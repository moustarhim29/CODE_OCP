"""
DQ Suite - PO Items - Streamlit Dashboard
3 pages: Overview KPIs, Results Table, Drill-down by Dimension.
"""

import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
import plotly.express as px
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent))

CACHE_FILE = Path(os.environ.get("DQ_CACHE_FILE", "dq_results_cache.csv"))

st.set_page_config(
    page_title="DQ Suite — PO Items",
    page_icon="📊",
    layout="wide",
)

STATUS_COLORS = {"PASS": "#22c55e", "FAIL": "#ef4444", "SKIPPED": "#9ca3af"}
ROW_COLORS = {"PASS": "#f0fdf4", "FAIL": "#fef2f2", "SKIPPED": "#f9fafb"}


# ── Data loading ──────────────────────────────────────────────────────────────

@st.cache_data(ttl=60)
def load_data() -> pd.DataFrame:
    """Load results from PostgreSQL, falling back to CSV cache."""
    try:
        from db.pg_loader import get_connection, fetch_latest_run
        conn = get_connection()
        df = fetch_latest_run(conn)
        conn.close()
        if not df.empty:
            return df
    except Exception:
        pass

    if CACHE_FILE.exists():
        df = pd.read_csv(CACHE_FILE)
        # Normalise column names from CSV (run_all_dq stores 'column', DB stores 'column_name')
        if "column" in df.columns and "column_name" not in df.columns:
            df = df.rename(columns={"column": "column_name"})
        return df

    return pd.DataFrame()


# ── Sidebar ───────────────────────────────────────────────────────────────────

st.sidebar.title("DQ — PO Items")
page = st.sidebar.radio(
    "Page",
    ["Overview", "Results Table", "Drill-down by Dimension"],
    index=0,
)

if st.sidebar.button("Refresh data"):
    st.cache_data.clear()
    st.rerun()

# ── Load ─────────────────────────────────────────────────────────────────────

df = load_data()

if df.empty:
    st.warning(
        "No results found. Run `python run_all_dq.py` first, "
        "or make sure PostgreSQL / CSV cache is accessible."
    )
    st.stop()

# Ensure column_name column exists
if "column_name" not in df.columns and "column" in df.columns:
    df = df.rename(columns={"column": "column_name"})

# ── Page 1 — Overview ────────────────────────────────────────────────────────

if page == "Overview":
    st.title("DQ Suite — PO Items — Overview")

    run_id = df["run_id"].max() if "run_id" in df.columns else "N/A"
    st.caption(f"Last run: **{run_id}**")

    total = len(df)
    passed = (df["status"] == "PASS").sum()
    failed = (df["status"] == "FAIL").sum()
    skipped = (df["status"] == "SKIPPED").sum()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total rules", total)
    c2.metric("PASS ✅", int(passed), delta=None)
    c3.metric("FAIL ❌", int(failed), delta=None)
    c4.metric("SKIPPED ⏭️", int(skipped), delta=None)

    # Colour the metric borders via markdown trick
    st.markdown(
        f"""<style>
        div[data-testid="metric-container"]:nth-child(2) {{border-left: 4px solid {STATUS_COLORS['PASS']}}}
        div[data-testid="metric-container"]:nth-child(3) {{border-left: 4px solid {STATUS_COLORS['FAIL']}}}
        div[data-testid="metric-container"]:nth-child(4) {{border-left: 4px solid {STATUS_COLORS['SKIPPED']}}}
        </style>""",
        unsafe_allow_html=True,
    )

    st.divider()

    # Pie chart
    pie_df = pd.DataFrame({
        "Status": ["PASS", "FAIL", "SKIPPED"],
        "Count": [int(passed), int(failed), int(skipped)],
    })
    fig = px.pie(
        pie_df,
        names="Status",
        values="Count",
        color="Status",
        color_discrete_map=STATUS_COLORS,
        title="Rule Results Distribution",
        hole=0.45,
    )
    fig.update_traces(textinfo="label+value+percent")
    st.plotly_chart(fig, use_container_width=True)


# ── Page 2 — Results Table ───────────────────────────────────────────────────

elif page == "Results Table":
    st.title("DQ Suite — PO Items — Results Table")

    # Filters
    col1, col2, col3 = st.columns(3)
    dims = sorted(df["dimension"].dropna().unique().tolist())
    statuses = sorted(df["status"].dropna().unique().tolist())
    sources = sorted(df["source"].dropna().unique().tolist()) if "source" in df.columns else []

    sel_dims = col1.multiselect("Dimension", dims, default=dims)
    sel_statuses = col2.multiselect("Status", statuses, default=statuses)
    sel_sources = col3.multiselect("Source", sources, default=sources) if sources else []

    mask = df["dimension"].isin(sel_dims) & df["status"].isin(sel_statuses)
    if sel_sources and "source" in df.columns:
        mask &= df["source"].isin(sel_sources)
    filtered = df[mask].copy()

    display_cols = [
        c for c in ["rule_id", "dimension", "column_name", "description",
                     "total_rows", "fail_count", "pass_pct", "status", "source"]
        if c in filtered.columns
    ]

    def _row_color(row):
        color = ROW_COLORS.get(row.get("status", ""), "")
        return [f"background-color: {color}"] * len(row)

    st.dataframe(
        filtered[display_cols].style.apply(_row_color, axis=1),
        use_container_width=True,
        height=600,
    )
    st.caption(f"Showing {len(filtered)} of {len(df)} rules")


# ── Page 3 — Drill-down by Dimension ─────────────────────────────────────────

elif page == "Drill-down by Dimension":
    st.title("DQ Suite — PO Items — Drill-down by Dimension")

    dimensions = sorted(df["dimension"].dropna().unique().tolist())

    for dim in dimensions:
        dim_df = df[df["dimension"] == dim].copy()
        fail_df = dim_df[dim_df["status"] != "SKIPPED"].copy()

        if fail_df.empty:
            continue

        st.subheader(f"Dimension: {dim}")

        fig = px.bar(
            fail_df.sort_values("fail_count", ascending=False),
            x="rule_id",
            y="fail_count",
            color="status",
            color_discrete_map=STATUS_COLORS,
            title=f"Fail count per rule — {dim}",
            labels={"rule_id": "Rule ID", "fail_count": "Failing rows"},
            text="fail_count",
        )
        fig.update_traces(textposition="outside")
        fig.update_layout(showlegend=True, xaxis_tickangle=-30)
        st.plotly_chart(fig, use_container_width=True)
        st.divider()
