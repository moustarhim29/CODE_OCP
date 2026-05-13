
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.db.repository import DQRepository
from src.core.dimension_translations import DIMENSION_TRANSLATION

# Lazy-populated map: table_name → CSV path (built once per process)
_TABLE_CSV_MAP: dict = {}


def _build_csv_map() -> None:
    """Scan all zone folders and map table_name -> file path.
    Supports both .csv and .xlsx source files."""
    global _TABLE_CSV_MAP
    if _TABLE_CSV_MAP:
        return
    try:
        from src.config import Config
        base = Config.EXTRACTS_DIR
        for zone in ["bronze", "silver", "gold"]:
            folder = os.path.join(base, zone)
            if not os.path.isdir(folder):
                continue
            for fname in os.listdir(folder):
                for ext in (".csv", ".xlsx", ".xls"):
                    if fname.endswith(ext):
                        tname = fname[: -len(ext)]
                        if tname not in _TABLE_CSV_MAP or ext in (".xlsx", ".xls"):
                            _TABLE_CSV_MAP[tname] = os.path.join(folder, fname)
    except Exception:
        pass


def _read_source_file(path: str) -> pd.DataFrame:
    """Read a CSV or Excel source file preserving all original columns."""
    try:
        if path.endswith((".xlsx", ".xls")):
            return pd.read_excel(path, dtype=str)
        return pd.read_csv(path, dtype=str)
    except Exception:
        return pd.DataFrame()


def _load_source_rows(table_name: str, pks: list) -> pd.DataFrame:
    """Return complete original rows (all columns) for the given row PKs.

    row_pk stores the pandas integer index of the row in the source file.
    Uses .iloc[] to retrieve exact rows — no column-value guessing needed.
    Falls back to column-value matching for non-integer PKs.
    """
    _build_csv_map()
    path = _TABLE_CSV_MAP.get(table_name)
    if not path:
        return pd.DataFrame()

    src = _read_source_file(path)
    if src.empty:
        return pd.DataFrame()

    int_pks = []
    str_pks = []
    for p in pks:
        if p is None:
            continue
        try:
            int_pks.append(int(str(p)))
        except (ValueError, TypeError):
            str_pks.append(str(p))

    result_parts = []

    # Primary: iloc by integer row index (common case — GX stores pandas index)
    if int_pks:
        valid_idx = [i for i in int_pks if 0 <= i < len(src)]
        if valid_idx:
            rows = src.iloc[valid_idx].copy()
            rows.insert(0, "_row_index", [str(i) for i in valid_idx])
            result_parts.append(rows)

    # Fallback: column-value matching for non-integer PKs
    if str_pks:
        for col in src.columns:
            matched = src[src[col].astype(str).isin(str_pks)].copy()
            if not matched.empty:
                matched.insert(0, "_row_index", matched.index.astype(str))
                result_parts.append(matched)
                break

    if not result_parts:
        return pd.DataFrame()

    combined = pd.concat(result_parts, ignore_index=True)
    combined = combined.drop_duplicates(subset=["_row_index"])
    return combined


def render_failures(
    data: pd.DataFrame,
    threshold_map: dict,
    repo: DQRepository,
    key_prefix: str,
    zone_tables: list | None = None,
    selected_tables: list | None = None,
) -> None:
    """
    Full failure details block:
      - Rule summary table (all attributes, color-coded by severity gap)
      - Column-score evolution line chart
      - Per-table failed-row drill-down with DQ + source views
    """
    scan_svc = st.session_state["scan_result_svc"]
    all_tables    = zone_tables if zone_tables is not None else sorted(data["table_name"].unique().tolist())
    active_tables = selected_tables if selected_tables else all_tables
    data_f = data[data["table_name"].isin(active_tables)].copy()
    fails  = data_f[data_f["status"].isin(["FAIL", "WARN"])].copy()
    data_dedup = data_f.sort_values("pass_ratio").drop_duplicates(
        subset=["table_name", "column_name", "dimension"], keep="first"
    )
    rows = []
    for _, r in data_dedup.iterrows():
        tbl   = r["table_name"]
        col   = r.get("column_name", "—")
        dim   = r.get("dimension", "—")
        score = r["pass_ratio"] * 100 if pd.notna(r.get("pass_ratio")) else 0.0
        thr   = threshold_map.get((tbl, col, dim))
        # Fallback: if threshold not found by key, try case-insensitive lookup
        if thr is None:
            for (t, c, d), v in threshold_map.items():
                if t == tbl and c.lower() == col.lower() and d == dim:
                    thr = v
                    break
        gap   = (score - thr * 100) if thr is not None else None
        # Traduire la dimension de l'anglais au français
        dim_fr = DIMENSION_TRANSLATION.get(dim, dim)
        rows.append({
            "Table":      tbl,
            "Attribut":   col,
            "Dimension":  dim_fr,
            "Score":      score,
            "Seuil":      thr * 100 if thr is not None else None,
            "Écart (pp)": gap,
            "Échecs":     int(r.get("failed_count", 0)) if pd.notna(r.get("failed_count")) else 0,
            "Total":      int(r.get("total_count", 0)) if pd.notna(r.get("total_count")) else 0,
            "Statut":     r.get("status", "—"),
            "Sévérité":   r.get("severity", "—"),
        })

    df_f = pd.DataFrame(rows)

    if fails.empty:
        st.success("No failures ni avertissement détecté pour cette zone.")

    st.markdown("##### Récapitulatif des règles par attribut")
    display = df_f.copy()
    display["Score"]      = display["Score"].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "—")
    display["Seuil"]      = display["Seuil"].apply(lambda x: f"{x:.0f}%" if pd.notna(x) and x is not None else "—")
    display["Écart (pp)"] = display["Écart (pp)"].apply(
        lambda x: f"{x:+.1f}" if pd.notna(x) and x is not None else "—"
    )

    def _ecart_style(val):
        try:
            v = float(str(val).replace("+", ""))
            if v < -5: return "background-color:#FEF2F2; color:#DC2626;"
            if v < 0:  return "background-color:#FFFBEB; color:#D97706;"
        except Exception:
            pass
        return ""

    def _sev_style(val):
        return {
            "critical": "background-color:#FEF2F2; color:#DC2626;",
            "warning":  "background-color:#FFFBEB; color:#D97706;",
        }.get(str(val).lower(), "")

    st.dataframe(
        display.style
               .applymap(_ecart_style, subset=["Écart (pp)"])
               .applymap(_sev_style, subset=["Sévérité"]),
        use_container_width=True, hide_index=True,
    )
    col_hist = scan_svc.get_column_score_history(active_tables)
    st.markdown("<br>", unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("** Évolution du Score — par donnée**")
        if col_hist.empty or col_hist["run_timestamp"].nunique() < 2:
            st.info("Au moins 2 scans sont nécessaires pour afficher l'évolution.")
        else:
            col_hist["run_timestamp"] = pd.to_datetime(col_hist["run_timestamp"])
            col_hist["label"] = col_hist["table_name"] + " · " + col_hist["column_name"]
            all_col_labels = sorted(col_hist["label"].unique())
            sel_cols = st.multiselect(
                "Filtrer par donnée :",
                all_col_labels,
                default=all_col_labels[:min(6, len(all_col_labels))],
                key=f"col_filter_{key_prefix}",
            )
            filtered = col_hist[col_hist["label"].isin(sel_cols)] if sel_cols else col_hist
            palette  = px.colors.qualitative.Safe
            fig_evo  = go.Figure()
            for idx, lbl in enumerate(sorted(filtered["label"].unique())):
                d        = filtered[filtered["label"] == lbl].sort_values("run_timestamp")
                col_name = lbl.split(" · ")[-1]
                fig_evo.add_trace(go.Scatter(
                    x=d["run_timestamp"], y=d["score"],
                    mode="lines+markers", name=lbl,
                    line=dict(color=palette[idx % len(palette)], width=2.5),
                    marker=dict(size=6),
                    hovertemplate=f"<b>{col_name}</b><br>%{{x|%d %b}}<br>Score : %{{y:.1f}}%<extra></extra>",
                ))
            fig_evo.update_layout(
                yaxis=dict(range=[0, 105], ticksuffix="%"),
                xaxis_title=None, height=340,
                margin=dict(t=10, b=10, l=10, r=10),
                plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
                legend=dict(orientation="h", yanchor="bottom", y=-0.35),
            )
            st.plotly_chart(fig_evo, use_container_width=True, key=f"evo_col_{key_prefix}")

    st.markdown("<br>", unsafe_allow_html=True)
    if fails.empty:
        return

    fail_tables = sorted(data_f[data_f["status"].isin(["FAIL", "WARN"])]["table_name"].unique())
    if not fail_tables:
        return

    from src.ui.pages.dashboard.failed_rows_viewer import render_failed_rows_viewer
    render_failed_rows_viewer(
        fail_tables=fail_tables,
        data_f=data_f,
        repo=repo,
        key_prefix=key_prefix,
    )
