"""
DQ Suite - PO Items - Completeness Rules
Date    : 2026-05-12
Rules covered: with "Great Expectations"
    DQ_POI_005  Creation Date filled for all rows
    DQ_POI_006  If Status = Approved/Needs Reapproval -> Approval Date filled
    DQ_POI_007  Status never empty
    DQ_POI_012  Supplier Code S4 never empty
    DQ_POI_014  Supplier Name never empty
    DQ_POI_015  Supplier Site never empty and not '.'
    DQ_POI_016  Supplier Country never empty
    DQ_POI_017  Item number never empty
    DQ_POI_026  Currency filled for all rows
    DQ_POI_030  Purchase category (Sub-family) filled for all rows
"""
 
import os
import logging
import pandas as pd
import great_expectations as gx
from great_expectations import expectations as gxe
from datetime import datetime
 

# - Configuration from environment variables
#   How to set before running:
#     . Windows : set DQ_DATA_FILE=data\extracts\bronze\data_header.xlsx
#     . Mac/Linux: export DQ_DATA_FILE=data/extracts/bronze/data_header.xlsx
#
# If not set, falls back to the default path below.
DATA_FILE = os.environ.get(
    "DQ_DATA_FILE",
    r"data\extracts\bronze\data_header.xlsx"
)
LOG_FILE = os.environ.get("DQ_LOG_FILE", "dq_results.log")
 
# Statuses that require an Approval Date
APPROVED_STATUSES = {"Approved", "Needs Reapproval"}
 
# NULL-like strings to replace with real NaN
NULL_STRINGS = ["nan", "none", "null", "n/a", "na", ".", "", " "]
 
 
# - Logging setup (writes to terminal AND to log file simultaneously)
def setup_logging(log_file: str) -> logging.Logger:
    """
    1.Creates a logger that writes to both terminal  
    2.log file
    --> The log file is appended (not overwritten) on each run.
    """
    logger = logging.getLogger("DQ_POI")
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(message)s")
 
    # Terminal
    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
 
    # File - appends so history is preserved
    fh = logging.FileHandler(log_file, mode="a", encoding="utf-8")
    fh.setFormatter(fmt)
 
    logger.addHandler(ch)
    logger.addHandler(fh)
    return logger
 
 
#Replace placeholder null strings with real NaN.
def normalize_nulls(df: pd.DataFrame) -> pd.DataFrame:
    
    # Step 1 - trim whitespace on all string columns
    str_cols = df.select_dtypes(include="object").columns
    df[str_cols] = df[str_cols].apply(lambda col: col.str.strip())
 
    # Step 2 - build a full replacement map including upper/title case variants
    replace_map = {}
    for v in NULL_STRINGS:
        replace_map[v] = pd.NA
        replace_map[v.upper()] = pd.NA
        replace_map[v.capitalize()] = pd.NA
 
    # Step 3 - replace all at once in a single vectorised pass
    df[str_cols] = df[str_cols].replace(replace_map)
 
    return df
 
 
# GE validation runner
#Run a GE suite, print results to terminal, log results to file.
def run_and_print(ctx, suite, batch_def, df, label, logger):
    vd_name = f"vd_{suite.name}"
    try:
        vd = ctx.validation_definitions.add(
            gx.ValidationDefinition(name=vd_name, data=batch_def, suite=suite)
        )
    except Exception:
        vd = ctx.validation_definitions.get(vd_name)
 
    result = vd.run(batch_parameters={"dataframe": df})
    stats  = result["statistics"]
 
    print(f"\n{'─'*72}")
    print(f"  {label}")
    print(f"{'─'*72}")
    print(f"  Rows evaluated : {df.shape[0]:,}")
    print(f"  Passed         : {stats['successful_expectations']}")
    print(f"  Failed         : {stats['unsuccessful_expectations']}")
    print(f"  Success rate   : {stats['success_percent']:.1f}%")
    print()
    print(f"  {'Rule':<14} {'Column':<22} {'Status':<6} {'Total':>8} {'Fails':>8} {'Pass%':>7}")
    print(f"  {'-'*64}")
 
    for r in result["results"]:
        cfg    = r["expectation_config"]
        res    = r["result"]
        meta   = cfg.get("meta", {})
        rule   = meta.get("rule_id", "-")
        col    = cfg["kwargs"].get("column", "-")
        status = "PASS" if r["success"] else "FAIL"
        total  = res.get("element_count", df.shape[0])
        fails  = res.get("unexpected_count", 0)
        pct    = res.get("unexpected_percent") or 0.0
        pass_p = 100.0 - pct
        flag   = "  <-- ACTION NEEDED" if not r["success"] else ""
 
        print(f"  {rule:<14} {col:<22} {status:<6} {total:>8,} {fails:>8,} {pass_p:>6.1f}%{flag}")
 
        # Log every rule result - WARN level if failed so it stands out in the log
        logger.log(
            logging.WARNING if not r["success"] else logging.INFO,
            f"{rule} | {col} | {status} | rows={total} | fails={fails} | pass={pass_p:.1f}%"
        )
 
    return result
 
 
# MAIN
def main():
    logger = setup_logging(LOG_FILE)
    run_id = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
 
    print("=" * 72)
    print("  DQ - PO Items - Completeness Suite")
    print(f"  Run    : {run_id}")
    print(f"  Source : {DATA_FILE}")
    print(f"  Log    : {LOG_FILE}")
    print("=" * 72)
 
    logger.info("=" * 50)
    logger.info(f"RUN STARTED | {run_id} | source={DATA_FILE}")
 
    # 1. Load
    print(f"\n[ Loading data...")
    if not os.path.exists(DATA_FILE):
        logger.error(f"File not found: {DATA_FILE}")
        print(f"\n  ERROR: File not found: {DATA_FILE}")
        print("  Tip: set the DQ_DATA_FILE environment variable to the correct path.")
        return
 
    df = pd.read_excel(DATA_FILE, dtype=str)
    df = normalize_nulls(df)
    print(f"      {df.shape[0]:,} rows x {df.shape[1]} columns loaded")
    logger.info(f"Data loaded | rows={df.shape[0]} | cols={df.shape[1]}")
 
    # 2. GE setup
    print("Setting up Great Expectations context...")
    ctx = gx.get_context(mode="ephemeral")
    ds  = ctx.data_sources.add_pandas("poi_datasource")
 
    asset_all = ds.add_dataframe_asset("poi_all")
    bd_all    = asset_all.add_batch_definition_whole_dataframe("all_rows")
 
    df_approved = df[
    df["Status"].str.lower().isin(
        {s.lower() for s in APPROVED_STATUSES}
    )
].copy()
    asset_appr  = ds.add_dataframe_asset("poi_approved_subset")
    bd_appr     = asset_appr.add_batch_definition_whole_dataframe("approved_rows")
 
    # 3. Build suites
    print("Building expectation suites...")
 
    # Create the main suite that will hold all unconditional rules (all rows)
    suite_all = ctx.suites.add(gx.ExpectationSuite(name="poi_completeness_all"))

    # DQ_POI_005 - Creation Date must be filled for every PO line
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Creation date",
        meta={"rule_id": "DQ_POI_005", "description": "Creation Date filled for all rows"},
    ))

    # DQ_POI_007 - Status must never be empty on any PO line
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Status",
        meta={"rule_id": "DQ_POI_007", "description": "Status never empty"},
    ))

    # DQ_POI_012 - Supplier Code S4 must always be present
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Supplier code",
        meta={"rule_id": "DQ_POI_012", "description": "Supplier Code S4 never empty"},
    ))

    # DQ_POI_014 - Supplier Name must always be present
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Supplier",
        meta={"rule_id": "DQ_POI_014", "description": "Supplier Name never empty"},
    ))

    # DQ_POI_015a - Supplier Site must not be null
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Supplier site",
        meta={"rule_id": "DQ_POI_015a", "description": "Supplier Site never empty"},
    ))

    # DQ_POI_015b - Supplier Site must not contain a lone dot '.'
    # (belt-and-braces: normalize_nulls already converts '.' to None,
    #  This regex check makes the intent explicit and visible in the report)
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotMatchRegex(
        column="Supplier site",
        regex=r"^\.$",
        meta={"rule_id": "DQ_POI_015b", "description": "Supplier Site value not '.'"},
    ))

    # DQ_POI_016 - Supplier Country must always be present
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Supplier country",
        meta={"rule_id": "DQ_POI_016", "description": "Supplier Country never empty"},
    ))

    # DQ_POI_017 - Item line number must never be missing
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Item",
        meta={"rule_id": "DQ_POI_017", "description": "Item number never empty"},
    ))

    # DQ_POI_026 - Currency must be filled on every single PO line
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Currency",
        meta={"rule_id": "DQ_POI_026", "description": "Currency filled for all rows"},
    ))

    # DQ_POI_030 - Purchase category (Sub-family) must always be present
    suite_all.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Sub-family",
        meta={"rule_id": "DQ_POI_030", "description": "Purchase category filled"},
    ))
 
    # Rule: IF Status = Approved OR Needs Reapproval THEN Approval Date required
    # The dataframe is pre-filtered to those rows before this suite runs
    suite_cond = ctx.suites.add(gx.ExpectationSuite(name="poi_completeness_conditional"))

    # DQ_POI_006 - Approval Date must be filled when Status is Approved/Needs Reapproval
    suite_cond.add_expectation(gxe.ExpectColumnValuesToNotBeNull(
        column="Approval date",
        meta={
            "rule_id": "DQ_POI_006",
            "description": "If Approved/Needs Reapproval -> Approval Date filled",
            "filter": "Status IN ('Approved','Needs Reapproval')",
        },
    ))
 
    # 4. Run
    print(" Running validations...")
 
    run_and_print(
        ctx, suite_all, bd_all, df,
        label="Suite A - All rows (10 expectations)",
        logger=logger,
    )
 
    if len(df_approved) > 0:
        run_and_print(
            ctx, suite_cond, bd_appr, df_approved,
            label=f"Suite B - DQ_POI_006 | {len(df_approved):,} Approved rows",
            logger=logger,
        )
    else:
        msg = "Suite B (DQ_POI_006) skipped: 0 Approved/Needs Reapproval rows"
        print(f"\n  {msg}")
        logger.info(msg)
 
    logger.info(f"RUN COMPLETED | {run_id}")
    print("\n" + "=" * 72)
    print(f"  Run complete. Full log saved to: {LOG_FILE}")
    print("=" * 72)
 
 
if __name__ == "__main__":
    main()