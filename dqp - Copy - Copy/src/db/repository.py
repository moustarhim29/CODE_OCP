from __future__ import annotations

import hashlib
import os
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Generator

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

try:
    from psycopg2.extras import execute_values as _pg_execute_values
except ImportError:
    _pg_execute_values = None

from src.utils.logger import logger


def _build_pg_url() -> str:
    from src.config import Config
    if Config.DATABASE_URL:
        return Config.DATABASE_URL
    return (
        f"postgresql+psycopg2://{Config.PG_USER}:{Config.PG_PASSWORD}"
        f"@{Config.PG_HOST}:{Config.PG_PORT}/{Config.PG_DB}"
    )


_pg_engine = None
_pg_engine_lock = __import__("threading").Lock()


def _get_pg_engine():
    global _pg_engine
    if _pg_engine is None:
        with _pg_engine_lock:
            if _pg_engine is None:
                url = _build_pg_url()
                _pg_engine = create_engine(
                    url, poolclass=QueuePool,
                    pool_size=5, max_overflow=10,
                    pool_pre_ping=True, pool_recycle=1800,
                    connect_args={"connect_timeout": 10},
                )
                logger.info(f"DQRepository: PostgreSQL — {url.split('@')[-1]}")
    return _pg_engine


class DQRepository:

    def __init__(self) -> None:
        self._engine = _get_pg_engine()

    @contextmanager
    def _conn(self) -> Generator:
        """Yield a raw DBAPI connection with auto commit/rollback."""
        con = self._engine.raw_connection()
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _read_sql(self, query: str, params=None) -> pd.DataFrame:
        con = self._engine.raw_connection()
        try:
            cur = con.cursor()
            cur.execute(query, tuple(params) if params else None)
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description] if cur.description else []
            con.rollback()
            return pd.DataFrame(rows, columns=cols)
        except Exception as e:
            con.rollback()
            logger.error(f"_read_sql: {e}")
            return pd.DataFrame()
        finally:
            con.close()

    def _to_sql(self, df: pd.DataFrame, table: str) -> None:
        """Bulk insert using psycopg2 execute_values (10-20× faster than executemany)."""
        if df.empty:
            return
        cols  = list(df.columns)
        col_s = ", ".join(f'"{c}"' for c in cols)
        rows  = [tuple(r) for r in df.itertuples(index=False, name=None)]
        with self._conn() as con:
            if _pg_execute_values is not None:
                _pg_execute_values(
                    con.cursor(),
                    f"INSERT INTO {table} ({col_s}) VALUES %s",
                    rows,
                    page_size=1000,
                )
            else:
                ph_s = ", ".join(["%s"] * len(cols))
                con.cursor().executemany(
                    f"INSERT INTO {table} ({col_s}) VALUES ({ph_s})", rows
                )

    def _upd(self, sql: str, params: list) -> bool:
        try:
            with self._conn() as con:
                con.cursor().execute(sql, tuple(params))
            return True
        except Exception as e:
            logger.error(f"_upd: {e}")
            return False


    def stable_cache_token(self) -> str:
        """Return a short deterministic string that changes only when new scan
        data is written to dq_failed_rows.

        Use this as the *_cache_token* parameter in @st.cache_data functions
        instead of id(repo).  id(repo) is the Python memory address of the
        repository object — it changes every time a new DQRepository() is
        instantiated (i.e. on every Streamlit rerun), which causes every
        module-level @st.cache_data call to miss unconditionally.

        This token is stable across reruns: it is the MD5 hex of the MAX
        run_timestamp in dq_failed_rows.  It only changes when save_failed_rows()
        writes new data, which is exactly when the UI should refresh.
        """
        try:
            r = self._read_sql(
                "SELECT MAX(run_timestamp)::text AS ts FROM dq_failed_rows"
            )
            raw = str(r.iloc[0]["ts"]) if not r.empty else "empty"
            return hashlib.md5(raw.encode()).hexdigest()[:16]
        except Exception:
            return "fallback"

    # Database initialisation

    def init_db(self) -> None:
        """Create all tables and seed default data. Safe to call on every boot."""
        from src.utils.password import hash_password
        import json as _j

        try:
            with self._conn() as con:
                c = con.cursor()
                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_runs (
                        run_id TEXT, run_timestamp TIMESTAMP, environment TEXT,
                        zone TEXT, data_object TEXT DEFAULT '', table_name TEXT,
                        column_name TEXT, dimension TEXT, rule_name TEXT,
                        rule_type TEXT, severity TEXT, pass_ratio REAL,
                        failed_count INTEGER, total_count INTEGER,
                        status TEXT, engine TEXT, details_json TEXT,
                        steward_email TEXT DEFAULT '',
                        owner_email TEXT DEFAULT '')
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_failed_rows (
                        id SERIAL PRIMARY KEY, run_id TEXT NOT NULL,
                        run_timestamp TIMESTAMP NOT NULL,
                        zone TEXT, table_name TEXT NOT NULL,
                        column_name TEXT NOT NULL,
                        rule_type TEXT, dimension TEXT, severity TEXT,
                        row_pk TEXT, row_value TEXT, error_reason TEXT)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_failed_rows_run
                    ON dq_failed_rows (run_id, table_name, column_name)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_failed_rows_ts
                    ON dq_failed_rows (run_timestamp)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_runs_ts
                    ON dq_runs (run_timestamp)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_runs_table
                    ON dq_runs (table_name, zone)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_runs_latest_lookup
                    ON dq_runs (zone, table_name, column_name, dimension, rule_name, run_timestamp DESC)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_runs_score_history
                    ON dq_runs (table_name, run_timestamp, zone, dimension)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_failed_rows_table_col
                    ON dq_failed_rows (table_name, column_name, dimension, run_timestamp DESC)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_failed_rows_table_run
                    ON dq_failed_rows (table_name, run_id, column_name, dimension, id)
                """)

                # Pre-computes the latest run_id per
                # (table_name, column_name, dimension) BY ANCHORING ON
                # dq_runs — which records every rule execution, not just
                # the ones that produced failed rows.
                #
                # Why this matters (this was the source of the
                # "5 anomalies but UI shows 4" bug): the previous MV was
                # built solely from dq_failed_rows.  If a rule produced 5
                # failed rows in run A and 0 in run B, the MV continued to
                # surface the 5 rows from run A indefinitely — they were
                # the "latest" failed rows but the latest *execution* found
                # nothing wrong.  Likewise the MV could mix run_ids from
                # different scans for the same table, leading to the
                # preview showing rows from one run and the count summing
                # rows from several.
                #
                # Anchoring on dq_runs ensures: "what is the most recent
                # run_id in which this exact (table, column, dimension)
                # was evaluated?"  We then surface failed rows ONLY for
                # that run_id.  No more cross-run contamination.
                #
                # MIGRATION: drop-and-recreate so an existing DB picks up
                # the corrected definition (CREATE ... IF NOT EXISTS would
                # silently keep the old, broken view).
                try:
                    c.execute("DROP MATERIALIZED VIEW IF EXISTS mv_latest_failed_rows")
                except Exception as _e:
                    logger.warning(f"drop mv_latest_failed_rows: {_e}")

                c.execute("""
                    CREATE MATERIALIZED VIEW mv_latest_failed_rows AS
                    SELECT
                        latest.table_name,
                        latest.column_name,
                        latest.dimension,
                        latest.run_id  AS latest_run_id,
                        latest.run_ts  AS latest_ts
                    FROM (
                        SELECT
                            table_name, column_name,
                            COALESCE(dimension, '') AS dimension,
                            run_id, run_timestamp AS run_ts,
                            ROW_NUMBER() OVER (
                                PARTITION BY table_name, column_name,
                                             COALESCE(dimension, '')
                                ORDER BY run_timestamp DESC
                            ) AS rn
                        FROM dq_runs
                        WHERE table_name IS NOT NULL
                          AND column_name IS NOT NULL
                    ) latest
                    WHERE latest.rn = 1
                """)
                # Unique index required for REFRESH CONCURRENTLY
                c.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_latest_pk
                    ON mv_latest_failed_rows (table_name, column_name, dimension, latest_run_id)
                """)

                # Stores pre-computed row counts per (table, column, dimension,
                # run_id).  count_failed_rows_filtered() reads from here
                # instead of doing COUNT(*) on dq_failed_rows.
                c.execute("""
                    CREATE TABLE IF NOT EXISTS failed_rows_summary (
                        id           SERIAL PRIMARY KEY,
                        table_name   TEXT NOT NULL,
                        column_name  TEXT NOT NULL,
                        dimension    TEXT,
                        severity     TEXT,
                        run_id       TEXT NOT NULL,
                        run_timestamp TIMESTAMP NOT NULL,
                        row_count    INTEGER NOT NULL DEFAULT 0,
                        UNIQUE (table_name, column_name, dimension, run_id))
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_summary_lookup
                    ON failed_rows_summary (table_name, column_name, dimension, run_id)
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_issues (
                        issue_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                        run_timestamp TIMESTAMP, zone TEXT,
                        table_name TEXT NOT NULL, column_name TEXT NOT NULL,
                        rule_type TEXT, dimension TEXT, severity TEXT,
                        failed_count INTEGER DEFAULT 0,
                        total_count INTEGER DEFAULT 0,
                        pass_ratio REAL DEFAULT 0.0,
                        issue_status TEXT DEFAULT 'open',
                        steward_email TEXT, owner_email TEXT,
                        custodian_email TEXT, assigned_to TEXT,
                        proposed_solution TEXT, owner_comment TEXT,
                        approved_by TEXT, action_taken TEXT,
                        created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP,
                        approved_at TIMESTAMP, resolved_at TIMESTAMP,
                        custodian_notified_at TIMESTAMP,
                        remediation_type TEXT DEFAULT '',
                        remediation_action TEXT DEFAULT '',
                        remediation_system TEXT DEFAULT '',
                        remediation_owner TEXT DEFAULT '',
                        remediation_due TEXT DEFAULT '',
                        register_ref TEXT DEFAULT '')
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_issues_status
                    ON dq_issues (issue_status, table_name)
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_corrections (
                        id SERIAL PRIMARY KEY, issue_id TEXT NOT NULL,
                        table_name TEXT NOT NULL, column_name TEXT NOT NULL,
                        row_pk TEXT NOT NULL, original_value TEXT,
                        corrected_value TEXT NOT NULL,
                        correction_note TEXT, corrected_by TEXT,
                        corrected_at TIMESTAMP NOT NULL,
                        created_at TIMESTAMP,
                        approved INTEGER DEFAULT 0,
                        exported INTEGER DEFAULT 0,
                        correction_action TEXT DEFAULT 'UPDATE')
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_corrections_issue
                    ON dq_corrections (issue_id, table_name)
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_alert_log (
                        id SERIAL PRIMARY KEY, alert_id TEXT NOT NULL UNIQUE,
                        sent_at TIMESTAMP NOT NULL,
                        alert_type TEXT NOT NULL,
                        trigger_event TEXT, run_id TEXT,
                        table_name TEXT, column_name TEXT,
                        dimension TEXT, rule_type TEXT,
                        severity TEXT, pass_ratio REAL,
                        failed_count INTEGER, status TEXT,
                        steward_name TEXT,
                        steward_email TEXT NOT NULL,
                        custom_note TEXT,
                        smtp_delivered INTEGER DEFAULT 0,
                        error_message TEXT)
                """)
                c.execute("""
                    CREATE INDEX IF NOT EXISTS idx_alert_log_sent
                    ON dq_alert_log (sent_at DESC, steward_email)
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_users (
                        id SERIAL PRIMARY KEY, username TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        full_name TEXT DEFAULT '',
                        email TEXT DEFAULT '',
                        role TEXT NOT NULL DEFAULT 'steward',
                        domains TEXT DEFAULT '[]',
                        is_active INTEGER DEFAULT 1,
                        created_at TEXT DEFAULT '',
                        updated_at TEXT DEFAULT '',
                        last_login TEXT,
                        created_by TEXT DEFAULT 'admin',
                        notes TEXT DEFAULT '')
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_admin_audit (
                        id SERIAL PRIMARY KEY, action TEXT NOT NULL,
                        target_user TEXT,
                        performed_by TEXT NOT NULL,
                        details TEXT DEFAULT '',
                        timestamp TEXT DEFAULT '')
                """)

                c.execute("""
                    CREATE TABLE IF NOT EXISTS dq_roles (
                        id SERIAL PRIMARY KEY, role_name TEXT UNIQUE NOT NULL,
                        label TEXT NOT NULL,
                        color TEXT DEFAULT '#374151',
                        permissions TEXT DEFAULT '[]',
                        description TEXT DEFAULT '')
                """)

                con.commit()
                roles = [
                    ("admin",   "Administrateur", "#7C3AED",
                     _j.dumps(["view_all","edit_rules","manage_users","run_scan",
                               "approve_corrections","view_issues","view_audit",
                               "manage_settings"]),
                     "Accès complet"),
                    ("steward", "Data Steward",   "#D97706",
                     _j.dumps(["view_all","propose_corrections","view_issues","run_scan"]),
                     "Analyse les issues"),
                    ("owner",   "Data Owner",     "#16A34A",
                     _j.dumps(["view_all","approve_corrections","view_issues"]),
                     "Valide et approuve"),
                    ("viewer",  "Lecteur",        "#0054A6",
                     _j.dumps(["view_all"]),
                     "Lecture seule"),
                ]
                for r in roles:
                    c.execute(
                        "INSERT INTO dq_roles "
                        "(role_name,label,color,permissions,description) "
                        "VALUES (%s,%s,%s,%s,%s) "
                        "ON CONFLICT (role_name) DO NOTHING",
                        r,
                    )
                plain  = os.getenv("DQ_AUTH_PASSWORD", "ocp2026")
                h      = hash_password(plain)
                now_s  = datetime.now().isoformat()
                c.execute(
                    "INSERT INTO dq_users "
                    "(username,password_hash,full_name,email,role,domains,"
                    "created_by,created_at,updated_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT (username) DO UPDATE SET "
                    "password_hash = EXCLUDED.password_hash, "
                    "updated_at    = EXCLUDED.updated_at",
                    ("admin", h, "Administrateur Système", "admin@ocp.ma",
                     "admin", "[]", "system", now_s, now_s),
                )

                con.commit()
                self._sync_env_users(conn=con)
                con.commit()

                # ── Schema migrations (safe to re-run on every boot) ──────────
                for col, definition in [
                    ("steward_email", "TEXT DEFAULT ''"),
                    ("owner_email",   "TEXT DEFAULT ''"),
                ]:
                    try:
                        c.execute(
                            f"ALTER TABLE dq_runs ADD COLUMN {col} {definition}"
                        )
                        con.commit()
                        logger.info(f"Migration: added dq_runs.{col}")
                    except Exception:
                        pass  # column already exists — safe to ignore

            logger.info("Database ready (PostgreSQL).")

        except Exception as e:
            logger.error(f"init_db failed: {e}")
            raise

    def _sync_env_users(self, conn=None) -> None:
        """Upsert users declared in DQ_USERS=user:pass:role:email,... into dq_users."""
        from src.utils.password import hash_password
        raw = os.getenv("DQ_USERS", "").strip()
        if not raw:
            return
        own = conn is None
        if own:
            conn = self._engine.raw_connection()
        now    = datetime.now().isoformat()
        synced = 0
        try:
            cur = conn.cursor()
            for entry in raw.split(","):
                parts = [p.strip() for p in entry.strip().split(":")]
                if len(parts) < 3:
                    continue
                uname, pwd, role = parts[0], parts[1], parts[2]
                email = parts[3] if len(parts) > 3 else ""
                # 5th field: pipe-separated domain list, e.g. "procurement|finance"
                raw_domains = parts[4] if len(parts) > 4 else ""
                import json as _json
                if raw_domains:
                    domains_json = _json.dumps([d.strip() for d in raw_domains.split("|") if d.strip()])
                else:
                    domains_json = "[]"
                if not uname or not pwd:
                    continue
                cur.execute(
                    "SELECT password_hash FROM dq_users WHERE username=%s",
                    (uname,),
                )
                row = cur.fetchone()
                h = row[0] if (row and str(row[0]).startswith("$2b$")) else hash_password(pwd)
                cur.execute(
                    "INSERT INTO dq_users "
                    "(username,password_hash,role,email,domains,created_by,created_at,updated_at) "
                    "VALUES (%s,%s,%s,%s,%s,'env',%s,%s) "
                    "ON CONFLICT(username) DO UPDATE SET "
                    "password_hash = EXCLUDED.password_hash, "
                    "role          = EXCLUDED.role, "
                    "domains       = EXCLUDED.domains, "
                    "email         = CASE WHEN EXCLUDED.email != '' "
                    "                THEN EXCLUDED.email "
                    "                ELSE dq_users.email END, "
                    "updated_at    = EXCLUDED.updated_at",
                    (uname, h, role, email, domains_json, now, now),
                )
                synced += 1
            conn.commit()
            if synced:
                logger.info(f"_sync_env_users: {synced} user(s) synced.")
        except Exception as e:
            logger.error(f"_sync_env_users: {e}")
        finally:
            if own:
                conn.close()

    def log_alerts_bulk(self, entries: list) -> bool:
        if not entries:
            return True
        try:
            now = datetime.now().isoformat()
            for e in entries:
                e.setdefault("alert_id", str(uuid.uuid4()))
                e.setdefault("sent_at", now)
            self._to_sql(pd.DataFrame(entries), "dq_alert_log")
            return True
        except Exception as e:
            logger.error(f"log_alerts_bulk: {e}")
            return False

    def get_alert_log(self, limit: int = 200) -> pd.DataFrame:
        return self._read_sql(
            f"SELECT * FROM dq_alert_log ORDER BY sent_at DESC LIMIT {int(limit)}"
        )

    def get_alert_log_stats(self) -> dict:
        try:
            df = self._read_sql(
                "SELECT COUNT(*) AS total, SUM(smtp_delivered) AS delivered, "
                "COUNT(DISTINCT steward_email) AS unique_stewards, "
                "COUNT(DISTINCT table_name) AS unique_tables, "
                "SUM(CASE WHEN alert_type='auto' THEN 1 ELSE 0 END) AS auto_count, "
                "SUM(CASE WHEN alert_type='manual' THEN 1 ELSE 0 END) AS manual_count "
                "FROM dq_alert_log"
            )
            if df.empty:
                return {}
            row = df.iloc[0]
            return {k: int(row[k]) if row[k] is not None else 0
                    for k in ["total","delivered","unique_stewards",
                               "unique_tables","auto_count","manual_count"]}
        except Exception as e:
            logger.error(f"get_alert_log_stats: {e}")
            return {}

    def save_run_result(self, result: dict) -> None:
        try:
            self._to_sql(pd.DataFrame([result]), "dq_runs")
        except Exception as e:
            logger.error(f"save_run_result: {e}")

    def save_multiple_results(self, results: list[dict]) -> None:
        try:
            self._to_sql(pd.DataFrame(results), "dq_runs")
            logger.info(f"Saved {len(results)} scan results.")
        except Exception as e:
            logger.error(f"save_multiple_results: {e}")

    # Zone → allowed dimensions mapping.
    _ZONE_ALLOWED_DIMS: dict = {
        "Bronze": ("Completeness", "Uniqueness", "Validity", "Consistency", "Accuracy","Timeliness"),
        "Silver": ("Accuracy", "Completeness", "Consistency", "Uniqueness", "Validity","Timeliness"),
        "Gold":   ("Consistency", "Timeliness"),
    }

    def _zone_dim_filter_sql(self) -> tuple[str, list]:
        ph = "%s"
        clauses: list[str] = []
        params:  list      = []

        for zone, dims in self._ZONE_ALLOWED_DIMS.items():
            phs = ", ".join([ph] * len(dims))
            clauses.append(f"(zone = {ph} AND dimension IN ({phs}))")
            params += [zone, *dims]

        known_zones_phs = ", ".join([ph] * len(self._ZONE_ALLOWED_DIMS))
        clauses.append(f"zone NOT IN ({known_zones_phs})")
        params += list(self._ZONE_ALLOWED_DIMS.keys())

        return "(" + " OR ".join(clauses) + ")", params

    def get_latest_results(self, zone: str | None = None,
                           table_name: str | None = None) -> pd.DataFrame:
        ph = "%s"
        try:
            dc, dp = self._zone_dim_filter_sql()
            q = (
                f"SELECT * FROM ("
                f"SELECT *, ROW_NUMBER() OVER("
                f"PARTITION BY zone,table_name,column_name,dimension,rule_name "
                f"ORDER BY run_timestamp DESC) AS rn "
                f"FROM dq_runs WHERE {dc}) sub WHERE rn=1"
            )
            params = list(dp)
            conds  = []
            if zone:
                conds.append(f"zone={ph}"); params.append(zone)
            if table_name:
                conds.append(f"table_name={ph}"); params.append(table_name)
            if conds:
                q += " AND " + " AND ".join(conds)
            df = self._read_sql(q, params)
            if not df.empty and "rn" in df.columns:
                df = df.drop(columns=["rn"])
            return df
        except Exception as e:
            logger.error(f"get_latest_results: {e}")
            return pd.DataFrame()

    def get_score_history(self, domain_tables: list = None) -> pd.DataFrame:
        ph = "%s"
        try:
            q      = ("SELECT run_timestamp,zone,dimension,table_name,"
                      "AVG(pass_ratio)*100 AS score FROM dq_runs")
            params: list = []
            if domain_tables:
                phs = ",".join([ph]*len(domain_tables))
                q  += f" WHERE table_name IN ({phs})"
                params = list(domain_tables)
            q += " GROUP BY run_timestamp,zone,dimension,table_name ORDER BY run_timestamp"
            return self._read_sql(q, params)
        except Exception as e:
            logger.error(f"get_score_history: {e}")
            return pd.DataFrame()

    def get_column_score_history(self, zone_tables: list) -> pd.DataFrame:
        ph = "%s"
        try:
            if not zone_tables:
                return pd.DataFrame()
            phs = ",".join([ph]*len(zone_tables))
            return self._read_sql(
                f"SELECT run_timestamp,table_name,column_name,"
                f"AVG(pass_ratio)*100 AS score FROM dq_runs "
                f"WHERE table_name IN ({phs}) "
                f"GROUP BY run_timestamp,table_name,column_name ORDER BY run_timestamp",
                list(zone_tables),
            )
        except Exception as e:
            logger.error(f"get_column_score_history: {e}")
            return pd.DataFrame()

    def get_previous_results(self, days_ago: int = 7) -> pd.DataFrame:
        ph = "%s"
        try:
            ts_rows = self._read_sql(
                "SELECT DISTINCT run_timestamp FROM dq_runs "
                "ORDER BY run_timestamp DESC LIMIT 2"
            )
            if ts_rows.empty or len(ts_rows) < 2:
                return pd.DataFrame()

            prev_ts = ts_rows.iloc[1]["run_timestamp"]

            dc, dp = self._zone_dim_filter_sql()
            q = (
                f"SELECT * FROM ("
                f"SELECT *, ROW_NUMBER() OVER("
                f"PARTITION BY zone,table_name,column_name,dimension,rule_name "
                f"ORDER BY run_timestamp DESC) AS rn "
                f"FROM dq_runs WHERE run_timestamp<={ph} AND {dc}) sub WHERE rn=1"
            )
            df = self._read_sql(q, [prev_ts] + list(dp))
            if not df.empty and "rn" in df.columns:
                df = df.drop(columns=["rn"])
            return df
        except Exception as e:
            logger.error(f"get_previous_results: {e}")
            return pd.DataFrame()

    def clear_results(self) -> None:
        try:
            with self._conn() as con:
                con.cursor().execute("DELETE FROM dq_runs")
        except Exception as e:
            logger.error(f"clear_results: {e}")

    def purge_old_results(self, retention_days: int = 90) -> dict[str, int]:
        """Delete dq_runs and dq_failed_rows older than retention_days.
        Refreshes the MV and rebuilds summary counts afterwards.
        """
        from datetime import timedelta
        ph = "%s"
        totals = {"runs": 0, "failed_rows": 0}
        cutoff = datetime.now() - timedelta(days=retention_days)
        try:
            with self._conn() as con:
                cur = con.cursor()
                cur.execute(
                    f"DELETE FROM dq_runs WHERE run_timestamp < {ph}", (cutoff,)
                )
                totals["runs"] = cur.rowcount if hasattr(cur, "rowcount") else -1
                cur.execute(
                    f"DELETE FROM dq_failed_rows WHERE run_timestamp < {ph}", (cutoff,)
                )
                totals["failed_rows"] = cur.rowcount if hasattr(cur, "rowcount") else -1
            # Keep MV and summary in sync after bulk delete
            self.refresh_mv()
            self._rebuild_summary()
            logger.info(
                f"purge_old_results: deleted {totals['runs']} runs and "
                f"{totals['failed_rows']} failed_rows rows."
            )
        except Exception as e:
            logger.error(f"purge_old_results: {e}")
        return totals

    def purge_stale_results(self) -> int:
        """Remove orphaned dq_runs rows that have no matching failed rows."""
        try:
            with self._conn() as con:
                cur = con.cursor()
                cur.execute(
                    "DELETE FROM dq_runs WHERE run_id NOT IN "
                    "(SELECT DISTINCT run_id FROM dq_failed_rows) "
                    "AND status IN ('FAIL','WARN')"
                )
                deleted = cur.rowcount if hasattr(cur, "rowcount") else 0
            return deleted
        except Exception as e:
            logger.error(f"purge_stale_results: {e}")
            return 0

    def purge_ghost_column_results(self, table_name: str, bad_columns: list) -> int:
        if not bad_columns:
            return 0
        ph = "%s"
        try:
            phs = ",".join([ph] * len(bad_columns))
            with self._conn() as con:
                cur = con.cursor()
                cur.execute(
                    f"DELETE FROM dq_runs WHERE table_name={ph} "
                    f"AND column_name IN ({phs})",
                    tuple([table_name] + bad_columns),
                )
                deleted = cur.rowcount if hasattr(cur, "rowcount") else 0
            return deleted
        except Exception as e:
            logger.error(f"purge_ghost_column_results: {e}")
            return 0


    def save_failed_rows(self, rows: list[dict]) -> None:
        """Persist failed rows, refresh MV, and upsert summary counts.

        after inserting rows we atomically upsert into
        failed_rows_summary so that downstream code can read pre-aggregated
        counts.  The unique key is (table, column, dimension, run_id), so
        each run gets its own row — no cross-run accumulation.

        Within a single run we still need to add (multiple batches of the
        same run can call save_failed_rows()).  Since count_*() now reads
        directly from dq_failed_rows via the MV, this summary table is
        purely informational — it is NOT trusted for the headline counts
        any more.

        REFRESH MATERIALIZED VIEW is non-CONCURRENT after the first
        creation so we always get a fresh snapshot.  CONCURRENT was unsafe
        because the new MV depends on dq_runs, which means save_run_result
        callers also need an updated view.  A plain REFRESH is fast at
        this volume.

        OPT-5 (new): The summary upsert used to run row-by-row via
        cur.execute() — O(groups) round-trips per scan.  Replaced with
        execute_values so the whole upsert is one round-trip.  On a scan
        with 500+ distinct (table, column, dimension, run_id) groups this
        is the difference between 2-3 seconds and 50 ms.
        """
        if not rows:
            return
        try:
            self._to_sql(pd.DataFrame(rows), "dq_failed_rows")
        except Exception as e:
            logger.error(f"save_failed_rows (insert): {e}")
            return

        # OPT-2/upsert summary counts in ONE round-trip.
        try:
            df = pd.DataFrame(rows)
            grp = (
                df.groupby(["table_name", "column_name", "dimension", "run_id",
                             "run_timestamp", "severity"], dropna=False)
                  .size()
                  .reset_index(name="row_count")
            )
            # Build tuple list once (faster than iterrows), then one bulk upsert.
            tuples = [
                (
                    str(r.table_name), str(r.column_name),
                    str(r.dimension) if r.dimension is not None else "",
                    str(r.severity) if r.severity is not None else "",
                    str(r.run_id), r.run_timestamp, int(r.row_count),
                )
                for r in grp.itertuples(index=False)
            ]

            with self._conn() as con:
                cur = con.cursor()
                if _pg_execute_values is not None and tuples:
                    _pg_execute_values(
                        cur,
                        "INSERT INTO failed_rows_summary "
                        "(table_name, column_name, dimension, severity, "
                        " run_id, run_timestamp, row_count) "
                        "VALUES %s "
                        "ON CONFLICT (table_name, column_name, dimension, run_id) "
                        # Per-run additive (multiple batches in same run).
                        # Across different runs the key changes, so no
                        # cross-run accumulation is possible.
                        "DO UPDATE SET row_count = failed_rows_summary.row_count "
                        "                         + EXCLUDED.row_count, "
                        "              severity = EXCLUDED.severity",
                        tuples,
                        page_size=500,
                    )
                elif tuples:
                    cur.executemany(
                        "INSERT INTO failed_rows_summary "
                        "(table_name, column_name, dimension, severity, "
                        " run_id, run_timestamp, row_count) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT (table_name, column_name, dimension, run_id) "
                        "DO UPDATE SET row_count = failed_rows_summary.row_count "
                        "                         + EXCLUDED.row_count, "
                        "              severity = EXCLUDED.severity",
                        tuples,
                    )
        except Exception as e:
            logger.error(f"save_failed_rows (summary upsert): {e}")

        self.refresh_mv()

    def refresh_mv(self) -> None:
        """Refresh mv_latest_failed_rows so the latest run is visible.

        Tries CONCURRENTLY first (non-blocking reads).  If the MV has just
        been recreated (by init_db migration) it has never been populated,
        so CONCURRENTLY would fail with "must be populated first" — in
        that case we fall back to a plain REFRESH which builds the
        initial snapshot.
        """
        try:
            with self._conn() as con:
                con.autocommit = True
                cur = con.cursor()
                try:
                    cur.execute(
                        "REFRESH MATERIALIZED VIEW CONCURRENTLY mv_latest_failed_rows"
                    )
                except Exception:
                    # First-time refresh after CREATE — needs non-concurrent
                    cur.execute(
                        "REFRESH MATERIALIZED VIEW mv_latest_failed_rows"
                    )
                con.autocommit = False
        except Exception as e:
            logger.warning(f"refresh_mv (non-blocking): {e}")

    def _rebuild_summary(self) -> None:
        """Rebuild failed_rows_summary from scratch (used after bulk purge)."""
        try:
            with self._conn() as con:
                cur = con.cursor()
                cur.execute("TRUNCATE failed_rows_summary")
                cur.execute("""
                    INSERT INTO failed_rows_summary
                        (table_name, column_name, dimension, severity, run_id, run_timestamp, row_count)
                    SELECT table_name, column_name,
                           COALESCE(dimension,'') AS dimension,
                           COALESCE(severity,'')  AS severity,
                           run_id, MAX(run_timestamp) AS run_timestamp,
                           COUNT(*) AS row_count
                    FROM dq_failed_rows
                    GROUP BY table_name, column_name, dimension, severity, run_id
                    ON CONFLICT (table_name, column_name, dimension, run_id)
                    DO UPDATE SET row_count = EXCLUDED.row_count,
                                  severity  = EXCLUDED.severity
                """)
        except Exception as e:
            logger.error(f"_rebuild_summary: {e}")

    # ══════════════════════════════════════════════════════════════════════════

    # ══════════════════════════════════════════════════════════════════════════

    def get_latest_failed_rows_for_table(
        self, table_name: str, column_name=None, limit: int = 500
    ) -> pd.DataFrame:
        """JOINs mv_latest_failed_rows instead of inline subquery.

        Note: dq_failed_rows.dimension may be NULL or '' so we COALESCE both
        sides of the join — the MV stores '' for NULL dimensions.
        """
        ph = "%s"
        try:
            if column_name:
                r = self._read_sql(
                    f"SELECT run_id FROM dq_failed_rows "
                    f"WHERE table_name={ph} AND column_name={ph} "
                    f"GROUP BY run_id ORDER BY MAX(run_timestamp) DESC LIMIT 1",
                    [table_name, column_name],
                )
                if r.empty:
                    return pd.DataFrame()
                lid = r["run_id"].iloc[0]
                return self._read_sql(
                    f"SELECT * FROM dq_failed_rows "
                    f"WHERE table_name={ph} AND column_name={ph} AND run_id={ph} "
                    f"ORDER BY id LIMIT {int(limit)}",
                    [table_name, column_name, lid],
                )

            return self._read_sql(
                f"SELECT fr.* FROM dq_failed_rows fr "
                f"JOIN mv_latest_failed_rows mv "
                f"  ON  fr.table_name  = mv.table_name "
                f"  AND fr.column_name = mv.column_name "
                f"  AND COALESCE(fr.dimension, '') = mv.dimension "
                f"  AND fr.run_id      = mv.latest_run_id "
                f"WHERE fr.table_name = {ph} "
                f"ORDER BY fr.column_name, fr.dimension, fr.id "
                f"LIMIT {int(limit)}",
                [table_name],
            )
        except Exception as e:
            logger.error(f"get_latest_failed_rows_for_table: {e}")
            return pd.DataFrame()

    def get_failed_rows_filtered(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
        severity: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> pd.DataFrame:
        """Return failed rows for the LATEST run of each (col, dim) combo.

        JOINs mv_latest_failed_rows so we don't re-evaluate the
        ROW_NUMBER() subquery on every call.

        Correctness fixes (vs previous version):
          - dimension JOIN uses COALESCE on both sides — dq_failed_rows
            may store NULL or '' for the dimension; the MV always stores ''.
          - When the caller passes a dimension filter we COALESCE it the
            same way so '' and NULL both match the requested dimension.
          - Deterministic ordering by id so the same offset returns the
            same slice across calls (preview ↔ export consistency).
        """
        ph = "%s"
        try:
            join_conds = [
                "fr.table_name  = mv.table_name",
                "fr.column_name = mv.column_name",
                "COALESCE(fr.dimension, '') = mv.dimension",
                "fr.run_id      = mv.latest_run_id",
            ]

            where_parts = [f"fr.table_name = {ph}"]
            params: list = [table_name]

            if column_name:
                where_parts.append(f"fr.column_name = {ph}")
                params.append(column_name)
            if dimension:
                where_parts.append(f"COALESCE(fr.dimension, '') = {ph}")
                params.append(dimension)
            if severity:
                where_parts.append(f"fr.severity = {ph}")
                params.append(severity)

            where_clause = " AND ".join(where_parts)
            join_clause  = " AND ".join(join_conds)

            return self._read_sql(
                f"SELECT fr.* FROM dq_failed_rows fr "
                f"JOIN mv_latest_failed_rows mv ON {join_clause} "
                f"WHERE {where_clause} "
                f"ORDER BY fr.column_name, fr.dimension, fr.id "
                f"LIMIT {int(limit)} OFFSET {int(offset)}",
                params,
            )
        except Exception as e:
            logger.error(f"get_failed_rows_filtered: {e}")
            return pd.DataFrame()

    def count_failed_rows_filtered(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
        severity: str | None = None,
    ) -> int:
        """Count failed rows for the LATEST run of each (col, dim) combo.

        Counts directly from dq_failed_rows filtered through
        mv_latest_failed_rows.  We deliberately do NOT use
        failed_rows_summary here: that table accumulates with a `+=`
        upsert per run, so SUM(row_count) over multiple runs would
        double-count.  An exact COUNT(*) is fast enough at this volume
        and is the only way to guarantee the count matches what
        get_failed_rows_filtered() / get_all_failed_rows_for_export()
        actually return.
        """
        ph = "%s"
        try:
            where_parts = [f"fr.table_name = {ph}"]
            params: list = [table_name]

            if column_name:
                where_parts.append(f"fr.column_name = {ph}")
                params.append(column_name)
            if dimension:
                where_parts.append(f"COALESCE(fr.dimension, '') = {ph}")
                params.append(dimension)
            if severity:
                where_parts.append(f"fr.severity = {ph}")
                params.append(severity)

            where_clause = " AND ".join(where_parts)

            r = self._read_sql(
                f"SELECT COUNT(*) AS n "
                f"FROM dq_failed_rows fr "
                f"JOIN mv_latest_failed_rows mv "
                f"  ON  fr.table_name  = mv.table_name "
                f"  AND fr.column_name = mv.column_name "
                f"  AND COALESCE(fr.dimension, '') = mv.dimension "
                f"  AND fr.run_id      = mv.latest_run_id "
                f"WHERE {where_clause}",
                params,
            )
            return int(r.iloc[0]["n"]) if not r.empty else 0
        except Exception as e:
            logger.error(f"count_failed_rows_filtered: {e}")
            # Fallback: ROW_NUMBER() subquery on dq_failed_rows alone.
            # Used when the MV is missing/corrupted; correct but slower.
            try:
                where_parts2 = [f"table_name = {ph}"]
                params2: list = [table_name]
                if column_name:
                    where_parts2.append(f"column_name = {ph}")
                    params2.append(column_name)
                if dimension:
                    where_parts2.append(f"COALESCE(dimension, '') = {ph}")
                    params2.append(dimension)
                if severity:
                    where_parts2.append(f"severity = {ph}")
                    params2.append(severity)
                wc = " AND ".join(where_parts2)
                r2 = self._read_sql(
                    f"SELECT COUNT(*) AS n FROM dq_failed_rows fr "
                    f"WHERE {wc} AND fr.run_id IN ("
                    f"  SELECT run_id FROM ("
                    f"    SELECT run_id, ROW_NUMBER() OVER ("
                    f"      PARTITION BY column_name, COALESCE(dimension,'') "
                    f"      ORDER BY MAX(run_timestamp) DESC"
                    f"    ) AS rn "
                    f"    FROM dq_failed_rows "
                    f"    WHERE table_name = {ph}"
                    + (f" AND column_name = {ph}" if column_name else "")
                    + "    GROUP BY column_name, COALESCE(dimension,''), run_id"
                    + "  ) sub WHERE rn = 1"
                    + ")",
                    params2 + [table_name] + ([column_name] if column_name else []),
                )
                return int(r2.iloc[0]["n"]) if not r2.empty else 0
            except Exception:
                return 0

    def count_distinct_failing_pks(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
    ) -> int:
        """Count DISTINCT row_pk values across latest-run failed rows.

        Returns the true number of unique source rows in failure across
        whichever (column, dimension) slice is requested.  Uses the MV so
        it stays consistent with get_failed_rows_filtered() / count_*().
        """
        ph = "%s"
        try:
            mv_where_parts = [f"fr.table_name = {ph}"]
            mv_params: list = [table_name]
            if column_name:
                mv_where_parts.append(f"fr.column_name = {ph}")
                mv_params.append(column_name)
            if dimension:
                mv_where_parts.append(f"COALESCE(fr.dimension, '') = {ph}")
                mv_params.append(dimension)
            mv_where = " AND ".join(mv_where_parts)
            r = self._read_sql(
                f"SELECT COUNT(DISTINCT fr.row_pk) AS n "
                f"FROM dq_failed_rows fr "
                f"JOIN mv_latest_failed_rows mv "
                f"  ON  fr.table_name  = mv.table_name "
                f"  AND fr.column_name = mv.column_name "
                f"  AND COALESCE(fr.dimension, '') = mv.dimension "
                f"  AND fr.run_id      = mv.latest_run_id "
                f"WHERE {mv_where}",
                mv_params,
            )
            if not r.empty:
                return int(r.iloc[0]["n"])
        except Exception as e:
            logger.warning(f"count_distinct_failing_pks MV path failed ({e}), fallback")
        # Fallback: ROW_NUMBER() inline — correct even if MV is missing.
        try:
            inner_where = [f"table_name = {ph}"]
            inner_params: list = [table_name]
            if column_name:
                inner_where.append(f"column_name = {ph}")
                inner_params.append(column_name)
            if dimension:
                inner_where.append(f"COALESCE(dimension, '') = {ph}")
                inner_params.append(dimension)
            iwc = " AND ".join(inner_where)
            r2 = self._read_sql(
                f"SELECT COUNT(DISTINCT row_pk) AS n FROM dq_failed_rows fr "
                f"WHERE {iwc} AND fr.run_id IN ("
                f"  SELECT run_id FROM ("
                f"    SELECT run_id, ROW_NUMBER() OVER ("
                f"      PARTITION BY column_name, COALESCE(dimension,'') "
                f"      ORDER BY MAX(run_timestamp) DESC"
                f"    ) AS rn "
                f"    FROM dq_failed_rows WHERE {iwc} "
                f"    GROUP BY column_name, COALESCE(dimension,''), run_id"
                f"  ) sub WHERE rn = 1"
                f")",
                inner_params + inner_params,
            )
            return int(r2.iloc[0]["n"]) if not r2.empty else 0
        except Exception:
            return 0

    def count_distinct_parent_docs(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
    ) -> int:
        """Count DISTINCT parent documents impacted by failures.

        Row_pk stored in dq_failed_rows is the composite line-item key,
        e.g. "1600006749|1410".  For tables with no natural unique
        composite PK (Rapport_Detail_participation), the engine appends
        a hash disambiguator: "Doc2937673663#a1b2c3d4e5".  The parent
        document is everything BEFORE the first '|' AND before the '#'
        — i.e. the first natural-PK fragment.

        Used by Vue Anomalies to show "N documents impactés · M lignes
        en échec" so users see both scale AND blast radius.
        """
        ph = "%s"
        try:
            mv_where_parts = [f"fr.table_name = {ph}"]
            mv_params: list = [table_name]
            if column_name:
                mv_where_parts.append(f"fr.column_name = {ph}")
                mv_params.append(column_name)
            if dimension:
                mv_where_parts.append(f"COALESCE(fr.dimension, '') = {ph}")
                mv_params.append(dimension)
            mv_where = " AND ".join(mv_where_parts)
            # Strip everything after '#' (hash disambiguator) OR '|'
            # (composite separator), whichever comes first.  The result
            # is the first natural-PK fragment = the parent document.
            r = self._read_sql(
                f"SELECT COUNT(DISTINCT "
                f"  SPLIT_PART(SPLIT_PART(fr.row_pk, '#', 1), '|', 1)"
                f") AS n "
                f"FROM dq_failed_rows fr "
                f"JOIN mv_latest_failed_rows mv "
                f"  ON  fr.table_name  = mv.table_name "
                f"  AND fr.column_name = mv.column_name "
                f"  AND COALESCE(fr.dimension, '') = mv.dimension "
                f"  AND fr.run_id      = mv.latest_run_id "
                f"WHERE {mv_where}",
                mv_params,
            )
            return int(r.iloc[0]["n"]) if not r.empty else 0
        except Exception as e:
            logger.warning(f"count_distinct_parent_docs: {e}")
            return 0

    def get_all_failed_rows_for_export(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
        severity: str | None = None,
    ) -> pd.DataFrame:
        """Return ALL latest failed rows for export — no LIMIT.

        CRITICAL: this MUST return exactly the same rows that
        get_failed_rows_filtered() returns (without the limit), and
        exactly the count that count_failed_rows_filtered() reports.
        Any divergence here is the cause of the
        "Excel export contains the same rows as the on-screen preview"
        bug — the previous version only fell back to the slower-but-
        correct ROW_NUMBER() path when the MV returned ZERO rows; a
        partial-but-non-empty MV slipped through and the export
        inherited the truncated set.

        We therefore use exactly the same MV-anchored query as the
        preview, with no LIMIT, and only fall back to the inline
        ROW_NUMBER() if the MV query itself errors out.
        """
        ph = "%s"

        # ── Primary: MV JOIN — same query shape as get_failed_rows_filtered ─
        try:
            where_parts = [f"fr.table_name = {ph}"]
            params: list = [table_name]
            if column_name:
                where_parts.append(f"fr.column_name = {ph}")
                params.append(column_name)
            if dimension:
                where_parts.append(f"COALESCE(fr.dimension, '') = {ph}")
                params.append(dimension)
            if severity:
                where_parts.append(f"fr.severity = {ph}")
                params.append(severity)
            where_clause = " AND ".join(where_parts)

            df = self._read_sql(
                f"SELECT fr.* FROM dq_failed_rows fr "
                f"JOIN mv_latest_failed_rows mv "
                f"  ON  fr.table_name  = mv.table_name "
                f"  AND fr.column_name = mv.column_name "
                f"  AND COALESCE(fr.dimension, '') = mv.dimension "
                f"  AND fr.run_id      = mv.latest_run_id "
                f"WHERE {where_clause} "
                f"ORDER BY fr.column_name, fr.dimension, fr.id",
                params,
            )
            # Return whatever the MV gives us — including an empty result.
            # An empty result here means "no failed rows for the latest run
            # of this slice", which is the correct answer.  The fallback
            # path is only for hard errors (MV missing, etc).
            return df
        except Exception as e:
            logger.warning(
                f"get_all_failed_rows_for_export MV path failed ({e}), fallback"
            )

        # ── Fallback: inline ROW_NUMBER() — slower but correct without MV ─
        try:
            where_parts2 = [f"table_name = {ph}"]
            params2: list = [table_name]
            if column_name:
                where_parts2.append(f"column_name = {ph}")
                params2.append(column_name)
            if dimension:
                where_parts2.append(f"COALESCE(dimension, '') = {ph}")
                params2.append(dimension)
            if severity:
                where_parts2.append(f"severity = {ph}")
                params2.append(severity)
            wc2 = " AND ".join(where_parts2)
            return self._read_sql(
                f"SELECT * FROM dq_failed_rows fr WHERE {wc2} "
                f"AND fr.run_id IN ("
                f"  SELECT run_id FROM ("
                f"    SELECT run_id, ROW_NUMBER() OVER ("
                f"      PARTITION BY column_name, COALESCE(dimension,'') "
                f"      ORDER BY MAX(run_timestamp) DESC"
                f"    ) AS rn "
                f"    FROM dq_failed_rows WHERE {wc2} "
                f"    GROUP BY column_name, COALESCE(dimension,''), run_id"
                f"  ) sub WHERE rn = 1"
                f") ORDER BY column_name, dimension, id",
                params2 + params2,
            )
        except Exception as e:
            logger.error(f"get_all_failed_rows_for_export fallback failed: {e}")
            return pd.DataFrame()

    # ══════════════════════════════════════════════════════════════════════════
    # Issues
    # ══════════════════════════════════════════════════════════════════════════

    def create_issue(self, issue_data: dict) -> str:
        try:
            existing = self.get_open_issue(
                issue_data["table_name"],
                issue_data["column_name"],
                issue_data.get("rule_type", ""),
            )
            if existing:
                return existing
            iid = str(uuid.uuid4())[:12]
            now = datetime.now().isoformat()
            self._to_sql(pd.DataFrame([{
                "issue_id":        iid,
                "run_id":          issue_data.get("run_id", ""),
                "run_timestamp":   issue_data.get("run_timestamp", now),
                "zone":            issue_data.get("zone", ""),
                "table_name":      issue_data["table_name"],
                "column_name":     issue_data["column_name"],
                "rule_type":       issue_data.get("rule_type", ""),
                "dimension":       issue_data.get("dimension", ""),
                "severity":        issue_data.get("severity", "warning"),
                "failed_count":    issue_data.get("failed_count", 0),
                "total_count":     issue_data.get("total_count", 0),
                "pass_ratio":      issue_data.get("pass_ratio", 0.0),
                "issue_status":    "open",
                "steward_email":   issue_data.get("steward_email", ""),
                "owner_email":     issue_data.get("owner_email", ""),
                "custodian_email": issue_data.get("custodian_email", ""),
                "assigned_to":     issue_data.get("assigned_to", ""),
                "proposed_solution": "",
                "owner_comment":   "",
                "approved_by":     "",
                "action_taken":    "",
                "created_at":      now,
                "updated_at":      now,
                "approved_at":     None,
                "resolved_at":     None,
                "custodian_notified_at": None,
            }]), "dq_issues")
            logger.info(f"Issue {iid} created: {issue_data['table_name']}.{issue_data['column_name']}")
            return iid
        except Exception as e:
            logger.error(f"create_issue: {e}")
            return ""

    def get_open_issue(self, table_name: str, column_name: str,
                       rule_type: str) -> str | None:
        ph = "%s"
        try:
            df = self._read_sql(
                f"SELECT issue_id FROM dq_issues "
                f"WHERE table_name={ph} AND column_name={ph} AND rule_type={ph} "
                f"AND issue_status NOT IN ('resolved','ignored') LIMIT 1",
                [table_name, column_name, rule_type],
            )
            return df.iloc[0]["issue_id"] if not df.empty else None
        except Exception as e:
            logger.error(f"get_open_issue: {e}")
            return None

    def get_issue_by_id(self, issue_id: str) -> dict | None:
        ph = "%s"
        try:
            df = self._read_sql(
                f"SELECT * FROM dq_issues WHERE issue_id={ph}", [issue_id]
            )
            return df.iloc[0].to_dict() if not df.empty else None
        except Exception as e:
            logger.error(f"get_issue_by_id: {e}")
            return None

    def get_all_issues(self, status_filter=None, severity_filter=None,
                       zone_filter=None, table_filter=None) -> pd.DataFrame:
        ph = "%s"
        try:
            conds, params = [], []
            if status_filter:
                phs = ",".join([ph]*len(status_filter))
                conds.append(f"issue_status IN ({phs})"); params.extend(status_filter)
            if severity_filter:
                phs = ",".join([ph]*len(severity_filter))
                conds.append(f"severity IN ({phs})"); params.extend(severity_filter)
            if zone_filter:
                conds.append(f"zone={ph}"); params.append(zone_filter)
            if table_filter:
                conds.append(f"table_name={ph}"); params.append(table_filter)
            where = ("WHERE " + " AND ".join(conds)) if conds else ""
            return self._read_sql(
                f"SELECT * FROM dq_issues {where} "
                "ORDER BY CASE issue_status "
                "WHEN 'open' THEN 1 WHEN 'in_progress' THEN 2 "
                "WHEN 'pending_approval' THEN 3 WHEN 'approved' THEN 4 "
                "WHEN 'resolved' THEN 5 ELSE 6 END, "
                "CASE severity WHEN 'critical' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END, "
                "created_at DESC",
                params,
            )
        except Exception as e:
            logger.error(f"get_all_issues: {e}")
            return pd.DataFrame()

    def steward_propose_solution(self, issue_id: str, proposed_solution: str,
                                  assigned_to: str = "") -> bool:
        now = datetime.now().isoformat()
        return self._upd(
            "UPDATE dq_issues SET issue_status='pending_approval', "
            "proposed_solution=%s, assigned_to=%s, updated_at=%s WHERE issue_id=%s",
            [proposed_solution, assigned_to, now, issue_id],
        )

    def owner_approve(self, issue_id: str, approved_by: str,
                      owner_comment: str = "") -> bool:
        now = datetime.now().isoformat()
        return self._upd(
            "UPDATE dq_issues SET issue_status='approved', approved_by=%s, "
            "owner_comment=%s, approved_at=%s, updated_at=%s WHERE issue_id=%s",
            [approved_by, owner_comment, now, now, issue_id],
        )

    def owner_reject(self, issue_id: str, owner_comment: str,
                     rejected_by: str = "") -> bool:
        now = datetime.now().isoformat()
        return self._upd(
            "UPDATE dq_issues SET issue_status='in_progress', owner_comment=%s, "
            "approved_by='', updated_at=%s WHERE issue_id=%s",
            [f"[REJETÉ par {rejected_by}] {owner_comment}", now, issue_id],
        )

    def mark_resolved(self, issue_id: str, action_taken: str = "") -> bool:
        now = datetime.now().isoformat()
        return self._upd(
            "UPDATE dq_issues SET issue_status='resolved', action_taken=%s, "
            "resolved_at=%s, updated_at=%s WHERE issue_id=%s",
            [action_taken, now, now, issue_id],
        )

    def update_issue(self, issue_id: str, new_status: str,
                     action_taken: str, assigned_to: str = "") -> bool:
        now = datetime.now().isoformat()
        ra  = now if new_status == "resolved" else None
        return self._upd(
            "UPDATE dq_issues SET issue_status=%s, action_taken=%s, "
            "assigned_to=%s, updated_at=%s, resolved_at=%s WHERE issue_id=%s",
            [new_status, action_taken, assigned_to, now, ra, issue_id],
        )

    def update_issue_approval(self, issue_id: str, approved: bool,
                               approver: str, rejection_reason: str = "") -> bool:
        now = datetime.now().isoformat()
        ns  = "approved" if approved else "in_progress"
        sfx = (f" |  Approuvé par {approver} le {now[:10]}" if approved
               else f" |  Rejeté par {approver} : {rejection_reason}")
        ph = "%s"
        try:
            df  = self._read_sql(
                f"SELECT action_taken FROM dq_issues WHERE issue_id={ph}", [issue_id]
            )
            cur = str(df.iloc[0]["action_taken"] if not df.empty else "") + sfx
            return self._upd(
                "UPDATE dq_issues SET issue_status=%s, action_taken=%s, "
                "approved_by=%s, updated_at=%s WHERE issue_id=%s",
                [ns, cur, approver if approved else None, now, issue_id],
            )
        except Exception as e:
            logger.error(f"update_issue_approval: {e}")
            return False

    def get_all_approved_issues(self) -> pd.DataFrame:
        try:
            return self._read_sql(
                "SELECT i.issue_id,i.table_name,i.column_name,i.zone,"
                "i.rule_type,i.dimension,i.severity,i.failed_count,"
                "i.approved_by,i.updated_at,i.assigned_to,i.action_taken,"
                "COUNT(c.id) AS correction_count "
                "FROM dq_issues i "
                "LEFT JOIN dq_corrections c ON i.issue_id=c.issue_id "
                "WHERE i.issue_status='approved' "
                "GROUP BY i.issue_id,i.table_name,i.column_name,i.zone,"
                "i.rule_type,i.dimension,i.severity,i.failed_count,"
                "i.approved_by,i.updated_at,i.assigned_to,i.action_taken "
                "ORDER BY i.updated_at DESC"
            )
        except Exception as e:
            logger.error(f"get_all_approved_issues: {e}")
            return pd.DataFrame()

    def get_issues_for_steward(self, steward_email: str) -> pd.DataFrame:
        ph = "%s"
        try:
            return self._read_sql(
                f"SELECT * FROM dq_issues "
                f"WHERE issue_status NOT IN ('resolved','ignored') "
                f"AND (steward_email={ph} OR assigned_to={ph} "
                f"OR (steward_email='' AND assigned_to='')) "
                "ORDER BY CASE issue_status "
                "WHEN 'open' THEN 1 WHEN 'in_progress' THEN 2 "
                "WHEN 'approved' THEN 3 WHEN 'pending_approval' THEN 4 ELSE 5 END, "
                "CASE severity WHEN 'critical' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END, "
                "created_at DESC",
                [steward_email, steward_email],
            )
        except Exception as e:
            logger.error(f"get_issues_for_steward: {e}")
            return pd.DataFrame()

    def get_issues_for_owner(self, owner_email: str) -> pd.DataFrame:
        ph = "%s"
        try:
            return self._read_sql(
                f"SELECT * FROM dq_issues "
                f"WHERE owner_email={ph} "
                f"AND issue_status IN ('pending_approval','approved','resolved','ignored') "
                "ORDER BY CASE issue_status "
                "WHEN 'pending_approval' THEN 1 WHEN 'approved' THEN 2 "
                "WHEN 'resolved' THEN 3 ELSE 4 END, "
                "CASE severity WHEN 'critical' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END, "
                "created_at DESC",
                [owner_email],
            )
        except Exception as e:
            logger.error(f"get_issues_for_owner: {e}")
            return pd.DataFrame()

    def get_issue_kpis(self) -> dict[str, int]:
        kpis = {s: 0 for s in
                ["open","in_progress","pending_approval","approved",
                 "resolved","rejected","ignored"]}
        try:
            df = self._read_sql(
                "SELECT issue_status, COUNT(*) AS cnt FROM dq_issues GROUP BY issue_status"
            )
            for _, r in df.iterrows():
                kpis[str(r["issue_status"])] = int(r["cnt"])
        except Exception as e:
            logger.error(f"get_issue_kpis: {e}")
        return kpis

    def save_remediation_plan(
        self, issue_id, remediation_type, remediation_action,
        remediation_system, remediation_owner, remediation_due,
        register_ref="", assigned_to="", owner_email=""
    ) -> bool:
        now = datetime.now().isoformat()
        return self._upd(
            "UPDATE dq_issues SET issue_status='pending_approval', "
            "remediation_type=%s, remediation_action=%s, remediation_system=%s, "
            "remediation_owner=%s, remediation_due=%s, register_ref=%s, "
            "assigned_to=%s, owner_email=%s, updated_at=%s WHERE issue_id=%s",
            [remediation_type, remediation_action, remediation_system,
             remediation_owner, remediation_due, register_ref,
             assigned_to, owner_email, now, issue_id],
        )

    def get_remediation_register(self) -> pd.DataFrame:
        try:
            return self._read_sql(
                "SELECT issue_id,zone,table_name,column_name,rule_type,dimension,"
                "severity,failed_count,pass_ratio,issue_status,remediation_type,"
                "remediation_action,remediation_system,remediation_owner,"
                "remediation_due,register_ref,assigned_to,approved_by,"
                "owner_comment,created_at,approved_at,resolved_at "
                "FROM dq_issues WHERE remediation_action IS NOT NULL "
                "AND remediation_action!='' "
                "ORDER BY CASE severity WHEN 'critical' THEN 1 "
                "WHEN 'warning' THEN 2 ELSE 3 END, created_at DESC"
            )
        except Exception as e:
            logger.error(f"get_remediation_register: {e}")
            return pd.DataFrame()

    def _del_corr(self, conn, issue_id: str, column_name: str) -> None:
        conn.cursor().execute(
            "DELETE FROM dq_corrections WHERE issue_id=%s AND column_name=%s",
            tuple([issue_id, column_name]),
        )

    def save_corrections_with_action(self, corrections: list[dict]) -> bool:
        if not corrections:
            return False
        try:
            now = datetime.now().isoformat()
            for c in corrections:
                c.setdefault("corrected_at", now)
                c.setdefault("created_at",   now)
                c.setdefault("approved",      0)
                c.setdefault("exported",      0)
                c.setdefault("correction_action", "UPDATE")
                if c.get("correction_action") in ("DELETE","KEEP"):
                    c.setdefault("corrected_value", c.get("original_value","—"))
            with self._conn() as con:
                self._del_corr(
                    con,
                    corrections[0].get("issue_id"),
                    corrections[0].get("column_name"),
                )
            self._to_sql(pd.DataFrame(corrections), "dq_corrections")
            return True
        except Exception as e:
            logger.error(f"save_corrections_with_action: {e}")
            return False

    _STANDALONE_PREFIX = "standalone:"

    def save_standalone_corrections(self, corrections: list[dict]) -> bool:
        if not corrections:
            return False
        try:
            now = datetime.now().isoformat()
            for c in corrections:
                c.setdefault(
                    "issue_id",
                    f"{self._STANDALONE_PREFIX}{c.get('table_name','')}",
                )
                c.setdefault("corrected_at", now)
                c.setdefault("created_at",   now)
                c.setdefault("approved",      0)
                c.setdefault("exported",      0)
                c.setdefault("correction_action", "UPDATE")
            with self._conn() as con:
                cur = con.cursor()
                for c in corrections:
                    cur.execute(
                        "DELETE FROM dq_corrections "
                        "WHERE table_name=%s AND column_name=%s "
                        "AND row_pk=%s AND issue_id LIKE %s",
                        tuple([c["table_name"], c["column_name"],
                            c["row_pk"], f"{self._STANDALONE_PREFIX}%"]),
                    )
            self._to_sql(pd.DataFrame(corrections), "dq_corrections")
            return True
        except Exception as e:
            logger.error(f"save_standalone_corrections: {e}")
            return False

    def get_standalone_corrections(self, table_name: str) -> pd.DataFrame:
        ph = "%s"
        try:
            return self._read_sql(
                f"SELECT * FROM dq_corrections "
                f"WHERE table_name={ph} AND issue_id LIKE {ph} "
                f"ORDER BY column_name,row_pk",
                [table_name, f"{self._STANDALONE_PREFIX}%"],
            )
        except Exception as e:
            logger.error(f"get_standalone_corrections: {e}")
            return pd.DataFrame()

    def delete_standalone_correction(self, correction_id: int) -> bool:
        ph = "%s"
        try:
            with self._conn() as con:
                con.cursor().execute(
                    f"DELETE FROM dq_corrections WHERE id={ph}",
                    tuple([correction_id]),
                )
            return True
        except Exception as e:
            logger.error(f"delete_standalone_correction: {e}")
            return False

    def get_corrections_with_action(self, issue_id: str) -> pd.DataFrame:
        ph = "%s"
        try:
            return self._read_sql(
                f"SELECT id,issue_id,table_name,column_name,row_pk,"
                f"original_value,corrected_value,correction_note,corrected_by,"
                f"corrected_at,"
                f"COALESCE(correction_action,'UPDATE') AS correction_action,"
                f"approved,exported FROM dq_corrections "
                f"WHERE issue_id={ph} ORDER BY correction_action DESC,row_pk",
                [issue_id],
            )
        except Exception as e:
            logger.error(f"get_corrections_with_action: {e}")
            return pd.DataFrame()

    def get_corrections_for_export(self, issue_id: str) -> pd.DataFrame:
        ph = "%s"
        try:
            return self._read_sql(
                f"SELECT c.row_pk,c.column_name,c.original_value,"
                f"c.corrected_value,c.correction_note,c.corrected_by,"
                f"c.corrected_at,i.table_name,i.rule_type,i.dimension,"
                f"i.proposed_solution,i.approved_by,i.approved_at "
                f"FROM dq_corrections c "
                f"JOIN dq_issues i ON c.issue_id=i.issue_id "
                f"WHERE c.issue_id={ph} ORDER BY c.row_pk",
                [issue_id],
            )
        except Exception as e:
            logger.error(f"get_corrections_for_export: {e}")
            return pd.DataFrame()

    def mark_corrections_exported(self, issue_id: str) -> bool:
        ph = "%s"
        try:
            with self._conn() as con:
                con.cursor().execute(
                    f"UPDATE dq_corrections SET exported=1 WHERE issue_id={ph}",
                    tuple([issue_id]),
                )
            return True
        except Exception as e:
            logger.error(f"mark_corrections_exported: {e}")
            return False

    def get_all_users(self) -> pd.DataFrame:
        return self._read_sql(
            "SELECT id,username,full_name,email,role,domains,is_active,"
            "created_at,last_login FROM dq_users ORDER BY username"
        )

    def get_all_roles(self) -> pd.DataFrame:
        return self._read_sql(
            "SELECT role_name,label,color,permissions,description FROM dq_roles"
        )

    def get_admin_audit(self, limit: int = 200) -> pd.DataFrame:
        return self._read_sql(
            f"SELECT * FROM dq_admin_audit ORDER BY timestamp DESC LIMIT {int(limit)}"
        )
