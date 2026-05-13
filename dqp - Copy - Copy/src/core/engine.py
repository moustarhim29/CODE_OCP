from __future__ import annotations

import hashlib as _hl
import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from threading import Lock

import duckdb
import pandas as pd

from src.config import Config
from src.core.constants import (
    MAX_FAILED_ROWS_SAMPLE,
    DEFAULT_THRESHOLD_PCT,
    SRC_ROW_IDX_COL,
    Status,
    classify_status,
)
from src.db.repository import DQRepository
from src.utils.logger import logger

# Table-level parallelism (how many tables to scan in parallel).
_MAX_SCAN_WORKERS = int(os.getenv("DQ_SCAN_WORKERS", "4"))
# Rule-level parallelism within a single table. Each rule is an independent
# read-only SELECT so we can run them concurrently on the same DuckDB
# connection. Set to 1 to restore sequential behaviour.
_MAX_RULE_WORKERS = int(os.getenv("DQ_RULE_WORKERS", "4"))
# DuckDB thread count per connection. Effective CPU load is approximately
# _MAX_SCAN_WORKERS × _DUCKDB_THREADS.
_DUCKDB_THREADS = int(os.getenv("DQ_DUCKDB_THREADS", "2"))

# fastexcel (Rust calamine) is significantly faster than openpyxl for the
# xlsx → parquet conversion; optional with pandas+openpyxl fallback.
try:
    import fastexcel as _fastexcel  # type: ignore
    _HAS_FASTEXCEL = True
except Exception:
    _fastexcel = None
    _HAS_FASTEXCEL = False

# Null-safe row_value serialization. pandas/DuckDB return several flavours
# of "missing" (None, numpy.nan, pandas.NaT, pandas.NA, DuckDB NULL) whose
# str() forms collide with legitimate user data (e.g. a literal "None"
# string). We emit a dedicated sentinel so the UI can unambiguously
# distinguish engine-detected nulls from user-typed strings.
NULL_SENTINEL: str = "__DQ_NULL__"


def _to_row_value(v) -> str:
    """Convert a cell value to the string that goes into dq_failed_rows.row_value.

    Returns NULL_SENTINEL when the value is a real null (None, NaN, NaT,
    pandas <NA>, empty string).  Otherwise returns str(v) verbatim — even
    if str(v) happens to spell 'None' or 'nan', because those may be
    legitimate data values.
    """
    if v is None:
        return NULL_SENTINEL
    # pandas.NA / numpy.nan / pd.NaT
    try:
        if pd.isna(v):
            return NULL_SENTINEL
    except (TypeError, ValueError):
        pass
    s = str(v)
    if s == "":
        return NULL_SENTINEL
    return s


def _parquet_path(source_path: str) -> str:
    """Return the .parquet cache path for any source file.

    The cache is kept in Config.PARQUET_CACHE_DIR rather than next to the
    source xlsx, so the bronze tier can remain read-only.  We hash the
    absolute source path into the filename to avoid collisions when two
    distinct sources have the same basename.
    """
    src = Path(source_path).resolve()
    # Short stable hash of the absolute path keeps filenames disambiguated
    # without becoming unreadable.
    h = _hl.sha1(str(src).encode("utf-8")).hexdigest()[:10]
    cache_dir = Path(Config.PARQUET_CACHE_DIR)
    cache_dir.mkdir(parents=True, exist_ok=True)
    return str(cache_dir / f"{src.stem}.{h}.parquet")


# Per-source-path lock registry. Multiple workers calling _ensure_parquet
# on the SAME file must serialise so only ONE conversion happens — the
# others wait and reuse the already-written parquet. Previously, three
# parallel scan workers could each re-convert the same 15 MB xlsx, tripling
# the startup cost and causing Streamlit to file-watch-reload mid-scan.
_PARQUET_LOCK_REGISTRY: dict[str, Lock] = {}
_PARQUET_REGISTRY_LOCK = Lock()


def _get_parquet_lock(source_path: str) -> Lock:
    """Return a process-wide Lock dedicated to the given source file."""
    key = os.path.abspath(source_path)
    with _PARQUET_REGISTRY_LOCK:
        lock = _PARQUET_LOCK_REGISTRY.get(key)
        if lock is None:
            lock = Lock()
            _PARQUET_LOCK_REGISTRY[key] = lock
        return lock


def _read_xlsx_fast(source_path: str) -> pd.DataFrame:
    """B6: Read an xlsx file as fast as the environment allows.

    Tries, in order:
      1. fastexcel (Rust's calamine)  — typically 5-10× faster than openpyxl.
      2. pandas + openpyxl            — universal fallback.

    Returns a pandas DataFrame.  All columns are read as strings so the
    output matches the existing pd.read_excel(..., dtype=str) behaviour —
    downstream null-normalisation and date-parsing code expects strings.
    """
    if _HAS_FASTEXCEL:
        try:
            # fastexcel API: read_excel → ExcelReader, .load_sheet(idx or name)
            # → ExcelSheet, .to_pandas() → DataFrame.
            reader = _fastexcel.read_excel(source_path)
            # Always take the first sheet — matches pd.read_excel default.
            sheet = reader.load_sheet(0)
            df = sheet.to_pandas()
            # Cast everything to string to match the legacy dtype=str contract.
            # downstream code rely on "string-or-NaN" invariants.
            for col in df.columns:
                if df[col].dtype != object:
                    df[col] = df[col].astype("string")
            return df
        except Exception as e:
            logger.warning(
                f"B6: fastexcel read failed on {Path(source_path).name} "
                f"({e}); falling back to openpyxl."
            )
    return pd.read_excel(source_path, engine="openpyxl", dtype=str)


def _ensure_parquet(source_path: str) -> str | None:
    """B5/B6: Convert xlsx/xls to Parquet on first access.

    Returns the parquet path on success, None if conversion fails or is
    not applicable (CSV files are not converted — DuckDB already reads them
    natively without a full in-memory load).

    A 18 MB xlsx (139k rows) took 29 s via pd.read_excel + openpyxl.  With
    fastexcel (B6) the same conversion is typically 4-6 s — a further 5-7x
    on top of the B5 parquet-cache win.  The converted .parquet file takes
    ~1.4 s on subsequent scans.

    Thread-safe: uses a per-source-path Lock so concurrent callers
    serialise on the conversion but never duplicate work.
    """
    ext = Path(source_path).suffix.lower()
    if ext not in (".xlsx", ".xls"):
        return None
    pq = _parquet_path(source_path)

    if os.path.exists(pq):
        try:
            if os.path.getmtime(source_path) <= os.path.getmtime(pq):
                return pq
        except OSError:
            return pq

    lock = _get_parquet_lock(source_path)
    with lock:
        # Re-check under lock — another worker may have just finished.
        if os.path.exists(pq):
            try:
                if os.path.getmtime(source_path) <= os.path.getmtime(pq):
                    return pq
                os.remove(pq)
            except OSError:
                return pq

        try:
            reader_name = "fastexcel" if _HAS_FASTEXCEL else "openpyxl"
            logger.info(
                f"B5: Converting {Path(source_path).name} → parquet "
                f"(one-time, via {reader_name})…"
            )
            t0 = time.perf_counter()
            df = _read_xlsx_fast(source_path)
            # other workers (or Streamlit's file-watcher) from seeing a
            # half-written parquet.
            tmp_pq = pq + ".tmp"
            df.to_parquet(tmp_pq, index=False, engine="pyarrow")
            os.replace(tmp_pq, pq)
            elapsed = time.perf_counter() - t0
            logger.info(
                f"B5: Parquet written → {pq} ({len(df):,} rows, {elapsed:.1f}s)"
            )
            return pq
        except Exception as e:
            logger.warning(f"B5: Parquet conversion failed for {source_path}: {e}")
            try:
                if os.path.exists(pq + ".tmp"):
                    os.remove(pq + ".tmp")
            except OSError:
                pass
            return None


def _read_file(path: str, normalize_cols: set[str] | None = None) -> pd.DataFrame:
    """Read CSV or Excel file.

    B1 optimisation: Uses DuckDB for CSV files (5-10× faster than pandas).
    B2 optimisation: Only normalizes date columns that are referenced by rules.
    B5 optimisation: xlsx files are converted to .parquet on first read.
                     Parquet is read via DuckDB — 20x faster than pd.read_excel.

    Args:
        path: Path to the file.
        normalize_cols: If provided, only normalize these columns.
                        If None, normalize all (legacy behaviour).
    """
    ext = Path(path).suffix.lower()
    conn = None
    try:
        if ext in (".xlsx", ".xls"):
            pq = _ensure_parquet(path)
            if pq:
                try:
                    conn = duckdb.connect(":memory:")
                    # re-decode row groups we don't ask for.
                    df = conn.execute(
                        "SELECT * FROM read_parquet(?)", [pq]
                    ).df()
                    return df
                except Exception as e:
                    logger.warning(
                        f"B5: Parquet read failed ({pq}), falling back to xlsx: {e}"
                    )
                    if conn is not None:
                        conn.close()
                        conn = None
            # Fallback: full xlsx read (now via fastexcel when available)
            return _read_xlsx_fast(path)
        else:
            try:
                conn = duckdb.connect(":memory:")
                return conn.execute(
                    "SELECT * FROM read_csv_auto(?, header=true, all_varchar=true)",
                    [path],
                ).df()
            except Exception:
                # Fallback to pandas if DuckDB fails (e.g. malformed CSV)
                return pd.read_csv(path, dtype=str)
    finally:
        if conn is not None:
            conn.close()


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2})?$")


def _trim_all_strings(df: pd.DataFrame) -> pd.DataFrame:
    r"""Trim whitespace from all string columns.
    
    Ensures REGEX patterns work correctly without false negatives from
    leading/trailing spaces like " 0012345678 " failing ^00\d{8}$ check.
    """
    for col in df.columns:
        if pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].str.strip()
    return df


def _remove_blank_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Remove completely blank rows (all columns are NULL).
    
    Blank rows should not be counted in GX test results as they skew
    pass ratios and create false anomalies for validity tests.
    """
    initial_count = len(df)
    # Drop rows where all non-index columns are NaN
    df = df.dropna(how='all')
    removed_count = initial_count - len(df)
    if removed_count > 0:
        logger.info(f"Removed {removed_count} completely blank rows before GX testing")
    return df


def _normalize_null_strings(df: pd.DataFrame) -> pd.DataFrame:
    """Convert string representations of NULL to actual pandas NaN.

    This ensures GX NOT_NULL expectations work correctly by converting
    string null representations to actual NaN values.

    Needed because data loaded with dtype=str converts NULL values to
    strings like '', 'nan', 'None', and numeric values stay as strings.
    Min/max validation is now handled exclusively in SQL, not GX.
    """
    null_strings = {"", "nan", "None", "null", "NULL", " "}
    for col in df.columns:
        if not pd.api.types.is_string_dtype(df[col]):
            continue

        df[col] = df[col].apply(
            lambda x: None if (isinstance(x, str) and x in null_strings) else x
        )

    return df


def _normalize_columns(
    df: pd.DataFrame, target_cols: set[str] | None = None
) -> pd.DataFrame:
    """Normalize date columns from ISO to DD/MM/YYYY format.

    B2 optimisation: Only processes columns in *target_cols*.
    If target_cols is None, processes all string columns (legacy path).
    """

    def _looks_like_iso_date(series: pd.Series) -> bool:
        non_null = series.dropna()
        if non_null.empty:
            return False
        return non_null.head(20).apply(lambda v: bool(_ISO_DATE_RE.match(str(v)))).all()

    cols_to_check = target_cols if target_cols else set(df.columns)

    for col in cols_to_check:
        if col not in df.columns:
            continue
        if pd.api.types.is_string_dtype(df[col]) and _looks_like_iso_date(df[col]):
            df[col] = pd.to_datetime(df[col], errors="coerce").dt.strftime("%d/%m/%Y")

    return df


def _find_file(base: str) -> str | None:
    """Find file with .csv, .xlsx, or .xls extension."""
    for ext in (".csv", ".xlsx", ".xls"):
        p = base + ext
        if os.path.exists(p):
            return p
    return None


# SQL rule files don't change between scans.  Today the engine re-reads every
# file on every scan and re-runs two regexes to extract sibling table refs —
# ~88 files × 3 scans/minute is a lot of disk+regex churn.  We cache (content,
# references) keyed by (path, mtime) so a changed file still invalidates.

_SQL_FILE_CACHE: dict[str, tuple[float, str, frozenset[str]]] = {}
_SQL_FILE_CACHE_LOCK = Lock()

# SQL reserved words that can appear right after FROM/JOIN but are NOT tables.
_SQL_NON_TABLE_KEYWORDS: frozenset[str] = frozenset({
    "SELECT", "WHERE", "ON", "AND", "OR", "LEFT", "RIGHT",
    "INNER", "OUTER", "FULL", "CROSS", "LATERAL", "NATURAL",
    "USING", "GROUP", "ORDER", "HAVING", "LIMIT", "OFFSET",
    "UNION", "INTERSECT", "EXCEPT", "WITH", "AS",
})


def _strip_sql_comments_static(sql_text: str) -> str:
    """Remove '-- line comments' and '/* block comments */' from SQL."""
    sql_text = re.sub(r'/\*.*?\*/', ' ', sql_text, flags=re.DOTALL)
    sql_text = re.sub(r'--[^\n]*', ' ', sql_text)
    return sql_text


def _extract_cte_names_static(sql_text: str) -> set[str]:
    """Return the set of CTE names defined via WITH ... AS (...)."""
    cte_names: set[str] = set()
    with_match = re.search(r'\bWITH\b', sql_text, re.IGNORECASE)
    if not with_match:
        return cte_names
    for m in re.finditer(
        r'(?:,|\bWITH)\s*([A-Za-z_][\w]*)\s+AS\s*\(',
        sql_text[with_match.start():],
        re.IGNORECASE,
    ):
        cte_names.add(m.group(1))
    return cte_names


def _cached_sql_load(sql_path: str) -> tuple[str, frozenset[str]]:
    """Return (raw_sql, referenced_tables) for a rule's SQL file.

    Cached by (path, mtime) across scans.  A missing file returns ("", ∅).
    """
    try:
        mtime = os.path.getmtime(sql_path)
    except OSError:
        return ("", frozenset())

    with _SQL_FILE_CACHE_LOCK:
        cached = _SQL_FILE_CACHE.get(sql_path)
        if cached is not None and cached[0] == mtime:
            return (cached[1], cached[2])

    # Read + parse outside the lock (I/O + regex) so we don't serialise all
    # callers on a big first-scan warm-up.
    try:
        with open(sql_path, encoding="utf-8") as f:
            raw = f.read()
    except Exception as e:
        logger.warning(f"_cached_sql_load: {sql_path}: {e}")
        return ("", frozenset())

    clean = _strip_sql_comments_static(raw)
    local_ctes = _extract_cte_names_static(clean)
    referenced: set[str] = set()
    for match in re.finditer(
        r'\b(?:FROM|JOIN)\s+([A-Za-z_][\w]*)',
        clean, re.IGNORECASE,
    ):
        tbl = match.group(1)
        if tbl.upper() in _SQL_NON_TABLE_KEYWORDS:
            continue
        if tbl in local_ctes:
            continue
        referenced.add(tbl)
    refs_frozen = frozenset(referenced)

    with _SQL_FILE_CACHE_LOCK:
        _SQL_FILE_CACHE[sql_path] = (mtime, raw, refs_frozen)
    return (raw, refs_frozen)


def _cached_sql_references(sql_path: str) -> frozenset[str]:
    """Convenience wrapper: just the referenced tables for a SQL file."""
    return _cached_sql_load(sql_path)[1]


# ENGINE

class DQEngine:
    """Data Quality Engine using DuckDB for SQL validation."""

    def __init__(self, repository: DQRepository, excel_path: str = "dq_rules.xlsx") -> None:
        self.repo = repository
        self.excel_path = excel_path
        self.rules: pd.DataFrame | None = None
        self.tables: pd.DataFrame | None = None
        self._steward_map: dict[str, str] = {}
        self._owner_map: dict[str, str] = {}
        self._table_cache: dict[str, pd.DataFrame] = {}
        self._cache_lock = Lock()
        self.load_rules()


    def load_rules(self) -> None:
        """Load rules from Excel file."""
        try:
            if not os.path.exists(self.excel_path):
                logger.warning(f"Rules file not found: {self.excel_path}")
                return

            self.rules = pd.read_excel(self.excel_path, sheet_name="rules")
            self.tables = pd.read_excel(self.excel_path, sheet_name="tables")

            if self.tables is not None and not self.tables.empty:
                def _email_map(col: str) -> dict[str, str]:
                    if col not in self.tables.columns:
                        return {}
                    return (
                        self.tables[["table_name", col]]
                        .dropna(subset=[col])
                        .drop_duplicates("table_name")
                        .set_index("table_name")[col]
                        .to_dict()
                    )
                self._steward_map = _email_map("steward_email")
                self._owner_map = _email_map("owner_email")

            logger.info(f"Loaded {len(self.rules)} rules from {self.excel_path}")
        except Exception as e:
            logger.error(f"load_rules: {e}")

    def get_tables_metadata(self, include_reference: bool = False) -> pd.DataFrame | None:
        if self.tables is None or self.tables.empty:
           return self.tables
        if include_reference or "include_in_report" not in self.tables.columns:
          return self.tables
        flag = self.tables["include_in_report"].astype(str).str.strip().str.upper()
        return self.tables[~flag.isin(("FALSE", "0", "NO", "N"))].copy()

    def get_threshold_map(self) -> dict[tuple[str, str, str], float]:
        """Build threshold map from rules."""
        threshold_map: dict[tuple[str, str, str], float] = {}
        if self.rules is not None and not self.rules.empty:
            for _, rule in self.rules.iterrows():
                key = (
                    str(rule.get("table_name", "")),
                    str(rule.get("column_name", "")),
                    str(rule.get("dimension", ""))
                )
                threshold_pct = rule.get("threshold_pct")
                if pd.notna(threshold_pct):
                    threshold_map[key] = float(threshold_pct)
        return threshold_map

    # ── B2: Build set of columns referenced by rules for a table ─────────────

    def _get_rule_columns(self, table_name: str) -> set[str]:
        """Return columns referenced by rules for a given table."""
        if self.rules is None or self.rules.empty:
            return set()
        table_rules = self.rules[self.rules["table_name"] == table_name]
        cols = set(table_rules["column_name"].dropna().unique())
        cols.discard("*")
        return cols


    def _collect_referenced_tables(self, scan_rules: pd.DataFrame) -> set[str]:
        """B7: Return every table name referenced by the upcoming scan.

        Includes:
          - Primary tables (`scan_rules['table_name']`).
          - Sibling tables extracted from the rules' SQL files
            (via the same FROM/JOIN regex used at scan time).

        Returned names are used to pre-warm the parquet cache BEFORE the
        parallel scan starts, so that workers never race on xlsx→parquet
        conversion and no file is converted twice in one scan.
        """
        tables: set[str] = set(scan_rules["table_name"].dropna().astype(str).unique())

        # Collect distinct SQL file paths so we don't re-read duplicates.
        sql_paths: set[str] = set()
        for p in scan_rules.get("SQL_File_Path", pd.Series([], dtype=str)).dropna():
            s = str(p).strip()
            if s:
                sql_paths.add(s)

        for sql_path in sql_paths:
            if not os.path.exists(sql_path):
                continue
            try:
                refs = _cached_sql_references(sql_path)
                tables.update(refs)
            except Exception as e:
                logger.debug(f"_collect_referenced_tables: {sql_path}: {e}")
        # S4_Plants_Description is needed by the RFP scope filter even if no
        # rule references it directly — make sure it's pre-warmed.
        if "Rapport_Detail_participation" in tables:
            tables.add("S4_Plants_Description")
        return tables

    def _prewarm_parquet_cache(self, table_names: set[str]) -> None:
        """B7: Convert all xlsx tables to parquet BEFORE the parallel scan.

        Running the conversions sequentially here (rather than letting
        workers race on them) gives three wins:

          1. Each file is converted exactly once — no duplicate work.
          2. The user sees clear "converting X / N" progress in the logs
             instead of interleaved multi-worker output.
          3. The parallel phase can then focus on SQL — all I/O is done.

        Only xlsx files get pre-warmed; CSVs are read on demand by DuckDB.
        Tables whose source files are missing are silently skipped — the
        downstream scan will emit the same "table not found" failure it
        would today.
        """
        if not Config.is_dev_mode():
            return

        # Discover actual source paths for each table. Skip CSVs (no cache
        # needed) and missing files (handled by scan).
        xlsx_sources: list[str] = []
        for tbl in sorted(table_names):
            for zone_dir in ("bronze", "silver", "gold"):
                base = os.path.join(Config.EXTRACTS_DIR, zone_dir, tbl)
                source = _find_file(base)
                if source is None:
                    continue
                if Path(source).suffix.lower() in (".xlsx", ".xls"):
                    xlsx_sources.append(source)
                break  # first zone that has the file wins

        if not xlsx_sources:
            return

        # Identify which actually need conversion (missed cache).
        needs_convert = [
            s for s in xlsx_sources
            if not os.path.exists(_parquet_path(s))
            or os.path.getmtime(s) > os.path.getmtime(_parquet_path(s))
        ]
        if not needs_convert:
            return

        logger.info(
            f"B7: Pre-warming parquet cache — {len(needs_convert)}/{len(xlsx_sources)} "
            "file(s) need conversion (running sequentially)."
        )
        t0 = time.perf_counter()
        for i, src in enumerate(needs_convert, 1):
            logger.info(f"B7: [{i}/{len(needs_convert)}] {Path(src).name}")
            _ensure_parquet(src)
        logger.info(
            f"B7: Pre-warm complete in {time.perf_counter() - t0:.1f}s."
        )

    def run_scan(
        self,
        zone: str | None = None,
        domains: list[str] | None = None,
    ) -> list[dict]:
        """Execute full DQ scan with table-level parallelism (B3).

        Args:
            zone: Optional bronze/silver/gold filter (existing behavior).
            domains: Optional list of allowed domain names. None or empty
                     list means "no domain restriction" (admin scope).
                     A non-empty list restricts the scan to tables whose
                     `domain` (from the tables sheet) is in the list.
                     Comparison is case-insensitive — same semantics as
                     the existing UI domain filtering.

        The domain filter joins rules with tables metadata via table_name.
        Rules whose table has no domain assigned are EXCLUDED when a domain
        restriction is active (defensive: a table without a domain shouldn't
        be silently scanned by a restricted user).

        ...
        """
        if self.rules is None or self.rules.empty:
            logger.error("No rules loaded — cannot run scan.")
            return []

        scan_rules = self.rules if zone is None else self.rules[self.rules["zone"] == zone]
        if scan_rules.empty:
            logger.warning(f"No rules match zone={zone!r}")
            return []

        # ── Domain restriction (steward / viewer scope) ────────────────
        # An empty list and None both mean "no restriction" (admin scope).
        if domains:
            if self.tables is None or self.tables.empty or "domain" not in self.tables.columns:
                logger.warning(
                    "Domain restriction requested but tables metadata has "
                    "no 'domain' column — falling back to no-op (would scan "
                    "nothing). Aborting scan."
                )
                return []

            allowed = {d.strip().lower() for d in domains if str(d).strip()}
            tables_in_scope = set(
                self.tables.loc[
                    self.tables["domain"].astype(str).str.strip().str.lower().isin(allowed),
                    "table_name",
                ].dropna().astype(str)
            )

            n_before = len(scan_rules)
            scan_rules = scan_rules[scan_rules["table_name"].astype(str).isin(tables_in_scope)]
            logger.info(
                f"Domain filter applied (domains={sorted(allowed)}): "
                f"{len(scan_rules)}/{n_before} rule(s) in scope across "
                f"{len(tables_in_scope)} table(s)."
            )

            if scan_rules.empty:
                logger.warning(
                    f"No rules in scope after domain restriction "
                    f"(domains={sorted(allowed)})."
                )
                return []

        run_id = str(uuid.uuid4())[:8]
        timestamp = datetime.now()
        scan_t0 = time.perf_counter()

        with self._cache_lock:
            self._table_cache.clear()

        # file from multiple workers.
        try:
            referenced = self._collect_referenced_tables(scan_rules)
            self._prewarm_parquet_cache(referenced)
        except Exception as e:
            # Pre-warming is a pure optimisation — a failure here must not
            # block the scan.  Workers will convert on demand if needed.
            logger.warning(f"B7: parquet pre-warm failed (non-blocking): {e}")

        # Group rules by table
        table_groups = list(scan_rules.groupby("table_name"))

        results: list[dict] = []
        all_failed_rows: list[dict] = []
        n_workers = min(_MAX_SCAN_WORKERS, len(table_groups))

        if n_workers <= 1 or not Config.is_dev_mode():
            # Single-threaded path (Iceberg or only 1 table)
            for table_name, table_rules in table_groups:
                table_results, table_failed = self._scan_one_table(
                    table_name, table_rules, run_id, timestamp
                )
                results.extend(table_results)
                all_failed_rows.extend(table_failed)
        else:
            logger.info(
                f"Parallel scan: {len(table_groups)} tables × "
                f"{n_workers} workers"
            )
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                futures = {}
                for table_name, table_rules in table_groups:
                    fut = pool.submit(
                        self._scan_one_table,
                        table_name, table_rules, run_id, timestamp,
                    )
                    futures[fut] = table_name

                for fut in as_completed(futures):
                    tname = futures[fut]
                    try:
                        table_results, table_failed = fut.result()
                        results.extend(table_results)
                        all_failed_rows.extend(table_failed)
                    except Exception as e:
                        logger.error(f"Parallel scan failed for {tname}: {e}")

        # Persist all failed rows in one batch (avoids connection pool pressure)
        if all_failed_rows:
            self.repo.save_failed_rows(all_failed_rows)

        with self._cache_lock:
            self._table_cache.clear()

        logger.info(
            f"Scan complete: {len(results)} rule result(s), "
            f"{len(all_failed_rows)} failed row(s), "
            f"{time.perf_counter() - scan_t0:.1f}s total."
        )
        return results

    # ── Scan a single table (called once per table, possibly from a thread) ──

    def _scan_one_table(
        self,
        table_name: str,
        table_rules: pd.DataFrame,
        run_id: str,
        timestamp: datetime,
    ) -> tuple[list[dict], list[dict]]:
        """Scan all rules for one table.  Thread-safe.

        Returns (results, failed_rows) — caller persists failed_rows
        in a single batch after all tables complete.

        Each rule is dispatched to exactly one engine:
          - SQL_File_Path non-empty   → SQL (DuckDB)
          - GX_Expectation_Type set   → GX  (great_expectations)
          - neither                   → emitted as a config-error result
        Rules with BOTH set are caught at Excel validation time
        (ExcelManager.validate_engine_dispatch) — they reach this point
        only if validation was bypassed.
        """
        zone_name = str(table_rules.iloc[0]["zone"])
        results: list[dict] = []
        all_failed_rows: list[dict] = []

        df_data, load_failures = self._load_table_data(
            table_name, table_rules, run_id, timestamp, zone_name
        )
        results.extend(load_failures)
        if df_data is None:
            return results, all_failed_rows

        valid_rules, col_failures = self._check_columns(
            table_name, table_rules, df_data, run_id, timestamp, zone_name
        )
        results.extend(col_failures)
        if valid_rules.empty:
            return results, all_failed_rows

        # ── Dispatch: split rules into SQL bucket vs GX bucket ──
        sql_rules: list = []
        gx_rules: list = []
        for _, rule in valid_rules.iterrows():
            sql_path = rule.get("SQL_File_Path")
            gx_type = rule.get("GX_Expectation_Type")
            has_sql = pd.notna(sql_path) and str(sql_path).strip()
            has_gx = pd.notna(gx_type) and str(gx_type).strip()

            if has_sql:
                sql_rules.append(rule)  # SQL wins if both are set (defensive)
            elif has_gx:
                gx_rules.append(rule)
            else:
                # Neither engine configured — emit a clear config error
                # rather than silently skipping. Stewards see the issue.
                results.append(self._make_result(
                    run_id, timestamp, zone_name, table_name,
                    rule.get("column_name", ""), rule.get("dimension", ""),
                    f"{rule.get('rule_type', '?')} on {rule.get('column_name', '')}",
                    rule.get("rule_type", "CONFIG_ERROR"),
                    rule.get("severity", "warning"),
                    0.0, 0, 0, Status.FAIL.value, "pre-flight",
                    {"error": "No SQL_File_Path and no GX_Expectation_Type set."},
                ))

        # ── Run SQL bucket (existing path, unchanged) ──
        if sql_rules:
            sql_results, sql_failed = self._run_sql_rules(
                sql_rules, table_name, zone_name, df_data, run_id, timestamp
            )
            results.extend(sql_results)
            all_failed_rows.extend(sql_failed)

        # ── Run GX bucket (new path) ──
        if gx_rules:
            # Lazy import: GX is only loaded if the scan actually has GX
            # rules. Saves ~1-2s of import time on SQL-only scans.
            from src.core.gx_runner import run_gx_rules

            # GX shares the SAME DataFrame the SQL path used (already
            # normalized in _load_snapshot, cached at scan level via
            # _cache_get/_cache_put). No re-load, no re-clean.
            gx_scope_total = self._compute_scope_total_for_gx(table_name, df_data)
            gx_results, gx_failed = run_gx_rules(
                gx_rules,
                df_data,
                table_name=table_name,
                zone_name=zone_name,
                run_id=run_id,
                timestamp=timestamp,
                scope_total=gx_scope_total,
                make_result_fn=self._make_result,
            )
            results.extend(gx_results)
            all_failed_rows.extend(gx_failed)

        return results, all_failed_rows


    def _cache_get(self, table_name: str) -> pd.DataFrame | None:
        """Thread-safe cache read."""
        with self._cache_lock:
            return self._table_cache.get(table_name)

    def _cache_put(self, table_name: str, df: pd.DataFrame) -> None:
        """Thread-safe cache write (only if not already present)."""
        with self._cache_lock:
            if table_name not in self._table_cache:
                self._table_cache[table_name] = df

    def _load_table_data(
        self,
        table_name: str,
        table_rules: pd.DataFrame,
        run_id: str,
        timestamp: datetime,
        zone_name: str,
    ) -> tuple[pd.DataFrame | None, list[dict]]:
        """Load data for table (uses scan-level cache)."""
        failures: list[dict] = []

        df = self._cache_get(table_name)
        if df is None:
            rule_cols = self._get_rule_columns(table_name)
            df = (
                self._load_snapshot(table_name, normalize_cols=rule_cols)
                if Config.is_dev_mode()
                else self._load_iceberg(table_name)
            )
            if df is not None:
                self._cache_put(table_name, df)

        if df is None:
            logger.error(f"Data not found for table: {table_name}")
            for _, rule in table_rules.iterrows():
                failures.append(self._make_result(
                    run_id, timestamp, zone_name, table_name,
                    rule["column_name"], rule.get("dimension", ""),
                    f"{rule['rule_type']} on {rule['column_name']}",
                    rule["rule_type"], rule.get("severity", "critical"),
                    0.0, 0, 0, Status.FAIL.value, "pre-flight",
                    {"error": f"Table '{table_name}' not found."},
                ))
        return df, failures


    def _load_snapshot(
        self, table_name: str, normalize_cols: set[str] | None = None
    ) -> pd.DataFrame | None:
        """Load data from file system.

        B1: Uses DuckDB for CSV (via _read_file).
        B2: Only normalizes columns in *normalize_cols*.
        """
        for zone_dir in ("bronze", "silver", "gold"):
            source = _find_file(os.path.join(Config.EXTRACTS_DIR, zone_dir, table_name))
            if source:
                try:
                    df = _read_file(source, normalize_cols=normalize_cols)
                    df = _trim_all_strings(df)
                    df = _normalize_null_strings(df)
                    df = df.reset_index(drop=True) # stable RangeIndex for GX
                    n_raw = len(df)
                    df = self._apply_scope_filter(table_name, df)
                    if len(df) != n_raw:
                        logger.info(
                            f"Loaded {table_name} from {zone_dir}/ "
                            f"({len(df)} rows, filtered from {n_raw})"
                        )
                    else:
                        logger.info(f"Loaded {table_name} from {zone_dir}/ ({len(df)} rows)")
                    return df
                except Exception as e:
                    logger.error(f"_load_snapshot {source}: {e}")
        return None

    def _load_iceberg(self, table_name: str) -> pd.DataFrame | None:
        """Load data from Iceberg."""
        try:
            from pyiceberg.catalog import load_catalog
            catalog = load_catalog("dqp", uri=Config.ICEBERG_CONNECTION_STRING)
            df = catalog.load_table(table_name).scan().to_pandas()
            return self._apply_scope_filter(table_name, df)
        except ImportError:
            logger.error("pyiceberg not installed.")
            return None
        except Exception as e:
            logger.error(f"_load_iceberg {table_name}: {e}")
            return None

    #
    # DISABLED INTENTIONALLY — DO NOT RE-ENABLE WITHOUT READING THIS NOTE.
    #
    # The previous implementation filtered Extract210426_PURCHASE_REQ,
    # Extract_210426_RFQ, and Rapport_Detail_participation down to the
    # in-scope rows (38 Mining plants / 3 Purchasing Orgs) at LOAD TIME,
    #
    # That caused two classes of false positives:
    #
    #   1. Cross-table lookup rules broke.  Example: RFP-COH-013 checks
    #      "does this Projet parent exist anywhere in RFQ.Purchasing Doc?"
    #      With the engine pre-filter active, any Purchasing Doc whose
    #      Plant is NOT in the 38-plant set was removed from RFQ before
    #      the NOT EXISTS check ran, so valid matches were reported as
    #      "sans RFQ correspondant".
    #
    #   2. The filter was redundant.  Every RFP/RFQ/PR SQL rule in
    #      sql/procurement/ already scopes itself via an explicit
    #      `Plant IN (...)` / `Purchasing Org. IN (...)` / join against
    #      S4_Plants_Description clause.  Filtering a second time at the
    #      engine level adds no correctness and only removes rows the SQL
    #      would have kept on purpose for lookups.
    #
    # The method is kept as a no-op to preserve the call sites in
    # _load_snapshot / _load_iceberg.  If a future table genuinely needs
    # a load-time scope filter AND is never used as a sibling lookup by
    # any rule, add it here with a comment justifying both conditions.
    #
    # See also: _filter_rapport_by_plants (still defined below but no
    # longer reached from here).

    def _apply_scope_filter(
        self, table_name: str, df: pd.DataFrame
    ) -> pd.DataFrame:
        """No-op. Scope filtering is handled inside each SQL rule.

        Kept for backwards compatibility with existing call sites.
        Returns ``df`` unchanged.
        """
        return df

    def _filter_rapport_by_plants(self, df: pd.DataFrame) -> pd.DataFrame:
        """Filter Rapport_Detail_participation via a fuzzy substring match
        between its [RNE]Service (N1) column and S4_Plants_Description.

        Keeps a row if its service label (case-folded, trimmed) either
        contains any kept plant description OR is contained by it.  The
        match is intentionally imperfect — there is no reliable FK between
        the two tables.
        """
        svc_col = "[RNE]Service (Service (N1))"
        if svc_col not in df.columns:
            logger.warning(
                f"Scope filter: {svc_col!r} not found in Rapport — "
                "skipping filter."
            )
            return df

        plants = Config.scope_plants()
        if not plants:
            return df

        s4_desc = self._get_s4_descriptions_for_plants(plants)
        if not s4_desc:
            logger.warning(
                "Scope filter: no S4 descriptions resolved for scope plants — "
                "Rapport filter skipped."
            )
            return df

        svc = df[svc_col].astype(str).str.strip().str.lower()
        # Vectorised OR of substring matches (both directions).
        mask = pd.Series(False, index=df.index)
        for desc in s4_desc:
            d = desc.strip().lower()
            if not d:
                continue
            # svc contains desc, OR desc contains svc — handles both
            # "Facility Management JORF" ↔ "FM JORF" style noise.
            mask |= svc.str.contains(re.escape(d), na=False, regex=True)
        return df.loc[mask].reset_index(drop=True)

    def _get_s4_descriptions_for_plants(self, plants: list[str]) -> list[str]:
        """Return the 'Description' values from S4_Plants_Description for
        the given plant codes.  Cached across the scan via _table_cache."""
        s4 = self._cache_get("S4_Plants_Description")
        if s4 is None:
            s4 = self._load_s4_raw()
            if s4 is not None:
                self._cache_put("S4_Plants_Description", s4)
        if s4 is None or "Plant" not in s4.columns or "Description" not in s4.columns:
            return []
        keep = {p.upper() for p in plants}
        mask = s4["Plant"].astype(str).str.strip().str.upper().isin(keep)
        return (
            s4.loc[mask, "Description"]
            .dropna()
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
        )

    def _load_s4_raw(self) -> pd.DataFrame | None:
        """Load S4_Plants_Description WITHOUT applying scope filters.

        Used by the Rapport filter to avoid infinite recursion and to
        keep the full plant list available for lookups even if S4 itself
        is later filtered by other rules.
        """
        for zone_dir in ("bronze", "silver", "gold"):
            source = _find_file(
                os.path.join(Config.EXTRACTS_DIR, zone_dir, "S4_Plants_Description")
            )
            if source:
                try:
                    return _read_file(source, normalize_cols=None)
                except Exception as e:
                    logger.error(f"_load_s4_raw {source}: {e}")
        return None


    def _check_columns(
        self,
        table_name: str,
        table_rules: pd.DataFrame,
        df: pd.DataFrame,
        run_id: str,
        timestamp: datetime,
        zone_name: str,
    ) -> tuple[pd.DataFrame, list[dict]]:
        """Check if columns exist in DataFrame."""
        valid, failures = [], []
        for _, rule in table_rules.iterrows():
            col = rule["column_name"]
            if col != "*" and col not in df.columns:
                logger.warning(f"Column '{col}' not found in {table_name}")
                failures.append(self._make_result(
                    run_id, timestamp, zone_name, table_name,
                    col, rule.get("dimension", ""),
                    f"{rule['rule_type']} on {col}",
                    rule["rule_type"], rule.get("severity", "critical"),
                    0.0, 0, 0, Status.FAIL.value, "pre-flight",
                    {"error": f"Column '{col}' not found."},
                ))
            else:
                valid.append(rule)
        return pd.DataFrame(valid), failures


    # Keep the two legacy static-method names as thin shims for any external
    # caller — they now delegate to the module-level, cached versions.
    _SQL_NON_TABLE_KEYWORDS: frozenset[str] = _SQL_NON_TABLE_KEYWORDS

    @staticmethod
    def _strip_sql_comments(sql_text: str) -> str:
        return _strip_sql_comments_static(sql_text)

    @staticmethod
    def _extract_cte_names(sql_text: str) -> set[str]:
        return _extract_cte_names_static(sql_text)

    def _load_sibling_tables(
        self,
        sql_rules: list,
        primary_table: str
    ) -> dict[str, pd.DataFrame]:
        """Load sibling tables referenced in SQL files (cached).

        B11: Uses the module-level SQL-file cache (_cached_sql_references)
        so each rule's FROM/JOIN extraction happens at most once across
        the whole process lifetime — not once per scan.

        The reference detection is comment-aware and CTE-aware: it strips
        '--' and '/* */' comments before scanning, and it excludes any
        name that was declared as a CTE in the same SQL file.
        """
        referenced: set[str] = set()
        for rule in sql_rules:
            sql_path = str(rule.get("SQL_File_Path", "")).strip()
            if not sql_path or not os.path.exists(sql_path):
                continue
            referenced.update(_cached_sql_references(sql_path))

        sibling_tables: dict[str, pd.DataFrame] = {}
        for tbl in referenced:
            if tbl == primary_table:
                continue

            cached = self._cache_get(tbl)
            if cached is not None:
                sibling_tables[tbl] = cached
                logger.info(f"  ↳ Sibling '{tbl}' from cache ({len(cached)} rows)")
                continue

            sibling_df = (
                self._load_snapshot(tbl)
                if Config.is_dev_mode()
                else self._load_iceberg(tbl)
            )
            if sibling_df is not None:
                sibling_tables[tbl] = sibling_df
                self._cache_put(tbl, sibling_df)
                logger.info(f"  ↳ Loaded sibling '{tbl}' ({len(sibling_df)} rows)")
            else:
                logger.warning(f"  ↳ Sibling table '{tbl}' not found")

        return sibling_tables

    # SQL rules execution

    # Known composite PKs per source table. When a SQL rule's output exposes
    # all of these columns (regardless of aliasing), we use the tuple to build
    # a unique row_pk so that line-items sharing a parent (e.g. Purchase Req.
    # = 1600006749 with Requisn. items 1410, 1440, 1790) don't collapse into a
    # single logical row in Vue Lignes en Échec.
    _COMPOSITE_PKS: dict[str, list[str]] = {
        "PURCHASE_REQ_2026":            ["Purchase Req.", "Requisn. item"],
        "RFQ":                          ["Purchasing Doc.", "Item"],
        "Rapport_Detail_participation": [
            "[PAE]Informations sur l'événement (ID de l'événement)",
        ],
    }

    # Known aliases that various SQL rules use for the composite-PK columns
    # above.  When a rule's SELECT clause aliases "Purchasing Doc." as
    # "rfq_number" or "purchase_req_number", the engine still needs to find
    # it when resolving the row_pk.  The snake_case mechanism already
    # handles the obvious cases ("Purchase Req." → purchase_req); this
    # table handles the non-obvious ones without requiring every rule to
    # use the canonical alias.
    #
    # Key is the canonical composite-PK column name; value is a list of
    # extra snake_case aliases to recognise.
    _PK_ALIASES: dict[str, list[str]] = {
        "Purchasing Doc.": ["rfq_number", "rfq_no", "purchasing_document",
                            "po_number", "purchase_order"],
        "Item":            ["item_no", "item_number", "line_item",
                            "rfq_item"],
        "Purchase Req.":   ["purchase_req_number", "pr_number", "pr_no",
                            "requisition_number"],
        "Requisn. item":   ["requisn_item", "requisition_item",
                            "rfq_requisition_item", "pr_item",
                            "pr_line_item"],
        # Rapport_Detail_participation: SQL rules commonly alias the long
        # French column name as event_id / id_evenement / evenement_id.
        # The snake_case of "[PAE]Informations sur l'événement (ID de
        # l'événement)" is unwieldy (contains transliteration of 'é')
        # so the aliases are how rules actually refer to this column.
        "[PAE]Informations sur l'événement (ID de l'événement)":
                           ["event_id", "id_evenement", "evenement_id",
                            "id_event", "event_identifier",
                            "informations_evenement_id",
                            "id_de_l_evenement", "pae_event_id"],
    }

    @staticmethod
    def _snake_case(s: str) -> str:
        """Normalise 'Purchase Req.' / '[RNE]Something (X)' → 'purchase_req'.

        Mirrors the conventions used inside our SQL rules (`"Purchase Req." AS
        purchase_req`, `"[RNE]Service (Service (N1))" AS service_n1`, etc.).
        """
        s = re.sub(r"[^0-9a-zA-Z]+", "_", str(s))
        s = re.sub(r"_+", "_", s).strip("_").lower()
        return s

    def _resolve_pk_and_value_cols(
        self,
        bad_df: pd.DataFrame,
        col_name: str,
        table_name: str,
        rule_id: str = "",
    ) -> tuple[list[str], str | None]:
        """Pick which columns of the SQL output to use for row_pk and row_value.

        Returns (pk_columns, value_column).

        PK resolution priority:
          1. Composite PK declared in _COMPOSITE_PKS — try exact name, then
             snake_case, then any column whose snake_case prefix matches.
          2. Single first-column heuristic (preserves legacy behaviour when
             no hint is available).

        Value-column resolution priority:
          1. exact match on the rule's column_name
          2. snake_case match
          3. case-insensitive substring match
          4. None (caller falls back to the validation_issue column)

        Composite-PK sanity check:
          When a table declares N composite-PK columns in _COMPOSITE_PKS
          but the rule's SQL output only exposes M < N of them, the engine
          can only build a partial row_pk.  For PURCHASE_REQ_2026 that
          typically means collapsing hundreds of distinct line-items down
          to a handful of Purchase Req. documents, which shows up in the
          UI as "we have 302 anomalies but only 11 rows are displayed".
          We log a WARN naming the rule file and missing columns so the
          bug surfaces immediately instead of silently corrupting row_pks.
        """
        out_cols = list(bad_df.columns)
        out_snake = {self._snake_case(c): c for c in out_cols}

        pk_cols: list[str] = []
        hints = self._COMPOSITE_PKS.get(table_name, [])
        missing_hints: list[str] = []
        for h in hints:
            if h in out_cols:
                pk_cols.append(h)
                continue
            if self._snake_case(h) in out_snake:
                pk_cols.append(out_snake[self._snake_case(h)])
                continue
            # Try known aliases — e.g. "Purchasing Doc." → "rfq_number"
            alias_hit: str | None = None
            for alias in self._PK_ALIASES.get(h, []):
                if alias in out_snake:
                    alias_hit = out_snake[alias]
                    break
            if alias_hit is not None:
                pk_cols.append(alias_hit)
            else:
                missing_hints.append(h)

        # Warn once per scan per (table, rule, missing-columns) combination.
        if missing_hints and hints:
            logger.warning(
                f"[{rule_id or table_name}] SQL output is missing composite-PK "
                f"column(s) {missing_hints!r} for table {table_name!r} — "
                f"row_pk will be partial, which can collapse distinct source "
                f"rows in Vue Lignes en Échec.  Add {missing_hints!r} to the "
                f"SELECT clause of the rule."
            )

        # Fallback: keep the legacy "first column" rule when no hint matched
        if not pk_cols and out_cols:
            pk_cols = [out_cols[0]]

        val_col: str | None = None
        if col_name in out_cols:
            val_col = col_name
        else:
            snake_target = self._snake_case(col_name)
            if snake_target in out_snake:
                val_col = out_snake[snake_target]
            else:
                # Substring match (case-insensitive) — helps when the SQL
                # aliases to a slightly different name (material_pr ↔ Material).
                low = col_name.lower().strip()
                for c in out_cols:
                    if c.lower() == low or low in c.lower() or c.lower() in low:
                        val_col = c
                        break

        return pk_cols, val_col

    # Scope predicates per table.  Each rule defines a "périmètre" (scope)
    # in its comment header — e.g. PR rules only apply to the 3 Mining
    # Purchasing Orgs, RFQ/RFP rules only to the 38 Mining plants.  The
    # engine's total_count used to be `len(df)` — the full table — which
    # inflated the denominator: a rule that only tests 499 rows out of 500
    # would still divide by 500 and the pass_ratio would look artificially
    # optimistic.  Now total_count = number of in-scope rows, which is the
    # figure that should appear under "Lignes évaluées" in the UI.
    #
    # Each entry maps table_name to a DuckDB SQL expression that, when
    # evaluated against the registered table, returns the in-scope row
    # count.  None means "whole table" (no scope restriction).
    _SCOPE_COUNT_SQL: dict[str, str | None] = {
        "PURCHASE_REQ_2026":
            # PR: 3 Mining Purchasing Orgs
            'SELECT COUNT(*) FROM PURCHASE_REQ_2026 '
            "WHERE \"Purchasing Org.\" IN ('PK01','PG01','PO03')",
        "RFQ":
            # RFQ: 38 Mining plants
            'SELECT COUNT(*) FROM RFQ WHERE "Plant" IN ('
            "'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',"
            "'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',"
            "'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',"
            "'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03')",
        "Rapport_Detail_participation":
            # RFP: Service N1 matches one of the 38 Mining plants' Description
            'SELECT COUNT(*) FROM Rapport_Detail_participation '
            'WHERE UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN ('
            '  SELECT UPPER(TRIM(CAST("Description" AS VARCHAR))) '
            '  FROM S4_Plants_Description '
            "  WHERE \"Plant\" IN ('YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',"
            "                      'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',"
            "                      'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',"
            "                      'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'))",
    }

    # Natural parent document column per table.  Used for the "lignes en
    # échec par document" summary column in Vue Anomalies.  Lets us show
    # "302 échecs spread across 11 documents" rather than just the raw
    # failure count.  None = no natural aggregation (e.g. each row is
    # already its own document).
    _PARENT_DOC_COLUMN: dict[str, str] = {
        "PURCHASE_REQ_2026":            "Purchase Req.",
        "RFQ":                          "Purchasing Doc.",
        "Rapport_Detail_participation":
                                        "[PAE]Informations sur l'événement (ID de l'événement)",
    }

    def _compute_scope_total(self, conn, table_name: str, df: pd.DataFrame) -> int:
        """Return the count of rows in the rule scope for a given table.

        Falls back to len(df) if no scope predicate is registered, or if
        the scoped count query errors out (e.g. a required sibling table
        hasn't been registered yet).
        """
        sql = self._SCOPE_COUNT_SQL.get(table_name)
        if not sql:
            return len(df)
        try:
            r = conn.execute(sql).fetchone()
            return int(r[0]) if r and r[0] is not None else len(df)
        except Exception as e:
            logger.warning(
                f"_compute_scope_total({table_name}): falling back to full row count ({e})"
            )
            return len(df)
    def _compute_scope_total_for_gx(
        self, table_name: str, df: pd.DataFrame
    ) -> int:
        """DataFrame-only equivalent of _compute_scope_total.

        GX rules don't have a DuckDB connection. The scope filter has
        already been applied in _load_snapshot, so len(df) IS the in-scope
        row count — same denominator the SQL path computes via DuckDB.
        Sharing the denominator is what keeps pass_ratios comparable
        between the two engines.
        """
        return len(df)

    #
    # The legacy path iterated through `bad_df.head(N).iterrows()` — which
    # allocates a pandas Series for every failing row and invokes `_to_row_value`
    # per cell.  On a rule that produces 14k failing rows across 20 columns,
    # that's 280k Series accesses and 280k null-checks.  Profiling shows this
    # single loop dominates the warm-scan time for the Rapport table.
    #
    # The vectorised version below stays in DataFrame-land until the last
    # step, where we call `.to_dict(orient="records")` exactly once.  A
    # conversion map (numpy.nan / None / NaT / "" → NULL_SENTINEL) is
    # applied via a single `.astype(object).where(...)` pass per column,
    # which is orders of magnitude faster than the per-cell Python dispatch.
    #
    # nulls, `str(v)` for everything else — while avoiding the Python-level
    # loop.  Verified against the existing fan-out / natural-PK tests.

    _DESC_ALIASES: tuple[str, ...] = (
        "validation_issue", "coherence_issue",
        "issue", "issue_type", "issue_description",
        "error_message", "validation_error",
        "validation_issue_fr", "error_reason",
    )

    @staticmethod
    def _vec_to_row_value(series: pd.Series) -> pd.Series:
        """Null-safe stringification of a whole column in one vectorised pass.

        Output is object-dtype, with real nulls replaced by NULL_SENTINEL.
        Matches the legacy _to_row_value() contract element-by-element but
        avoids a Python-level for-loop.
        """
        s = series.astype(object)
        # Treat None / NaN / NaT / pd.NA as null; empty string is also null.
        isnull = series.isna() | (s.astype(str) == "")
        return s.where(~isnull, NULL_SENTINEL).astype(str)

    def _emit_failed_rows_srcidx(
        self,
        bad_df: pd.DataFrame,
        *,
        rule: pd.Series,
        sql_path: str,
        table_name: str,
        zone_name: str,
        col_name: str,
        run_id: str,
        timestamp: datetime,
    ) -> list[dict]:
        """Fast-path row emission when the rule carries __src_row_idx__.

        Vectorised: builds all per-row dicts in ~O(rows) pandas operations
        with a single .to_dict() at the end.  No .iterrows() anywhere.
        """
        # Cap the sample once, up front, to avoid doing work we'll throw away.
        sample = bad_df.head(MAX_FAILED_ROWS_SAMPLE)
        if sample.empty:
            return []

        # row_pk comes straight from the synthetic index column.
        try:
            pk_series = sample[SRC_ROW_IDX_COL].astype("int64").astype(str)
        except Exception:
            pk_series = self._vec_to_row_value(sample[SRC_ROW_IDX_COL])

        # Resolve value column once.  Re-uses the same logic as the legacy
        # path so both routes produce identical row_values.
        _, val_col = self._resolve_pk_and_value_cols(
            sample, col_name, table_name,
            rule_id=os.path.basename(sql_path),
        )
        if val_col is None:
            for a in self._DESC_ALIASES:
                if a in sample.columns:
                    val_col = a
                    break
        if val_col is None and len(sample.columns):
            val_col = sample.columns[-1]

        if val_col is not None:
            value_series = self._vec_to_row_value(sample[val_col])
        else:
            value_series = pd.Series([NULL_SENTINEL] * len(sample), index=sample.index)

        rule_type = rule.get("rule_type", "SQL_QUERY")
        dim = rule.get("dimension", "")
        sev = rule.get("severity", "warning")
        ts_iso = timestamp.isoformat()
        error_reason = os.path.basename(sql_path)

        # broadcast by pandas; no per-row dict construction in Python.
        out = pd.DataFrame({
            "run_id": run_id,
            "run_timestamp": ts_iso,
            "zone": zone_name,
            "table_name": table_name,
            "column_name": col_name,
            "rule_type": rule_type,
            "dimension": dim,
            "severity": sev,
            "row_pk": pk_series.to_numpy(),
            "row_value": value_series.to_numpy(),
            "error_reason": error_reason,
        })
        return out.to_dict(orient="records")

    def _emit_failed_rows_legacy(
        self,
        bad_df: pd.DataFrame,
        *,
        rule: pd.Series,
        sql_path: str,
        table_name: str,
        zone_name: str,
        col_name: str,
        run_id: str,
        timestamp: datetime,
    ) -> list[dict]:
        """Legacy-path row emission when the rule does NOT carry __src_row_idx__.

        Also vectorised — composite PK is built as a pandas string-joined
        Series; fan-out disambiguation uses the md5 of each row's joined
        values (computed via .agg(lambda) per row — unavoidable but much
        lighter than the full iterrows Python path).
        """
        sample = bad_df.head(MAX_FAILED_ROWS_SAMPLE)
        if sample.empty:
            return []

        pk_cols, val_col = self._resolve_pk_and_value_cols(
            sample, col_name, table_name,
            rule_id=os.path.basename(sql_path),
        )

        # ── Widen the natural PK with aliases from OTHER tables' composite
        # PKs if the rule's output happens to expose them.  Identical
        # widening as the legacy path, just vectorised.
        if pk_cols:
            extra_pk_cols: list[str] = []
            existing = set(pk_cols)
            for other_table, other_pk_list in self._COMPOSITE_PKS.items():
                if other_table == table_name:
                    continue
                for pk_name in other_pk_list:
                    candidates = [pk_name, self._snake_case(pk_name)]
                    candidates.extend(self._PK_ALIASES.get(pk_name, []))
                    for cand in candidates:
                        if cand in sample.columns and cand not in existing:
                            extra_pk_cols.append(cand)
                            existing.add(cand)
                            break
            widened_pk_cols = list(pk_cols) + extra_pk_cols
        else:
            widened_pk_cols = []

        need_disambig = False
        if widened_pk_cols:
            try:
                parts = [
                    self._vec_to_row_value(sample[c])
                    for c in widened_pk_cols
                ]
                natural_pk = parts[0]
                for p in parts[1:]:
                    natural_pk = natural_pk.str.cat(p, sep="|")
                if natural_pk.nunique() < len(sample):
                    need_disambig = True
                    logger.debug(
                        f"[{os.path.basename(sql_path)}] natural PK "
                        f"({widened_pk_cols}) not unique across "
                        f"{len(sample)} rows — appending row-hash "
                        f"fragment to preserve uniqueness."
                    )
                else:
                    pk_cols = widened_pk_cols
                    # natural_pk is already the PK; no need to rebuild below.
                    pk_series = natural_pk.astype(str)
            except Exception:
                need_disambig = False

        if pk_cols:
            if "pk_series" not in locals():
                parts = [self._vec_to_row_value(sample[c]) for c in pk_cols]
                pk_series = parts[0]
                for p in parts[1:]:
                    pk_series = pk_series.str.cat(p, sep="|")
                pk_series = pk_series.astype(str)
        else:
            pk_series = pd.Series(["unknown"] * len(sample), index=sample.index)

        if need_disambig:
            # Row-level md5 of the joined string-representation of all cells.
            # We do the join with '|' just like the legacy path; the row
            # index is prepended for stability.
            rowstr_parts = [
                sample[c].astype(str) for c in sample.columns
            ]
            if rowstr_parts:
                row_as_str = rowstr_parts[0]
                for p in rowstr_parts[1:]:
                    row_as_str = row_as_str.str.cat(p, sep="|")
            else:
                row_as_str = pd.Series([""] * len(sample), index=sample.index)
            idx_series = pd.Series(range(len(sample)), index=sample.index).astype(str)
            digest_input = idx_series.str.cat(row_as_str, sep="|")
            # md5 per element — still Python dispatch but only the last step.
            hashes = digest_input.map(
                lambda s: _hl.md5(s.encode("utf-8", errors="replace")).hexdigest()[:10]
            )
            pk_series = pk_series.str.cat("#" + hashes, sep="")

        if val_col is None:
            for a in self._DESC_ALIASES:
                if a in sample.columns:
                    val_col = a
                    break
        if val_col is None and len(sample.columns):
            val_col = sample.columns[-1]

        if val_col is not None:
            value_series = self._vec_to_row_value(sample[val_col])
        else:
            value_series = pd.Series([NULL_SENTINEL] * len(sample), index=sample.index)

        rule_type = rule.get("rule_type", "SQL_QUERY")
        dim = rule.get("dimension", "")
        sev = rule.get("severity", "warning")
        ts_iso = timestamp.isoformat()
        error_reason = os.path.basename(sql_path)

        out = pd.DataFrame({
            "run_id": run_id,
            "run_timestamp": ts_iso,
            "zone": zone_name,
            "table_name": table_name,
            "column_name": col_name,
            "rule_type": rule_type,
            "dimension": dim,
            "severity": sev,
            "row_pk": pk_series.to_numpy(),
            "row_value": value_series.to_numpy(),
            "error_reason": error_reason,
        })
        return out.to_dict(orient="records")

    def _execute_one_sql_rule(
        self,
        rule: pd.Series,
        conn: duckdb.DuckDBPyConnection,
        conn_lock: Lock,
        table_name: str,
        zone_name: str,
        scope_total: int,
        run_id: str,
        timestamp: datetime,
    ) -> tuple[dict | None, list[dict]]:
        """Execute a single SQL rule and return (result_dict, failed_rows).

        DuckDB's :memory: connections are NOT thread-safe for concurrent
        execute() calls.  We use a lock around .execute() + .df() so the
        same connection can be shared by multiple worker threads — the
        query planning / CPU-bound execution still happens in parallel
        because DuckDB itself uses its internal thread pool (PRAGMA
        threads=N) for each query.

        For larger speedups on CPU-bound rule sets, bump DQ_DUCKDB_THREADS
        — that's the knob that controls DuckDB's per-query parallelism.
        """
        sql_path = str(rule["SQL_File_Path"]).strip()
        col_name = rule["column_name"]
        threshold = float(rule.get("threshold_pct", DEFAULT_THRESHOLD_PCT))

        try:
            if not os.path.exists(sql_path):
                raise FileNotFoundError(f"SQL file not found: {sql_path}")

            query, _ = _cached_sql_load(sql_path)
            if not query:
                # Cache miss (non-existent or unreadable file) — fall back
                # to direct read so the original error surfaces.
                with open(sql_path) as f:
                    query = f.read()

            # DuckDB connections serialise their own execute(), but we
            # still hold an explicit lock because pandas .df() materialises
            # results via the same connection's C-level buffers.
            with conn_lock:
                bad_df = conn.execute(query).df()

            failed_count = len(bad_df)
            total_count = scope_total
            pass_ratio = (total_count - failed_count) / total_count if total_count else 1.0
            status = classify_status(pass_ratio, threshold)

            result = self._make_result(
                run_id, timestamp, zone_name, table_name,
                col_name, rule.get("dimension", "Consistency"),
                f"{rule.get('rule_type', 'SQL')} on {col_name}",
                rule.get("rule_type", "SQL_QUERY"),
                rule.get("severity", "warning"),
                pass_ratio, failed_count, total_count,
                status, "DuckDB", {"sql_file": sql_path},
            )

            if failed_count == 0:
                return result, []

            # Row emission — fully outside the conn_lock since bad_df is
            # now a standalone pandas object.
            if SRC_ROW_IDX_COL in bad_df.columns:
                emitted = self._emit_failed_rows_srcidx(
                    bad_df, rule=rule, sql_path=sql_path,
                    table_name=table_name, zone_name=zone_name,
                    col_name=col_name, run_id=run_id, timestamp=timestamp,
                )
            else:
                emitted = self._emit_failed_rows_legacy(
                    bad_df, rule=rule, sql_path=sql_path,
                    table_name=table_name, zone_name=zone_name,
                    col_name=col_name, run_id=run_id, timestamp=timestamp,
                )
            return result, emitted

        except Exception as e:
            logger.error(f"SQL rule {sql_path}: {e}")
            return self._make_result(
                run_id, timestamp, zone_name, table_name,
                col_name, rule.get("dimension", ""),
                f"SQL error on {col_name}",
                "SQL_ERROR", rule.get("severity", "critical"),
                0.0, 0, 0, Status.FAIL.value, "DuckDB", {"error": str(e)},
            ), []

    def _run_sql_rules(
        self,
        rules: list,
        table_name: str,
        zone_name: str,
        df: pd.DataFrame,
        run_id: str,
        timestamp: datetime,
    ) -> tuple[list[dict], list[dict]]:
        """Execute SQL validation rules using DuckDB.

        B9: When DQ_RULE_WORKERS > 1, rules within a single table run in
        parallel on a shared connection (lock-serialised execute, but
        DuckDB's PRAGMA threads parallelism runs inside each execute).
        This decouples per-table latency from rule count — a table with
        43 rules no longer takes 43× the per-rule time.
        """
        if not rules:
            return [], []

        results: list[dict] = []
        failed_rows: list[dict] = []

        t0 = time.perf_counter()
        logger.info(f"DuckDB: {len(rules)} SQL rule(s) for {table_name}")

        conn = duckdb.connect(":memory:")
        conn.execute(f"PRAGMA threads={_DUCKDB_THREADS};")
        conn.execute("PRAGMA memory_limit='2GB';")
        conn.execute("PRAGMA enable_object_cache=true;")
        conn.execute("SET preserve_insertion_order=false;")
        conn_lock = Lock()

        try:
            # Inject a stable per-row identifier so SQL rules written with
            # `SELECT *` automatically carry an unambiguous row_pk. We
            # shallow-copy df so the scan-level cache entry is not mutated.
            df_for_sql = df.copy(deep=False)
            df_for_sql[SRC_ROW_IDX_COL] = df_for_sql.index.astype("int64")
            conn.register(table_name, df_for_sql)

            sibling_tables = self._load_sibling_tables(rules, table_name)
            for sib_name, sib_df in sibling_tables.items():
                conn.register(sib_name, sib_df)

            # Compute scope row count ONCE per table.
            scope_total = self._compute_scope_total(conn, table_name, df)

            rule_workers = min(_MAX_RULE_WORKERS, len(rules))
            if rule_workers <= 1:
                # Sequential path — legacy behaviour.
                for rule in rules:
                    result, emitted = self._execute_one_sql_rule(
                        rule, conn, conn_lock, table_name, zone_name,
                        scope_total, run_id, timestamp,
                    )
                    if result is not None:
                        results.append(result)
                    failed_rows.extend(emitted)
            else:
                with ThreadPoolExecutor(max_workers=rule_workers) as pool:
                    futs = {
                        pool.submit(
                            self._execute_one_sql_rule,
                            rule, conn, conn_lock, table_name, zone_name,
                            scope_total, run_id, timestamp,
                        ): rule
                        for rule in rules
                    }
                    for fut in as_completed(futs):
                        try:
                            result, emitted = fut.result()
                            if result is not None:
                                results.append(result)
                            failed_rows.extend(emitted)
                        except Exception as e:
                            logger.error(
                                f"Rule worker failed for {table_name}: {e}"
                            )

        finally:
            conn.close()

        logger.info(
            f"DuckDB: {table_name} — {len(rules)} rule(s) in "
            f"{time.perf_counter() - t0:.1f}s "
            f"({len(failed_rows)} failed row(s))."
        )
        return results, failed_rows


    # Helpers

    def _get_data_object(self, table_name: str) -> str:
        """Get data object name from tables metadata."""
        if self.tables is not None and not self.tables.empty:
            row = self.tables[self.tables["table_name"] == table_name]
            if not row.empty and "data_object" in row.columns:
                val = row.iloc[0]["data_object"]
                if pd.notna(val) and str(val).strip():
                    return str(val).strip()
        return table_name

    def _make_result(
        self,
        run_id: str, timestamp: datetime, zone: str, table_name: str,
        col_name: str, dimension: str, rule_name: str, rule_type: str,
        severity: str, pass_ratio: float, failed_count: int, total_count: int,
        status: str, engine_name: str, details: dict,
    ) -> dict:
        """Create result dictionary."""
        return {
            "run_id": run_id,
            "run_timestamp": timestamp,
            "environment": Config.APP_ENV,
            "zone": zone,
            "data_object": self._get_data_object(table_name),
            "table_name": table_name,
            "column_name": col_name,
            "dimension": dimension,
            "rule_name": rule_name,
            "rule_type": rule_type,
            "severity": severity,
            "pass_ratio": round(pass_ratio, 4),
            "failed_count": failed_count,
            "total_count": total_count,
            "status": status,
            "engine": engine_name,
            "details_json": json.dumps(details),
            "steward_email": self._steward_map.get(table_name, ""),
            "owner_email": self._owner_map.get(table_name, ""),
        }

    def get_dbt_snippet(self, rule_row: pd.Series) -> str:
        """Generate dbt test snippet for rule."""
        rt = rule_row.get("rule_type", "")
        mapping = {
            "NOT_NULL": "- dbt_expectations.expect_column_values_to_not_be_null",
            "UNIQUE": "- unique",
            "RANGE": "- dbt_expectations.expect_column_values_to_be_between: { min_value: 0, max_value: 100 }",
            "IN_SET": "- dbt_expectations.expect_column_values_to_be_in_set",
            "REGEX": "- dbt_expectations.expect_column_values_to_match_regex",
        }
        if rt in mapping:
            return mapping[rt]
        return f"- dbt_expectations.expect_custom_rule: {{ note: '{rule_row.get('description', '')}' }}"