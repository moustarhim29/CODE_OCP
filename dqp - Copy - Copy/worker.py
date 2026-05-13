import logging
import os
import time
from datetime import datetime

try:
    from dotenv import load_dotenv
    load_dotenv(
        dotenv_path=os.path.join(os.path.dirname(__file__), ".env"),
        override=True,
    )
except ImportError:
    pass

from src.config import Config

try:
    Config.validate()
except EnvironmentError as e:
    print(f"[worker] FATAL — configuration invalide:\n{e}")
    raise SystemExit(1)

from src.core.alerting import AlertingService
from src.core.engine import DQEngine
from src.db.repository import DQRepository

logging.basicConfig(
    level=getattr(logging, Config.LOG_LEVEL, logging.INFO),
    format="%(asctime)s [worker] %(levelname)s %(message)s",
)
logger = logging.getLogger("dq_worker")


def _build_alerting_service() -> "tuple[AlertingService, object]":
    """Return (AlertingService, tables_meta DataFrame)."""
    repo   = DQRepository()
    engine = DQEngine(repo, excel_path=Config.EXCEL_RULES_PATH)
    return AlertingService(repo), engine.get_tables_metadata()


def _resolve_schedule_tz() -> str | None:
    """Pick the IANA timezone name to feed schedule.at(tz=...).

    Order of precedence:
      1. DQ_SCHEDULER_TZ (explicit override).
      2. TZ from the environment (e.g. 'Africa/Casablanca' from .env).

    Returns None if nothing is configured — in which case the schedule
    uses the container's local time.  On python:*-slim images the
    container clock is UTC unless tzdata + TZ are properly set up, so
    leaving this unset is usually a bug; we log a WARNING when we have
    to fall back to UTC.
    """
    return (os.getenv("DQ_SCHEDULER_TZ", "").strip() or
            os.getenv("TZ", "").strip() or None)


def _validate_tz(tz_name):
    """Verify the timezone string is usable by `schedule`.

    `schedule.at(tz=...)` requires pytz to be installed.  If it isn't,
    log a clear error and return None so the scheduler falls back to
    container-local time (still bad, but the worker keeps running and
    the operator sees what's wrong in the logs).
    """
    if not tz_name:
        return None
    try:
        import pytz
    except ImportError:
        logger.warning(
            "pytz is not installed - schedule cannot honor TZ=%s. "
            "Add 'pytz' to requirements.txt and rebuild the image, "
            "otherwise the schedule will run in the container's clock "
            "(usually UTC inside Docker).",
            tz_name,
        )
        return None
    try:
        pytz.timezone(tz_name)
    except Exception as e:
        logger.warning(
            "Timezone '%s' is not recognized by pytz (%s). "
            "Schedule will fall back to the container clock.",
            tz_name, e,
        )
        return None
    return tz_name


def _log_startup_diagnostics(scheduler_tz):
    """Print a clear summary of how time is going to be interpreted.

    This is the FIRST thing to look at when 'the email did not arrive':
    it tells you exactly what the worker thinks the current time is,
    what timezone the schedule is using, and what the next firing
    moment will be.
    """
    container_now = datetime.now()
    logger.info("=" * 60)
    logger.info("Worker time diagnostics")
    logger.info(f"  Container local time : {container_now.isoformat()}")
    logger.info(f"  TZ env var           : {os.getenv('TZ', '(unset)')}")
    logger.info(f"  DQ_SCHEDULER_TZ      : {os.getenv('DQ_SCHEDULER_TZ', '(unset)')}")
    if scheduler_tz:
        try:
            import pytz
            tz_now = datetime.now(pytz.timezone(scheduler_tz))
            logger.info(f"  Schedule timezone    : {scheduler_tz}")
            logger.info(f"  Time in {scheduler_tz}: {tz_now.isoformat()}")
        except Exception as e:
            logger.info(f"  Schedule timezone    : {scheduler_tz} (error: {e})")
    else:
        logger.warning(
            "  Schedule timezone    : (none - using container clock, "
            "which is typically UTC inside Docker)"
        )
    logger.info("=" * 60)


def main() -> None:
    import schedule

    logger.info(
        f"DQ Worker starting - mode={Config.DATA_MODE}, "
        f"env={Config.APP_ENV}, version={Config.APP_VERSION}, "
        f"tz={os.getenv('TZ', 'system')}"
    )

    # Ensure the DB schema (including dq_alert_log) exists before the
    # weekly job runs.  Previously this was done as a side-effect of
    # building the ScanService for the daily scan.
    DQRepository().init_db()

    weekly_time    = os.getenv("DQ_WEEKLY_REPORT_TIME", "08:00")
    weekly_day     = os.getenv("DQ_WEEKLY_REPORT_DAY", "tuesday").strip().lower()

    # Resolve the timezone that schedule.at(tz=...) will use.  On Docker,
    # the container clock is UTC unless tzdata + TZ are correctly set up;
    # passing tz= to schedule lets us bypass that whole problem and get
    # the right local-wall-clock semantics regardless of the container
    # clock.
    scheduler_tz = _validate_tz(_resolve_schedule_tz())
    _log_startup_diagnostics(scheduler_tz)

    def weekly_report() -> None:
        logger.info("Weekly domain report starting.")
        try:
            svc, tables_meta = _build_alerting_service()
            r = svc.send_weekly_domain_report(tables_meta=tables_meta)
            logger.info(
                f"Weekly report done: sent={r['sent']} "
                f"skipped={r['skipped']} errors={r['errors']}"
            )
        except Exception as e:
            logger.error(f"Weekly report failed: {e}", exc_info=True)

    # ── Build the schedule ──────────────────────────────────────────────
    # Only the weekly report is scheduled here. Per-scan emails are sent
    # by ScanService.run() whenever a scan is triggered manually from the
    # UI; no daily scheduled scan is registered.
    #
    # When scheduler_tz is set, schedule.at() interprets HH:MM in that
    # timezone - so DQ_WEEKLY_REPORT_TIME=11:05 + TZ=Africa/Casablanca
    # really means 11:05 Casablanca time, even if the container clock
    # itself is UTC.

    # Map the configured day name onto the schedule API.  Defaulting to
    # tuesday matches the requirement; the env var lets you change it
    # for testing without editing code.
    day_jobs = {
        "monday":    schedule.every().monday,
        "tuesday":   schedule.every().tuesday,
        "wednesday": schedule.every().wednesday,
        "thursday":  schedule.every().thursday,
        "friday":    schedule.every().friday,
        "saturday":  schedule.every().saturday,
        "sunday":    schedule.every().sunday,
    }
    if weekly_day not in day_jobs:
        logger.warning(
            f"DQ_WEEKLY_REPORT_DAY='{weekly_day}' is not a valid day name. "
            f"Falling back to 'tuesday'."
        )
        weekly_day = "tuesday"

    if scheduler_tz:
        day_jobs[weekly_day].at(weekly_time, tz=scheduler_tz).do(weekly_report)
    else:
        day_jobs[weekly_day].at(weekly_time).do(weekly_report)

    tz_suffix = f' ({scheduler_tz})' if scheduler_tz else ' (container clock)'
    logger.info(
        f"Weekly domain report scheduled every {weekly_day.capitalize()} "
        f"at {weekly_time}{tz_suffix}."
    )

    # Print the actual next-run datetime for every registered job, so
    # the operator can immediately see when the next email is going
    # to leave the worker.
    for job in schedule.get_jobs():
        logger.info(f"  Next run for {job.job_func.__name__}: {job.next_run}")

    while True:
        schedule.run_pending()
        time.sleep(30)


if __name__ == "__main__":
    main()