
import io
from datetime import datetime

import pandas as pd
import streamlit as st
import plotly.graph_objects as go

from src.db.repository import DQRepository
from src.core.engine import DQEngine
from src.core.dimension_translations import DIMENSION_TRANSLATION

# Configure pandas to allow large dataframes with Styler
pd.set_option("styler.render.max_elements", 2000000)


# ── Styled Excel export ──────────────────────────────────────────────────────
# Color palette mirrors the UI styling (_ecart_style / _sev_style / _status_style):
#   • red on light red:    FAIL / critical / écart < -5
#   • amber on light amber: WARN / warning / écart in [-5, 0)
#   • neutral / no fill:    PASS / info / écart ≥ 0
# Hex codes match the CSS used in the Streamlit dataframe styler so the
# downloaded workbook looks identical to what's on screen.
_XL_RED_BG     = "FEF2F2"
_XL_RED_FG     = "DC2626"
_XL_AMBER_BG   = "FFFBEB"
_XL_AMBER_FG   = "D97706"
_XL_HEADER_BG  = "1E3A5F"   # dark blue header (matches existing exports)
_XL_HEADER_FG  = "FFFFFF"
_XL_BORDER     = "E5E7EB"


def _build_anomalies_summary_xlsx(df_summary: pd.DataFrame, domain: str) -> bytes:
    """Build a styled .xlsx file for the 'Récapitulatif des règles par attribut'.

    Mirrors the colour conventions of the UI table so the export is visually
    consistent with what the user sees on screen:

      • Statut       : red bg if FAIL, amber bg if WARN, plain otherwise
      • Sévérité     : red bg if critical, amber bg if warning
      • Écart (pp)   : red if < -5, amber if < 0
      • Score / Seuil : right-aligned, formatted as percentages
      • Échecs / Lignes évaluées : right-aligned thousands separator
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Récapitulatif"

    # Reusable styles
    _thin = Side(border_style="thin", color=_XL_BORDER)
    _border = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
    _header_font = Font(bold=True, color=_XL_HEADER_FG, size=11, name="Calibri")
    _header_fill = PatternFill("solid", fgColor=_XL_HEADER_BG)
    _hdr_align = Alignment(horizontal="left", vertical="center", wrap_text=True)
    _left_align = Alignment(horizontal="left", vertical="center", wrap_text=False)
    _right_align = Alignment(horizontal="right", vertical="center")
    _center_align = Alignment(horizontal="center", vertical="center")

    _red_fill   = PatternFill("solid", fgColor=_XL_RED_BG)
    _amber_fill = PatternFill("solid", fgColor=_XL_AMBER_BG)
    _red_font   = Font(bold=True, color=_XL_RED_FG, name="Calibri", size=10)
    _amber_font = Font(bold=True, color=_XL_AMBER_FG, name="Calibri", size=10)
    _plain_font = Font(color="111827", name="Calibri", size=10)

    # ── Banner row ────────────────────────────────────────────────────────
    banner = (
        f"Récapitulatif des règles par attribut · "
        f"Domaine : {domain or '—'} · "
        f"Généré le {datetime.now().strftime('%d/%m/%Y %H:%M')}"
    )
    ncols = len(df_summary.columns)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    bc = ws.cell(row=1, column=1, value=banner)
    bc.fill = _header_fill
    bc.font = Font(bold=True, color=_XL_HEADER_FG, size=12, name="Calibri")
    bc.alignment = _center_align
    ws.row_dimensions[1].height = 26

    # ── Header row ────────────────────────────────────────────────────────
    headers = list(df_summary.columns)
    for ci, h in enumerate(headers, 1):
        c = ws.cell(row=2, column=ci, value=str(h))
        c.fill = _header_fill
        c.font = _header_font
        c.alignment = _hdr_align
        c.border = _border
    ws.row_dimensions[2].height = 28

    # ── Data rows ─────────────────────────────────────────────────────────
    # Numeric columns are written as numbers + display formatted, so users can
    # still sort/filter in Excel.
    pct_cols     = {"Score", "Seuil"}
    pp_cols      = {"Écart (pp)"}
    int_cols     = {"Échecs", "Lignes évaluées"}
    status_col   = "Statut"
    severity_col = "Sévérité"

    for ri, (_, row) in enumerate(df_summary.iterrows(), start=3):
        for ci, h in enumerate(headers, 1):
            val = row[h]
            cell = ws.cell(row=ri, column=ci)
            cell.border = _border
            cell.font = _plain_font

            if pd.isna(val):
                cell.value = "—"
                cell.alignment = _center_align
                continue

            # Score / Seuil : numeric % with one decimal for Score, no decimal for Seuil
            if h in pct_cols:
                try:
                    cell.value = float(val) / 100.0  # store as fraction
                    cell.number_format = "0.0%" if h == "Score" else "0%"
                    cell.alignment = _right_align
                except Exception:
                    cell.value = val
                    cell.alignment = _right_align
                continue

            # Écart (pp): signed, 1 decimal, red if < -5, amber if < 0
            if h in pp_cols:
                try:
                    fv = float(val)
                    cell.value = fv
                    cell.number_format = "+0.0;-0.0;0.0"
                    cell.alignment = _right_align
                    if fv < -5:
                        cell.fill = _red_fill
                        cell.font = _red_font
                    elif fv < 0:
                        cell.fill = _amber_fill
                        cell.font = _amber_font
                except Exception:
                    cell.value = val
                    cell.alignment = _right_align
                continue

            # Échecs / Lignes évaluées : integer with thousands separator
            if h in int_cols:
                try:
                    cell.value = int(val)
                    cell.number_format = "#,##0"
                    cell.alignment = _right_align
                except Exception:
                    cell.value = val
                    cell.alignment = _right_align
                continue

            # Statut : red for FAIL, amber for WARN
            if h == status_col:
                sval = str(val).upper()
                cell.value = sval
                cell.alignment = _center_align
                if sval == "FAIL":
                    cell.fill = _red_fill
                    cell.font = _red_font
                elif sval == "WARN":
                    cell.fill = _amber_fill
                    cell.font = _amber_font
                continue

            # Sévérité : red for critical, amber for warning
            if h == severity_col:
                sval = str(val).lower()
                cell.value = sval
                cell.alignment = _center_align
                if sval == "critical":
                    cell.fill = _red_fill
                    cell.font = _red_font
                elif sval == "warning":
                    cell.fill = _amber_fill
                    cell.font = _amber_font
                continue

            # Default text columns (Table, Attribut, Dimension)
            cell.value = str(val)
            cell.alignment = _left_align

    # ── Column widths (tuned to typical content lengths) ──────────────────
    width_map = {
        "Table":            28,
        "Attribut":         44,
        "Dimension":        14,
        "Score":            10,
        "Seuil":            10,
        "Écart (pp)":       12,
        "Échecs":           12,
        "Lignes évaluées":  16,
        "Statut":           10,
        "Sévérité":         12,
    }
    for ci, h in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(ci)].width = width_map.get(h, 18)

    # Freeze header row and enable auto-filter
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:{get_column_letter(ncols)}{ws.max_row}"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _safe_get(row, col, default="—"):
    """Safely get a value from a row."""
    val = row.get(col, default)
    if not isinstance(val, str) and pd.isna(val):
        return default
    return val if val != "" else default


def render_vue_anomalies(
    repo: DQRepository, 
    engine: DQEngine, 
    domain: str,
    pre_filtered_data: pd.DataFrame | None = None
) -> None:
    """
    Render Vue Anomalies page with two main sections:
    1. Rule summary tables (Récapitulatif des règles par attribut)
    
    Args:
        repo: DQRepository instance
        engine: DQEngine instance
        domain: Domain name
        pre_filtered_data: Already filtered data from parent filters (optional)
    """
    scan_svc = st.session_state["scan_result_svc"]
    
    # Page header
    
    
    st.markdown("<br>", unsafe_allow_html=True)
    
    # Use pre-filtered data if provided, otherwise fetch and filter
    if pre_filtered_data is not None and not pre_filtered_data.empty:
        df_all = pre_filtered_data.copy()
    else:
        # Fetch latest scan data
        df_all = scan_svc.get_latest()
        if df_all.empty:
            st.warning("⚠ Aucune donnée de scan disponible. Veuillez lancer un scan pour voir les résultats.")
            return
        
        # Merge with table metadata for filtering
        tables_meta = engine.get_tables_metadata()
        if tables_meta is not None and not tables_meta.empty:
            meta_cols = [c for c in ["domain", "sub_domain", "data_object", "source", "zone"]
                         if c in tables_meta.columns]
            if meta_cols:
                merge_keys = ["table_name", "zone"] if "zone" in tables_meta.columns else ["table_name"]
                extra = [c for c in meta_cols if c not in merge_keys]
                meta_slim = tables_meta[merge_keys + extra].drop_duplicates(subset=merge_keys)
                df_all = df_all.merge(meta_slim, on=merge_keys, how="left", suffixes=("", "_meta"))
        
        # Filter by domain
        if domain != "All" and "domain" in df_all.columns:
            df_all = df_all[df_all["domain"] == domain]
    
    if df_all.empty:
        st.warning(f"Aucune donnée disponible pour le domaine '{domain}'.")
        return
    
    threshold_map = engine.get_threshold_map()
    
    rules_dimensions = set(threshold_map.keys())
    dims_in_rules = {dim for (tbl, col, dim) in rules_dimensions}
    dims_in_data = set(df_all["dimension"].dropna().unique())
    missing_dims = dims_in_rules - dims_in_data
    
    if missing_dims:
        st.info(
            f""
            f"**{', '.join(sorted(missing_dims))}**. "
            f""
        )
    
    # VUE ANOMALIES SPECIFIC FILTERS
    
    st.markdown(
        "<div style='font-size:0.68rem;font-weight:700;color:#6B7280;text-transform:uppercase;"
        "letter-spacing:0.08em;margin:12px 0 8px;border-left:2px solid #DC2626;padding-left:10px;'>"
        "Filtres Vue Anomalies</div>",
        unsafe_allow_html=True
    )
    
    fc1, fc2, fc3 = st.columns(3)
    
    # Build filter options from df_all BEFORE applying Vue Anomalies filters
    # This prevents the filter cascade issue where selecting one filter hides options in others
    all_available_severities = sorted(df_all["severity"].dropna().unique().tolist())
    all_available_statuses = sorted(df_all["status"].dropna().unique().tolist())
    all_available_attributes = sorted(df_all["column_name"].dropna().unique().tolist())
    
    filtered_data = df_all.copy()
    
    # Filter 1: Severity
    with fc1:
        selected_severities = st.multiselect(
            "Sévérité :",
            options=all_available_severities,
            default=all_available_severities,
            key=f"anomalies_severity_filter_{domain}",
            placeholder="Toutes les sévérités"
        )
    if selected_severities:
        filtered_data = filtered_data[filtered_data["severity"].isin(selected_severities)]
    
    # Filter 2: Status
    with fc2:
        selected_statuses = st.multiselect(
            "Statut :",
            options=all_available_statuses,
            default=all_available_statuses,  # Show ALL statuses by default (PASS, WARN, FAIL)
            key=f"anomalies_status_filter_{domain}",
            placeholder="Tous les statuts"
        )
    if selected_statuses:
        filtered_data = filtered_data[filtered_data["status"].isin(selected_statuses)]
    
    # Filter 3: Attribut (column_name)
    with fc3:
        selected_attributes = st.multiselect(
            "Attribut :",
            options=all_available_attributes,
            default=all_available_attributes,
            key=f"anomalies_attribute_filter_{domain}",
            placeholder="Tous les attributs"
        )
    if selected_attributes:
        filtered_data = filtered_data[filtered_data["column_name"].isin(selected_attributes)]
    
    st.markdown("<br>", unsafe_allow_html=True)
    
    # Apply anomalies data (only failures and warnings by default from status filter)
    anomalies_data = filtered_data.copy()
    
    if anomalies_data.empty:
        st.success("✅ Aucune anomalie détectée avec les filtres sélectionnés !")
        return
    
    
    # Count distinct rules in filtered data
    _nb_regles = len(anomalies_data.drop_duplicates(
        subset=["table_name", "column_name", "dimension", "rule_type"]
    ))
    
    st.markdown(
        f"<div style='font-size:0.9rem;font-weight:700;color:#111827;margin:24px 0 12px;"
        f"border-bottom:2px solid #DC2626;padding-bottom:8px;display:flex;"
        f"align-items:center;gap:10px;'>"
        f"Récapitulatif des règles par attribut"
        f"<span style='font-size:0.72rem;font-weight:600;background:#FEF2F2;color:#DC2626;"
        f"padding:2px 10px;border:1px solid #FECACA;'>"
        f"{_nb_regles} règle(s) évaluée(s)</span></div>",
        unsafe_allow_html=True
    )
    
    # IMPORTANT: Deduplicate by (table, column, dimension, rule_type) to show ALL rules
    # Don't just use (table, column, dimension) or you'll lose multiple rules on same column
    data_dedup = anomalies_data.sort_values("pass_ratio").drop_duplicates(
        subset=["table_name", "column_name", "dimension", "rule_type"], keep="first"
    )
    
    rows = []
    # Column header per table — what the aggregated count actually counts.
    # Mirrors engine._PARENT_DOC_COLUMN in user-facing FR.
    _AGG_HEADER: dict[str, str] = {
        "PURCHASE_REQ_2026":            "Anomalies par PR",
        "RFQ":                          "Anomalies par PD",
        "Rapport_Detail_participation": "Anomalies par événement",
    }
    for _, r in data_dedup.iterrows():
        tbl = r["table_name"]
        col = r.get("column_name", "—")
        dim = r.get("dimension", "—")
        rule_type = r.get("rule_type", "—")
        score = r["pass_ratio"] * 100 if pd.notna(r.get("pass_ratio")) else 0.0

        thr = threshold_map.get((tbl, col, dim))
        if thr is None:
            for (t, c, d), v in threshold_map.items():
                if t == tbl and c.lower() == col.lower() and d == dim:
                    thr = v
                    break

        gap = (score - thr * 100) if thr is not None else None

        # Traduire la dimension de l'anglais au français pour l'affichage
        dim_fr = DIMENSION_TRANSLATION.get(dim, dim)

        # ── Aggregated distinct anomalies per parent document ─────────
        # Per the user's request: count DISTINCT failing parent documents
        # (PR for PURCHASE_REQ_2026, PD for RFQ, event ID for RFP).
        # Example: Requisitioner / Completeness has 302 failing line-items
        # but they belong to only 11 distinct Purchase Requests → show 11.
        # Query only when there's at least one failure.
        failed_n = int(r.get("failed_count", 0)) if pd.notna(r.get("failed_count")) else 0
        agg_count: int | str = "—"
        if failed_n > 0:
            try:
                agg_count = scan_svc.count_distinct_parent_docs(
                    tbl, column_name=col, dimension=dim
                )
                if not agg_count:
                    agg_count = "—"
            except Exception:
                agg_count = "—"

        rows.append({
            "Table": tbl,
            "Attribut": col,
            "Dimension": dim_fr,
            "Score": score,
            "Seuil": thr * 100 if thr is not None else None,
            "Écart (pp)": gap,
            "Échecs": failed_n,
            # Total now carries the SCOPED evaluated count (set by the
            # engine using _SCOPE_COUNT_SQL) — e.g. 499 for PR, 46951
            # for RFQ, 53140 for RFP — not the raw row count.
            "Lignes évaluées": int(r.get("total_count", 0)) if pd.notna(r.get("total_count")) else 0,
            "Statut": r.get("status", "—"),
            "Sévérité": r.get("severity", "—"),
        })
    
    df_summary = pd.DataFrame(rows)
    
    # Format display
    display = df_summary.copy()
    display["Score"] = display["Score"].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "—")
    display["Seuil"] = display["Seuil"].apply(lambda x: f"{x:.0f}%" if pd.notna(x) and x is not None else "—")
    display["Écart (pp)"] = display["Écart (pp)"].apply(
        lambda x: f"{x:+.1f}" if pd.notna(x) and x is not None else "—"
    )
    
    def _ecart_style(val):
        try:
            v = float(str(val).replace("+", ""))
            if v < -5:
                return "background-color:#FEF2F2; color:#DC2626; font-weight:600;"
            if v < 0:
                return "background-color:#FFFBEB; color:#D97706; font-weight:600;"
        except Exception:
            pass
        return ""
    
    def _sev_style(val):
        return {
            "critical": "background-color:#FEF2F2; color:#DC2626; font-weight:600;",
            "warning": "background-color:#FFFBEB; color:#D97706; font-weight:600;",
        }.get(str(val).lower(), "")
    
    def _status_style(val):
        return {
            "FAIL": "background-color:#FEF2F2; color:#DC2626; font-weight:600;",
            "WARN": "background-color:#FFFBEB; color:#D97706; font-weight:600;",
        }.get(str(val).upper(), "")
    
    # Display the summary table with styling
    st.dataframe(
        display.style
            .applymap(_ecart_style, subset=["Écart (pp)"])
            .applymap(_sev_style, subset=["Sévérité"])
            .applymap(_status_style, subset=["Statut"]),
        use_container_width=True,
        hide_index=True,
        height=min(400, 80 + len(display) * 38)
    )
    
    # Download button for summary — Excel with the same colour coding as
    # the on-screen table (FAIL/critical → red, WARN/warning → amber, etc.)
    try:
        xlsx_bytes = _build_anomalies_summary_xlsx(df_summary, domain)
        st.download_button(
            "⬇ Exporter récapitulatif Excel",
            xlsx_bytes,
            file_name=f"anomalies_summary_{domain}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_summary_xlsx",
        )
    except Exception as e:
        # Defensive fallback: if openpyxl is unavailable for any reason,
        # fall back to CSV so the page never breaks for the user.
        st.warning(f"Export Excel indisponible ({e}); export CSV proposé à la place.")
        st.download_button(
            "⬇ Exporter récapitulatif CSV",
            df_summary.to_csv(index=False).encode(),
            file_name=f"anomalies_summary_{domain}.csv",
            mime="text/csv",
            key="download_summary",
        )
