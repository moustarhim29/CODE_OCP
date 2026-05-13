import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from src.db.repository import DQRepository
from src.core.engine import DQEngine
from src.ui.utils import _get_scan_svc
from src.ui.pages.dashboard.kpi_widgets import inline_kpi_card as _inline_kpi_card
from src.ui.pages.dashboard.kpi_widgets import small_kpi as _small_kpi
from src.ui.pages.dashboard.kpi_widgets import dimension_scorecard, inject_dimension_tooltip_styles
from src.ui.pages.dashboard.evolution import render_evolution as _render_evolution
from src.ui.pages.dashboard.failures import render_failures as _render_failures
from src.core.dimension_translations import DIMENSIONS_FR, DIMENSION_TRANSLATION
from src.ui.utils import _get_scan_svc, _run_scan_for_current_user, _scan_scope_label, safe_kp

DIMENSIONS       = DIMENSIONS_FR  # Utiliser les noms français
META_COLS_WANTED = ["domain", "sub_domain", "data_owner", "data_steward",
                    "data_custodian", "criticality", "description", "source"]
DIM_COLORS  = {
    "Complétude": "#374151", "Validité": "#374151", "Cohérence": "#374151",
    "Actualité":   "#374151", "Exactitude": "#374151", "Unicité":  "#374151",
}

# MODULE-LEVEL CACHES  (Fix C)
# A new closure object is created on every Streamlit rerun → cache key
# changes → guaranteed cache miss. Fixed by moving to module level and
# using repo.stable_cache_token() instead of id(repo).

@st.cache_data(ttl=3600, show_spinner=False)
def _cached_threshold_map(path: str) -> dict:
    """Cache dq_rules.xlsx threshold map. TTL 1h."""
    result: dict = {}
    try:
        rules_df = pd.read_excel(path, sheet_name="rules")
        for _, r in rules_df.iterrows():
            k = (str(r.get("table_name", "")), str(r.get("column_name", "")),
                 str(r.get("dimension", "")))
            result[k] = r.get("threshold_pct", None)
    except Exception:
        pass
    return result


@st.cache_data(ttl=120, show_spinner=False)
def _cached_latest_results(_cache_token: str) -> pd.DataFrame:
    """Cache latest scan results. _cache_token changes only on new scan data."""
    svc = st.session_state.get("scan_result_svc")
    if svc is None:
        return pd.DataFrame()
    return svc.get_latest()


@st.cache_data(ttl=120, show_spinner=False)
def _cached_previous_results(_cache_token: str) -> pd.DataFrame:
    """Cache previous scan results."""
    svc = st.session_state.get("scan_result_svc")
    if svc is None:
        return pd.DataFrame()
    return svc.get_previous()


def _safe_get(row, col, default="—"):
    val = row.get(col, default)
    if not isinstance(val, str) and pd.isna(val):
        return default
    return val if val != "" else default


def _merge_meta(results: pd.DataFrame, tables_meta: pd.DataFrame) -> pd.DataFrame:
    if tables_meta is None or tables_meta.empty or results.empty:
        return results
    meta_cols  = [c for c in set(META_COLS_WANTED + ["data_object", "sub_domain", "source"])
                  if c in tables_meta.columns]
    merge_keys = ["table_name", "zone"] if "zone" in tables_meta.columns else ["table_name"]
    extra      = [c for c in meta_cols if c not in merge_keys]
    meta_slim  = tables_meta[merge_keys + extra].drop_duplicates(subset=merge_keys)
    return results.merge(meta_slim, on=merge_keys, how="left", suffixes=("", "_meta"))


def _dim_pct(df: pd.DataFrame, dim: str):
    """Get dimension percentage. Supports both French and English dimension names."""
    if df.empty:
        return None
    from src.core.dimension_translations import DIMENSION_REVERSE_TRANSLATION
    dim_en = DIMENSION_REVERSE_TRANSLATION.get(dim, dim)
    s = df[df["dimension"] == dim_en]["pass_ratio"].mean()
    return float(s * 100) if not pd.isna(s) else None


def _render_dimension_scorecards(data, prev_data, key_prefix):
    """Render dimension scorecards for all dimensions present in the data."""
    from src.core.dimension_translations import DIMENSION_REVERSE_TRANSLATION
    dims_in_data = data["dimension"].unique().tolist() if not data.empty else []
    # Filter to only show dimensions that have data - check using English names
    active_dims = [d for d in DIMENSIONS if DIMENSION_REVERSE_TRANSLATION.get(d, d) in dims_in_data]
    
    if not active_dims:
        st.info("Aucune donnée de dimension disponible.")
        return
    
    st.markdown("<br>", unsafe_allow_html=True)
    dim_cols = st.columns(len(active_dims))
    
    for i, dim in enumerate(active_dims):
        pct = _dim_pct(data, dim)
        prev_pct = _dim_pct(prev_data, dim)
        delta = (pct - prev_pct) if (pct is not None and prev_pct is not None) else None
        dim_cols[i].markdown(dimension_scorecard(dim, pct, delta), unsafe_allow_html=True)


def _render_overview_tab(data, prev, repo, threshold_map, key_prefix,
                          show_sub_domain_dimension=False, tables_meta=None):
    scan_svc = st.session_state["scan_result_svc"]

    overall        = data["pass_ratio"].mean() * 100
    total_tables   = data["table_name"].nunique()
    total_rules    = len(data)
    critical_fails = len(data[(data["status"] == "FAIL") & (data["severity"] == "critical")])
    warn_count     = len(data[data["status"] == "WARN"])
    prev_overall   = prev["pass_ratio"].mean() * 100 if not prev.empty else None
    delta_overall  = (overall - prev_overall) if prev_overall is not None else None

    # Total lignes évaluées — one row-count per table (max of total_count across rules on that table),
    # then sum across tables. This avoids counting the same table rows multiple times
    # (once per rule) while still reflecting all domain tables in the current filtered view.
    total_lignes = 0
    if "total_count" in data.columns:
        total_lignes = int(
            data.groupby("table_name")["total_count"].max().fillna(0).sum()
        )

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    with c1:
        _inline_kpi_card(
            "Score Global", f"{overall:.1f}%", delta_overall,
            description="Moyenne des taux de réussite de toutes les règles du domaine sélectionné.",
           
        )
    with c2:
        _small_kpi(
            "Extracts controlées", total_tables,
            description="Nombre d'extractions distinctes couvertes par au moins une règle de qualité évaluée.",
            
        )
    with c3:
        _small_kpi(
            "Règles évaluées", total_rules,
            description="Nombre total de contrôles de qualité exécutés lors du dernier scan.",
           
        )
    with c4:
        _small_kpi(
            "Lignes évaluées", f"{total_lignes:,}".replace(",", " "),
            description="Somme du nombre de lignes analysées par l'ensemble des règles du dernier scan.",
           
        )
    with c5:
        _small_kpi(
            "Échecs critiques détectés", critical_fails,
            color="#DC2626" if critical_fails > 0 else "#009639",
            description="Nombre de règles échouées de sévérité critique lors du dernier scan.",
            
        )
    with c6:
        _small_kpi(
            "Avertissements détectés", warn_count,
            color="#D97706" if warn_count > 0 else "#009639",
            description="Nombre de règles échouées de sévérité avertissement lors du dernier scan.",
            
        )

    st.markdown("<br>", unsafe_allow_html=True)

    # ── All 6 dimensions always shown — N/A for those not present in this scan ──
    from src.core.dimension_translations import DIMENSION_REVERSE_TRANSLATION
    dim_agg = data.groupby("dimension")["pass_ratio"].mean()
    dim_rows = []
    for dim in DIMENSIONS:
        dim_en = DIMENSION_REVERSE_TRANSLATION.get(dim, dim)
        pct  = float(dim_agg[dim_en] * 100) if dim_en in dim_agg.index else None
        dim_rows.append({"dimension": dim, "pct": pct, "pass_ratio": dim_agg.get(dim_en)})
    dim_scores_top = pd.DataFrame(dim_rows)

    if not prev.empty:
        prev_dim = prev.groupby("dimension")["pass_ratio"].mean()
        def _delta(row):
            if row["pct"] is None:
                return None
            dim_en = DIMENSION_REVERSE_TRANSLATION.get(row["dimension"], row["dimension"])
            prev_val = prev_dim.get(dim_en)
            return float((row["pass_ratio"] - prev_val) * 100) if prev_val is not None else None
        dim_scores_top["delta"] = dim_scores_top.apply(_delta, axis=1)
    else:
        dim_scores_top["delta"] = None

    dim_cols = st.columns(len(DIMENSIONS))
    for di, (_, drow) in enumerate(dim_scores_top.iterrows()):
        with dim_cols[di]:
            st.markdown(dimension_scorecard(drow["dimension"], drow["pct"], drow.get("delta")), unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)

    fails_all   = data[data["status"].isin(["FAIL", "WARN"])].copy()
    dedup_fails = fails_all.sort_values("pass_ratio").drop_duplicates(
        subset=["table_name", "column_name", "dimension"], keep="first"
    )
    col_issues, col_dim = st.columns(2, gap="large")

    with col_issues:
        with st.container(border=True):
            st.markdown("<div style='font-size:0.72rem;font-weight:700;color:#374151;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:8px;'>Anomalies par sévérité</div>", unsafe_allow_html=True)
            if dedup_fails.empty:
                st.success(" Aucun échec détecté.")
                active_sev_filter = None
            else:
                sev_order  = ["critical", "warning", "info"]
                sev_colors = {"critical": "#DC2626", "warning": "#D97706", "info": "#6B7280"}
                sev_cnt    = dedup_fails["severity"].value_counts().reindex(sev_order).dropna()
                fig = go.Figure(go.Pie(
                    labels=[s.capitalize() for s in sev_cnt.index],
                    values=sev_cnt.values.tolist(), hole=0.55,
                    marker=dict(colors=[sev_colors[s] for s in sev_cnt.index]),
                    textinfo="percent+label",
                    hovertemplate="<b>%{label}</b><br>%{value} anomalie(s) (%{percent})<extra></extra>",
                    customdata=list(sev_cnt.index),
                ))
                fig.update_layout(
                    height=240, margin=dict(t=10, b=10, l=0, r=0),
                    annotations=[dict(text="Anomalies", x=0.5, y=0.5, font_size=14, showarrow=False)],
                    legend=dict(orientation="v", x=1.02, y=0.5),
                    plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
                )
                donut_event = st.plotly_chart(fig, use_container_width=True,
                                               key=f"donut_{key_prefix}",
                                               on_select="rerun", selection_mode="points")
                active_sev_filter = None
                if donut_event and donut_event.get("selection", {}).get("points"):
                    pt  = donut_event["selection"]["points"][0]
                    raw = pt.get("customdata") or pt.get("label", "")
                    if isinstance(raw, str):
                        active_sev_filter = raw.lower()
                    elif isinstance(raw, list) and raw:
                        active_sev_filter = str(raw[0]).lower()

                st.markdown("<div style='margin-top:8px;'>", unsafe_allow_html=True)
                sev_btn_cols = st.columns(len(sev_cnt) + 1)
                current_sev  = st.session_state.get(f"sev_filter_{key_prefix}", None)
                with sev_btn_cols[0]:
                    if st.button("Tout", key=f"sev_all_{key_prefix}",
                                 type="primary" if current_sev is None else "secondary",
                                 use_container_width=True):
                        st.session_state[f"sev_filter_{key_prefix}"] = None
                        st.rerun()
                for bi, sev in enumerate(sev_cnt.index):
                    clr_map = {"critical": "", "warning": "", "info": ""}
                    with sev_btn_cols[bi + 1]:
                        if st.button(f"{clr_map.get(sev, '')} {sev.capitalize()}",
                                     key=f"sev_{sev}_{key_prefix}",
                                     type="primary" if current_sev == sev else "secondary",
                                     use_container_width=True):
                            st.session_state[f"sev_filter_{key_prefix}"] = sev
                            st.rerun()
                st.markdown("</div>", unsafe_allow_html=True)
                if active_sev_filter:
                    st.session_state[f"sev_filter_{key_prefix}"] = active_sev_filter
                active_sev_filter = st.session_state.get(f"sev_filter_{key_prefix}", None)
                filtered_fails = (dedup_fails[dedup_fails["severity"] == active_sev_filter]
                                  if active_sev_filter else dedup_fails)
                if active_sev_filter:
                    sev_clr = {"critical": "#DC2626", "warning": "#D97706",
                               "info": "#059669"}.get(active_sev_filter, "#374151")
                    st.markdown(
                        f'<div style="background:{sev_clr}10; border:1px solid {sev_clr}40; '
                        f'padding:6px 10px; font-size:0.75rem; '
                        f'font-weight:700; color:{sev_clr}; margin-top:6px;">'
                        f'Filtre actif : {active_sev_filter.capitalize()} '
                        f'({len(filtered_fails)} anomalie(s))</div>', unsafe_allow_html=True)
                st.markdown("<div style='font-size:0.72rem;font-weight:700;color:#374151;text-transform:uppercase;letter-spacing:0.08em;margin:10px 0 6px;'>Top 5 règles en échec</div>", unsafe_allow_html=True)
                top5 = (
                    (filtered_fails if active_sev_filter else dedup_fails)
                    .assign(Règle=lambda d: d["rule_type"].fillna("—") + " sur " + d["column_name"].fillna("—"))
                    .sort_values("pass_ratio", ascending=True).head(5)[["Règle", "severity"]]
                    .rename(columns={"severity": "Sévérité"}).reset_index(drop=True)
                )
                st.dataframe(top5, use_container_width=True, hide_index=True)

    with col_dim:
        with st.container(border=True):
            if show_sub_domain_dimension and "sub_domain" in data.columns:
                st.markdown("<div style='font-size:0.72rem;font-weight:700;color:#374151;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:8px;'>Score par sous-domaine</div>", unsafe_allow_html=True)
                plot_data = data.copy()
                if active_sev_filter:
                    sev_tables = dedup_fails[dedup_fails["severity"] == active_sev_filter]["table_name"].unique()
                    plot_data  = plot_data[plot_data["table_name"].isin(sev_tables)]
                if plot_data.empty:
                    st.info("Aucune donnée pour ce filtre.")
                else:
                    _tm = tables_meta if (tables_meta is not None and not tables_meta.empty) else None
                    if _tm is not None and "sub_domain" in _tm.columns:
                        _dom_col  = "domain" if "domain" in _tm.columns else None
                        _dom_meta = (
                            _tm[_tm[_dom_col] == data["domain"].iloc[0]]
                            if (_dom_col and "domain" in data.columns and not data["domain"].isna().all())
                            else _tm
                        )
                        _sd_table_map = _dom_meta[["sub_domain", "table_name"]].drop_duplicates()
                        _sd_rows = []
                        for _sd in _sd_table_map["sub_domain"].dropna().unique():
                            _tbls   = _sd_table_map[_sd_table_map["sub_domain"] == _sd]["table_name"].tolist()
                            _sd_dat = plot_data[plot_data["table_name"].isin(_tbls)]
                            if _sd_dat.empty:
                                _sd_dat = data[data["table_name"].isin(_tbls)]
                            _pct = _sd_dat["pass_ratio"].mean() * 100 if not _sd_dat.empty else None
                            _sd_rows.append({"sub_domain": _sd, "pct": _pct})
                        sd_scores = pd.DataFrame(_sd_rows).dropna(subset=["pct"])
                    else:
                        sd_scores = plot_data.groupby("sub_domain")["pass_ratio"].mean().reset_index()
                        sd_scores["pct"] = sd_scores["pass_ratio"] * 100
                    sd_scores["color"] = sd_scores["pct"].apply(
                        lambda x: "#009639" if x >= 90 else ("#F59E0B" if x >= 75 else "#EF4444"))

                    # Compute pp écart vs previous scan per sub-domain
                    if not prev.empty and "sub_domain" in prev.columns:
                        prev_sd = []
                        for _sd2 in sd_scores["sub_domain"]:
                            _tbls2 = _sd_table_map[_sd_table_map["sub_domain"] == _sd2]["table_name"].tolist() if "_sd_table_map" in dir() else []
                            _prev_dat = prev[prev["table_name"].isin(_tbls2)] if _tbls2 else prev[prev.get("sub_domain", pd.Series()) == _sd2]
                            prev_sd.append(_prev_dat["pass_ratio"].mean() * 100 if not _prev_dat.empty else None)
                        sd_scores = sd_scores.copy()
                        sd_scores["prev_pct"] = prev_sd
                        sd_scores["delta"] = sd_scores.apply(
                            lambda r: r["pct"] - r["prev_pct"] if r["prev_pct"] is not None and not pd.isna(r["prev_pct"]) else None,
                            axis=1,
                        )
                        def _sd_label(row):
                            base = f"{row['pct']:.1f}%"
                            if row["delta"] is not None and not pd.isna(row["delta"]):
                                arrow = "▲" if row["delta"] >= 0 else "▼"
                                sign  = "+" if row["delta"] >= 0 else ""
                                return f"{base}<br><span style='font-size:10px'>{arrow} {sign}{row['delta']:.1f} pp</span>"
                            return base
                        sd_scores["label"] = sd_scores.apply(_sd_label, axis=1)
                    else:
                        sd_scores["label"] = sd_scores["pct"].apply(lambda x: f"{x:.1f}%")

                    fig_sd = px.bar(sd_scores, x="sub_domain", y="pct",
                                    color="color", color_discrete_map="identity", text="label")
                    fig_sd.update_traces(texttemplate="%{text}", textposition="outside")
                    fig_sd.update_layout(yaxis=dict(range=[0, 125], ticksuffix="%"),
                                         xaxis_title=None, yaxis_title=None, showlegend=False,
                                         height=320, margin=dict(t=30, b=10, l=10, r=10),
                                         plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig_sd, use_container_width=True, key=f"sd_bar_{key_prefix}")
            else:
                st.markdown("<div style='font-size:0.72rem;font-weight:700;color:#374151;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:8px;'>Score par dimension</div>", unsafe_allow_html=True)
                dim_scores = data.groupby("dimension")["pass_ratio"].mean().reset_index()
                dim_scores["pct"] = dim_scores["pass_ratio"] * 100
                if active_sev_filter:
                    sev_dims   = dedup_fails[dedup_fails["severity"] == active_sev_filter]["dimension"].unique()
                    dim_scores = dim_scores[dim_scores["dimension"].isin(sev_dims)]
                if dim_scores.empty:
                    st.info("Aucune donnée pour ce filtre.")
                else:
                    dim_scores["color"] = dim_scores["pct"].apply(
                        lambda x: "#009639" if x >= 90 else ("#F59E0B" if x >= 75 else "#EF4444"))

                    # Merge previous scan deltas per dimension
                    if not prev.empty:
                        _prev_dim = prev.groupby("dimension")["pass_ratio"].mean().reset_index()
                        _prev_dim.columns = ["dimension", "prev_ratio"]
                        dim_scores = dim_scores.merge(_prev_dim, on="dimension", how="left")
                        dim_scores["delta"] = (dim_scores["pct"] - dim_scores["prev_ratio"] * 100).where(
                            dim_scores["prev_ratio"].notna()
                        )
                    else:
                        dim_scores["delta"] = None

                    def _dim_label(row):
                        base = f"{row['pct']:.1f}%"
                        d = row.get("delta")
                        if d is not None and not pd.isna(d):
                            arrow = "▲" if d >= 0 else "▼"
                            sign  = "+" if d >= 0 else ""
                            return f"{base}<br><span style='font-size:10px'>{arrow} {sign}{d:.1f} pp</span>"
                        return base

                    dim_scores["label"] = dim_scores.apply(_dim_label, axis=1)
                    fig_dim = px.bar(dim_scores, x="dimension", y="pct",
                                     color="color", color_discrete_map="identity", text="label")
                    fig_dim.update_traces(texttemplate="%{text}", textposition="outside")
                    fig_dim.update_layout(yaxis=dict(range=[0, 125], ticksuffix="%"),
                                          xaxis_title=None, yaxis_title=None, showlegend=False,
                                          height=320, margin=dict(t=30, b=10, l=10, r=10),
                                          plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig_dim, use_container_width=True, key=f"dim_bar_{key_prefix}")

    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown("<div style='font-size:0.72rem;font-weight:700;color:#374151;text-transform:uppercase;letter-spacing:0.08em;margin:8px 0 10px;'>Évolution du score</div>", unsafe_allow_html=True)

    if tables_meta is not None and not tables_meta.empty:
        _tm_f = tables_meta.copy()
        if "domain" in _tm_f.columns and "domain" in data.columns and not data["domain"].isna().all():
            _dom_val = data["domain"].dropna().iloc[0] if not data["domain"].dropna().empty else None
            if _dom_val:
                _tm_f = _tm_f[_tm_f["domain"].str.lower() == _dom_val.lower()]
        domain_tables = sorted(_tm_f["table_name"].dropna().unique().tolist())
    else:
        domain_tables = sorted(data["table_name"].unique().tolist())

    history_df = scan_svc.get_score_history(domain_tables=domain_tables)
    with st.container(border=True):
        _render_evolution(history_df, domain_tables,
                          key_prefix=key_prefix, tables_meta=tables_meta)


def render_domain_dashboard(repo: DQRepository, engine: DQEngine, domain: str) -> None:
    inject_dimension_tooltip_styles()  # must be called at page level, not inside columns
    scan_svc      = st.session_state["scan_result_svc"]
    active_object = st.session_state.get("active_object", None)

    if active_object:
        col_back, _ = st.columns([1, 7])
        with col_back:
            if st.button("← Retour au domaine", key="back_to_domain_btn"):
                st.session_state.active_object = None
                st.rerun()
    else:
        if st.button("← Retour aux domaines", key="back_btn"):
            st.session_state.current_page = "domain_selector"
            st.session_state.pop("active_domain", None)
            st.rerun()

    if active_object and domain != "All":
        bc = (f"Tous les domaines &rsaquo; <b style='color:#374151;'>{domain}</b> &rsaquo; "
              f"<b style='color:#111827;'>{active_object}</b>")
    elif domain != "All":
        bc = f"Tous les domaines &rsaquo; <b style='color:#111827;'>{domain}</b>"
    else:
        bc = "<b style='color:#111827;'>Tous les domaines</b>"
    st.markdown(f"<div style='font-size:0.75rem;color:#9CA3AF;margin-bottom:10px;'>{bc}</div>",
                unsafe_allow_html=True)

    from src.config import Config as _Cfg
    # Fix C: caches are at module level — call with stable token
    _cache_token = repo.stable_cache_token()

    threshold_map: dict = _cached_threshold_map(_Cfg.EXCEL_RULES_PATH)
    results      = _cached_latest_results(_cache_token)
    prev_results = _cached_previous_results(_cache_token)  # second-most-recent scan
    tables_meta  = engine.get_tables_metadata()

    results      = _merge_meta(results, tables_meta)

    # ── Domain cloisonnement — restrict results to user's allowed domains ─────
    # When domain="All", a restricted user should only see their own domains.
    # When domain is specific, verify they are allowed to see it.
    _user_domains = st.session_state.get("user_domains", [])
    if _user_domains:
        _user_domains_lower = [d.lower() for d in _user_domains]
        if not results.empty and "domain" in results.columns:
            results = results[results["domain"].str.lower().isin(_user_domains_lower)]
        if not prev_results.empty and "domain" in prev_results.columns:
            prev_results = prev_results[prev_results["domain"].str.lower().isin(_user_domains_lower)]
        if tables_meta is not None and not tables_meta.empty and "domain" in tables_meta.columns:
            tables_meta = tables_meta[tables_meta["domain"].str.lower().isin(_user_domains_lower)]
        if domain != "All" and domain.lower() not in _user_domains_lower:
            st.warning(f" Accès refusé au domaine «{domain}». Vous n'êtes pas autorisé à consulter ce domaine.")
            st.session_state.current_page = "domain_selector"
            st.rerun()

    if not prev_results.empty:
        prev_results = _merge_meta(prev_results, tables_meta)

    if domain != "All":
        domain_data = (results[results["domain"].str.lower() == domain.lower()].copy()
                       if "domain" in results.columns else results.copy())
        domain_prev = (prev_results[prev_results["domain"].str.lower() == domain.lower()].copy()
                       if "domain" in prev_results.columns else prev_results.copy())
    else:
        domain_data = results.copy()
        domain_prev = prev_results.copy()

    if domain_data.empty:
        title = f" {active_object}" if active_object else f" {domain}"
        st.markdown(f"<h1 style='font-size:1.25rem;font-weight:700;color:#111827;margin-bottom:2px;'>{title}</h1>", unsafe_allow_html=True)
        st.warning("Aucun résultat de scan trouvé.")
        if st.button(" Lancer le scan"):
            with st.spinner(f"Scan en cours sur {_scan_scope_label()}..."):
                _run_scan_for_current_user()
            st.rerun()
        return
    if active_object:
        if "data_object" in domain_data.columns:
            obj_data = domain_data[domain_data["data_object"] == active_object].copy()
            obj_prev = (domain_prev[domain_prev["data_object"] == active_object].copy()
                        if (not domain_prev.empty and "data_object" in domain_prev.columns)
                        else pd.DataFrame())
        else:
            obj_tables = (
                tables_meta[tables_meta["data_object"] == active_object]["table_name"].tolist()
                if (tables_meta is not None and "data_object" in tables_meta.columns) else []
            )
            obj_data = domain_data[domain_data["table_name"].isin(obj_tables)].copy()
            obj_prev = (domain_prev[domain_prev["table_name"].isin(obj_tables)].copy()
                        if not domain_prev.empty else pd.DataFrame())

        st.markdown(f"<h1 style='font-size:1.25rem;font-weight:700;color:#111827;margin-bottom:2px;'>{active_object}</h1>", unsafe_allow_html=True)
        st.markdown(f"<p style='color:#9CA3AF;margin-top:0;font-size:0.78rem;'>Data Object &middot; {domain}</p>",
                    unsafe_allow_html=True)
        if obj_data.empty:
            st.warning("Aucune donnée pour cet objet. Lancez un scan pour obtenir des résultats.")
            return

        # Single unified view without zone separation
        _render_overview_tab(obj_data, obj_prev, repo, threshold_map,
                             key_prefix=f"obj_{active_object.replace(' ', '_')}")
        
        st.markdown("<br>", unsafe_allow_html=True)
        
        # Table filter for this data object
        obj_tables = sorted(obj_data["table_name"].unique().tolist())
        st.markdown(
            "<div style='font-size:0.68rem;font-weight:700;color:#6B7280;text-transform:uppercase;"
            "'letter-spacing:0.08em;margin:8px 0 6px;'>Filter by table</div>",
            unsafe_allow_html=True,
        )
        selected_tables = st.multiselect(
            "Tables à afficher :", options=obj_tables, default=obj_tables,
            key=f"tbl_filter_{active_object}", label_visibility="collapsed")
        
        if not selected_tables:
            st.warning("Select at least one table.")
        else:
            with st.container(border=True):
                _render_failures(obj_data, threshold_map, repo,
                                 key_prefix=f"obj_{active_object}",
                                 zone_tables=obj_tables, selected_tables=selected_tables)
        return
    st.markdown(
        f"<h1 style='font-size:1.25rem;font-weight:700;color:#111827;margin-bottom:2px;'>{domain if domain != 'All' else 'All Domains'}</h1>",
        unsafe_allow_html=True)
   

    # GLOBAL FILTERS (APPLY TO BOTH SYNTHÈSE AND VUE ANOMALIES)
    # Filter hierarchy: Sous-Domaine → Data Object → Source → Table
    # True cascade: selecting a parent auto-selects ALL its children.
    # Deselecting a parent removes its children; reselecting restores them.

    # Build the fkey using the SHARED safe_kp helper. Previously this used
    # `domain.replace(' ', '_')` which left `&` and accented characters in
    # the key, so for the «Maintenance & Fiabilité» domain the dashboard
    # registered widgets under  global_MAINTENANCE_&_FIABILITÉ  while
    # app.py:_route_deep_link cleared keys under  global_MAINTENANCE_FIABILITE
    # (its `_safe_kp` strips both `&` and accents). The two keys never
    # matched, so the deep-link's Attribut and Dimension pre-selection was
    # silently dropped and the user landed on "Tous"/"Toutes". Procurement
    # was unaffected because its name is plain ASCII (raw == safe_kp).
    fkey = f"global_{safe_kp(domain)}"

    has_sd     = "sub_domain"  in domain_data.columns and domain_data["sub_domain"].notna().any()
    has_obj    = "data_object" in domain_data.columns and domain_data["data_object"].notna().any()
    has_source = "source"      in domain_data.columns and domain_data["source"].notna().any()

    # ── Universe maps (from full domain_data, never filtered) ───────────────────
    # sd  → set of data_objects
    # obj → set of sources
    # src → set of table_names
    sd_to_objs: dict[str, set] = {}
    obj_to_srcs: dict[str, set] = {}
    src_to_tbls: dict[str, set] = {}

    for _, row in domain_data.iterrows():
        sd  = str(row.get("sub_domain",  "")) if pd.notna(row.get("sub_domain"))  else ""
        obj = str(row.get("data_object", "")) if pd.notna(row.get("data_object")) else ""
        src = str(row.get("source",      "")) if pd.notna(row.get("source"))      else ""
        tbl = str(row.get("table_name",  "")) if pd.notna(row.get("table_name"))  else ""
        if sd  and obj: sd_to_objs.setdefault(sd,  set()).add(obj)
        if obj and src: obj_to_srcs.setdefault(obj, set()).add(src)
        if src and tbl: src_to_tbls.setdefault(src, set()).add(tbl)
        # also map obj → tbl directly (for rows without source)
        if obj and tbl and not src:
            obj_to_srcs.setdefault(obj, set())  # keep obj even with no source

    all_sds   = sorted(domain_data["sub_domain"].dropna().unique().tolist())  if has_sd     else []
    all_objs  = sorted(domain_data["data_object"].dropna().unique().tolist()) if has_obj    else []
    all_srcs  = sorted([s for s in domain_data["source"].dropna().unique().tolist()
                        if str(s).strip()])                                   if has_source else []
    all_tbls  = sorted(domain_data["table_name"].dropna().unique().tolist())

    _sk_sd  = f"sd_filter_{fkey}"
    _sk_obj = f"obj_filter_{fkey}"
    _sk_src = f"source_filter_{fkey}"
    _sk_tbl = f"tbl_filter_{fkey}"
    _sk_prev_sd  = f"_prev_sd_{fkey}"
    _sk_prev_obj = f"_prev_obj_{fkey}"
    _sk_prev_src = f"_prev_src_{fkey}"

    # Initialise on first visit
    if _sk_sd  not in st.session_state: st.session_state[_sk_sd]  = all_sds
    if _sk_obj not in st.session_state: st.session_state[_sk_obj] = all_objs
    if _sk_src not in st.session_state: st.session_state[_sk_src] = all_srcs
    if _sk_tbl not in st.session_state: st.session_state[_sk_tbl] = all_tbls
    if _sk_prev_sd  not in st.session_state: st.session_state[_sk_prev_sd]  = all_sds
    if _sk_prev_obj not in st.session_state: st.session_state[_sk_prev_obj] = all_objs
    if _sk_prev_src not in st.session_state: st.session_state[_sk_prev_src] = all_srcs

    # ── Cascade logic — runs BEFORE widgets so defaults are pre-computed ─────────
    cur_sd  = st.session_state[_sk_sd]
    cur_obj = st.session_state[_sk_obj]
    cur_src = st.session_state[_sk_src]
    prev_sd  = st.session_state[_sk_prev_sd]
    prev_obj = st.session_state[_sk_prev_obj]
    prev_src = st.session_state[_sk_prev_src]

    # Detect SD change → recompute valid OBJs, then cascade to SRC and TBL
    if set(cur_sd) != set(prev_sd):
        # Derive valid objects for selected sous-domaines
        valid_objs = set()
        for sd in cur_sd:
            valid_objs |= sd_to_objs.get(sd, set())
        # If no SD→OBJ map (data has no sub_domain column), keep all objs
        if not sd_to_objs:
            valid_objs = set(all_objs)
        new_obj = sorted(valid_objs & set(all_objs))
        # Cascade OBJ → SRC
        valid_srcs = set()
        for obj in new_obj:
            valid_srcs |= obj_to_srcs.get(obj, set())
        if not obj_to_srcs:
            valid_srcs = set(all_srcs)
        new_src = sorted(valid_srcs & set(all_srcs))
        # Cascade SRC → TBL
        valid_tbls = set()
        for src in new_src:
            valid_tbls |= src_to_tbls.get(src, set())
        if not src_to_tbls:
            valid_tbls = set(all_tbls)
        new_tbl = sorted(valid_tbls & set(all_tbls))
        # Fallback: if no table mapping through sources, derive directly from SD
        if not new_tbl:
            _sd_mask = domain_data["sub_domain"].isin(cur_sd) if has_sd else pd.Series([True]*len(domain_data))
            new_tbl = sorted(domain_data[_sd_mask]["table_name"].dropna().unique().tolist())
        st.session_state[_sk_obj] = new_obj
        st.session_state[_sk_src] = new_src
        st.session_state[_sk_tbl] = new_tbl
        st.session_state[_sk_prev_sd]  = cur_sd
        st.session_state[_sk_prev_obj] = new_obj
        st.session_state[_sk_prev_src] = new_src
        cur_obj = new_obj
        cur_src = new_src

    # Detect OBJ change → recompute valid SRCs, cascade to TBL
    elif set(cur_obj) != set(prev_obj):
        valid_srcs = set()
        for obj in cur_obj:
            valid_srcs |= obj_to_srcs.get(obj, set())
        if not obj_to_srcs:
            valid_srcs = set(all_srcs)
        new_src = sorted(valid_srcs & set(all_srcs))
        valid_tbls = set()
        for src in new_src:
            valid_tbls |= src_to_tbls.get(src, set())
        if not src_to_tbls:
            valid_tbls = set(all_tbls)
        new_tbl = sorted(valid_tbls & set(all_tbls))
        if not new_tbl:
            _obj_mask = domain_data["data_object"].isin(cur_obj) if has_obj else pd.Series([True]*len(domain_data))
            new_tbl = sorted(domain_data[_obj_mask]["table_name"].dropna().unique().tolist())
        st.session_state[_sk_src] = new_src
        st.session_state[_sk_tbl] = new_tbl
        st.session_state[_sk_prev_obj] = cur_obj
        st.session_state[_sk_prev_src] = new_src
        cur_src = new_src

    # Detect SRC change → recompute valid TBLs
    elif set(cur_src) != set(prev_src):
        valid_tbls = set()
        for src in cur_src:
            valid_tbls |= src_to_tbls.get(src, set())
        if not src_to_tbls:
            valid_tbls = set(all_tbls)
        new_tbl = sorted(valid_tbls & set(all_tbls))
        if not new_tbl:
            _src_mask = domain_data["source"].isin(cur_src) if has_source else pd.Series([True]*len(domain_data))
            new_tbl = sorted(domain_data[_src_mask]["table_name"].dropna().unique().tolist())
        st.session_state[_sk_tbl] = new_tbl
        st.session_state[_sk_prev_src] = cur_src

    st.markdown(
        "<div style='font-size:0.68rem;font-weight:700;color:#6B7280;text-transform:uppercase;"
        "letter-spacing:0.08em;margin:12px 0 8px;border-left:2px solid #009639;padding-left:10px;'>"
        "Filtres</div>",
        unsafe_allow_html=True)

    fc1, fc2, fc3, fc4 = st.columns(4)

    with fc1:
        if has_sd:
            # Streamlit raises a warning if we pass BOTH default= and key=
            # when the key already exists in session_state (the Session State
            # API value takes precedence anyway, so default= is redundant).
            # Pass default= only on first render.
            _sd_kwargs = {"options": all_sds, "key": _sk_sd,
                          "placeholder": "Tous les Sous-Domaines"}
            if _sk_sd not in st.session_state:
                _sd_kwargs["default"] = all_sds
            st.multiselect("Sous-Domaine :", **_sd_kwargs)
        else:
            st.selectbox("Sous-Domaine :", options=["—"], disabled=True, key=f"sd_disabled_{fkey}")

    with fc2:
        # Options are constrained to what's valid for currently-selected SDs
        _valid_obj_opts = sorted(
            set(o for sd in st.session_state.get(_sk_sd, all_sds)
                for o in sd_to_objs.get(sd, set())) & set(all_objs)
        ) if has_obj and sd_to_objs else all_objs
        if not _valid_obj_opts: _valid_obj_opts = all_objs
        if has_obj:
            # Trim the session-state value to options that are still valid
            # under the current cascade selection BEFORE rendering, then let
            # Streamlit own the value via `key=`. Passing both `default=` and
            # `key=` while writing the same key from session_state produces
            # the warning seen in production:
            #   "The widget with key '...' was created with a default value
            #    but also had its value set via the Session State API."
            _cur_obj_val = [o for o in st.session_state[_sk_obj] if o in _valid_obj_opts]
            st.session_state[_sk_obj] = _cur_obj_val
            st.multiselect("Data Object :", options=_valid_obj_opts,
                           key=_sk_obj, placeholder="Tous les objets de données")
        else:
            st.selectbox("Data Object :", options=["—"], disabled=True, key=f"obj_disabled_{fkey}")

    with fc3:
        _valid_src_opts = sorted(
            set(s for obj in st.session_state.get(_sk_obj, all_objs)
                for s in obj_to_srcs.get(obj, set())) & set(all_srcs)
        ) if has_source and obj_to_srcs else all_srcs
        if not _valid_src_opts: _valid_src_opts = all_srcs
        if has_source and _valid_src_opts:
            _cur_src_val = [s for s in st.session_state[_sk_src] if s in _valid_src_opts]
            st.session_state[_sk_src] = _cur_src_val
            st.multiselect("Source :", options=_valid_src_opts,
                           key=_sk_src, placeholder="Toutes les sources")
        else:
            st.selectbox("Source :", options=["—"], disabled=True, key=f"source_disabled_{fkey}")

    with fc4:
        _valid_tbl_opts = sorted(
            set(t for src in st.session_state.get(_sk_src, all_srcs)
                for t in src_to_tbls.get(src, set())) & set(all_tbls)
        ) if src_to_tbls else all_tbls
        if not _valid_tbl_opts: _valid_tbl_opts = all_tbls
        _cur_tbl_val = [t for t in st.session_state[_sk_tbl] if t in _valid_tbl_opts]
        st.session_state[_sk_tbl] = _cur_tbl_val
        st.multiselect("Extractions :", options=_valid_tbl_opts,
                       key=_sk_tbl, placeholder="Toutes les tables")

    filtered_data = domain_data.copy()
    filtered_prev = domain_prev.copy()

    sel_sds   = st.session_state.get(_sk_sd,  all_sds)
    sel_objs  = st.session_state.get(_sk_obj, all_objs)
    sel_srcs  = st.session_state.get(_sk_src, all_srcs)
    sel_tbls  = st.session_state.get(_sk_tbl, all_tbls)

    if has_sd and sel_sds and set(sel_sds) != set(all_sds):
        filtered_data = filtered_data[filtered_data["sub_domain"].isin(sel_sds)]
        if not filtered_prev.empty and "sub_domain" in filtered_prev.columns:
            filtered_prev = filtered_prev[filtered_prev["sub_domain"].isin(sel_sds)]

    if has_obj and sel_objs and set(sel_objs) != set(all_objs):
        filtered_data = filtered_data[filtered_data["data_object"].isin(sel_objs)]
        if not filtered_prev.empty and "data_object" in filtered_prev.columns:
            filtered_prev = filtered_prev[filtered_prev["data_object"].isin(sel_objs)]

    if has_source and sel_srcs and set(sel_srcs) != set(all_srcs):
        filtered_data = filtered_data[filtered_data["source"].isin(sel_srcs)]
        if not filtered_prev.empty and "source" in filtered_prev.columns:
            filtered_prev = filtered_prev[filtered_prev["source"].isin(sel_srcs)]

    if sel_tbls and set(sel_tbls) != set(all_tbls):
        filtered_data = filtered_data[filtered_data["table_name"].isin(sel_tbls)]
        if not filtered_prev.empty:
            filtered_prev = filtered_prev[filtered_prev["table_name"].isin(sel_tbls)]
    
    st.markdown("<br>", unsafe_allow_html=True)
    
    # TABS: SYNTHÈSE + VUE ANOMALIES + RÈGLES
    
    if filtered_data.empty:
        st.warning("Aucune donnée pour les filtres sélectionnés.")
    else:
        # Use the shared safe_kp helper. Defining a local copy here was a
        # subtle hazard: any divergence from app.py's copy would silently
        # break deep-link routing. The single source of truth lives in
        # src/ui/utils.py.
        _dkey = safe_kp(domain)
        _tab_key = f"active_tab_{_dkey}"
        if _tab_key not in st.session_state:
            st.session_state[_tab_key] = "synthese"

        _VIEWS = [
            ("synthese",  "Synthèse",       "#487CB0DE", "#487CB0DE"),
            ("anomalies", "Anomalies",       "#BB772A", "#BB772A"),
            ("lignes",    "Lignes en Échec", "#E63A3A", "#E63A3A"),
            ("regles",    "Règles",          "#6B7280", "#4B5563"),
        ]

        _active_vid = st.session_state[_tab_key]

        _btn_cols = st.columns(len(_VIEWS))
        
        for idx, (_col, (_vid, _vlabel, _color, _color_dark)) in enumerate(zip(_btn_cols, _VIEWS)):
            _is_active = _active_vid == _vid
            with _col:
                _btn_id = f"nav_btn_{idx}"
                if _is_active:
                    st.markdown(f"""
                    <style>
                    div[data-testid="stColumn"]:nth-child({idx + 1}) button {{
                        background: {_color} !important;
                        border: 1px solid {_color} !important;
                        color: white !important;
                        font-weight: 700 !important;
                        font-size: 0.85rem !important;
                        padding: 16px 8px !important;
                        box-shadow: 0 4px 12px rgba(0,0,0,0.15) !important;
                    }}
                    div[data-testid="stColumn"]:nth-child({idx + 1}) button:hover {{
                        background: {_color_dark} !important;
                        border-color: {_color_dark} !important;
                    }}
                    </style>
                    """, unsafe_allow_html=True)
                else:
                    st.markdown(f"""
                    <style>
                    div[data-testid="stColumn"]:nth-child({idx + 1}) button {{
                        background: {_color} !important;
                        border: 1px solid {_color} !important;
                        color: white !important;
                        font-weight: 500 !important;
                        font-size: 0.78rem !important;
                        padding: 9px 8px !important;
                        opacity: 0.6 !important;
                    }}
                    div[data-testid="stColumn"]:nth-child({idx + 1}) button:hover {{
                        opacity: 0.85 !important;
                        background: {_color_dark} !important;
                        border-color: {_color_dark} !important;
                    }}
                    </style>
                    """, unsafe_allow_html=True)
                if st.button(
                    _vlabel,
                    key=f"nav_btn_{_vid}_{_dkey}",
                    use_container_width=True,
                ):
                    st.session_state[_tab_key] = _vid
                    st.rerun()

        st.markdown(
            "<hr style='margin:6px 0 16px;border:none;border-top:1px solid #E5E7EB;'>",
            unsafe_allow_html=True,
        )

        _active = st.session_state[_tab_key]

        if _active == "synthese":
            _render_overview_tab(
                filtered_data,
                filtered_prev,
                repo,
                threshold_map,
                key_prefix=f"synthese_{_dkey}",
                show_sub_domain_dimension="sub_domain" in filtered_data.columns,
                tables_meta=tables_meta,
            )

        elif _active == "anomalies":
            from src.ui.pages.vue_anomalies import render_vue_anomalies
            render_vue_anomalies(repo, engine, domain, pre_filtered_data=filtered_data)

        elif _active == "lignes":
            from src.ui.pages.vue_lignes_echec import render_vue_lignes_echec
            render_vue_lignes_echec(repo, engine, domain, pre_filtered_data=filtered_data)

        elif _active == "regles":
            from src.ui.pages.vue_regles import render_vue_regles
            render_vue_regles(repo, engine, domain)