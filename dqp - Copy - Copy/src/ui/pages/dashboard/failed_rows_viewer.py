
from __future__ import annotations

import os
import math
import pandas as pd
import streamlit as st

from src.db.repository import DQRepository
from src.core.dimension_translations import DIMENSION_TRANSLATION

_PAGE_SIZE = 50          # lignes source affichées par page Streamlit

# Engine-side null sentinel — see src/core/engine.py NULL_SENTINEL.
NULL_SENTINEL = "__DQ_NULL__"

# Engine-emitted nulls (used when interpreting dq_failed_rows.row_value).
# Deliberately MINIMAL — does NOT include "none" / "None" / "nan" because
# those may be legitimate string data values.
_NULL_STRINGS = {NULL_SENTINEL, ""}

# Display-time emptiness check (used when rendering SOURCE cells loaded
# from CSV/XLSX through pandas, which converts true empties to NaN →
# "nan" via str()).  Only used for cosmetic "(vide)" substitution, never
# for matching engine values to source values.
_DISPLAY_EMPTY = {NULL_SENTINEL, "nan", "NaT", "<NA>", ""}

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
                        # Prefer xlsx over csv when both exist
                        if tname not in _SOURCE_FILE_MAP or ext in (".xlsx", ".xls"):
                            _SOURCE_FILE_MAP[tname] = os.path.join(folder, fname)
    except Exception:
        pass


def _source_path(table_name: str) -> str | None:
    _build_source_map()
    return _SOURCE_FILE_MAP.get(table_name)


def _load_source_rows_by_pks(
    table_name: str,
    int_pks: list[int],
) -> pd.DataFrame:
    """Load only the rows at the given integer indices from the source file.

    Uses DuckDB with a row_number window to avoid loading the whole file
    into memory (critical for 18MB+ xlsx files).
    Returns all original columns plus a '_row_index' column.
    """
    if not int_pks:
        return pd.DataFrame()

    path = _source_path(table_name)
    if not path:
        return pd.DataFrame()

    # DuckDB can read CSVs natively and xlsx via the spatial/excel extension.
    # For xlsx files we fall back to openpyxl via pandas but with iloc (faster
    # than full Styler). For CSV we use DuckDB for maximum speed.
    is_csv = path.endswith(".csv")

    if is_csv:
        return _load_csv_rows_duckdb(path, int_pks)
    else:
        return _load_excel_rows_pandas(path, int_pks)


def _load_csv_rows_duckdb(path: str, int_pks: list[int]) -> pd.DataFrame:
    """Read specific rows from a CSV using DuckDB row_number — no full load."""
    try:
        import duckdb
        rn_list = ", ".join(str(i + 1) for i in sorted(int_pks))
        conn = duckdb.connect()
        df = conn.execute(
            f"SELECT * FROM ("
            f"  SELECT *, ROW_NUMBER() OVER () AS __rn "
            f"  FROM read_csv_auto('{path}')"
            f") t WHERE __rn IN ({rn_list})"
        ).fetchdf()
        conn.close()
        if df.empty:
            return pd.DataFrame()
        # Map __rn back to 0-based pandas index
        rn_to_pk = {i + 1: i for i in sorted(int_pks)}
        df["_row_index"] = df["__rn"].map(rn_to_pk).astype(str)
        df = df.drop(columns=["__rn"])
        # Put _row_index first
        cols = ["_row_index"] + [c for c in df.columns if c != "_row_index"]
        return df[cols]
    except Exception:
        # DuckDB fallback: pandas with iloc
        return _load_csv_rows_pandas(path, int_pks)


def _load_csv_rows_pandas(path: str, int_pks: list[int]) -> pd.DataFrame:
    """Pandas fallback for CSV when DuckDB is unavailable."""
    try:
        src = pd.read_csv(path, dtype=str)
        valid = [i for i in int_pks if 0 <= i < len(src)]
        if not valid:
            return pd.DataFrame()
        rows = src.iloc[valid].copy()
        rows.insert(0, "_row_index", [str(i) for i in valid])
        return rows
    except Exception:
        return pd.DataFrame()


def _load_excel_rows_pandas(path: str, int_pks: list[int]) -> pd.DataFrame:
    """Load specific rows from an xlsx/xls via pandas iloc.

    openpyxl read_only=True + skiprows would be faster but iloc is simpler
    and correct. For files >10MB we warn but still proceed.
    """
    try:
        src = pd.read_excel(path, dtype=str)
        valid = [i for i in int_pks if 0 <= i < len(src)]
        if not valid:
            return pd.DataFrame()
        rows = src.iloc[valid].copy()
        rows.insert(0, "_row_index", [str(i) for i in valid])
        return rows
    except Exception:
        return pd.DataFrame()


def _render_source_table_html(
    source_rows: pd.DataFrame,
    failing_cols_per_row: dict[str, set[str]],
) -> str:
    """Build an HTML table showing source rows with failing cells highlighted.

    Avoids pandas Styler entirely — plain string concatenation is orders of
    magnitude faster for large tables.
    """
    if source_rows.empty:
        return "<p style='color:var(--color-text-secondary);font-size:13px;'>Aucune ligne source.</p>"

    cols = list(source_rows.columns)

    # Header
    header_cells = "".join(
        f"<th style='padding:6px 10px;text-align:left;font-size:11px;"
        f"font-weight:600;color:#6B7280;text-transform:uppercase;"
        f"letter-spacing:0.05em;border-bottom:1px solid #E5E7EB;"
        f"white-space:nowrap;background:#F9FAFB;'>{c}</th>"
        for c in cols
    )

    # Rows
    row_htmls = []
    for _, row in source_rows.iterrows():
        pk = str(row.get("_row_index", ""))
        bad_cols = failing_cols_per_row.get(pk, set())
        cells = []
        for col in cols:
            val = row.get(col, "")
            display = "(vide)" if str(val).strip() in _DISPLAY_EMPTY else str(val).strip()
            if col == "_row_index":
                cells.append(
                    f"<td style='padding:5px 10px;font-size:12px;"
                    f"color:#9CA3AF;border-bottom:1px solid #F3F4F6;"
                    f"white-space:nowrap;font-family:monospace;'>{display}</td>"
                )
            elif col in bad_cols:
                cells.append(
                    f"<td style='padding:5px 10px;font-size:12px;"
                    f"background:#FEF2F2;color:#DC2626;font-weight:600;"
                    f"border-bottom:1px solid #F3F4F6;"
                    f"white-space:nowrap;max-width:220px;"
                    f"overflow:hidden;text-overflow:ellipsis;"
                    f"' title='{display}'>{display}</td>"
                )
            else:
                cells.append(
                    f"<td style='padding:5px 10px;font-size:12px;"
                    f"color:#374151;border-bottom:1px solid #F3F4F6;"
                    f"white-space:nowrap;max-width:220px;"
                    f"overflow:hidden;text-overflow:ellipsis;"
                    f"' title='{display}'>{display}</td>"
                )
        row_htmls.append(f"<tr>{''.join(cells)}</tr>")

    rows_html = "".join(row_htmls)
    return (
        f"<div style='overflow-x:auto;border:1px solid #E5E7EB;border-radius:6px;'>"
        f"<table style='width:100%;border-collapse:collapse;font-family:sans-serif;'>"
        f"<thead><tr>{header_cells}</tr></thead>"
        f"<tbody>{rows_html}</tbody>"
        f"</table></div>"
    )


def _skey(key_prefix: str, table: str, field: str) -> str:
    """Deterministic session_state key scoped to table + prefix."""
    safe = table.replace(" ", "_").replace("/", "_")
    return f"frv_{key_prefix}_{safe}_{field}"


def render_failed_rows_viewer(
    fail_tables: list[str],
    data_f: pd.DataFrame,
    repo: DQRepository,
    key_prefix: str,
) -> None:
    """Render the 'Lignes en échec' section.

    Args:
        fail_tables:  Tables with FAIL/WARN status (already filtered by caller).
        data_f:       Full filtered DQ results DataFrame for context.
        repo:         DQRepository instance for direct DB queries.
        key_prefix:   Unique prefix for Streamlit widget keys.
    """
    if not fail_tables:
        return

    scan_svc = st.session_state["scan_result_svc"]

    st.markdown("##### Lignes en échec — vue source complète")
    st.markdown(
        "<div style='font-size:0.78rem;color:#6B7280;margin-bottom:12px;'>"
        "Sélectionnez une table pour visualiser les lignes source exactes "
        "(tous les attributs originaux). Les cellules en "
        "<span style='background:#FEF2F2;color:#DC2626;padding:1px 5px;"
        "font-size:0.72rem;font-weight:600;'>rouge</span> "
        "sont les valeurs en échec DQ."
        "</div>",
        unsafe_allow_html=True,
    )

    sel_key = f"frv_table_sel_{key_prefix}"
    selected_table = st.selectbox(
        "Table :", options=fail_tables, key=sel_key,
        label_visibility="collapsed",
        format_func=lambda t: f"📋 {t}",
    )
    if not selected_table:
        return

    # ── Per-table available filter values (from dq_failed_rows) ───────────────
    all_fr = scan_svc.get_failed_rows(selected_table, limit=2000)
    if all_fr.empty:
        tbl_results = data_f[data_f["table_name"] == selected_table]
        has_real_failures = (
            not tbl_results.empty
            and tbl_results.get("failed_count", pd.Series(dtype=float)).fillna(0).sum() > 0
        )
        if has_real_failures:
            st.warning(
                f"Failures détectés pour `{selected_table}` mais aucune ligne "
                "individuelle enregistrée. Relancez un scan."
            )
        else:
            st.info(f"Aucune ligne en échec pour `{selected_table}` — lancez un scan.")
        return

    # Gather filter options from what's actually in the DB
    avail_cols = sorted(all_fr["column_name"].dropna().unique().tolist())
    avail_dims_raw = sorted(all_fr["dimension"].dropna().unique().tolist())
    avail_dims_fr = [DIMENSION_TRANSLATION.get(d, d) for d in avail_dims_raw]
    dim_fr_to_en = {DIMENSION_TRANSLATION.get(d, d): d for d in avail_dims_raw}
    avail_sevs = sorted(all_fr["severity"].dropna().unique().tolist())

    ts  = str(all_fr["run_timestamp"].iloc[0])[:16] if "run_timestamp" in all_fr.columns else "—"
    rid = all_fr["run_id"].iloc[0] if "run_id" in all_fr.columns else "—"

    # Summary pills: column → count
    col_counts = all_fr.groupby("column_name").size().reset_index(name="n")
    pills = "&nbsp;&nbsp;".join(
        f'<span style="background:#FEF2F2;color:#991B1B;border:1px solid #FECACA;'
        f'padding:2px 8px;font-size:0.72rem;font-weight:600;">'
        f'{row["column_name"]} — {row["n"]}</span>'
        for _, row in col_counts.iterrows()
    )
    st.markdown(
        f'<div style="font-size:0.8rem;color:#6B7280;margin:4px 0 10px;">'
        f'Scan : <b>{ts}</b> · Run : <code style="font-size:0.75rem">{rid}</code>'
        f'<div style="margin-top:6px;">{pills}</div></div>',
        unsafe_allow_html=True,
    )

    with st.container():
        fc1, fc2, fc3, fc4 = st.columns([2, 2, 2, 1])
        with fc1:
            sel_col = st.selectbox(
                "Attribut", ["Tous"] + avail_cols,
                key=_skey(key_prefix, selected_table, "col"),
            )
        with fc2:
            sel_dim_fr = st.selectbox(
                "Dimension", ["Toutes"] + avail_dims_fr,
                key=_skey(key_prefix, selected_table, "dim"),
            )
        with fc3:
            sel_sev = st.selectbox(
                "Sévérité", ["Toutes"] + avail_sevs,
                key=_skey(key_prefix, selected_table, "sev"),
            )
        with fc4:
            st.markdown("<div style='height:27px'></div>", unsafe_allow_html=True)
            if st.button("↺ Reset", key=_skey(key_prefix, selected_table, "reset"),
                         use_container_width=True):
                for field in ("col", "dim", "sev", "page"):
                    k = _skey(key_prefix, selected_table, field)
                    if k in st.session_state:
                        del st.session_state[k]
                st.rerun()

    # Resolve filter values
    col_filter  = sel_col  if sel_col  != "Tous"   else None
    dim_filter_en = dim_fr_to_en.get(sel_dim_fr) if sel_dim_fr != "Toutes" else None
    sev_filter  = sel_sev  if sel_sev  != "Toutes" else None

    total = scan_svc.count_failed_rows_filtered(
        selected_table,
        column_name=col_filter,
        dimension=dim_filter_en,
        severity=sev_filter,
    )
    total_pages = max(1, math.ceil(total / _PAGE_SIZE))

    page_key = _skey(key_prefix, selected_table, "page")
    if page_key not in st.session_state:
        st.session_state[page_key] = 1
    # Clamp after filter changes
    st.session_state[page_key] = min(st.session_state[page_key], total_pages)
    current_page = st.session_state[page_key]
    offset = (current_page - 1) * _PAGE_SIZE

    export_label = "⬇ Exporter tout"
    if col_filter or dim_filter_en or sev_filter:
        export_label += " (filtrés)"
    export_label += " CSV"

    # We generate the CSV lazily only when the button is clicked
    @st.cache_data(ttl=120, show_spinner=False)
    def _get_export_csv(tbl, col, dim, sev):
        df = repo.get_all_failed_rows_for_export(
            tbl, column_name=col, dimension=dim, severity=sev
        )
        if df.empty:
            return b""
        return df.to_csv(index=False).encode()

    export_csv = _get_export_csv(selected_table, col_filter, dim_filter_en, sev_filter)

    bar_c1, bar_c2, bar_c3, bar_c4, bar_c5 = st.columns([1, 1, 3, 1, 2])
    with bar_c1:
        if st.button("← Préc.", key=_skey(key_prefix, selected_table, "prev"),
                     disabled=current_page <= 1, use_container_width=True):
            st.session_state[page_key] = current_page - 1
            st.rerun()
    with bar_c2:
        if st.button("Suiv. →", key=_skey(key_prefix, selected_table, "next"),
                     disabled=current_page >= total_pages, use_container_width=True):
            st.session_state[page_key] = current_page + 1
            st.rerun()
    with bar_c3:
        st.markdown(
            f"<div style='padding:8px 4px;font-size:0.78rem;color:#6B7280;'>"
            f"Page <b>{current_page}</b> / {total_pages} "
            f"— <b>{total}</b> ligne(s) en échec</div>",
            unsafe_allow_html=True,
        )
    with bar_c5:
        if export_csv:
            st.download_button(
                export_label,
                data=export_csv,
                file_name=f"echecs_{selected_table}.csv",
                mime="text/csv",
                key=_skey(key_prefix, selected_table, "export"),
                use_container_width=True,
            )

    fr_page = scan_svc.get_failed_rows_filtered(
        selected_table,
        column_name=col_filter,
        dimension=dim_filter_en,
        severity=sev_filter,
        offset=offset,
        limit=_PAGE_SIZE,
    )

    if fr_page.empty:
        st.info("Aucun résultat pour ces filtres.")
        return

    int_pks: list[int] = []
    failing_cols_per_row: dict[str, set[str]] = {}

    for _, frow in fr_page.iterrows():
        pk_raw = frow.get("row_pk", "")
        col_name = str(frow.get("column_name", ""))
        try:
            pk_int = int(str(pk_raw))
            if pk_int not in int_pks:
                int_pks.append(pk_int)
            pk_str = str(pk_int)
        except (ValueError, TypeError):
            pk_str = str(pk_raw)

        failing_cols_per_row.setdefault(pk_str, set()).add(col_name)

    source_rows = _load_source_rows_by_pks(selected_table, int_pks)

    if source_rows.empty:
        # Source file not found — fall back to DQ-only view
        st.warning(
            f"Fichier source introuvable pour `{selected_table}`. "
            "Affichage des données DQ uniquement."
        )
        _render_dq_only_table(fr_page)
        return

    st.markdown(
        f"<div style='font-size:0.75rem;color:#6B7280;margin:6px 0 4px;'>"
        f"<b>{len(source_rows)}</b> ligne(s) source · "
        f"<b>{source_rows.shape[1] - 1}</b> attributs originaux · "
        f"<span style='background:#FEF2F2;color:#991B1B;"
        f"padding:1px 6px;font-size:0.72rem;font-weight:600;'>"
        f"cellules rouges = échec DQ</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    html = _render_source_table_html(source_rows, failing_cols_per_row)
    st.html(html)


def _render_dq_only_table(fr: pd.DataFrame) -> None:
    """Minimal DQ view when source file is unavailable."""
    MAP = {
        "column_name":  "Attribut",
        "dimension":    "Dimension",
        "rule_type":    "Règle",
        "row_value":    "Valeur en échec",
        "error_reason": "Raison",
        "severity":     "Sévérité",
        "row_pk":       "# ligne",
    }
    disp_cols = [c for c in MAP if c in fr.columns]
    disp = fr[disp_cols].rename(columns=MAP).copy()

    if "Valeur en échec" in disp.columns:
        disp["Valeur en échec"] = [
            "(vide)" if str(v).strip() in _DISPLAY_EMPTY else str(v).strip()
            for v in disp["Valeur en échec"]
        ]
    if "Dimension" in disp.columns:
        disp["Dimension"] = [DIMENSION_TRANSLATION.get(str(d), str(d)) for d in disp["Dimension"]]

    st.dataframe(disp, use_container_width=True, hide_index=True,
                 height=min(80 + len(disp) * 38, 500))
