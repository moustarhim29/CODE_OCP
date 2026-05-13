

import pandas as pd

from src.core.alerting import AlertingService
from src.core.engine import DQEngine
from src.db.repository import DQRepository
from src.services.issue_service import IssueService
from src.utils.logger import logger


class ScanService:
    def __init__(
        self,
        engine: DQEngine,
        repo: DQRepository,
        issue_service: IssueService,
    ):
        self._engine = engine
        self._repo = repo
        self._issue_service = issue_service
        self._alerter = AlertingService(repo=repo)

    def run(
        self,
        zone: str | None = None,
        domains: list[str] | None = None,
    ) -> list:
        """Run a DQ scan.

        Args:
            zone: bronze/silver/gold filter (passed through to engine).
            domains: Optional domain whitelist for non-admin users. None or
                     empty list = full scan (admin). Non-empty list = scan
                     restricted to tables in those domains. See
                     DQEngine.run_scan for join semantics.
        """
        # Always reload rules so UI edits take effect immediately
        self._engine.load_rules()

        # Refresh email maps in the issue service from the latest tables sheet
        tables_meta = self._engine.get_tables_metadata(include_reference=True)
        self._issue_service.set_tables_meta(tables_meta)

        # Run the scan — engine decides GX vs simulation
        results = self._engine.run_scan(zone=zone, domains=domains)

        if not results:
            logger.warning("ScanService.run: scan returned no results.")
            return results
        try:
            self._repo.save_multiple_results(results)
            logger.info(f"ScanService.run: persisted {len(results)} results to dq_runs.")
        except Exception as e:
            logger.error(f"ScanService.run: failed to persist results: {e}")

        # Auto-create issues (business logic in IssueService, not engine)
        self._issue_service.auto_create_from_scan(results)

        # Send email alerts
        try:
            summary = self._alerter.process_scan_results(results, tables_meta)
            logger.info(
                f"ScanService alerts: sent={summary['sent']} "
                f"skipped={summary['skipped']} errors={summary['errors']}"
            )
        except Exception as e:
            logger.error(f"ScanService: alerting failed (non-blocking): {e}")

        return results
