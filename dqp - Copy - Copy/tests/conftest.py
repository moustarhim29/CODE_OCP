"""
Shared pytest fixtures for the OCP Data Quality Platform.

All tests run against a real PostgreSQL database.
Set DQ_TEST_DATABASE_URL (or the standard DQ_PG_* variables) before running.

Quickstart with Docker:
    docker run -d --name dqp-test \\
        -e POSTGRES_USER=dqp -e POSTGRES_PASSWORD=dqp -e POSTGRES_DB=dqp_test \\
        -p 5433:5432 postgres:16-alpine
    export DQ_TEST_DATABASE_URL=postgresql+psycopg2://dqp:dqp@localhost:5433/dqp_test
    pytest

Each test gets an isolated schema (search_path) that is dropped on teardown,
so tests never interfere with each other or with the dev database.
"""

import os
import uuid

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.db.repository import DQRepository
from src.core.engine import DQEngine


def _test_db_url() -> str:
    url = os.getenv("DQ_TEST_DATABASE_URL", "")
    if url:
        return url
    host = os.getenv("DQ_PG_HOST", "localhost")
    port = os.getenv("DQ_PG_PORT", "5432")
    user = os.getenv("DQ_PG_USER", "dqp")
    pwd  = os.getenv("DQ_PG_PASSWORD", "dqp")
    db   = os.getenv("DQ_PG_DB", "dqp_test")
    return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{db}"


# ── session-scoped engine (one PG connection pool for the whole test run) ──────

@pytest.fixture(scope="session")
def pg_engine():
    url = _test_db_url()
    engine = create_engine(url, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture
def pg_schema(pg_engine):
    """
    Create a fresh PostgreSQL schema for each test and drop it after.
    Gives full isolation: every test starts with empty tables.
    """
    schema = f"test_{uuid.uuid4().hex[:12]}"
    with pg_engine.connect() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.commit()
    yield schema, pg_engine
    with pg_engine.connect() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.commit()


@pytest.fixture
def repo(pg_schema, monkeypatch):
    """
    Provides an initialized DQRepository pointing at the isolated test schema.
    Monkeypatches the module-level _pg_engine singleton so every DQRepository
    instance created in this test uses a schema-aware connection.
    """
    schema, _ = pg_schema
    test_url  = _test_db_url()

    monkeypatch.setenv("DQ_DATABASE_URL", test_url)
    monkeypatch.setenv("DQ_DATA_MODE",    "dev")

    import src.db.repository as repo_mod
    original_engine = repo_mod._pg_engine

    schema_engine = create_engine(
        test_url,
        pool_pre_ping=True,
        connect_args={"options": f"-csearch_path={schema},public"},
    )
    repo_mod._pg_engine = schema_engine

    repository = DQRepository()
    repository.init_db()
    yield repository

    schema_engine.dispose()
    repo_mod._pg_engine = original_engine


@pytest.fixture
def tmp_excel_path(tmp_path):
    return str(tmp_path / "test_rules.xlsx")


@pytest.fixture
def engine(repo, tmp_excel_path):
    """Provides a DQEngine with minimal sample rules."""
    tables_data = {
        "zone":        ["Bronze"],
        "table_name":  ["test"],
        "domain":      ["D"],
        "criticality": ["L"],
        "owner_email": ["e"],
        "description": ["d"],
    }
    rules_data = {
        "zone":                ["Bronze"],
        "table_name":          ["test"],
        "column_name":         ["c"],
        "dimension":           ["Completeness"],
        "rule_type":           ["NOT_NULL"],
        "description":         ["Tag must not be null"],
        "threshold_pct":       [0.9],
        "severity":            ["info"],
        "GX_Expectation_Type": ["expect_column_values_to_not_be_null"],
        "GX_Parameters":       ["{}"],
        "business_owner":      ["o"],
        "sla_minutes":         [0],
    }

    with pd.ExcelWriter(tmp_excel_path) as writer:
        pd.DataFrame(tables_data).to_excel(writer, sheet_name="tables", index=False)
        pd.DataFrame(rules_data).to_excel(writer, sheet_name="rules",  index=False)

    return DQEngine(repository=repo, excel_path=tmp_excel_path)
