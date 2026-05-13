"""
DQ Suite - PO Items - Orchestrator
Runs GE completeness suite + SQL rules, pushes results to PostgreSQL,
writes a CSV cache, and prints a final summary.
"""

import os
import sys
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

# Allow running from the project root without installing the package
sys.path.insert(0, str(Path(__file__).parent))

from dq.poi_completeness import main as run_ge_suite, normalize_nulls, setup_logging
from dq.poi_sql_rules import run_all_sql_rules, print_sql_results

DATA_FILE = Path(os.environ.get("DQ_DATA_FILE", "data/extracts/bronze/data_header.xlsx"))
LOG_FILE = os.environ.get("DQ_LOG_FILE", "dq_results.log")
CACHE_FILE = Path(os.environ.get("DQ_CACHE_FILE", "dq_results_cache.csv"))


def load_data(path: Path, logger: logging.Logger) -> pd.DataFrame | None:
    """Load and null-normalise the source Excel file."""
    if not path.exists():
        logger.error(f"Data file not found: {path}")
        print(f"\n  ERROR: File not found: {path}")
        print("  Tip: set DQ_DATA_FILE to the correct path.")
        return None
    df = pd.read_excel(path, dtype=str)
    df = normalize_nulls(df)
    logger.info(f"Loaded {df.shape[0]:,} rows x {df.shape[1]} cols from {path}")
    return df


def push_to_postgres(results: list[dict], logger: logging.Logger) -> bool:
    """Insert results into PostgreSQL. Returns True on success."""
    try:
        from db.pg_loader import get_connection, ensure_table, insert_results
        conn = get_connection()
        ensure_table(conn)

        ge_results = [r for r in results if r.get("_source") == "GE"]
        sql_results = [r for r in results if r.get("_source") == "SQL"]

        if ge_results:
            insert_results(conn, ge_results, source="GE")
        if sql_results:
            insert_results(conn, sql_results, source="SQL")

        conn.close()
        logger.info(f"Pushed {len(results)} results to PostgreSQL")
        return True
    except Exception as exc:
        logger.warning(f"PostgreSQL push failed: {exc}")
        return False


def write_cache(results: list[dict], path: Path, logger: logging.Logger) -> None:
    """Write results to CSV cache for Streamlit fallback."""
    df = pd.DataFrame(results)
    df.to_csv(path, index=False, encoding="utf-8")
    logger.info(f"CSV cache written to {path}")


def print_summary(results: list[dict]) -> None:
    """Print a final PASS/FAIL/SKIPPED tally."""
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    skipped = sum(1 for r in results if r["status"] == "SKIPPED")
    print("\n" + "=" * 72)
    print("  FINAL SUMMARY")
    print(f"  {passed} rules PASS  |  {failed} rules FAIL  |  {skipped} rules SKIPPED")
    print("=" * 72)


def main() -> None:
    """Run the full DQ pipeline: GE → SQL → PostgreSQL → CSV cache."""
    logger = setup_logging(LOG_FILE)
    run_id = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print("=" * 72)
    print("  DQ - PO Items - Full Suite")
    print(f"  Run : {run_id}")
    print("=" * 72)

    # 1. Run GE suite (also loads and normalises data internally)
    ge_results = run_ge_suite()
    for r in ge_results:
        r["_source"] = "GE"

    # 2. Load data for SQL rules
    df = load_data(DATA_FILE, logger)
    if df is None:
        return

    # 3. Run SQL rules
    print("\n" + "=" * 72)
    print("  DQ - PO Items - SQL Rules")
    print("=" * 72)
    sql_results = run_all_sql_rules(df, run_id, logger)
    for r in sql_results:
        r["_source"] = "SQL"
    print_sql_results(sql_results)

    # 4. Merge
    all_results = ge_results + sql_results

    # 5. Push to PostgreSQL
    pg_ok = push_to_postgres(all_results, logger)
    if pg_ok:
        print("\n  Results pushed to PostgreSQL.")
    else:
        print("\n  PostgreSQL not available — results cached to CSV only.")

    # 6. Write CSV cache regardless
    write_cache(all_results, CACHE_FILE, logger)
    print(f"  CSV cache saved to: {CACHE_FILE}")

    # 7. Summary
    print_summary(all_results)


if __name__ == "__main__":
    main()
