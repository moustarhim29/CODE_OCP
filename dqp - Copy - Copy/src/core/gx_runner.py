"""GX rule runner — executes great_expectations expectations on a
pre-loaded, pre-normalized pandas DataFrame.

Architectural contract:
  - The DataFrame this module receives has ALREADY been:
      * loaded once per scan (from xlsx/csv/parquet)
      * trimmed of whitespace
      * had string-NULLs ("", "NULL", "nan", " ") converted to pd.NA
      * had completely blank rows removed
      * re-indexed with a stable RangeIndex
    See engine._load_snapshot. This module MUST NOT re-clean.

  - This module does NOT touch disk, never reads source files. All I/O
    happened upstream. The DataFrame is passed by reference.

  - Output format is identical to engine._run_sql_rules so the rest of
    the pipeline (repository, UI, patch CSVs) is engine-agnostic.

  - GX legacy API (great_expectations.dataset.PandasDataset) is used
    for stability. If you migrate to GX 1.x Fluent API, only this file
    changes.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from threading import Lock

import pandas as pd

from src.core.constants import (
    MAX_FAILED_ROWS_SAMPLE,
    DEFAULT_THRESHOLD_PCT,
    Status,
    classify_status,
)
from src.utils.logger import logger

# ── Configuration ────────────────────────────────────────────────────
# Same env knob as the SQL path so ops tune one variable.
_MAX_RULE_WORKERS = int(os.getenv("DQ_RULE_WORKERS", "4"))
# Threshold below which parallelism overhead exceeds gain.
_GX_PARALLEL_THRESHOLD = 4

# Whitelist of allowed GX expectations. THIS IS THE SECURITY BOUNDARY:
# Excel content drives method dispatch via getattr, so anything not
# listed here cannot be invoked. To add a new expectation, add it here
# AND to the Expectations_Registry sheet in dq_rules.xlsx.
_GX_WHITELIST: frozenset[str] = frozenset({
    "expect_column_values_to_not_be_null",
    "expect_column_values_to_be_in_set",
    "expect_column_values_to_not_be_in_set",
    "expect_column_values_to_match_regex",
    "expect_column_values_to_not_match_regex",
    "expect_column_value_lengths_to_be_between",
    "expect_column_value_lengths_to_equal",
    "expect_column_values_to_be_between",
    "expect_column_values_to_be_unique",
    "expect_column_values_to_be_of_type",
    "expect_column_values_to_be_in_type_list",
})

# NULL sentinel — kept in sync with engine.NULL_SENTINEL via import to
# avoid a circular import. Resolved lazily.
_NULL_SENTINEL_CACHE: str | None = None


def _null_sentinel() -> str:
    global _NULL_SENTINEL_CACHE
    if _NULL_SENTINEL_CACHE is None:
        from src.core.engine import NULL_SENTINEL
        _NULL_SENTINEL_CACHE = NULL_SENTINEL
    return _NULL_SENTINEL_CACHE


# ── Lazy import of GX (defer the heavy import) ──────────────────────
_GX_PANDAS_DATASET = None
_GX_IMPORT_LOCK = Lock()


def _get_pandas_dataset_class():
    """Import great_expectations once, cache the PandasDataset class."""
    global _GX_PANDAS_DATASET
    if _GX_PANDAS_DATASET is None:
        with _GX_IMPORT_LOCK:
            if _GX_PANDAS_DATASET is None:
                from great_expectations.dataset import PandasDataset  # noqa
                _GX_PANDAS_DATASET = PandasDataset
    return _GX_PANDAS_DATASET


# ── Parameter parsing ───────────────────────────────────────────────
def _parse_gx_parameters(raw) -> dict:
    """Parse the JSON in the GX_Parameters cell.

    Empty / NaN / blank → {}. Already validated as JSON by
    ExcelManager.validate_gx_parameters at admin upload time, so any
    parse error here is a bug to surface, not a recoverable runtime
    case — we let it raise and the rule emits a clean error result.
    """
    import json
    if pd.isna(raw):
        return {}
    s = str(raw).strip()
    if not s:
        return {}
    parsed = json.loads(s)
    if not isinstance(parsed, dict):
        raise ValueError(f"GX_Parameters must be a JSON object, got {type(parsed).__name__}")
    return parsed


# ── Public entry point ──────────────────────────────────────────────
def run_gx_rules(
    rules: list,
    df: pd.DataFrame,
    *,
    table_name: str,
    zone_name: str,
    run_id: str,
    timestamp: datetime,
    scope_total: int,
    make_result_fn,
) -> tuple[list[dict], list[dict]]:
    """Execute all GX rules for one table. Mirror signature/return of
    engine._run_sql_rules.

    Args:
        rules: list of pandas Series (one per rule row in dq_rules.xlsx).
        df: pre-normalized DataFrame, shared with the SQL path. Not mutated.
        scope_total: row count after scope filter, computed once by engine
                     and shared with the SQL path. Single denominator.
        make_result_fn: bound method engine._make_result, injected so the
                        result dict schema stays in lock-step with SQL
                        (steward_email, owner_email, environment, etc.).

    Returns:
        (results, failed_rows) — same shape the SQL path returns.
    """
    if not rules:
        return [], []

    if df.empty:
        # Empty post-filter df. No rows to evaluate — every rule trivially
        # passes (pass_ratio=1.0 over a 0-row scope is the engine
        # convention; see _execute_one_sql_rule).
        return [], []

    t0 = time.perf_counter()
    logger.info(f"GX: {len(rules)} rule(s) for {table_name}")

    # Wrap the DataFrame ONCE per table. PandasDataset extends DataFrame —
    # no copy of underlying data, just methods bound. Reused across all
    # rules of this table.
    PandasDataset = _get_pandas_dataset_class()
    ge_df = PandasDataset(df)

    results: list[dict] = []
    failed_rows: list[dict] = []

    # Parallelism: only worth it past a threshold. PandasDataset is
    # read-only here (no expectation we use mutates it), so concurrent
    # method calls are safe in practice. A single rule won't be faster
    # in parallel because pandas itself releases the GIL on numpy ops.
    parallel = (
        len(rules) >= _GX_PARALLEL_THRESHOLD
        and _MAX_RULE_WORKERS > 1
    )

    if parallel:
        with ThreadPoolExecutor(max_workers=min(_MAX_RULE_WORKERS, len(rules))) as pool:
            futures = {
                pool.submit(
                    _execute_one_gx_rule,
                    rule, ge_df, df, table_name, zone_name,
                    scope_total, run_id, timestamp, make_result_fn,
                ): rule for rule in rules
            }
            for fut in as_completed(futures):
                try:
                    result, emitted = fut.result()
                    if result is not None:
                        results.append(result)
                    failed_rows.extend(emitted)
                except Exception as e:
                    rule = futures[fut]
                    logger.error(
                        f"GX rule crashed: {table_name}."
                        f"{rule.get('column_name', '?')}: {e}"
                    )
    else:
        for rule in rules:
            try:
                result, emitted = _execute_one_gx_rule(
                    rule, ge_df, df, table_name, zone_name,
                    scope_total, run_id, timestamp, make_result_fn,
                )
                if result is not None:
                    results.append(result)
                failed_rows.extend(emitted)
            except Exception as e:
                logger.error(
                    f"GX rule crashed: {table_name}."
                    f"{rule.get('column_name', '?')}: {e}"
                )

    logger.info(
        f"GX: {len(rules)} rule(s) for {table_name} done in "
        f"{time.perf_counter() - t0:.2f}s"
    )
    return results, failed_rows


# ── Single-rule executor ────────────────────────────────────────────
def _execute_one_gx_rule(
    rule, ge_df, raw_df, table_name, zone_name,
    scope_total, run_id, timestamp, make_result_fn,
):
    """Execute one GX expectation. Returns (result_dict, failed_rows_list).

    Mirrors engine._execute_one_sql_rule's contract.
    """
    col = rule["column_name"]
    exp_type = str(rule.get("GX_Expectation_Type", "") or "").strip()
    threshold = float(rule.get("threshold_pct", DEFAULT_THRESHOLD_PCT))
    rule_type_label = rule.get("rule_type", "GX")
    severity = rule.get("severity", "warning")
    dim = rule.get("dimension", "")

    # ── Validate expectation against whitelist ──
    if exp_type not in _GX_WHITELIST:
        return _build_error_result(
            rule, table_name, zone_name, col, run_id, timestamp,
            make_result_fn,
            f"Unknown or non-whitelisted GX_Expectation_Type: '{exp_type}'",
        ), []

    # ── Parse parameters ──
    try:
        params = _parse_gx_parameters(rule.get("GX_Parameters"))
    except Exception as e:
        return _build_error_result(
            rule, table_name, zone_name, col, run_id, timestamp,
            make_result_fn, f"Invalid GX_Parameters: {e}",
        ), []

    # Always request element-level results so we can emit failed rows.
    # Cap at MAX_FAILED_ROWS_SAMPLE to bound memory on rules with massive
    # failure counts (e.g., a not_null on a column that's 90% empty).
    params.setdefault("result_format", {
        "result_format": "COMPLETE",
        "partial_unexpected_count": MAX_FAILED_ROWS_SAMPLE,
    })

    # ── Execute ──
    try:
        method = getattr(ge_df, exp_type)
        gx_result = method(column=col, **params)
    except Exception as e:
        logger.error(f"GX execution error: {table_name}.{col} {exp_type}: {e}")
        return _build_error_result(
            rule, table_name, zone_name, col, run_id, timestamp,
            make_result_fn, f"GX runtime error: {e}",
        ), []

    # ── Account: use the SHARED scope_total, not gx_result element_count.
    # GX's element_count == len(df) which equals scope_total here, but
    # being explicit prevents drift if upstream filtering ever changes.
    failed_count = int(gx_result.result.get("unexpected_count", 0))
    pass_ratio = (
        (scope_total - failed_count) / scope_total if scope_total else 1.0
    )
    status = classify_status(pass_ratio, threshold)

    result = make_result_fn(
        run_id, timestamp, zone_name, table_name, col, dim,
        f"{exp_type} on {col}",
        rule_type_label, severity,
        pass_ratio, failed_count, scope_total,
        status, "GX",
        {"expectation_type": exp_type, "params": params},
    )

    if failed_count == 0:
        return result, []

    emitted = _emit_failed_rows_gx(
        gx_result, raw_df, rule, table_name, zone_name, col,
        run_id, timestamp,
    )
    return result, emitted


# ── Failed-row emission ──────────────────────────────────────────────
def _emit_failed_rows_gx(
    gx_result, raw_df, rule, table_name, zone_name, col,
    run_id, timestamp,
):
    """Convert GX unexpected indices into the same failed_rows schema
    used by the SQL path so UI / patch CSVs need zero changes.

    GX's unexpected_index_list is a list of positional indices into the
    DataFrame we passed. Because _load_snapshot calls reset_index(drop=True)
    after normalization, df.iloc[idx] is unambiguous and stable.
    """
    from src.core.engine import _to_row_value, SRC_ROW_IDX_COL  # local import to avoid cycle

    unexpected = gx_result.result.get("unexpected_index_list") or []
    if not unexpected:
        # GX may report unexpected_count > 0 with an empty index list
        # under SUMMARY result_format. We requested COMPLETE with a cap,
        # so this should be rare — but we degrade gracefully by sampling
        # via boolean mask on the raw value list instead.
        partial_vals = gx_result.result.get("partial_unexpected_list") or []
        if not partial_vals:
            return []
        # Best-effort: locate first occurrences of each bad value.
        unexpected = (
            raw_df.index[raw_df[col].isin(partial_vals)].tolist()
        )
        if not unexpected:
            return []

    sample_idx = unexpected[:MAX_FAILED_ROWS_SAMPLE]
    sample = raw_df.iloc[sample_idx].copy()

    # row_pk: use the same SRC_ROW_IDX_COL convention the SQL path uses
    # when no natural PK is available. This makes the UI's failed-rows
    # viewer treat GX failures and SQL failures uniformly.
    pk_series = pd.Series(sample_idx, index=sample.index).astype("int64").astype(str)

    # row_value: the actual cell value that failed, with NULL_SENTINEL
    # for nulls (matches _to_row_value semantics from the SQL path).
    value_series = sample[col].apply(_to_row_value)

    out = pd.DataFrame({
        "run_id": run_id,
        "run_timestamp": timestamp.isoformat(),
        "zone": zone_name,
        "table_name": table_name,
        "column_name": col,
        "rule_type": rule.get("rule_type", "GX"),
        "dimension": rule.get("dimension", ""),
        "severity": rule.get("severity", "warning"),
        "row_pk": pk_series.to_numpy(),
        "row_value": value_series.to_numpy(),
        "error_reason": str(rule.get("GX_Expectation_Type", "GX")),
    })
    return out.to_dict(orient="records")


# ── Error-result helper ──────────────────────────────────────────────
def _build_error_result(
    rule, table_name, zone_name, col, run_id, timestamp,
    make_result_fn, error_msg: str,
):
    """Emit a 'config-error' style result with status=FAIL, mirroring
    how _execute_one_sql_rule emits SQL_ERROR results."""
    return make_result_fn(
        run_id, timestamp, zone_name, table_name, col,
        rule.get("dimension", ""),
        f"GX error on {col}",
        "GX_ERROR",
        rule.get("severity", "critical"),
        0.0, 0, 0,
        Status.FAIL.value,
        "GX",
        {"error": error_msg, "expectation_type": rule.get("GX_Expectation_Type", "")},
    )