"""Tests for DQRepository — get_previous_results, zone filtering, save_multiple_results."""

from datetime import datetime, timedelta

import pytest
import pandas as pd

from src.db.repository import DQRepository
from src.core.constants import Status

# repo fixture is provided by conftest.py (PostgreSQL-backed, schema-isolated)


def _make_result(run_id="r1", zone="Bronze", table="t1", column="c1",
                 dimension="Completeness", pass_ratio=1.0, status="PASS",
                 timestamp=None, severity="info"):
    return {
        "run_id": run_id,
        "run_timestamp": timestamp or datetime.now(),
        "environment": "test",
        "zone": zone,
        "table_name": table,
        "column_name": column,
        "dimension": dimension,
        "rule_name": f"rule_{column}",
        "rule_type": "NOT_NULL",
        "severity": severity,
        "pass_ratio": pass_ratio,
        "failed_count": int((1 - pass_ratio) * 100),
        "total_count": 100,
        "status": status,
        "engine": "GX",
        "details_json": "{}",
    }


class TestGetPreviousResults:
    def test_empty_db_returns_empty(self, repo):
        df = repo.get_previous_results(days_ago=7)
        assert isinstance(df, pd.DataFrame)
        assert df.empty

    def test_recent_data_excluded(self, repo):
        """Data from today should NOT appear in get_previous_results."""
        repo.save_run_result(_make_result(timestamp=datetime.now()))
        df = repo.get_previous_results(days_ago=7)
        assert df.empty

    def test_old_data_included(self, repo):
        """Data from 10 days ago should appear."""
        old = datetime.now() - timedelta(days=10)
        repo.save_run_result(_make_result(timestamp=old))
        df = repo.get_previous_results(days_ago=7)
        assert len(df) == 1

    def test_custom_days_ago(self, repo):
        """Test with a custom days_ago value."""
        two_days_old = datetime.now() - timedelta(days=2)
        repo.save_run_result(_make_result(timestamp=two_days_old))
        # Should NOT appear with days_ago=1
        df1 = repo.get_previous_results(days_ago=1)
        assert len(df1) == 1
        # Should NOT appear with days_ago=7
        df7 = repo.get_previous_results(days_ago=7)
        assert df7.empty


class TestSaveMultipleResults:
    def test_batch_save(self, repo):
        results = [
            _make_result(column="c1"),
            _make_result(column="c2"),
            _make_result(column="c3"),
        ]
        repo.save_multiple_results(results)
        df = repo.get_latest_results()
        assert len(df) == 3

    def test_batch_save_empty_list(self, repo):
        repo.save_multiple_results([])
        df = repo.get_latest_results()
        assert df.empty


class TestGetLatestResultsFiltering:
    def test_zone_filter(self, repo):
        repo.save_run_result(_make_result(zone="Bronze"))
        repo.save_run_result(_make_result(zone="Silver", table="t2"))
        
        bronze = repo.get_latest_results(zone="Bronze")
        silver = repo.get_latest_results(zone="Silver")
        all_results = repo.get_latest_results()
        
        assert len(bronze) == 1
        assert len(silver) == 1
        assert len(all_results) == 2

    def test_nonexistent_zone(self, repo):
        repo.save_run_result(_make_result(zone="Bronze"))
        df = repo.get_latest_results(zone="Platinum")
        assert df.empty


class TestClearResults:
    def test_clear_populated_db(self, repo):
        repo.save_run_result(_make_result())
        assert not repo.get_latest_results().empty
        repo.clear_results()
        assert repo.get_latest_results().empty

    def test_double_clear(self, repo):
        """Clearing twice should not raise."""
        repo.clear_results()
        repo.clear_results()
        assert repo.get_latest_results().empty
