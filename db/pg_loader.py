"""
DQ Suite - PostgreSQL Loader
Handles table creation, bulk insert, and fetching of DQ results.
"""

import os
import logging
import pandas as pd
import psycopg2
import psycopg2.extras

logger = logging.getLogger("DQ_POI")

DDL = """
CREATE TABLE IF NOT EXISTS dq_poi_results (
    id          SERIAL PRIMARY KEY,
    run_id      TIMESTAMP NOT NULL,
    rule_id     VARCHAR(20) NOT NULL,
    dimension   VARCHAR(30) NOT NULL,
    column_name VARCHAR(60),
    description TEXT,
    total_rows  INTEGER,
    fail_count  INTEGER,
    pass_pct    NUMERIC(5,2),
    status      VARCHAR(10),
    source      VARCHAR(20)
);
"""


def get_connection() -> psycopg2.extensions.connection:
    """Read DB credentials from PG_URL or individual PG_* env vars."""
    pg_url = os.environ.get("PG_URL")
    if pg_url:
        return psycopg2.connect(pg_url)

    return psycopg2.connect(
        host=os.environ.get("PG_HOST", "localhost"),
        port=int(os.environ.get("PG_PORT", 5432)),
        dbname=os.environ.get("PG_DB", "dq_db"),
        user=os.environ.get("PG_USER", "postgres"),
        password=os.environ.get("PG_PASS", ""),
    )


def ensure_table(conn: psycopg2.extensions.connection) -> None:
    """Create dq_poi_results table if it does not already exist."""
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()


def insert_results(
    conn: psycopg2.extensions.connection,
    results: list[dict],
    source: str,
) -> None:
    """Bulk-insert a list of result dicts. source must be 'GE' or 'SQL'."""
    rows = [
        (
            r["run_id"],
            r["rule_id"],
            r.get("dimension", ""),
            r.get("column", ""),
            r.get("description", ""),
            r.get("total_rows"),
            r.get("fail_count"),
            r.get("pass_pct"),
            r.get("status", ""),
            source,
        )
        for r in results
    ]
    sql = """
        INSERT INTO dq_poi_results
            (run_id, rule_id, dimension, column_name, description,
             total_rows, fail_count, pass_pct, status, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with conn.cursor() as cur:
        psycopg2.extras.execute_batch(cur, sql, rows)
    conn.commit()


def fetch_latest_run(conn: psycopg2.extensions.connection) -> pd.DataFrame:
    """Return all rows for the most recent run_id."""
    sql = """
        SELECT * FROM dq_poi_results
        WHERE run_id = (SELECT MAX(run_id) FROM dq_poi_results)
        ORDER BY rule_id
    """
    return pd.read_sql(sql, conn)
