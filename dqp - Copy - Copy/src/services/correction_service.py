
import io
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.config import Config
from src.db.repository import DQRepository
from src.utils.logger import logger


class CorrectionService:
    def __init__(self, repo: DQRepository) -> None:
        self._repo = repo

    def save(self, corrections: list[dict]) -> bool:
        """Save corrections linked to an issue."""
        if not corrections:
            return False
        now = datetime.now().isoformat()
        for c in corrections:
            c.setdefault("corrected_at", now)
            c.setdefault("created_at",   now)
            c.setdefault("approved",      0)
            c.setdefault("exported",      0)
            c.setdefault("correction_action", "UPDATE")
            if c.get("correction_action") in ("DELETE", "KEEP"):
                c.setdefault("corrected_value", c.get("original_value", "—"))
        return self._repo.save_corrections_with_action(corrections)

    def save_standalone(self, corrections: list[dict]) -> bool:
        """Save corrections entered without a linked issue."""
        return self._repo.save_standalone_corrections(corrections)

    def get_for_issue(self, issue_id: str) -> pd.DataFrame:
        return self._repo.get_corrections_with_action(issue_id)

    def get_standalone(self, table_name: str) -> pd.DataFrame:
        return self._repo.get_standalone_corrections(table_name)

    def delete_standalone(self, correction_id: int) -> bool:
        return self._repo.delete_standalone_correction(correction_id)

    def get_latest_results(
        self,
        zone: str | None = None,
        table_name: str | None = None,
    ) -> pd.DataFrame:
        return self._repo.get_latest_results(zone=zone, table_name=table_name)

    def get_failed_rows(self, table_name: str, limit: int = 500) -> pd.DataFrame:
        return self._repo.get_latest_failed_rows_for_table(table_name, limit=limit)

    def build_export_csv(self, issue_id: str) -> bytes | None:
        """Build a CSV patch for Custodian download.

        Returns bytes ready for st.download_button().
        Nothing is written to disk here — writing is done by
        persist_corrected_snapshot() separately.
        """
        df = self._repo.get_corrections_for_export(issue_id)
        if df.empty:
            return None
        if "correction_action" not in df.columns:
            df["correction_action"] = "UPDATE"
        action_order = {"UPDATE": 0, "DELETE": 1, "KEEP": 2}
        df["_sort"] = df["correction_action"].map(action_order).fillna(9)
        df = df.sort_values(["_sort", "row_pk"]).drop(columns=["_sort"])
        buf = io.BytesIO()
        df.to_csv(buf, index=False, encoding="utf-8-sig")
        return buf.getvalue()

    def mark_exported(self, issue_id: str) -> bool:
        ok = self._repo.mark_corrections_exported(issue_id)
        if ok:
            logger.info(f"CorrectionService: corrections for {issue_id} marked exported")
        return ok

    def persist_corrected_snapshot(
        self,
        table_name: str,
        corrected_df: pd.DataFrame,
    ) -> str:
        """Write corrected data back to the appropriate backend.

        test / dev   → CSV file at files/corrected/<table>_corrected.csv
                       The engine will pick this up on the next scan.
        production   → Iceberg table in Config.ICEBERG_WRITE_NAMESPACE
                       (e.g. silver.corrections.<table>_corrected)

        Returns a human-readable description of where the data was written.
        """
        if Config.is_production_mode():
            return self._write_to_iceberg(table_name, corrected_df)
        else:
            return self._write_to_csv(table_name, corrected_df)

    def _write_to_csv(self, table_name: str, df: pd.DataFrame) -> str:
        """Write corrected snapshot to local CSV (test + dev modes)."""
        path = (
            Path(Config.EXTRACTS_DIR).parent
            / "corrected"
            / f"{table_name}_corrected.csv"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
        logger.info(
            f"CorrectionService: corrected snapshot written → {path} "
            f"({len(df)} rows)"
        )
        return str(path)

    def _write_to_iceberg(self, table_name: str, df: pd.DataFrame) -> str:
        """Write corrected rows back to the OCP Data Platform via Iceberg.

        The target table is:
            <ICEBERG_WRITE_NAMESPACE>.<table_name>_corrected

        Requires pyiceberg to be installed and DQ_ICEBERG_CONNECTION to be set.
        Falls back to CSV write with a warning if pyiceberg is unavailable.
        """
        target = f"{Config.ICEBERG_WRITE_NAMESPACE}.{table_name}_corrected"
        try:
            from pyiceberg.catalog import load_catalog  # type: ignore
            catalog = load_catalog("dqp", uri=Config.ICEBERG_CONNECTION_STRING)

            try:
                tbl = catalog.load_table(target)
                # Append corrected rows to existing Iceberg table
                import pyarrow as pa  # type: ignore
                arrow_schema = pa.Schema.from_pandas(df)
                tbl.append(pa.Table.from_pandas(df, schema=arrow_schema))
                logger.info(
                    f"CorrectionService: {len(df)} rows appended to Iceberg "
                    f"table {target}"
                )
            except Exception:
                # Table doesn't exist yet — create it
                import pyarrow as pa
                arrow_table = pa.Table.from_pandas(df)
                namespace   = Config.ICEBERG_WRITE_NAMESPACE
                catalog.create_table(target, schema=arrow_table.schema)
                catalog.load_table(target).append(arrow_table)
                logger.info(
                    f"CorrectionService: created Iceberg table {target} "
                    f"and wrote {len(df)} rows"
                )
            return target

        except ImportError:
            logger.warning(
                "pyiceberg not installed — falling back to CSV write. "
                "Install pyiceberg to enable Data Platform write-back."
            )
            return self._write_to_csv(table_name, df)
        except Exception as e:
            logger.error(
                f"CorrectionService: Iceberg write-back failed for {target}: {e}. "
                "Falling back to CSV."
            )
            return self._write_to_csv(table_name, df)
