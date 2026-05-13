from __future__ import annotations

import io
import os
from typing import Any

import pandas as pd
import streamlit as st

from src.db.repository import DQRepository
from src.core.engine import DQEngine
from src.core.dimension_translations import DIMENSION_TRANSLATION
from src.ui.utils import safe_kp

_PREVIEW_ROWS = 20
_FETCH_LIMIT  = 500

# Engine-side null sentinel — see src/core/engine.py NULL_SENTINEL.
# When the engine writes this value into dq_failed_rows.row_value it means
# "the failing cell was a real null (None / NaN / NaT / empty)".  Anything
# else is treated as a literal data value.
NULL_SENTINEL = "__DQ_NULL__"

# Strings we treat as engine-null markers when normalising row_pk values.
# DELIBERATELY MINIMAL — we only catch the engine sentinel and the empty
# string.  The lowercase "none", literal "None", "nan", "NaT" etc are NOT
# in this set: those may be legitimate data values and the previous version
# of this file collapsed them all to "(vide)" in the UI, which was the
# source of "we have null values in the file but they show up as something
# that exists / vice-versa" reports.
_NULL_STRINGS = {NULL_SENTINEL, ""}

# A wider set used ONLY when checking display-time emptiness of a SOURCE
# cell (i.e. the value pulled from the original CSV/XLSX).  Pandas/duckdb
# load "" → NaN → "nan" through str(), so we still need to render those as
# "(vide)" — but we must NOT use this set when comparing engine-emitted
# row_value to a source cell (see _resolve_source_rows).
_DISPLAY_EMPTY = {NULL_SENTINEL, "nan", "NaT", "<NA>", ""}

# Dimension color palette — source of truth for HTML preview AND Excel export
# Each entry: (bg_hex, fg_hex, border_hex, label_fr, excel_bg, excel_fg)
_DIM_PALETTE: dict[str, dict[str, str]] = {
    "Completeness": {"bg": "#FDE8E8", "fg": "#C0392B", "bd": "#F1948A", "fr": "Complétude",  "xbg": "FDE8E8", "xfg": "C0392B"},
    "Validity":     {"bg": "#FEF0E6", "fg": "#D35400", "bd": "#F0B27A", "fr": "Validité",    "xbg": "FEF0E6", "xfg": "D35400"},
    "Consistency":  {"bg": "#F4ECF7", "fg": "#8E44AD", "bd": "#D2B4DE", "fr": "Cohérence",   "xbg": "F4ECF7", "xfg": "8E44AD"},
    "Timeliness":   {"bg": "#D6EAF8", "fg": "#1A5276", "bd": "#85C1E9", "fr": "Actualité",   "xbg": "D6EAF8", "xfg": "1A5276"},
    "Accuracy":     {"bg": "#D5F5E3", "fg": "#1E8449", "bd": "#82E0AA", "fr": "Exactitude",  "xbg": "D5F5E3", "xfg": "1E8449"},
    "Uniqueness":   {"bg": "#F0E6FA", "fg": "#ED08D2", "bd": "#C39BD3", "fr": "Unicité",     "xbg": "F0E6FA", "xfg": "ED08D2"},
}
_DIM_ORDER = ["Completeness", "Validity", "Consistency", "Timeliness", "Accuracy", "Uniqueness"]

def _dim_fr(dim: str) -> str:
    return _DIM_PALETTE.get(dim, {}).get("fr") or DIMENSION_TRANSLATION.get(dim, dim)

def _palette(dim: str) -> dict[str, str]:
    return _DIM_PALETTE.get(dim, {"bg": "#F3F4F6", "fg": "#374151", "bd": "#E5E7EB",
                                  "fr": dim, "xbg": "F3F4F6", "xfg": "374151"})

_SOURCE_FILE_MAP: dict[str, str] = {}

def _build_source_map() -> None:
    global _SOURCE_FILE_MAP
    if _SOURCE_FILE_MAP:
        return
    try:
        from src.config import Config
        base = Config.EXTRACTS_DIR
        for zone in ("bronze", "silver", "gold"):
            folder = os.path.join(base, zone)
            if not os.path.isdir(folder):
                continue
            for fname in os.listdir(folder):
                for ext in (".csv", ".xlsx", ".xls"):
                    if fname.endswith(ext):
                        tname = fname[: -len(ext)]
                        if tname not in _SOURCE_FILE_MAP or ext in (".xlsx", ".xls"):
                            _SOURCE_FILE_MAP[tname] = os.path.join(folder, fname)
    except Exception:
        pass

def _source_path(table_name: str) -> str | None:
    _build_source_map()
    return _SOURCE_FILE_MAP.get(table_name)

def _parquet_path(p: str) -> str:
    # Mirror src.core.engine._parquet_path: store the cache outside the
    # source directory so bronze can remain read-only.
    import hashlib
    from src.config import Config
    src = os.path.abspath(p)
    h = hashlib.sha1(src.encode("utf-8")).hexdigest()[:10]
    stem = os.path.splitext(os.path.basename(src))[0]
    cache_dir = Config.PARQUET_CACHE_DIR
    os.makedirs(cache_dir, exist_ok=True)
    return os.path.join(cache_dir, f"{stem}.{h}.parquet")

def _ensure_parquet(xlsx: str) -> str | None:
    pq = _parquet_path(xlsx)
    if os.path.exists(pq):
        try:
            if os.path.getmtime(xlsx) > os.path.getmtime(pq):
                os.remove(pq)
            else:
                return pq
        except OSError:
            return pq
    try:
        # Atomic write: tmp file lives in the same (writable) cache dir.
        tmp = pq + ".tmp"
        pd.read_excel(xlsx, dtype=str).to_parquet(tmp, index=False, engine="pyarrow")
        os.replace(tmp, pq)
        return pq
    except Exception:
        try:
            if os.path.exists(pq + ".tmp"):
                os.remove(pq + ".tmp")
        except OSError:
            pass
        return None

@st.cache_data(ttl=300, show_spinner=False)
def _load_full_source(path: str, _mtime: float) -> pd.DataFrame:
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".xlsx", ".xls"):
            pq = _ensure_parquet(path)
            if pq:
                try:
                    import duckdb
                    c = duckdb.connect(":memory:")
                    df = c.execute(f"SELECT * FROM read_parquet('{pq}')").df()
                    c.close()
                    return df.reset_index(drop=True)
                except Exception:
                    pass
            return pd.read_excel(path, dtype=str).reset_index(drop=True)
        try:
            import duckdb
            c = duckdb.connect(":memory:")
            df = c.execute(f"SELECT * FROM read_csv_auto('{path}')").df()
            c.close()
            return df.reset_index(drop=True)
        except Exception:
            return pd.read_csv(path, dtype=str).reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

def _get_source_df(table_name: str) -> pd.DataFrame:
    path = _source_path(table_name)
    if not path or not os.path.exists(path):
        return pd.DataFrame()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0.0
    return _load_full_source(path, mtime)

def _norm(v: str) -> str:
    try:
        return str(int(v)) if v.isdigit() else v
    except Exception:
        return v

def _resolve_source_rows(source_df: pd.DataFrame, row_pks: list[str]) -> pd.DataFrame:
    """Find source rows matching a list of row_pks.

    Supports three modes:
      • Integer index          — '42' → source_df.iloc[42]
      • Scalar PK              — '1600006749' → row where any column equals it
      • Composite PK           — '1600006749|1410' → row where ALL fragments
                                  appear (in any order, across any columns).
                                  Required to disambiguate line-items sharing
                                  the same parent PK. (FIX BUG 3/4.)

    Correctness fix vs previous version:
      - Each source row is matched AT MOST ONCE.  The previous version had
        dead code (`if i in pk_to_row_idx.values(): pass`) intending to do
        this but the `pass` made it a no-op, so a fragment that appears in
        many rows (e.g. quantity '1410') could grab the wrong row when
        another PK with the same fragment came along.
      - Fragments equal to NULL_SENTINEL are skipped — they originate from
        the engine when a composite-PK column was null in the source row,
        and matching them against a literal '__DQ_NULL__' would obviously
        never resolve.
    """
    if source_df.empty or not row_pks:
        return pd.DataFrame()
    clean = [str(p).strip() for p in row_pks if str(p).strip() not in _NULL_STRINGS]
    if not clean:
        return pd.DataFrame()

    has_composite = any("|" in p for p in clean)
    nrows = len(source_df)

    # ── Integer index fast path (only when no composite PKs present) ──
    if not has_composite:
        try:
            int_pks = [int(p) for p in clean]
            if all(0 <= i < nrows for i in int_pks):
                rows = source_df.iloc[int_pks].copy()
                rows.insert(0, "_row_index", [str(i) for i in int_pks])
                return rows.reset_index(drop=True)
        except (ValueError, TypeError):
            pass

    # For each row we build a set of normalised string values to allow
    # O(1) "all-fragments-present" checks for composite PKs.
    str_df = source_df.astype(str).apply(lambda col: col.str.strip())
    norm_df = str_df.map(_norm)

    # row_index → set(str cells ∪ normalised cells)
    row_value_sets: list[set[str]] = []
    for i in range(nrows):
        s = set(str_df.iloc[i].tolist()) | set(norm_df.iloc[i].tolist())
        s.discard("")
        s.discard("nan")
        s.discard("None")
        s.discard(NULL_SENTINEL)
        row_value_sets.append(s)

    pk_to_row_idx: dict[str, int] = {}
    used_rows: set[int] = set()  # enforce each source row is matched once
    for pk in clean:
        if pk in pk_to_row_idx:
            continue
        # Strip the disambiguation hash suffix (see engine._run_sql_rules):
        # for tables with no natural unique composite PK (e.g.
        # Rapport_Detail_participation), the engine appends '#<md5>' so
        # each failing line-item gets a distinct row_pk.  When matching
        # against the source file we only use the natural-PK fragments
        # — the hash is purely a DB-side disambiguator.  Without this
        # strip, a row_pk like 'Doc2937673663#a1b2c3d4e5' would try to
        # find a source row containing the literal hash, and fail.
        pk_for_match = pk.split("#", 1)[0]
        fragments = [
            _norm(f.strip())
            for f in pk_for_match.split("|")
            if f.strip() and f.strip() != NULL_SENTINEL
        ]
        if not fragments:
            continue
        for i in range(nrows):
            if i in used_rows:
                continue  # already claimed by another pk
            if all(frag in row_value_sets[i] for frag in fragments):
                pk_to_row_idx[pk] = i
                used_rows.add(i)
                break

    if not pk_to_row_idx:
        return pd.DataFrame()

    # Preserve input order, skip unresolved
    rows = []
    matched_pks = []
    for pk in clean:
        if pk in pk_to_row_idx:
            rows.append(source_df.iloc[pk_to_row_idx[pk]])
            matched_pks.append(pk)

    if not rows:
        return pd.DataFrame()

    result = pd.DataFrame(rows, columns=source_df.columns).reset_index(drop=True)
    result.insert(0, "_pk_matched", matched_pks)
    return result

# pk → column_name → {"dims": {dim: severity}, "row_value": str}
# This is the canonical representation. Each (column, dimension) pair
# carries its own severity so multi-dim failures are fully preserved.

def _build_pk_fail_info(fr_df: pd.DataFrame) -> dict[str, dict[str, dict]]:
    """
    Returns:
      pk -> {
        column_name -> {
          "dims":      {dimension: severity},   # one entry per failing dim
          "row_value": str                       # last seen raw value
        }
      }
    """
    out: dict[str, dict[str, dict]] = {}
    for _, r in fr_df.iterrows():
        pk  = str(r.get("row_pk", "")).strip()
        col = str(r.get("column_name", ""))
        dim = str(r.get("dimension", ""))
        sev = str(r.get("severity", ""))
        val = str(r.get("row_value", ""))
        if pk in _NULL_STRINGS or not col:
            continue
        out.setdefault(pk, {}).setdefault(col, {"dims": {}, "row_value": val})
        if dim and dim not in _NULL_STRINGS:
            out[pk][col]["dims"][dim] = sev

    return out

def _rekey_fail_info(
    source_rows: pd.DataFrame,
    pk_fail_info: dict[str, dict[str, dict]],
) -> dict[str, dict[str, dict]]:
    """Rekey pk_fail_info from original PKs to the id column in source_rows."""
    id_col = "_row_index" if "_row_index" in source_rows.columns else "_pk_matched"
    out: dict[str, dict[str, dict]] = {}
    for _, row in source_rows.iterrows():
        id_val = str(row.get(id_col, ""))
        if id_val in pk_fail_info:
            out[id_val] = pk_fail_info[id_val]
        else:
            for pk, info in pk_fail_info.items():
                try:
                    if int(pk) == int(id_val):
                        out[id_val] = info
                        break
                except (ValueError, TypeError):
                    pass
            if id_val not in out:
                out[id_val] = {}
    return out

@st.cache_data(ttl=120, show_spinner=False)
def _cached_get_latest_vle(_t: str) -> pd.DataFrame:
    svc = st.session_state.get("scan_result_svc")
    return svc.get_latest() if svc else pd.DataFrame()

@st.cache_data(ttl=120, show_spinner=False)
def _cached_count_filtered(table: str, col: str | None, dim: str | None, _t: str) -> int:
    svc = st.session_state.get("scan_result_svc")
    return svc.count_failed_rows_filtered(table, column_name=col, dimension=dim) if svc else 0

@st.cache_data(ttl=120, show_spinner=False)
def _cached_preview_rows(table: str, col: str | None, dim: str | None, limit: int, _t: str) -> pd.DataFrame:
    svc = st.session_state.get("scan_result_svc")
    return svc.get_failed_rows_filtered(table, column_name=col, dimension=dim, offset=0, limit=limit) if svc else pd.DataFrame()

@st.cache_data(ttl=120, show_spinner=False)
def _cached_all_rows(table: str, col: str | None, dim: str | None, _t: str) -> pd.DataFrame:
    svc = st.session_state.get("scan_result_svc")
    return svc.get_all_failed_rows_for_export(table, column_name=col, dimension=dim) if svc else pd.DataFrame()

@st.cache_data(ttl=120, show_spinner=False)
def _cached_distinct_pks(table: str, col: str | None, dim: str | None, _t: str) -> int:
    repo = st.session_state.get("repo")
    if repo is None:
        return 0
    try:
        return repo.count_distinct_failing_pks(table, column_name=col, dimension=dim)
    except Exception:
        return 0

def _rule_descs(engine: DQEngine, table_name: str) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    try:
        if engine.rules is None or engine.rules.empty:
            return out
        for _, r in engine.rules[engine.rules["table_name"] == table_name].iterrows():
            c, d, desc = str(r.get("column_name", "")), str(r.get("dimension", "")), str(r.get("description", ""))
            if c and d and desc and desc not in _NULL_STRINGS:
                out[(c, d)] = desc
    except Exception:
        pass
    return out


def _table_meta(engine: DQEngine, table_name: str) -> dict[str, str]:
    try:
        if engine.tables is None or engine.tables.empty:
            return {}
        row = engine.tables[engine.tables["table_name"] == table_name]
        if row.empty:
            return {}
        r = row.iloc[0]
        return {k: str(r.get(k, "")) for k in ("zone", "domain", "sub_domain", "criticality", "description")}
    except Exception:
        return {}

def _html_legend() -> str:
    badges = "".join(
        f"<span style='display:inline-flex;align-items:center;gap:4px;"
        f"background:{c['bg']};color:{c['fg']};border:1px solid {c['bd']};"
        f"padding:2px 8px;border-radius:4px;font-size:0.7rem;font-weight:700;"
        f"margin-right:6px;'>"
        f"<span style='width:8px;height:8px;border-radius:50%;background:{c['fg']};display:inline-block;'></span>"
        f"{c['fr']}</span>"
        for c in [_palette(d) for d in _DIM_ORDER]
    )
    return (
        f"<div style='margin:6px 0 10px;padding:8px 12px;background:#F8FAFC;"
        f"border:1px solid #E2E8F0;border-radius:6px;'>"
        f"<span style='font-size:0.68rem;color:#9CA3AF;font-weight:600;text-transform:uppercase;"
        f"letter-spacing:.05em;margin-right:10px;'>Légende</span>"
        f"{badges}</div>"
    )

def _html_cell_failing(val: str, dims_sevs: dict[str, str]) -> str:
    """Return HTML <td> for a failing cell.

    - Single dimension → cell background = dim color, value in dim fg color
    - Multi dimension  → white/light bg, value in black, then one badge per dim
    """
    val_esc = val.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if not dims_sevs:
        return f"<td style='padding:5px 10px;font-size:12px;color:#374151;'>{val_esc}</td>"

    ordered_dims = [d for d in _DIM_ORDER if d in dims_sevs] + \
                   [d for d in dims_sevs if d not in _DIM_ORDER]

    if len(ordered_dims) == 1:
        # Single dimension: full cell in dim color
        dim = ordered_dims[0]
        p = _palette(dim)
        tooltip = f"{_dim_fr(dim)} · {dims_sevs[dim]}"
        return (
            f"<td style='padding:5px 10px;font-size:12px;background:{p['bg']};"
            f"border-left:3px solid {p['fg']};border-bottom:1px solid {p['bd']};"
            f"white-space:nowrap;max-width:200px;overflow:hidden;text-overflow:ellipsis;'"
            f" title='{tooltip}'>"
            f"<span style='color:{p['fg']};font-weight:700;'>{val_esc}</span>"
            f"</td>"
        )
    else:
        # Multi-dimension: value in dark, colored badges for each dim
        badges = "".join(
            f"<span style='display:inline-block;background:{_palette(d)['fg']};color:#FFF;"
            f"font-size:9px;font-weight:700;padding:1px 5px;border-radius:3px;margin-left:3px;'"
            f" title=\"{_dim_fr(d)} · {dims_sevs[d]}\">{_dim_fr(d)[:4]}</span>"
            for d in ordered_dims
        )
        # Left border striped: use the first dim color
        first_p = _palette(ordered_dims[0])
        all_tips = " | ".join(f"{_dim_fr(d)} [{dims_sevs[d]}]" for d in ordered_dims)
        return (
            f"<td style='padding:5px 10px;font-size:12px;background:#FFF8F0;"
            f"border-left:3px solid {first_p['fg']};border-bottom:1px solid #E5E7EB;"
            f"white-space:nowrap;max-width:220px;overflow:hidden;text-overflow:ellipsis;'"
            f" title='{all_tips}'>"
            f"<span style='color:#1E293B;font-weight:700;'>{val_esc}</span>{badges}"
            f"</td>"
        )

def _render_html_table(
    source_rows: pd.DataFrame,
    fail_map: dict[str, dict[str, dict]],
) -> str:
    if source_rows.empty:
        return ""
    id_col = "_row_index" if "_row_index" in source_rows.columns else "_pk_matched"
    cols = list(source_rows.columns)
    th = "".join(
        f"<th style='padding:6px 10px;font-size:11px;font-weight:600;color:#6B7280;"
        f"text-transform:uppercase;letter-spacing:.05em;border-bottom:2px solid #E5E7EB;"
        f"white-space:nowrap;background:#F9FAFB;position:sticky;top:0;z-index:1;'>{c}</th>"
        for c in cols
    )
    rows_html = []
    for _, row in source_rows.iterrows():
        pk_val   = str(row.get(id_col, ""))
        col_info = fail_map.get(pk_val, {})
        tds = []
        for col in cols:
            raw  = row.get(col, "")
            disp = "(vide)" if str(raw).strip() in _DISPLAY_EMPTY else str(raw).strip()
            if col in ("_row_index", "_pk_matched"):
                tds.append(
                    f"<td style='padding:5px 10px;font-size:11px;color:#9CA3AF;"
                    f"border-bottom:1px solid #F3F4F6;font-family:monospace;"
                    f"background:#F8FAFC;white-space:nowrap;'>{disp}</td>"
                )
            elif col in col_info:
                tds.append(_html_cell_failing(disp, col_info[col]["dims"]))
            else:
                tds.append(
                    f"<td style='padding:5px 10px;font-size:12px;color:#374151;"
                    f"border-bottom:1px solid #F3F4F6;white-space:nowrap;"
                    f"max-width:200px;overflow:hidden;text-overflow:ellipsis;'>{disp}</td>"
                )
        rows_html.append(f"<tr>{''.join(tds)}</tr>")
    return (
        f"<div style='overflow-x:auto;border:1px solid #E5E7EB;border-radius:6px;"
        f"max-height:500px;overflow-y:auto;'>"
        f"<table style='width:100%;border-collapse:collapse;font-family:sans-serif;'>"
        f"<thead><tr>{th}</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody></table></div>"
    )

def _build_excel(
    source_df: pd.DataFrame,
    fr_all: pd.DataFrame,
    table_name: str,
    engine: DQEngine,
) -> bytes:
    """
    3-sheet Excel export:

    Sheet 1 — Lignes en échec:
      • One row = one unique source row (zero duplicates)
      • Failing cell: bg = dimension color, value in fg color, RichText badges for each dim
      • Multi-dim cell: light bg, value in black + colored ■DimFR badges inline
      • OK cell: plain value

    Sheet 2 — Résumé par attribut:
      • Row per (column, dimension): nb lignes, %, sévérité, description règle

    Sheet 3 — Contacts & Légende:
      • Owner / Steward / Custodian with roles
      • Color legend for autonomous reading
    """
    try:
        from openpyxl import Workbook
        from openpyxl.cell.rich_text import TextBlock, CellRichText
        from openpyxl.cell.text import InlineFont
        from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        return b""

    pk_fail = _build_pk_fail_info(fr_all)
    all_pks = list(pk_fail.keys())
    if not all_pks:
        return b""

    all_src = _resolve_source_rows(source_df, all_pks)
    if all_src.empty:
        return b""

    display_map = _rekey_fail_info(all_src, pk_fail)
    id_col = "_row_index" if "_row_index" in all_src.columns else "_pk_matched"

    rule_desc = _rule_descs(engine, table_name)
    tmeta = _table_meta(engine, table_name)

    def _fill(hex6: str) -> PatternFill:
        return PatternFill(start_color=hex6, end_color=hex6, fill_type="solid")

    def _font(color: str = "1E293B", bold: bool = False, sz: int = 10, italic: bool = False) -> Font:
        return Font(color=color, bold=bold, size=sz, italic=italic)

    THIN_S = Side(border_style="thin",   color="E2E8F0")
    MED_S  = Side(border_style="medium", color="CBD5E1")
    TBORDER = Border(left=THIN_S, right=THIN_S, top=THIN_S, bottom=THIN_S)
    MBORDER = Border(left=MED_S,  right=MED_S,  top=MED_S,  bottom=MED_S)

    CTR  = Alignment(horizontal="center", vertical="center")
    LEFT = Alignment(horizontal="left",   vertical="center")
    WRAP = Alignment(horizontal="left",   vertical="top",   wrap_text=True)

    HDR_FILL = _fill("1E3A5F")
    HDR_FONT = Font(color="FFFFFF", bold=True, size=10)

    # Dimension Excel fills
    def _dim_fill(dim: str) -> PatternFill:
        return _fill(_palette(dim)["xbg"])

    def _dim_ifont(dim: str, sz: int = 85) -> InlineFont:
        return InlineFont(b=True, color=_palette(dim)["xfg"], sz=sz)

    def _dim_label_fr(dim: str) -> str:
        return _palette(dim)["fr"]

    # SHEET 1 — Lignes en échec
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Lignes en échec"

    pk_col  = all_src.columns[0]        # _pk_matched or _row_index
    src_cols = list(all_src.columns[1:])
    out_cols = [pk_col] + src_cols      # NO _echecs_résumé in sheet1 — info is IN the cells

    # Header
    ws1.row_dimensions[1].height = 24
    for ci, col in enumerate(out_cols, 1):
        c = ws1.cell(row=1, column=ci, value=col)
        c.fill = HDR_FILL; c.font = HDR_FONT; c.border = MBORDER; c.alignment = CTR

    # Rows
    for ri, (_, row) in enumerate(all_src.iterrows(), 2):
        pk_val   = str(row.get(id_col, ""))
        col_info = display_map.get(pk_val, {})
        ws1.row_dimensions[ri].height = 18

        for ci, col in enumerate(out_cols, 1):
            raw = row.get(col, "")
            val_str = "" if str(raw).strip() in _DISPLAY_EMPTY else str(raw)

            if col == pk_col:
                c = ws1.cell(row=ri, column=ci, value=val_str)
                c.fill = _fill("F1F5F9"); c.font = _font("64748B", italic=True)
                c.border = TBORDER; c.alignment = CTR

            elif col in col_info:
                finfo = col_info[col]
                dims_sevs: dict[str, str] = finfo.get("dims", {})
                ordered = [d for d in _DIM_ORDER if d in dims_sevs] + \
                          [d for d in dims_sevs if d not in _DIM_ORDER]

                if len(ordered) == 1:
                    # Single dimension: cell bg = dim color, value bold in dim fg
                    dim = ordered[0]
                    c = ws1.cell(row=ri, column=ci)
                    c.value = CellRichText(
                        TextBlock(InlineFont(b=True, color=_palette(dim)["xfg"]), val_str or "(vide)")
                    )
                    c.fill = _dim_fill(dim)
                    c.border = TBORDER; c.alignment = LEFT

                else:
                    # Multi-dimension: value in black + one colored badge per dim
                    parts: list[Any] = [
                        TextBlock(InlineFont(b=True, color="1E293B"), val_str or "(vide)"),
                        TextBlock(InlineFont(sz=70), "  "),
                    ]
                    for i, dim in enumerate(ordered):
                        if i > 0:
                            parts.append(TextBlock(InlineFont(sz=70), " "))
                        parts.append(
                            TextBlock(_dim_ifont(dim), f"■{_dim_label_fr(dim)[:4]}")
                        )
                    c = ws1.cell(row=ri, column=ci)
                    c.value = CellRichText(*parts)
                    # Light warning bg for multi-dim
                    c.fill = _fill("FFF8F0")
                    c.border = TBORDER; c.alignment = LEFT

            else:
                c = ws1.cell(row=ri, column=ci, value=val_str)
                c.font = _font(); c.border = TBORDER; c.alignment = LEFT

    # Column widths
    for ci, col in enumerate(out_cols, 1):
        ltr = get_column_letter(ci)
        if col == pk_col:
            ws1.column_dimensions[ltr].width = 16
        else:
            sample = [str(ws1.cell(row=r, column=ci).value or "") for r in range(1, min(ws1.max_row + 1, 60))]
            ws1.column_dimensions[ltr].width = min(max(max((len(s) for s in sample), default=6) + 2, 8), 32)

    ws1.freeze_panes = "B2"

    # SHEET 2 — Légende
    ws3 = wb.create_sheet("Légende")

    # Banner
    banner = f"Table : {table_name}  |  Domaine : {tmeta.get('domain','—')}"
    ws3.merge_cells("A1:E1")
    bc = ws3["A1"]
    bc.value = banner; bc.fill = HDR_FILL; bc.font = Font(bold=True, color="FFFFFF", size=11)
    bc.alignment = CTR; ws3.row_dimensions[1].height = 28

    ri = 3
    ws3.merge_cells(f"A{ri}:E{ri}")
    lh = ws3.cell(row=ri, column=1, value="LÉGENDE DES COULEURS PAR DIMENSION")
    lh.fill = _fill("1E3A5F"); lh.font = Font(bold=True, color="FFFFFF", size=10)
    lh.alignment = CTR; ws3.row_dimensions[ri].height = 22
    ri += 1

    for dim in _DIM_ORDER:
        p = _palette(dim)
        ws3.row_dimensions[ri].height = 20
        # Color swatch with dimension name
        c1 = ws3.cell(row=ri, column=1)
        c1.fill = _fill(p["xbg"])
        c1.value = CellRichText(
            TextBlock(InlineFont(b=True, color=p["xfg"]), f"■  {p['fr']}")
        )
        c1.border = TBORDER; c1.alignment = LEFT
        ws3.merge_cells(f"A{ri}:E{ri}")
        ri += 1
    ri += 1

    for ci, w in enumerate([28, 22, 32, 40, 40], 1):
        ws3.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
def _sk(prefix: str, field: str) -> str:
    return f"vle_{prefix}_{field}"

def render_vue_lignes_echec(
    repo: DQRepository,
    engine: DQEngine,
    domain: str,
    pre_filtered_data: pd.DataFrame | None = None,
) -> None:
    _t = repo.stable_cache_token()

    from src.utils.logger import logger as _lg_entry
    _lg_entry.info(
        "DEEPLINK[entry] render_vue_lignes_echec(domain=%r, pre_filtered_data shape=%s)",
        domain,
        None if pre_filtered_data is None else pre_filtered_data.shape,
    )

    # 1. Load scan results
    if pre_filtered_data is not None and not pre_filtered_data.empty:
        df_all = pre_filtered_data.copy()
    else:
        df_all = _cached_get_latest_vle(_t)
        if df_all.empty:
            st.warning("Aucune donnée de scan. Lancez un scan d'abord.")
            return
        meta = engine.get_tables_metadata()
        if meta is not None and not meta.empty:
            mk = ["table_name", "zone"] if "zone" in meta.columns else ["table_name"]
            ex = [c for c in ["domain", "sub_domain", "data_object", "source", "zone"]
                  if c in meta.columns and c not in mk]
            df_all = df_all.merge(meta[mk + ex].drop_duplicates(subset=mk),
                                  on=mk, how="left", suffixes=("", "_meta"))
        if domain != "All" and "domain" in df_all.columns:
            df_all = df_all[df_all["domain"] == domain]

    if df_all.empty:
        st.warning(f"Aucune donnée disponible pour le domaine '{domain}'.")
        return

    fcc = df_all.get("failed_count", pd.Series(0, index=df_all.index)).fillna(0)
    # Show a row in the Lignes en Échec view whenever the rule found any
    # anomalies, regardless of whether the overall rule status was PASS,
    # WARN, or FAIL.  The previous filter (status in ['FAIL','WARN'])
    # silently hid attributes that had 1 or 2 anomalies because the
    # pass_ratio still exceeded the threshold and the rule classified
    # as PASS.  Users reported: "attributes that have anomalies even 1
    # anomaly do not appear in ligne en echec".  The only correct filter
    # is failed_count > 0.
    fails_df = df_all[fcc > 0].copy()
    if fails_df.empty:
        st.success("Aucune ligne en échec pour ce domaine.")
        return

    # Use the shared safe_kp helper from src.ui.utils. The local copy that
    # used to live here was identical to app.py's, but defining the helper
    # in three places invited drift — and that drift is exactly what broke
    # email pre-selection on «Maintenance & Fiabilité» (the dashboard's
    # local copy did NOT strip "&" or accents, so app.py and the dashboard
    # operated on different keys for the same domain).
    kp = safe_kp(domain)
    fail_tables = sorted(fails_df["table_name"].dropna().unique().tolist())

    # ── Deep-link consumption (set up by app.py:_route_deep_link) ──────────
    # The email-link router stashes the desired (table, column, dimension)
    # in st.session_state["_deep_link_apply"] BEFORE this view renders.
    # We can only commit those values to the selectbox keys once we know
    # exactly which tables / columns / dimensions exist in the current
    # scan — otherwise Streamlit silently drops invalid pre-selections.
    #
    # MATCHING IS DELIBERATELY TOLERANT.  Maintenance & Fiabilité column
    # names contain accents, apostrophes, and punctuation
    # (e.g. "Durée d'arrêt", "Centre de coûts", "Grpe codes - Probl.").
    # The same string can travel through pandas → ODBC → DuckDB and come
    # back with leading/trailing whitespace, NFC↔NFD differences, or
    # NBSP↔SP swaps.  Procurement uses ASCII-only column names so it
    # never tripped this.  We compare with a normaliser that strips
    # surrounding whitespace, collapses NFC, and replaces NBSP → SP, so
    # the email's column / dimension matches the dashboard's even when
    # bytes don't strictly equal.
    import unicodedata as _u
    def _norm(s: str) -> str:
        if not s:
            return ""
        s = _u.normalize("NFC", str(s))
        s = s.replace("\u00A0", " ").replace("\u200B", "").strip()
        return s

    # ── Deep-link pre-selection state ──────────────────────────────────
    # We resolve the email's (table, column, dimension) NOW, but we do NOT
    # write to the widget keys and `st.rerun()` — that pattern is unreliable
    # in Streamlit when the widget is rendering for the first time on this
    # run.  The values get written to session_state, the rerun fires, but
    # on the next run the widget instantiates with no prior value and the
    # session_state assignment is silently discarded.  This is EXACTLY what
    # the production logs show:  DEEPLINK[4/4] confirms the writes happen
    # ('vle_..._col=Profil de catalogue', 'vle_..._dim=Cohérence'),  the
    # rerun fires,  and yet the screen lands on "Tous"/"Toutes".
    #
    # The robust approach is:
    #   1. resolve table / col / dim from the payload
    #   2. KEEP them in local variables (no session_state write, no rerun)
    #   3. when the selectbox is rendered below, pass `index=` pointing at
    #      the resolved value on the very first render — this is the only
    #      pre-selection mechanism Streamlit guarantees to honour for a
    #      brand-new widget.
    #   4. on subsequent reruns the widget owns its own state via `key=`
    #      and the user's selection is preserved.
    _preselect_tbl: str | None = None
    _preselect_col: str | None = None
    _preselect_dim_fr: str | None = None  # already in French (UI label)
    # Option-list overrides used when a deep-link is staged.  These force
    # the selectbox to include the resolved column/dimension even if the
    # post-filter `avail_cols`/`avail_dims_fr` no longer contain them.
    _preselect_col_options: list[str] | None = None
    _preselect_dim_options: list[str] | None = None
    # English-name candidate dimensions captured at deep-link resolution
    # time.  Used below to extend `dim_fr_to_en` so the FR->EN dimension
    # translation still works for a preselect that was filtered out of
    # `avail_dims_en`.
    _preselect_dim_en_candidates: list[str] = []

    _dl = st.session_state.get("_deep_link_apply")
    if _dl:
        from src.utils.logger import logger as _lg
        _lg.info(
            "DEEPLINK[1/4] payload received: domain=%r table=%r column=%r dimension=%r",
            _dl.get("domain"), _dl.get("table"),
            _dl.get("column"), _dl.get("dimension"),
        )
        _lg.info(
            "DEEPLINK[2/4] context: render_domain=%r kp=%r fail_tables=%r",
            domain, kp, fail_tables,
        )
    if _dl and _norm(_dl.get("domain", "")) == _norm(domain):
        _dl_tbl = _dl.get("table", "") or ""
        _dl_col = _dl.get("column", "") or ""
        _dl_dim = _dl.get("dimension", "") or ""

        _ft_norm = {_norm(t): t for t in fail_tables}
        _resolved_tbl = _ft_norm.get(_norm(_dl_tbl))

        if _resolved_tbl is not None:
            _dl_runs = fails_df[fails_df["table_name"] == _resolved_tbl]
            _dl_cols_raw = list(_dl_runs["column_name"].dropna().unique())
            _dl_dims_raw = list(_dl_runs["dimension"].dropna().unique())
            if _dl_col and not any(_norm(c) == _norm(_dl_col) for c in _dl_cols_raw):
                _all_runs = df_all[df_all["table_name"] == _resolved_tbl]
                _dl_cols_raw = list(_all_runs["column_name"].dropna().unique())
                _dl_dims_raw = list(_all_runs["dimension"].dropna().unique())

            _col_norm = {_norm(c): c for c in _dl_cols_raw}
            _dim_norm = {_norm(d): d for d in _dl_dims_raw}
            _resolved_col = _col_norm.get(_norm(_dl_col)) if _dl_col else None
            _resolved_dim = _dim_norm.get(_norm(_dl_dim)) if _dl_dim else None

            from src.utils.logger import logger as _lg
            _lg.info(
                "DEEPLINK[3/4] resolved: tbl=%r col=%r dim=%r "
                "(candidates cols=%r dims=%r)",
                _resolved_tbl, _resolved_col, _resolved_dim,
                list(_dl_cols_raw), list(_dl_dims_raw),
            )

            # Stage the resolved values for the selectbox renders below.
            # Note: we ALSO clear the widget keys so a stale value from a
            # previous deep-link cannot fight with our `index=` argument.
            for _f in ("table", "col", "dim"):
                st.session_state.pop(_sk(kp, _f), None)

            _preselect_tbl    = _resolved_tbl
            _preselect_col    = _resolved_col
            _preselect_dim_fr = _dim_fr(_resolved_dim) if _resolved_dim else None

            # Capture the candidate option lists that we KNOW contain the
            # resolved column / dimension.  We pass these to the selectbox
            # below instead of letting it re-derive options from a possibly
            # over-filtered `fails_df`.  Without this override the option
            # list at render time can be smaller than at resolution time
            # (the dashboard's outer filters or a `pre_filtered_data` from
            # a re-entered call can shrink it), and the preselect would
            # silently fall back to "Tous"/"Toutes" — which is exactly what
            # the production logs showed:
            #
            #   DEEPLINK[3/4] candidates cols=[..., 'Ordre', ...]  (24 cols)
            #   DEEPLINK[render-col] preselect 'Ordre' NOT in options (total=8)
            #
            # By forcing the option list to include the resolved value we
            # guarantee the selectbox can honour the preselect.
            _preselect_col_options: list[str] | None = None
            _preselect_dim_options: list[str] | None = None
            if _resolved_col is not None:
                _preselect_col_options = ["Tous"] + sorted(_dl_cols_raw)
            if _resolved_dim is not None:
                _preselect_dim_options = ["Toutes"] + sorted(
                    [_dim_fr(d) for d in _dl_dims_raw]
                )
                _preselect_dim_en_candidates = list(_dl_dims_raw)

            _lg.info(
                "DEEPLINK[4/4] preselect staged (no rerun): "
                "tbl=%r col=%r dim_fr=%r col_opts=%r dim_opts=%r",
                _preselect_tbl, _preselect_col, _preselect_dim_fr,
                _preselect_col_options, _preselect_dim_options,
            )

            # Consume the payload so this only fires once per session.
            st.session_state.pop("_deep_link_apply", None)
        else:
            from src.utils.logger import logger as _lg
            _lg.warning(
                "DEEPLINK[X] table %r from email is NOT in fail_tables=%r — "
                "dropping payload (user lands on default filters)",
                _dl_tbl, fail_tables,
            )
            st.session_state.pop("_deep_link_apply", None)

    # 2. Filters
    with st.container(border=True):
        st.markdown(
            "<div style='font-size:0.7rem;font-weight:700;color:#6B7280;"
            "text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px;'>Filtres</div>",
            unsafe_allow_html=True,
        )
        fc1, fc2, fc3, fc4 = st.columns([2, 2, 2, 1])
        from src.utils.logger import logger as _lg_sb

        # ── Bulletproof Streamlit pre-selection pattern ──────────────────
        # The naive `st.session_state[key] = value; st.rerun()` does NOT
        # work for first-render widgets (Streamlit silently drops the
        # value).  And the alternative `st.selectbox(..., index=N)` is
        # ignored once the key already exists in session_state.  The ONLY
        # pattern that works across Streamlit versions and across both
        # first-render and subsequent renders is:
        #
        #   1. ALWAYS write the desired value into session_state[key]
        #      BEFORE the widget is created (when a deep-link preselect
        #      is pending), AFTER asserting the value is in `options`.
        #   2. Render the widget with `key=` only (no `index=`, no
        #      `default=`).  Streamlit reads session_state[key] as the
        #      initial value the first time, and as the user's selection
        #      thereafter.
        #   3. Clear the staging variable so this fires only once.

        # Step 1a: Table — always present in fail_tables by construction.
        _table_key = _sk(kp, "table")
        if _preselect_tbl and _preselect_tbl in fail_tables:
            st.session_state[_table_key] = _preselect_tbl
            _lg_sb.info(
                "DEEPLINK[render-table] forced session_state[%r]=%r before render",
                _table_key, _preselect_tbl,
            )
        with fc1:
            sel_table = st.selectbox(
                "Table", options=fail_tables, key=_table_key,
                format_func=lambda t: f" {t}",
            )
            _lg_sb.info("DEEPLINK[render-table] returned sel_table=%r", sel_table)

        tbl_runs      = fails_df[fails_df["table_name"] == sel_table]
        avail_cols    = sorted(tbl_runs["column_name"].dropna().unique().tolist())
        avail_dims_en = sorted(tbl_runs["dimension"].dropna().unique().tolist())
        avail_dims_fr = [_dim_fr(d) for d in avail_dims_en]
        dim_fr_to_en  = {_dim_fr(d): d for d in avail_dims_en}
        # If a deep-link is staged the resolved dimension may have been
        # over-filtered out of `avail_dims_en` — ensure dim_fr_to_en still
        # knows how to translate the FR label back to its EN counterpart
        # so the downstream filter `tbl_runs[dimension] == dim_f` works.
        for _en in _preselect_dim_en_candidates:
            dim_fr_to_en.setdefault(_dim_fr(_en), _en)

        # Step 1b: Attribut.  When a deep-link is staged we use the
        # candidate option list captured at resolution time — that list
        # is guaranteed to contain `_preselect_col`.  Otherwise we use
        # the post-filter `avail_cols` as before.
        _col_key = _sk(kp, "col")
        if _preselect_col_options is not None:
            _col_options = _preselect_col_options
            _lg_sb.info(
                "DEEPLINK[render-col] using deep-link option override "
                "(size=%d)", len(_col_options),
            )
        else:
            _col_options = ["Tous"] + avail_cols
        if _preselect_col and _preselect_col in _col_options:
            st.session_state[_col_key] = _preselect_col
            _lg_sb.info(
                "DEEPLINK[render-col] forced session_state[%r]=%r before render "
                "(options size=%d)",
                _col_key, _preselect_col, len(_col_options),
            )
        elif _preselect_col:
            _lg_sb.warning(
                "DEEPLINK[render-col] preselect %r NOT in options[:5]=%r (total=%d) — "
                "selectbox will fall back to 'Tous'",
                _preselect_col, _col_options[:5], len(_col_options),
            )
        with fc2:
            sel_col = st.selectbox("Attribut", _col_options, key=_col_key)
            _lg_sb.info("DEEPLINK[render-col] returned sel_col=%r", sel_col)

        # Step 1c: Dimension — same logic as Attribut.
        _dim_key = _sk(kp, "dim")
        if _preselect_dim_options is not None:
            _dim_options = _preselect_dim_options
            _lg_sb.info(
                "DEEPLINK[render-dim] using deep-link option override "
                "(options=%r)", _dim_options,
            )
        else:
            _dim_options = ["Toutes"] + avail_dims_fr
        if _preselect_dim_fr and _preselect_dim_fr in _dim_options:
            st.session_state[_dim_key] = _preselect_dim_fr
            _lg_sb.info(
                "DEEPLINK[render-dim] forced session_state[%r]=%r before render "
                "(options=%r)",
                _dim_key, _preselect_dim_fr, _dim_options,
            )
        elif _preselect_dim_fr:
            _lg_sb.warning(
                "DEEPLINK[render-dim] preselect %r NOT in options=%r — "
                "selectbox will fall back to 'Toutes'",
                _preselect_dim_fr, _dim_options,
            )
        with fc3:
            sel_dim = st.selectbox("Dimension", _dim_options, key=_dim_key)
            _lg_sb.info("DEEPLINK[render-dim] returned sel_dim=%r", sel_dim)

        with fc4:
            st.markdown("<div style='height:27px'></div>", unsafe_allow_html=True)
            if st.button("↺ Reset", key=_sk(kp, "reset"), use_container_width=True):
                for f in ("table", "col", "dim", "exp_req", "exp_data", "exp_sig"):
                    st.session_state.pop(_sk(kp, f), None)
                st.rerun()

    col_f = sel_col if sel_col != "Tous" else None
    dim_f = dim_fr_to_en.get(sel_dim) if sel_dim != "Toutes" else None

    # 3. Summary
    filt = tbl_runs.copy()
    if col_f:
        filt = filt[filt["column_name"] == col_f]
    if dim_f:
        filt = filt[filt["dimension"] == dim_f]
    if filt.empty:
        st.info("Aucun résultat pour ces filtres.")
        return

    # ── Headline count: ALWAYS use the distinct-pk count from
    # dq_failed_rows (via the MV).  The previous version mixed two
    # different metrics:
    #   • column-filtered → max(failed_count) from dq_runs
    #   • table-level     → distinct row_pks from dq_failed_rows
    # These can legitimately disagree (a single source row failing 3 rules
    # = 3 in dq_runs but 1 distinct pk).  Mixing them is what produced the
    # "we have 5 anomalies but it shows 4" symptom.  The number we display
    # next to "ligne(s) source en échec" must mean exactly that — unique
    # source rows — so we use distinct_pks unconditionally.
    unique_fail = _cached_distinct_pks(sel_table, col_f, dim_f, _t)
    if unique_fail == 0 and "failed_count" in filt.columns:
        # Fallback only when the MV path returns nothing (e.g. very fresh
        # scan, MV not yet refreshed).  Reading dq_runs is at least an
        # upper bound on what we'll show.
        try:
            unique_fail = int(filt["failed_count"].max())
        except Exception:
            unique_fail = 0

    total_dq = _cached_count_filtered(sel_table, col_f, dim_f, _t)
    ts = str(filt["run_timestamp"].iloc[0])[:16] if "run_timestamp" in filt.columns else "—"

    # Pills per attribute
    col_sum = (filt.groupby("column_name", as_index=False)
               .agg(e=("failed_count", "max"), t=("total_count", "first"))
               .sort_values("e", ascending=False))
    pills = "&nbsp;".join(
        f'<span style="background:#FEF2F2;color:#991B1B;border:1px solid #FECACA;'
        f'padding:2px 8px;font-size:0.72rem;font-weight:600;border-radius:4px;">'
        f'{r["column_name"]} {int(r["e"])}/{int(r["t"])}</span>'
        for _, r in col_sum.iterrows()
    )

    st.markdown(
        f"<div style='font-size:0.8rem;color:#6B7280;margin:10px 0 6px;'>"
        f"Scan : <b>{ts}</b> · <b>{unique_fail}</b> ligne(s) en échec"
        f"<div style='margin-top:6px;'>{pills}</div></div>",
        unsafe_allow_html=True,
    )

    if total_dq == 0:
        st.warning("Des échecs détectés mais aucune ligne enregistrée. Relancez un scan.")
        return

    # 4. Preview
    fr_prev = _cached_preview_rows(sel_table, col_f, dim_f, _FETCH_LIMIT, _t)
    if fr_prev.empty:
        st.info("Aucun résultat pour ces filtres.")
        return

    prev_fail = _build_pk_fail_info(fr_prev)
    prev_pks  = list(prev_fail.keys())
    if not prev_pks:
        st.info("Aucun identifiant de ligne disponible.")
        return

    source_df = _get_source_df(sel_table)
    if source_df.empty:
        st.warning(f"Fichier source introuvable pour **{sel_table}**.")
        return

    prev_src = _resolve_source_rows(source_df, prev_pks)
    if prev_src.empty:
        st.warning("Identifiants introuvables dans le fichier source. Relancez un scan.")
        return

    disp_map = _rekey_fail_info(prev_src, prev_fail)

    # Legend + table
    st.html(_html_legend())
    st.markdown(
        f"<div style='font-size:0.75rem;color:#6B7280;margin:0 0 4px;'>"
        f"Aperçu des lignes en échec</div>",
        unsafe_allow_html=True,
    )
    st.html(_render_html_table(prev_src.head(_PREVIEW_ROWS), disp_map))

    # 5. Export
    st.markdown("<div style='margin-top:14px;'></div>", unsafe_allow_html=True)

    exp_req  = _sk(kp, "exp_req")
    exp_data = _sk(kp, "exp_data")
    exp_sig  = _sk(kp, "exp_sig")
    cur_sig  = f"{sel_table}|{col_f}|{dim_f}"

    if st.session_state.get(exp_sig) != cur_sig:
        st.session_state.pop(exp_req, None)
        st.session_state.pop(exp_data, None)
        st.session_state[exp_sig] = cur_sig

    col_btn, col_info2 = st.columns([3, 5])
    

    with col_btn:
        if not st.session_state.get(exp_req, False):
            if st.button("Exporter Excel", key=_sk(kp, "exp_btn"), use_container_width=True):
                st.session_state[exp_req] = True
                st.rerun()
        else:
            if exp_data not in st.session_state:
                with st.spinner("Génération de l'export Excel…"):
                    fr_all = _cached_all_rows(sel_table, col_f, dim_f, _t)
                    st.session_state[exp_data] = _build_excel(source_df, fr_all, sel_table, engine)

            xlsx = st.session_state.get(exp_data, b"")
            if xlsx:
                st.download_button(
                    "⬇ Télécharger Excel",
                    data=xlsx,
                    file_name=f"lignes_echec_{sel_table}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=_sk(kp, "exp_dl"),
                    use_container_width=True,
                )
            else:
                st.info("Aucune ligne source à exporter.")

            if st.button("✕ Annuler", key=_sk(kp, "exp_cancel")):
                st.session_state.pop(exp_req, None)
                st.session_state.pop(exp_data, None)
                st.rerun()