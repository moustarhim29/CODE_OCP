import streamlit as st
import pandas as pd
from src.ui.utils import _get_scan_svc, _run_scan_for_current_user, _scan_scope_label

# Domain cosmetics
DOMAIN_META = {
    "industrial iot":         {"color": "#374151", "bg": "#F9FAFB"},
    "finance":                {"color": "#374151", "bg": "#F9FAFB"},
    "hse":                    {"color": "#374151", "bg": "#F9FAFB"},
    "maintenance & fiabilité":{"color": "#374151", "bg": "#F9FAFB"},
    "supply chain":           {"color": "#374151", "bg": "#F9FAFB"},
    "procurement":            {"color": "#374151", "bg": "#F9FAFB"},
}

ZONE_COLOR = {"Bronze": "#92400E", "Silver": "#374151", "Gold": "#92400E"}
ZONE_BG    = {"Bronze": "#FFFBEB", "Silver": "#F9FAFB", "Gold": "#FFFBEB"}


def _domain_meta(domain: str) -> dict:
    return DOMAIN_META.get(domain, {"color": "#374151", "bg": "#F9FAFB"})


def _score_color(score):
    if score is None:   return "#9CA3AF"
    if score >= 90:     return "#009639"
    if score >= 75:     return "#F59E0B"
    return "#EF4444"


def _merge_with_meta(results: pd.DataFrame, tables_meta: pd.DataFrame) -> pd.DataFrame:
    if tables_meta is None or tables_meta.empty or results.empty:
        return results
    want_cols = [c for c in ["table_name", "domain", "sub_domain", "data_object",
                              "data_owner", "data_steward", "criticality", "description"]
                 if c in tables_meta.columns]
    return results.merge(tables_meta[want_cols], on="table_name", how="left")
# ─
# VIEW A: All Domains
# ─

def render_domain_selector(repo, engine, navigate_to):
    """Top-level view: domain tiles + global controls."""
    scan_svc = st.session_state["scan_result_svc"]

    # ── Resolve user domain restriction FIRST — used throughout this function ──
    user_domains = st.session_state.get("user_domains", [])
    is_restricted = bool(user_domains)  # empty list = no restriction (admin/viewer)

    @st.cache_data(ttl=120, show_spinner=False)
    def _cached_latest():
        return scan_svc.get_latest()

    @st.cache_data(ttl=120, show_spinner=False)
    def _cached_previous():
        return scan_svc.get_previous()

    results      = _cached_latest()
    prev_results = _cached_previous()
    tables_meta  = engine.get_tables_metadata()
    results      = _merge_with_meta(results, tables_meta)

    # Apply domain restriction to both results and tables_meta before any KPI calc
    if is_restricted:
        user_domains_lower = [d.lower() for d in user_domains]
        if not results.empty and "domain" in results.columns:
            results = results[results["domain"].str.lower().isin(user_domains_lower)]
        if tables_meta is not None and not tables_meta.empty and "domain" in tables_meta.columns:
            tables_meta = tables_meta[tables_meta["domain"].str.lower().isin(user_domains_lower)]

    st.markdown(
        "<h1 style='margin-bottom:2px;font-size:1.25rem;font-weight:700;color:#111827;'>"
        "Vue d'ensemble Domaines</h1>"
        "<p style='color:#9CA3AF;margin-top:0;font-size:0.78rem;margin-bottom:12px;'>"
        "Tous les domaines &middot; Dernier scan il y a 2h</p>",
        unsafe_allow_html=True,
    )

    col_all, col_scan = st.columns([3, 1])
    with col_all:
        # Only show "All Domains" button to unrestricted users
        if not is_restricted:
            if st.button(" Tous les domaines: Vue globale", use_container_width=True,
                         type="primary", key="btn_all_domains"):
                st.session_state.active_domain = "All"
                st.session_state.active_object = None
                st.session_state.active_sub_domain = None
                navigate_to("domain_dashboard")
    with col_scan:
        # Button label honestly reflects the scope: "global" only for admins,
        # "mes domaines" for restricted users. Avoids the confusing case
        # where a steward sees "scan global" but actually triggers a
        # restricted scan.
        is_admin = st.session_state.get("user_role") == "admin"
        scan_label = " Lancer un scan global" if is_admin else " Lancer un scan sur mes domaines"
        if st.button(scan_label, use_container_width=True, key="btn_global_scan"):
            with st.spinner(f"Scan en cours sur {_scan_scope_label()}..."):
                _run_scan_for_current_user()
            st.rerun()
    if not results.empty:
        g_score   = results["pass_ratio"].mean() * 100
        g_tables  = results["table_name"].nunique()
        g_crit    = len(results[(results["status"] == "FAIL") & (results["severity"] == "critical")])
        g_warn    = len(results[results["status"] == "WARN"])

        # Score delta vs previous scan
        if not prev_results.empty:
            prev_score = prev_results["pass_ratio"].mean() * 100
            delta      = g_score - prev_score
            if delta > 0:
                score_sub       = f"\u25b2 +{delta:.1f} pp vs dernier scan"
                score_sub_color = "#009639"
            elif delta < 0:
                score_sub       = f"\u25bc {delta:.1f} pp vs dernier scan"
                score_sub_color = "#DC2626"
            else:
                score_sub       = "= 0.0 pp vs dernier scan"
                score_sub_color = "#6B7280"
        else:
            score_sub       = "vs dernier scan"
            score_sub_color = "#6B7280"

        # Count domains, sub-domains, data objects from tables_meta (source of truth)
        # so new entries (e.g. procurement silver/gold) are always included even  # if they haven't been scanned yet.
        if tables_meta is not None and not tables_meta.empty:
            g_domains    = tables_meta["domain"].dropna().nunique() if "domain" in tables_meta.columns else len(DOMAIN_META)
            g_subdomains = tables_meta["sub_domain"].dropna().nunique() if "sub_domain" in tables_meta.columns else "—"
            g_objects    = tables_meta["data_object"].dropna().nunique() if "data_object" in tables_meta.columns else g_tables
        else:
            g_domains    = results["domain"].dropna().nunique() if "domain" in results.columns else len(DOMAIN_META)
            g_subdomains = results["sub_domain"].dropna().nunique() if "sub_domain" in results.columns else "—"
            g_objects    = results["data_object"].nunique() if "data_object" in results.columns else g_tables

        top_border = {
            "Score Global":   "#009639",
            "Échecs critiques détectés":   "#DC2626" if g_crit else "#009639",
            "Avertissements détectés":     "#D97706" if g_warn else "#009639",
            "Sources controlées":   "#2563EB",
            "Domaines":           "#009639",
            "Objets de données":  "#009639",
        }
        kpi_rows = [
            ("Score Global",   f"{g_score:.1f}%",  score_sub,               "#009639"),
            ("Échecs critiques détectés",  str(g_crit),          "échecs détectés",      "#DC2626" if g_crit else "#009639"),
            ("Avertissements détectés",    str(g_warn),          "règles en avertissement", "#D97706" if g_warn else "#009639"),
            ("Sources controlées",  str(g_tables),        "extracts surveillées",   "#2563EB"),
            ("Domaines",          str(g_domains),      f"{g_objects} objets de données", "#009639"),
        ]
        kc = st.columns(5)
        for col, (label, val, sub, border_color) in zip(kc, kpi_rows):
            sub_color = score_sub_color if label == "Score Global" else \
                        "#DC2626" if (label == "Échecs critiques détectés" and g_crit) else \
                        "#D97706" if (label == "Avertissements détectés" and g_warn) else "#6B7280"
            with col:
                st.markdown(
                    f"""<div style="background:white;border:1px solid #E5E7EB;
                            border-top:2px solid {border_color};padding:14px 16px;margin-bottom:12px;">
                      <div style="font-size:0.68rem;color:#6B7280;text-transform:uppercase;
                                  font-weight:600;letter-spacing:.08em;margin-bottom:8px;">{label}</div>
                      <div style="font-size:1.9rem;font-weight:700;color:#111827;line-height:1;margin-bottom:4px;">{val}</div>
                      <div style="font-size:0.72rem;color:{sub_color};">{sub}</div>
                    </div>""",
                    unsafe_allow_html=True,
                )
        st.markdown("<br style='margin:0;padding:0;display:block;line-height:4px;'>", unsafe_allow_html=True)
    st.markdown(
        "<div style='font-size:0.72rem;font-weight:700;color:#374151;text-transform:uppercase;"
        "letter-spacing:0.08em;margin:16px 0 10px;'>Domaines métier</div>",
        unsafe_allow_html=True,
    )

    # tables_meta and results are already filtered by user_domains at the top
    if tables_meta is not None and not tables_meta.empty and "domain" in tables_meta.columns:
        domains = sorted(tables_meta["domain"].dropna().unique().tolist())
    elif not results.empty and "domain" in results.columns:
        domains = sorted(results["domain"].dropna().unique().tolist())
    else:
        domains = []

    if not domains:
        if is_restricted:
            st.warning(
                "Aucun domaine accessible. Votre compte est restreint aux domaines : "
                + ", ".join(user_domains)
                + ". Contactez un administrateur pour élargir vos accès."
            )
        else:
            st.info("No domain data found. Make sure dq_rules.xlsx is loaded and a scan has been run.")
        return

    COLS_PER_ROW = 3
    for i in range(0, len(domains), COLS_PER_ROW):
        cols = st.columns(COLS_PER_ROW)
        for j, domain in enumerate(domains[i: i + COLS_PER_ROW]):
            with cols[j]:
                meta = _domain_meta(domain)

                # Objects list for this domain
                obj_names = []
                if tables_meta is not None and not tables_meta.empty and "domain" in tables_meta.columns:
                    dom_objects = tables_meta[tables_meta["domain"] == domain]
                    if "data_object" in dom_objects.columns:
                        obj_names = dom_objects["data_object"].dropna().unique().tolist()

                # Compute domain score from results
                dom_score = None
                dom_n_tables = 0
                dom_n_rules = 0
                if not results.empty and "domain" in results.columns:
                    dom_res = results[results["domain"] == domain] if "domain" in results.columns else pd.DataFrame()
                    if not dom_res.empty:
                        dom_score = dom_res["pass_ratio"].mean() * 100
                        dom_n_tables = dom_res["table_name"].nunique()
                        dom_n_rules = len(dom_res)

                # Status tag
                if dom_score is None:
                    tag_label, tag_bg, tag_color = "Aucune donnée", "#F3F4F6", "#6B7280"
                elif dom_score >= 90:
                    tag_label, tag_bg, tag_color = "Sain", "#F0FDF4", "#166534"
                elif dom_score >= 75:
                    tag_label, tag_bg, tag_color = "À revoir", "#FFFBEB", "#92400E"
                else:
                    tag_label, tag_bg, tag_color = "Critique", "#FEF2F2", "#991B1B"

                bar_color = "#009639" if (dom_score or 0) >= 90 else "#D97706" if (dom_score or 0) >= 75 else "#DC2626"
                bar_pct = f"{dom_score:.0f}%" if dom_score is not None else "—"
                bar_width = f"{dom_score:.0f}%" if dom_score is not None else "0%"

                st.markdown(
                    f"""<div style="background:white;border:1px solid #E5E7EB;padding:14px;margin-bottom:10px;position:relative;">
                      <div style="position:absolute;top:10px;right:10px;font-size:0.62rem;font-weight:700;
                                  text-transform:uppercase;letter-spacing:0.06em;padding:2px 7px;
                                  background:{tag_bg};color:{tag_color};">{tag_label}</div>
                      <div style="font-weight:700;color:#111827;font-size:0.88rem;margin-bottom:3px;padding-right:70px;">{domain}</div>
                      <div style="font-size:0.68rem;color:#9CA3AF;margin-bottom:12px;">
                        {dom_n_tables} extract{"s" if dom_n_tables != 1 else ""}&nbsp;·&nbsp;{dom_n_rules} règle{"s" if dom_n_rules != 1 else ""}
                      </div>
                      <div style="display:flex;align-items:center;gap:10px;">
                        <div style="flex:1;height:3px;background:#F3F4F6;">
                          <div style="height:3px;background:{bar_color};width:{bar_width};"></div>
                        </div>
                        <div style="font-size:0.82rem;font-weight:700;color:#111827;min-width:42px;text-align:right;">{bar_pct}</div>
                      </div>
                    </div>""",
                    unsafe_allow_html=True,
                )
                if st.button(
                    f"Ouvrir {domain} →",
                    key=f"btn_dom_{i}_{j}",
                    use_container_width=True,
                ):
                    st.session_state.active_domain = domain
                    st.session_state.active_object = None
                    st.session_state.active_sub_domain = None
                    st.session_state.current_page  = "domain_dashboard"
                    st.rerun()

# VIEW B: Domain → Data Objects
# ─
