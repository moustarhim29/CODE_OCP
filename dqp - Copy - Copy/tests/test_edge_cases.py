"""Edge case tests for robustness: malformed Excel, empty scans, duplicate rules."""

import os
import tempfile

import pytest
import pandas as pd

from src.db.repository import DQRepository
from src.core.engine import DQEngine
from src.core.constants import Status


# ---- Malformed Excel Tests ----


class TestMalformedExcel:
    """Tests for engine behavior when the Excel file is invalid or missing."""

    def test_missing_excel_file(self, repo):
        """Engine should handle a non-existent Excel file gracefully."""
        engine = DQEngine(
            repository=repo,
            excel_path="/tmp/does_not_exist.xlsx",
        )
        assert engine.rules is None

    def test_excel_missing_rules_sheet(self, repo):
        """Engine should handle an Excel file without a 'rules' sheet."""
        path = os.path.join(tempfile.gettempdir(), "test_missing_sheet.xlsx")
        try:
            with pd.ExcelWriter(path) as writer:
                pd.DataFrame({"zone": ["Bronze"]}).to_excel(
                    writer, sheet_name="tables", index=False
                )
            engine = DQEngine(repository=repo, excel_path=path)
            # Should not crash — rules may be None or empty
            assert engine.rules is None or engine.rules.empty
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_excel_empty_rules_sheet(self, repo):
        """Engine should handle an Excel file with an empty rules sheet."""
        path = os.path.join(tempfile.gettempdir(), "test_empty_rules.xlsx")
        try:
            with pd.ExcelWriter(path) as writer:
                pd.DataFrame(
                    {"zone": ["Bronze"], "table_name": ["t"]}
                ).to_excel(writer, sheet_name="tables", index=False)
                pd.DataFrame(
                    columns=[
                        "zone",
                        "table_name",
                        "column_name",
                        "dimension",
                        "rule_type",
                        "description",
                        "threshold_pct",
                        "severity",
                    ]
                ).to_excel(writer, sheet_name="rules", index=False)

            engine = DQEngine(repository=repo, excel_path=path)
            # Rules loaded but empty
            assert engine.rules is not None
            assert len(engine.rules) == 0
        finally:
            if os.path.exists(path):
                os.remove(path)


# ---- Empty Scan Tests ----


class TestEmptyScans:
    """Tests for scan behavior when there are no matching rules or data."""

    def test_scan_with_no_rules(self, repo):
        """Scan should return empty list when no rules are loaded."""
        path = os.path.join(tempfile.gettempdir(), "test_no_rules_scan.xlsx")
        try:
            with pd.ExcelWriter(path) as writer:
                pd.DataFrame(
                    {"zone": ["Bronze"], "table_name": ["t"]}
                ).to_excel(writer, sheet_name="tables", index=False)
                pd.DataFrame(
                    columns=[
                        "zone",
                        "table_name",
                        "column_name",
                        "dimension",
                        "rule_type",
                        "description",
                        "threshold_pct",
                        "severity",
                    ]
                ).to_excel(writer, sheet_name="rules", index=False)

            engine = DQEngine(repository=repo, excel_path=path)
            results = engine.run_scan()
            assert results == []
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_scan_nonexistent_zone(self, engine):
        """Scan for a zone that doesn't exist in rules should return empty."""
        results = engine.run_scan(zone="Platinum")
        assert results == []

    def test_get_results_empty_db(self, repo):
        """Querying an empty database should return an empty DataFrame."""
        df = repo.get_latest_results()
        assert isinstance(df, pd.DataFrame)
        assert df.empty

    def test_get_results_nonexistent_zone(self, repo):
        """Querying for a non-existent zone should return empty DataFrame."""
        df = repo.get_latest_results(zone="Nonexistent")
        assert isinstance(df, pd.DataFrame)
        assert df.empty


# ---- Duplicate / Boundary Tests ----


class TestDuplicatesAndBoundaries:
    """Tests for duplicate data handling and edge conditions."""

    def test_save_duplicate_results(self, repo):
        """Repository should accept duplicate results (append-only model)."""
        result = {
            "run_id": "dup_test",
            "run_timestamp": pd.Timestamp.now(),
            "environment": "test",
            "zone": "Bronze",
            "table_name": "t1",
            "column_name": "c1",
            "dimension": "Completeness",
            "rule_name": "r1",
            "rule_type": "NOT_NULL",
            "severity": "info",
            "pass_ratio": 1.0,
            "failed_count": 0,
            "total_count": 100,
            "status": Status.PASS.value,
            "engine": "test",
            "details_json": "{}",
        }
        repo.save_run_result(result)
        repo.save_run_result(result)

        df = repo.get_latest_results()
        assert len(df) == 1  # get_latest_results now correctly deduplicates and returns 1 row

    def test_save_empty_batch(self, repo):
        """Saving an empty results list should not raise an error."""
        repo.save_multiple_results([])
        df = repo.get_latest_results()
        assert df.empty

    def test_clear_already_empty_db(self, repo):
        """Clearing an already empty database should not raise an error."""
        repo.clear_results()  # Should not raise
        df = repo.get_latest_results()
        assert df.empty

    def test_pass_ratio_boundary_values(self, repo):
        """Test boundary pass_ratio values (0.0 and 1.0)."""
        for ratio in [0.0, 1.0]:
            result = {
                "run_id": f"boundary_{ratio}",
                "run_timestamp": pd.Timestamp.now(),
                "environment": "test",
                "zone": "Bronze",
                "table_name": "t_boundary",
                "column_name": "c1",
                "dimension": "Completeness",
                "rule_name": f"r_{ratio}",
                "rule_type": "NOT_NULL",
                "severity": "info",
                "pass_ratio": ratio,
                "failed_count": int((1 - ratio) * 100),
                "total_count": 100,
                "status": Status.PASS.value if ratio >= 0.9 else Status.FAIL.value,
                "engine": "test",
                "details_json": "{}",
            }
            repo.save_run_result(result)

        df = repo.get_latest_results(zone="Bronze")
        assert len(df) == 2
        ratios = df["pass_ratio"].tolist()
        assert 0.0 in ratios
        assert 1.0 in ratios
