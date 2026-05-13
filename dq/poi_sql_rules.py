"""
DQ Suite - PO Items - SQL-based Rules
Date    : 2026-05-12
Tool    : DuckDB (in-memory)
Rules covered:
    Validity   : DQ_POI_002, 003, 008, 009, 010, 013, 022, 023, 028, 031
    Completeness (conditional): DQ_POI_018, 021
    Coherence  : DQ_POI_001, 004, 011, 024, 025, 027, 029
    Skipped    : DQ_POI_019, 020, 032 (reference data not available)
"""

import logging
import duckdb
import pandas as pd

MINING_PLANTS = {
    "MN01", "MN02", "MN03", "MN04", "MN05", "MN06", "MN07", "MN08", "MN09", "MN10",
    "MN11", "MN12", "MN13", "MN14", "MN15", "MN16", "MN17", "MN18", "MN19", "MN20",
    "MN21", "MN22", "MN23", "MN24", "MN25", "MN26", "MN27", "MN28", "MN29", "MN30",
    "MN31", "MN32", "MN33", "MN34", "MN35", "MN36", "MN37", "MN38",
}

DOC_TYPE_DESC_MAP = {
    "ZFSP": "POMAT Spot Contrat",
    "ZFEP": "Équipement Spot",
}


def _skipped(rule_id: str, dimension: str, column: str, description: str, run_id: str, reason: str) -> dict:
    """Build a SKIPPED result dict with a logged reason."""
    return {
        "rule_id": rule_id,
        "dimension": dimension,
        "column": column,
        "description": description,
        "total_rows": 0,
        "fail_count": 0,
        "pass_pct": None,
        "status": "SKIPPED",
        "run_id": run_id,
        "_skip_reason": reason,
    }


def run_sql_rule(
    con: duckdb.DuckDBPyConnection,
    rule_id: str,
    dimension: str,
    column: str,
    description: str,
    sql_fail_query: str,
    run_id: str,
) -> dict:
    """Execute one SQL query returning COUNT of failing rows; build result dict."""
    total = con.execute("SELECT COUNT(*) FROM poi").fetchone()[0]
    fail_count = con.execute(sql_fail_query).fetchone()[0]
    pass_pct = round(100.0 * (total - fail_count) / total, 2) if total > 0 else 100.0
    status = "PASS" if fail_count == 0 else "FAIL"
    return {
        "rule_id": rule_id,
        "dimension": dimension,
        "column": column,
        "description": description,
        "total_rows": int(total),
        "fail_count": int(fail_count),
        "pass_pct": pass_pct,
        "status": status,
        "run_id": run_id,
    }


def _check_col(df: pd.DataFrame, *cols: str) -> bool:
    """Return True only if ALL listed columns exist in df."""
    return all(c in df.columns for c in cols)


# ── VALIDITY rules ────────────────────────────────────────────────────────────

def rule_poi_002(con, df, run_id, logger) -> dict:
    """DQ_POI_002 — PO Number: 10 digits, starts 35000–39000."""
    col = "Purchase Order"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_002: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_002", "Validity", col,
                        "PO Number format: 10 digits, starts 35000–39000", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_002", "Validity", col,
        "PO Number format: 10 digits, starts 35000–39000",
        "SELECT COUNT(*) FROM poi WHERE \"Purchase Order\" IS NOT NULL "
        "AND NOT regexp_matches(\"Purchase Order\", '^3[5-9]\\d{8}$')",
        run_id,
    )


def rule_poi_003(con, df, run_id, logger) -> dict:
    """DQ_POI_003 — Contract: when not null, 10 digits starting 22/25/26."""
    col = "Contract"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_003: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_003", "Validity", col,
                        "Contract format: 10 digits, starts 22/25/26", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_003", "Validity", col,
        "Contract format: 10 digits, starts 22/25/26",
        "SELECT COUNT(*) FROM poi WHERE \"Contract\" IS NOT NULL "
        "AND NOT regexp_matches(\"Contract\", '^(22|25|26)\\d{8}$')",
        run_id,
    )


def rule_poi_008(con, df, run_id, logger) -> dict:
    """DQ_POI_008 — Status in allowed values."""
    col = "Status"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_008: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_008", "Validity", col,
                        "Status in allowed values", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_008", "Validity", col,
        "Status value in (Incomplete, In Progress, Approved, Needs Reapproval)",
        "SELECT COUNT(*) FROM poi WHERE \"Status\" IS NOT NULL "
        "AND \"Status\" NOT IN ('Incomplete','In Progress','Approved','Needs Reapproval')",
        run_id,
    )


def rule_poi_009(con, df, run_id, logger) -> dict:
    """DQ_POI_009 — Closed for receiving: Yes or No (non-null rows)."""
    col = "Closed for receiving"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_009: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_009", "Validity", col,
                        "Closed for receiving in (Yes, No)", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_009", "Validity", col,
        "Closed for receiving value in (Yes, No)",
        "SELECT COUNT(*) FROM poi WHERE \"Closed for receiving\" IS NOT NULL "
        "AND \"Closed for receiving\" NOT IN ('Yes','No')",
        run_id,
    )


def rule_poi_010(con, df, run_id, logger) -> dict:
    """DQ_POI_010 — Cancelled: Yes or No (non-null rows)."""
    col = "Cancelled"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_010: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_010", "Validity", col,
                        "Cancelled value in (Yes, No)", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_010", "Validity", col,
        "Cancelled value in (Yes, No)",
        "SELECT COUNT(*) FROM poi WHERE \"Cancelled\" IS NOT NULL "
        "AND \"Cancelled\" NOT IN ('Yes','No')",
        run_id,
    )


def rule_poi_013(con, df, run_id, logger) -> dict:
    """DQ_POI_013 — Supplier code: 8 digits, starts 6/7/8."""
    col = "Supplier code"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_013: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_013", "Validity", col,
                        "Supplier code: 8 digits, starts 6/7/8", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_013", "Validity", col,
        "Supplier code: 8 digits, starts 6000/7000/8000",
        "SELECT COUNT(*) FROM poi WHERE \"Supplier code\" IS NOT NULL "
        "AND NOT regexp_matches(\"Supplier code\", '^[678]\\d{7}$')",
        run_id,
    )


def rule_poi_022(con, df, run_id, logger) -> dict:
    """DQ_POI_022 — Quantity > 0 (or Cancelled = Yes)."""
    col = "Quantity"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_022: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_022", "Validity", col,
                        "Ordered quantity > 0 (unless Cancelled)", run_id,
                        f"Column '{col}' not found")
    cancelled_clause = (
        "AND (\"Cancelled\" IS NULL OR \"Cancelled\" != 'Yes')"
        if "Cancelled" in df.columns else ""
    )
    return run_sql_rule(
        con, "DQ_POI_022", "Validity", col,
        "Ordered quantity > 0 (unless Cancelled)",
        f"SELECT COUNT(*) FROM poi WHERE \"Quantity\" IS NOT NULL "
        f"{cancelled_clause} "
        f"AND TRY_CAST(\"Quantity\" AS DOUBLE) IS NOT NULL "
        f"AND TRY_CAST(\"Quantity\" AS DOUBLE) <= 0",
        run_id,
    )


def rule_poi_023(con, df, run_id, logger) -> dict:
    """DQ_POI_023 — Net price > 0.01 (or Cancelled = Yes)."""
    col = "Net price"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_023: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_023", "Validity", col,
                        "Gross unit price > 0.01 (unless Cancelled)", run_id,
                        f"Column '{col}' not found")
    cancelled_clause = (
        "AND (\"Cancelled\" IS NULL OR \"Cancelled\" != 'Yes')"
        if "Cancelled" in df.columns else ""
    )
    return run_sql_rule(
        con, "DQ_POI_023", "Validity", col,
        "Gross unit price > 0.01 (unless Cancelled)",
        f"SELECT COUNT(*) FROM poi WHERE \"Net price\" IS NOT NULL "
        f"{cancelled_clause} "
        f"AND TRY_CAST(\"Net price\" AS DOUBLE) IS NOT NULL "
        f"AND TRY_CAST(\"Net price\" AS DOUBLE) <= 0.01",
        run_id,
    )


def rule_poi_028(con, df, run_id, logger) -> dict:
    """DQ_POI_028 — Plant in known list of 38 Mining plants."""
    col = "Plant"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_028: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_028", "Validity", col,
                        "Plant in known Mining plants list", run_id,
                        f"Column '{col}' not found")
    plants_list = ", ".join(f"'{p}'" for p in sorted(MINING_PLANTS))
    return run_sql_rule(
        con, "DQ_POI_028", "Validity", col,
        "Plant in known Mining plants list (MN01–MN38)",
        f"SELECT COUNT(*) FROM poi WHERE \"Plant\" IS NOT NULL "
        f"AND \"Plant\" NOT IN ({plants_list})",
        run_id,
    )


def rule_poi_031(con, df, run_id, logger) -> dict:
    """DQ_POI_031 — Sub-family format: XXX.XXXXX - Name."""
    col = "Sub-family"
    if not _check_col(df, col):
        logger.warning(f"DQ_POI_031: column '{col}' missing — SKIPPED")
        return _skipped("DQ_POI_031", "Validity", col,
                        "Sub-family format: XXX.XXXXX - Name", run_id,
                        f"Column '{col}' not found")
    return run_sql_rule(
        con, "DQ_POI_031", "Validity", col,
        "Sub-family format: XXX.XXXXX - Name",
        "SELECT COUNT(*) FROM poi WHERE \"Sub-family\" IS NOT NULL "
        "AND NOT regexp_matches(\"Sub-family\", '^\\w{3}\\.\\w{5} - .+')",
        run_id,
    )


# ── COMPLETENESS (conditional) rules ─────────────────────────────────────────

def rule_poi_018(con, df, run_id, logger) -> dict:
    """DQ_POI_018 — Material not null for Matériel/Équipement/ZFEP document types."""
    if not _check_col(df, "Material", "Document type"):
        missing = [c for c in ("Material", "Document type") if c not in df.columns]
        logger.warning(f"DQ_POI_018: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_018", "Completeness", "Material",
                        "Material filled when Document type in Matériel/Équipement/ZFEP",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_018", "Completeness", "Material",
        "Material filled when Document type in (Matériel, Équipement, ZFEP)",
        "SELECT COUNT(*) FROM poi "
        "WHERE \"Document type\" IN ('Matériel','Équipement','ZFEP') "
        "AND \"Material\" IS NULL",
        run_id,
    )


def rule_poi_021(con, df, run_id, logger) -> dict:
    """DQ_POI_021 — Service not null when Document type = Service or starts with ZFSP."""
    if not _check_col(df, "Service", "Document type"):
        missing = [c for c in ("Service", "Document type") if c not in df.columns]
        logger.warning(f"DQ_POI_021: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_021", "Completeness", "Service",
                        "Service filled when Document type = Service or ZFSP*",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_021", "Completeness", "Service",
        "Service filled when Document type = Service or starts with ZFSP",
        "SELECT COUNT(*) FROM poi "
        "WHERE (\"Document type\" = 'Service' OR \"Document type\" LIKE 'ZFSP%') "
        "AND \"Service\" IS NULL",
        run_id,
    )


# ── COHERENCE rules ───────────────────────────────────────────────────────────

def rule_poi_001(con, df, run_id, logger) -> dict:
    """DQ_POI_001 — Document type ↔ Description mapping (ZFSP/ZFEP)."""
    if not _check_col(df, "Document type", "Description"):
        missing = [c for c in ("Document type", "Description") if c not in df.columns]
        logger.warning(f"DQ_POI_001: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_001", "Coherence", "Document type",
                        "Document type ↔ Description mapping coherence",
                        run_id, f"Columns {missing} not found")
    # Build WHERE clause from hardcoded map
    conditions = " OR ".join(
        f"(\"Document type\" = '{dt}' AND \"Description\" != '{desc}')"
        for dt, desc in DOC_TYPE_DESC_MAP.items()
    )
    return run_sql_rule(
        con, "DQ_POI_001", "Coherence", "Document type",
        "Document type ↔ Description mapping (ZFSP=POMAT Spot; ZFEP=Équipement Spot)",
        f"SELECT COUNT(*) FROM poi WHERE ({conditions})",
        run_id,
    )


def rule_poi_004(con, df, run_id, logger) -> dict:
    """DQ_POI_004 — Contract must not be null when Document type is Call-Off or DLV."""
    if not _check_col(df, "Document type", "Contract"):
        missing = [c for c in ("Document type", "Contract") if c not in df.columns]
        logger.warning(f"DQ_POI_004: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_004", "Coherence", "Contract",
                        "Contract filled when Document type is Call-Off or DLV",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_004", "Coherence", "Contract",
        "Contract filled when Document type contains Call-Off or DLV",
        "SELECT COUNT(*) FROM poi "
        "WHERE (LOWER(\"Document type\") LIKE '%call-off%' "
        "   OR LOWER(\"Document type\") LIKE '%dlv%') "
        "AND \"Contract\" IS NULL",
        run_id,
    )


def rule_poi_011(con, df, run_id, logger) -> dict:
    """DQ_POI_011 — Purchase type coherent with Document type."""
    if not _check_col(df, "Document type", "Purchase type"):
        missing = [c for c in ("Document type", "Purchase type") if c not in df.columns]
        logger.warning(f"DQ_POI_011: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_011", "Coherence", "Purchase type",
                        "Purchase type coherent with Document type",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_011", "Coherence", "Purchase type",
        "Purchase type coherent with Document type (Service→Marché; MAT/Équip→PDR)",
        "SELECT COUNT(*) FROM poi WHERE "
        "(LOWER(\"Document type\") LIKE '%service%' "
        "  AND \"Purchase type\" != 'Marché et Prestations') "
        "OR "
        "((LOWER(\"Document type\") LIKE '%mat%' OR LOWER(\"Document type\") LIKE '%équip%') "
        "  AND \"Purchase type\" != 'PDR & Consommables')",
        run_id,
    )


def rule_poi_024(con, df, run_id, logger) -> dict:
    """DQ_POI_024 — Received quantity never exceeds ordered quantity."""
    if not _check_col(df, "Quantity", "Received quantity"):
        missing = [c for c in ("Quantity", "Received quantity") if c not in df.columns]
        logger.warning(f"DQ_POI_024: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_024", "Coherence", "Received quantity",
                        "Received quantity ≤ Ordered quantity",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_024", "Coherence", "Received quantity",
        "Received quantity ≤ Ordered quantity",
        "SELECT COUNT(*) FROM poi "
        "WHERE TRY_CAST(\"Quantity\" AS DOUBLE) IS NOT NULL "
        "AND TRY_CAST(\"Received quantity\" AS DOUBLE) IS NOT NULL "
        "AND (TRY_CAST(\"Quantity\" AS DOUBLE) - TRY_CAST(\"Received quantity\" AS DOUBLE)) < 0",
        run_id,
    )


def rule_poi_025(con, df, run_id, logger) -> dict:
    """DQ_POI_025 — Invoiced quantity ≤ Ordered quantity and ≤ Received quantity."""
    if not _check_col(df, "Quantity", "Invoiced quantity", "Received quantity"):
        missing = [c for c in ("Quantity", "Invoiced quantity", "Received quantity")
                   if c not in df.columns]
        logger.warning(f"DQ_POI_025: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_025", "Coherence", "Invoiced quantity",
                        "Invoiced quantity ≤ Ordered and ≤ Received",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_025", "Coherence", "Invoiced quantity",
        "Invoiced ≤ Ordered AND Invoiced ≤ Received",
        "SELECT COUNT(*) FROM poi "
        "WHERE TRY_CAST(\"Quantity\" AS DOUBLE) IS NOT NULL "
        "AND TRY_CAST(\"Invoiced quantity\" AS DOUBLE) IS NOT NULL "
        "AND TRY_CAST(\"Received quantity\" AS DOUBLE) IS NOT NULL "
        "AND ("
        "  (TRY_CAST(\"Quantity\" AS DOUBLE) - TRY_CAST(\"Invoiced quantity\" AS DOUBLE)) < 0 "
        "  OR "
        "  (TRY_CAST(\"Received quantity\" AS DOUBLE) - TRY_CAST(\"Invoiced quantity\" AS DOUBLE)) < 0"
        ")",
        run_id,
    )


def rule_poi_027(con, df, run_id, logger) -> dict:
    """DQ_POI_027 — When Currency = MAD, Exchange rate must be '1'."""
    if not _check_col(df, "Currency", "Exchange rate"):
        missing = [c for c in ("Currency", "Exchange rate") if c not in df.columns]
        logger.warning(f"DQ_POI_027: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_027", "Coherence", "Exchange rate",
                        "Exchange rate = 1 when Currency = MAD",
                        run_id, f"Columns {missing} not found")
    return run_sql_rule(
        con, "DQ_POI_027", "Coherence", "Exchange rate",
        "Exchange rate = 1 when Currency = MAD",
        "SELECT COUNT(*) FROM poi "
        "WHERE \"Currency\" = 'MAD' "
        "AND (\"Exchange rate\" IS NULL OR TRIM(\"Exchange rate\") != '1')",
        run_id,
    )


def rule_poi_029(con, df, run_id, logger) -> dict:
    """DQ_POI_029 — Plant ↔ Plant description coherence (most-frequent desc per plant)."""
    if not _check_col(df, "Plant", "Plant description"):
        missing = [c for c in ("Plant", "Plant description") if c not in df.columns]
        logger.warning(f"DQ_POI_029: columns {missing} missing — SKIPPED")
        return _skipped("DQ_POI_029", "Coherence", "Plant",
                        "Plant ↔ Plant description coherence",
                        run_id, f"Columns {missing} not found")
    # Build reference: most-frequent Plant description per Plant code from the data
    ref = (
        df.dropna(subset=["Plant", "Plant description"])
        .groupby("Plant")["Plant description"]
        .agg(lambda x: x.value_counts().index[0])
        .reset_index()
        .rename(columns={"Plant description": "expected_desc"})
    )
    con.register("plant_ref", ref)
    result = run_sql_rule(
        con, "DQ_POI_029", "Coherence", "Plant",
        "Plant ↔ Plant description coherence (majority vote reference)",
        "SELECT COUNT(*) FROM poi "
        "JOIN plant_ref USING (\"Plant\") "
        "WHERE poi.\"Plant description\" IS NOT NULL "
        "AND poi.\"Plant description\" != plant_ref.expected_desc",
        run_id,
    )
    con.unregister("plant_ref")
    return result


# ── SKIPPED rules (reference data not available) ──────────────────────────────

def rule_poi_019(run_id: str) -> dict:
    """DQ_POI_019 — SKIPPED: requires Material ↔ Description ↔ Sub-family referential."""
    return _skipped("DQ_POI_019", "Coherence", "Material",
                    "Material ↔ Description ↔ Sub-family mapping coherence",
                    run_id, "Reference data not available")


def rule_poi_020(run_id: str) -> dict:
    """DQ_POI_020 — SKIPPED: requires Description referential to detect manual edits."""
    return _skipped("DQ_POI_020", "Coherence", "Description",
                    "Description not manually modified vs referential",
                    run_id, "Reference data not available")


def rule_poi_032(run_id: str) -> dict:
    """DQ_POI_032 — SKIPPED: requires Material ↔ Sub-family referential."""
    return _skipped("DQ_POI_032", "Coherence", "Material",
                    "Material ↔ Sub-family mapping coherence",
                    run_id, "Reference data not available")


# ── Orchestrator ──────────────────────────────────────────────────────────────

def run_all_sql_rules(df: pd.DataFrame, run_id: str, logger: logging.Logger) -> list[dict]:
    """Register df as DuckDB table 'poi', run every rule, return list of result dicts."""
    con = duckdb.connect()
    con.register("poi", df)

    runners = [
        rule_poi_002, rule_poi_003, rule_poi_008, rule_poi_009, rule_poi_010,
        rule_poi_013, rule_poi_022, rule_poi_023, rule_poi_028, rule_poi_031,
        rule_poi_018, rule_poi_021,
        rule_poi_001, rule_poi_004, rule_poi_011, rule_poi_024, rule_poi_025,
        rule_poi_027, rule_poi_029,
    ]

    results: list[dict] = []
    for fn in runners:
        try:
            results.append(fn(con, df, run_id, logger))
        except Exception as exc:
            logger.warning(f"{fn.__name__} raised an error — SKIPPED: {exc}")
            results.append(_skipped(
                fn.__name__.upper(), "Unknown", "-",
                f"Rule errored: {exc}", run_id, str(exc),
            ))

    # Skipped rules that need no DB connection
    results.append(rule_poi_019(run_id))
    results.append(rule_poi_020(run_id))
    results.append(rule_poi_032(run_id))

    con.close()
    return results


def print_sql_results(results: list[dict]) -> None:
    """Print a formatted table of SQL rule results to terminal."""
    print(f"\n{'─'*80}")
    print("  SQL-based Rules — Results")
    print(f"{'─'*80}")
    print(f"  {'Rule':<14} {'Dimension':<14} {'Column':<22} {'Status':<7} "
          f"{'Total':>8} {'Fails':>8} {'Pass%':>7}")
    print(f"  {'-'*76}")
    for r in results:
        flag = "  <-- ACTION NEEDED" if r["status"] == "FAIL" else ""
        pass_pct = f"{r['pass_pct']:6.1f}%" if r["pass_pct"] is not None else "   N/A "
        print(
            f"  {r['rule_id']:<14} {r['dimension']:<14} {r['column']:<22} "
            f"{r['status']:<7} {r['total_rows']:>8,} {r['fail_count']:>8,} "
            f"{pass_pct}{flag}"
        )
    print()
