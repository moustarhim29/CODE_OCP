import pandas as pd
from src.db.repository import DQRepository


class ScanResultService:
    def __init__(self, repo: DQRepository):
        self._repo = repo

    def get_latest(self, zone: str | None = None,
                   table_name: str | None = None) -> pd.DataFrame:
        return self._repo.get_latest_results(zone=zone, table_name=table_name)

    def get_previous(self, days_ago: int = 7) -> pd.DataFrame:
        """Return results from the scan immediately before the latest one."""
        return self._repo.get_previous_results()

    def get_score_history(self, domain_tables: list[str | None] = None) -> pd.DataFrame:
        return self._repo.get_score_history(domain_tables=domain_tables)

    def get_column_score_history(self, zone_tables: list[str]) -> pd.DataFrame:
        return self._repo.get_column_score_history(zone_tables)

    def get_failed_rows(self, table_name: str,
                        column_name: str | None = None,
                        limit: int = 500) -> pd.DataFrame:
        return self._repo.get_latest_failed_rows_for_table(
            table_name, column_name=column_name, limit=limit)

    def get_failed_rows_filtered(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
        severity: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> pd.DataFrame:
        """single MV JOIN query in repository ."""
        return self._repo.get_failed_rows_filtered(
            table_name, column_name=column_name, dimension=dimension,
            severity=severity, offset=offset, limit=limit,
        )

    def count_failed_rows_filtered(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
        severity: str | None = None,
    ) -> int:
        """O(1) summary lookup in repository ."""
        return self._repo.count_failed_rows_filtered(
            table_name, column_name=column_name, dimension=dimension, severity=severity,
        )

    def get_all_failed_rows_for_export(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
        severity: str | None = None,
    ) -> pd.DataFrame:
        """Returns all latest failed rows — called only on explicit export click ."""
        return self._repo.get_all_failed_rows_for_export(
            table_name, column_name=column_name, dimension=dimension, severity=severity,
        )

    def count_distinct_parent_docs(
        self,
        table_name: str,
        column_name: str | None = None,
        dimension: str | None = None,
    ) -> int:
        """Number of distinct PARENT documents impacted by failures.

        A 'parent document' is the top-level entity a line-item belongs
        to — Purchase Req. for PR, Purchasing Doc. for RFQ, event ID for
        RFP.  Used by Vue Anomalies to surface blast radius alongside
        raw failure counts.
        """
        return self._repo.count_distinct_parent_docs(
            table_name, column_name=column_name, dimension=dimension,
        )
