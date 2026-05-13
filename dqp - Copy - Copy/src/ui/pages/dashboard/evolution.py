
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from src.core.dimension_translations import DIMENSION_TRANSLATION

DIM_COLORS = {
    "Complétude": "#0054A6", "Validité": "#009639", "Cohérence": "#F59E0B",
    "Actualité":   "#EF4444", "Exactitude": "#8B5CF6", "Unicité":  "#06B6D4",
}


def render_evolution(
    history_df: pd.DataFrame,
    domain_tables: list,
    key_prefix: str,
    tables_meta: pd.DataFrame | None = None,
) -> None:
    """
    4 sub-tabs: Par Dimension | Par extraction | Par Sous-Domaine | Par Data Object.

    Uses (zone, table_name) as the composite key for lookup maps so that
    tables registered in multiple zones each get the correct sub_domain /
    data_object for their specific zone.
    """
    palette = px.colors.qualitative.Safe
    all_sub_domains: list  = []
    all_data_objects: list = []
    zone_tbl_sd_map:  dict = {}
    zone_tbl_obj_map: dict = {}
    all_zone_table_pairs: list = []

    if tables_meta is not None and not tables_meta.empty:
        _meta = tables_meta[tables_meta["table_name"].isin(domain_tables)].copy()
        for _, row in _meta.iterrows():
            tname = str(row.get("table_name", ""))
            zname = str(row.get("zone", "Bronze"))
            pair  = (zname, tname)
            if pair not in all_zone_table_pairs:
                all_zone_table_pairs.append(pair)
            if "sub_domain" in row and pd.notna(row["sub_domain"]):
                zone_tbl_sd_map[pair] = str(row["sub_domain"])
            if "data_object" in row and pd.notna(row["data_object"]):
                zone_tbl_obj_map[pair] = str(row["data_object"])
        if "sub_domain" in _meta.columns:
            all_sub_domains = sorted(_meta["sub_domain"].dropna().unique().tolist())
        if "data_object" in _meta.columns:
            all_data_objects = sorted(_meta["data_object"].dropna().unique().tolist())
    hist = history_df[history_df["table_name"].isin(domain_tables)].copy()
    if not hist.empty:
        hist["run_timestamp"] = pd.to_datetime(hist["run_timestamp"])
        # Traduire les dimensions de l'anglais au français
        hist["dimension"] = hist["dimension"].map(lambda d: DIMENSION_TRANSLATION.get(d, d))
        if "zone" not in hist.columns or hist["zone"].isna().all():
            zone_lookup = {t: z for (z, t) in all_zone_table_pairs}
            hist["zone"] = hist["table_name"].map(zone_lookup).fillna("Bronze")

    has_history = not hist.empty

    def _no_data_msg() -> None:
        st.info("Aucune donnée de scan disponible pour ce domaine.")

    def _make_fig(height: int = 360) -> go.Figure:
        fig = go.Figure()
        fig.update_layout(
            yaxis=dict(range=[0, 105], ticksuffix="%"),
            xaxis_title=None, height=height,
            margin=dict(t=10, b=10, l=10, r=10),
            plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=-0.4, font=dict(size=11)),
        )
        return fig

    def _series_mode(d: pd.DataFrame) -> str:
        return "lines+markers" if len(d) >= 2 else "markers"

    def _marker_size(d: pd.DataFrame) -> int:
        return 10 if len(d) == 1 else 7
    tab_labels = ["Par Dimension", "Par extraction"]
    if all_sub_domains:
        tab_labels.append("Par Sous-Domaine")
    if all_data_objects:
        tab_labels.append("Par Data Object")

    tabs    = st.tabs(tab_labels)
    tab_idx = 0
    with tabs[tab_idx]:
        tab_idx += 1
        if not has_history:
            _no_data_msg()
        else:
            agg = hist.groupby(["run_timestamp", "dimension"])["score"].mean().reset_index()
            fig = _make_fig()
            for dim in sorted(agg["dimension"].unique()):
                d = agg[agg["dimension"] == dim].sort_values("run_timestamp")
                fig.add_trace(go.Scatter(
                    x=d["run_timestamp"], y=d["score"],
                    mode=_series_mode(d), name=dim,
                    line=dict(color=DIM_COLORS.get(dim, "#888"), width=2.5),
                    marker=dict(size=_marker_size(d)),
                    hovertemplate=f"<b>{dim}</b><br>%{{x|%d %b}}<br>Score : %{{y:.1f}}%<extra></extra>",
                ))
            st.plotly_chart(fig, use_container_width=True, key=f"evo_dim_{key_prefix}")
    with tabs[tab_idx]:
        tab_idx += 1
        if not has_history:
            _no_data_msg()
        else:
            hist_t = hist.copy()
            hist_t["zone"] = hist_t["zone"].fillna("Bronze")
            zone_icons = {"Bronze": "", "Silver": "", "Gold": ""}
            hist_t["series_label"] = (
                hist_t["zone"].map(lambda z: zone_icons.get(z, z) + " " + z)
                + " · " + hist_t["table_name"]
            )
            scanned_series = set(hist_t["zone"] + " · " + hist_t["table_name"])
            unscanned = [
                f"{z} · {t}" for z, t in all_zone_table_pairs
                if f"{z} · {t}" not in scanned_series
            ]
            if unscanned:
                st.caption(f" Non scannés : {', '.join(sorted(unscanned))}")
            agg2 = hist_t.groupby(["run_timestamp", "series_label"])["score"].mean().reset_index()
            fig2 = _make_fig()
            for ci, series in enumerate(sorted(agg2["series_label"].unique())):
                d = agg2[agg2["series_label"] == series].sort_values("run_timestamp")
                fig2.add_trace(go.Scatter(
                    x=d["run_timestamp"], y=d["score"],
                    mode=_series_mode(d), name=series,
                    line=dict(color=palette[ci % len(palette)], width=2.5),
                    marker=dict(size=_marker_size(d)),
                    hovertemplate=f"<b>{series}</b><br>%{{x|%d %b}}<br>Score : %{{y:.1f}}%<extra></extra>",
                ))
            st.plotly_chart(fig2, use_container_width=True, key=f"evo_tbl_{key_prefix}")
    if all_sub_domains:
        with tabs[tab_idx]:
            tab_idx += 1
            if not has_history:
                _no_data_msg()
            else:
                sd_hist = hist.copy()
                sd_hist["zone"] = sd_hist["zone"].fillna("Bronze")
                sd_hist["sub_domain"] = sd_hist.apply(
                    lambda r: zone_tbl_sd_map.get(
                        (r["zone"], r["table_name"]),
                        next((v for (z, t), v in zone_tbl_sd_map.items() if t == r["table_name"]), None),
                    ), axis=1,
                )
                scanned_sds = set(sd_hist.dropna(subset=["sub_domain"])["sub_domain"].unique())
                unscanned_sds = [s for s in all_sub_domains if s not in scanned_sds]
                if unscanned_sds:
                    st.caption(f" Sous-domaines sans scan : {', '.join(sorted(unscanned_sds))}")
                agg_sd = (
                    sd_hist.dropna(subset=["sub_domain"])
                    .groupby(["run_timestamp", "sub_domain"])["score"].mean()
                    .reset_index()
                )
                if agg_sd.empty:
                    st.info("Aucune donnée de scan disponible pour les sous-domaines.")
                else:
                    fig_sd = _make_fig()
                    for ci, sd in enumerate(sorted(agg_sd["sub_domain"].unique())):
                        d = agg_sd[agg_sd["sub_domain"] == sd].sort_values("run_timestamp")
                        fig_sd.add_trace(go.Scatter(
                            x=d["run_timestamp"], y=d["score"],
                            mode=_series_mode(d), name=str(sd),
                            line=dict(color=palette[ci % len(palette)], width=2.5),
                            marker=dict(size=_marker_size(d)),
                            hovertemplate=f"<b>{sd}</b><br>%{{x|%d %b}}<br>Score : %{{y:.1f}}%<extra></extra>",
                        ))
                    st.plotly_chart(fig_sd, use_container_width=True, key=f"evo_sd_{key_prefix}")
    if all_data_objects:
        with tabs[tab_idx]:
            tab_idx += 1
            if not has_history:
                _no_data_msg()
            else:
                obj_hist = hist.copy()
                obj_hist["zone"] = obj_hist["zone"].fillna("Bronze")
                obj_hist["data_object"] = obj_hist.apply(
                    lambda r: zone_tbl_obj_map.get(
                        (r["zone"], r["table_name"]),
                        next((v for (z, t), v in zone_tbl_obj_map.items() if t == r["table_name"]), None),
                    ), axis=1,
                )
                scanned_objs = set(obj_hist.dropna(subset=["data_object"])["data_object"].unique())
                unscanned_objs = [o for o in all_data_objects if o not in scanned_objs]
                if unscanned_objs:
                    st.caption(f" Data objects sans scan : {', '.join(sorted(unscanned_objs))}")
                agg_obj = (
                    obj_hist.dropna(subset=["data_object"])
                    .groupby(["run_timestamp", "data_object"])["score"].mean()
                    .reset_index()
                )
                if agg_obj.empty:
                    st.info("Aucune donnée de scan disponible pour les data objects.")
                else:
                    fig_obj = _make_fig()
                    for ci, obj in enumerate(sorted(agg_obj["data_object"].unique())):
                        d = agg_obj[agg_obj["data_object"] == obj].sort_values("run_timestamp")
                        fig_obj.add_trace(go.Scatter(
                            x=d["run_timestamp"], y=d["score"],
                            mode=_series_mode(d), name=str(obj),
                            line=dict(color=palette[ci % len(palette)], width=2.5),
                            marker=dict(size=_marker_size(d)),
                            hovertemplate=f"<b>{obj}</b><br>%{{x|%d %b}}<br>Score : %{{y:.1f}}%<extra></extra>",
                        ))
                    st.plotly_chart(fig_obj, use_container_width=True, key=f"evo_obj_{key_prefix}")
