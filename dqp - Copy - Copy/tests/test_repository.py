import pytest
import pandas as pd
from src.db.repository import DQRepository
from src.core.constants import Status


def test_init_db(repo):
    df = repo.get_latest_results()
    assert isinstance(df, pd.DataFrame)
    assert df.empty


def test_save_and_get_results(repo):
    result = {
        "run_id": "test_r",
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
        "engine": "GX",
        "details_json": "{}",
    }
    repo.save_run_result(result)

    df = repo.get_latest_results(zone="Bronze")
    assert len(df) == 1
    assert df.iloc[0]["table_name"] == "t1"


def test_clear_results(repo):
    repo.save_run_result(
        {
            "run_id": "r",
            "run_timestamp": pd.Timestamp.now(),
            "environment": "e",
            "zone": "z",
            "table_name": "t",
            "column_name": "c",
            "dimension": "d",
            "rule_name": "rn",
            "rule_type": "rt",
            "severity": "s",
            "pass_ratio": 1.0,
            "failed_count": 0,
            "total_count": 1,
            "status": "PASS",
            "engine": "e",
            "details_json": "{}",
        }
    )
    repo.clear_results()
    df = repo.get_latest_results()
    assert df.empty
