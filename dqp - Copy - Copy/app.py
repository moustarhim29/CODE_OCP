import os
import time

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"), override=True)
except ImportError:
    pass

import streamlit as st

from src.config import Config

try:
    Config.validate()
except EnvironmentError as _cfg_err:
    st.error(f"**Erreur de configuration DQP**\n\n{_cfg_err}\n\nCorriger `.env` et relancer l'application.")
    st.stop()

from src.core.constants import PRIMARY_GREEN
from src.core.engine import DQEngine
from src.db.repository import DQRepository
from src.services.correction_service import CorrectionService
from src.services.issue_service import IssueService
from src.services.scan_result_service import ScanResultService
from src.services.scan_service import ScanService
from src.ui.pages.login import render_login_page

st.set_page_config(
    page_title="OCP Group – Cockpit Qualité des Données",
    page_icon="",
    layout="wide",
)

with open(Config.CSS_PATH) as f:
    st.markdown(f"<style>\n{f.read()}\n</style>", unsafe_allow_html=True)


@st.cache_resource
def _bootstrap_db() -> DQRepository:
    r = DQRepository()
    r.init_db()
    return r


_repo_bootstrap = _bootstrap_db()


@st.cache_resource
def _sync_users_once(snapshot: str) -> None:  # noqa: ARG001
    _repo_bootstrap._sync_env_users()


_sync_users_once(os.getenv("DQ_USERS", ""))

_IDLE_TIMEOUT_S = 3600

_SESSION_KEYS = (
    "authenticated", "username", "user_role", "user_email", "user_domains",
    "login_time", "last_active",
    "scan_svc", "repo", "engine", "issue_svc", "correction_svc",
    "scan_result_svc", "current_page", "active_nav",
    "admin_edit_uid", "admin_edit_tab",
)

# ── Stash deep-link query params BEFORE the auth gate ──────────────────────
# When a recipient clicks an email link they are usually unauthenticated.
# Streamlit will then run the login page and stop the script — by the time
# the user submits credentials and the script reruns, st.query_params can be
# empty (depending on Streamlit version, browser, and whether the form
# submit replaced the URL).  Stashing the params in session_state on the
# very first run is what guarantees the deep-link survives the login
# round-trip; the routing happens further down once auth is confirmed.
def _stash_deep_link_from_url() -> None:
    qp = st.query_params
    if not qp:
        return
    # qp values can be lists (Streamlit returns lists). Extract first element.
    nav_val = qp.get("nav", [""])
    nav_first = nav_val[0] if isinstance(nav_val, (list, tuple)) else nav_val
    if nav_first != "lignes":
        return
    # Only stash once per session — repeated stashing on every rerun would
    # mean a user who manually clears their filters has them reset.
    if st.session_state.get("_deep_link_stashed"):
        return
    st.session_state["_deep_link_stashed"] = True
    def _first(qp_val):
        if isinstance(qp_val, (list, tuple)):
            return qp_val[0] if qp_val else ""
        return qp_val or ""
    from urllib.parse import unquote_plus as _unq
    import unicodedata as _u

    def _norm_q(s: str) -> str:
        # decode percent/plus, normalize NFC, replace NBSP/ZWSP and trim
        try:
            t = _unq(s or "")
        except Exception:
            t = s or ""
        t = _u.normalize("NFC", str(t))
        t = t.replace("\u00A0", " ").replace("\u200B", "").strip()
        return t

    st.session_state["_deep_link_payload"] = {
        "domain":    _norm_q(_first(qp.get("domain", ""))),
        "table":     _norm_q(_first(qp.get("table", ""))),
        "column":    _norm_q(_first(qp.get("column", ""))),
        "dimension": _norm_q(_first(qp.get("dimension", ""))),
    }
    try:
        from src.utils.logger import logger as _lg
        _lg.info(
            "DEEPLINK[stash] payload=%r",
            st.session_state["_deep_link_payload"],
        )
    except Exception:
        pass
    # Clear the URL so it doesn't keep re-firing on every interaction.
    try:
        st.query_params.clear()
    except Exception:
        pass


_stash_deep_link_from_url()

if st.session_state.get("authenticated", False):
    last = st.session_state.get("last_active", time.time())
    if time.time() - last > _IDLE_TIMEOUT_S:
        for k in _SESSION_KEYS:
            st.session_state.pop(k, None)
        st.warning("Session expirée — veuillez vous reconnecter.")
    else:
        st.session_state["last_active"] = time.time()

if not st.session_state.get("authenticated", False):
    render_login_page()
    st.stop()


def _refresh_user_session(username: str) -> None:
    """Re-read role/email/domains from DB on every rerun so admin changes take
    effect without requiring re-login. Reuses the bootstrap repository."""
    import json as _json
    try:
        df = _repo_bootstrap._read_sql(
            "SELECT role, email, domains, is_active FROM dq_users WHERE username=%s",
            [username],
        )
        if df.empty or int(df.iloc[0]["is_active"]) == 0:
            for k in _SESSION_KEYS:
                st.session_state.pop(k, None)
            st.warning("Votre compte a été désactivé. Contactez un administrateur.")
            st.stop()
        row = df.iloc[0]
        raw_domains = row.get("domains", "[]") or "[]"
        try:
            parsed_domains = _json.loads(raw_domains) if isinstance(raw_domains, str) else raw_domains
        except Exception:
            parsed_domains = []
        st.session_state["user_role"]    = row["role"]
        st.session_state["user_email"]   = row.get("email", "")
        st.session_state["user_domains"] = parsed_domains
    except Exception:
        pass


_refresh_user_session(st.session_state.get("username", ""))

if "scan_svc" not in st.session_state:
    _repo      = DQRepository()
    _engine    = DQEngine(_repo, excel_path=Config.EXCEL_RULES_PATH)
    _issue_svc = IssueService(_repo, tables_meta=_engine.get_tables_metadata())
    _corr_svc  = CorrectionService(_repo)
    _scan_svc  = ScanService(engine=_engine, repo=_repo, issue_service=_issue_svc)
    _scan_res  = ScanResultService(_repo)

    st.session_state["repo"]            = _repo
    st.session_state["engine"]          = _engine
    st.session_state["issue_svc"]       = _issue_svc
    st.session_state["correction_svc"]  = _corr_svc
    st.session_state["scan_svc"]        = _scan_svc
    st.session_state["scan_result_svc"] = _scan_res

repo            = st.session_state["repo"]
engine          = st.session_state["engine"]
correction_svc  = st.session_state["correction_svc"]
scan_svc        = st.session_state["scan_svc"]
scan_result_svc = st.session_state["scan_result_svc"]

if "current_page" not in st.session_state:
    st.session_state.current_page = "domain_selector"


# ── Deep-link router ─────────────────────────────────────────────────────
# Now that auth is confirmed and services are bootstrapped, read the
# stashed payload (if any) and route to the right domain + tab.  We do
# NOT pre-set the vle_{kp}_table / col / dim widget keys here — that
# approach is fragile because:
#   • the dashboard's outer filters can still trim filtered_data before
#     vue_lignes_echec sees it;
#   • the col/dim selectbox options depend on the chosen table, so a
#     value that's valid for one table may be silently dropped for
#     another;
#   • Streamlit's "set widget key before render" rule has subtle timing
#     issues across versions when a widget was instantiated in a prior
#     run of the same session.
#
# Instead we hand the raw payload to render_vue_lignes_echec via
# st.session_state["_deep_link_apply"], which the line view consumes
# AFTER the table is resolved — at which point it knows exactly which
# columns and dimensions are valid options and can safely set the keys
# and call st.rerun() to bind them on a clean re-render.
def _route_deep_link() -> None:
    payload = st.session_state.get("_deep_link_payload")
    if not payload:
        return
    if st.session_state.get("_deep_link_routed"):
        return
    st.session_state["_deep_link_routed"] = True

    domain = payload.get("domain", "") or ""
    if not domain:
        return

    # 1. Open the right domain on the dashboard
    st.session_state["active_domain"] = domain
    st.session_state["current_page"]  = "domain_dashboard"
    st.session_state["active_nav"]    = "Vue Domaines"

    # 2. Activate the "Lignes en Échec" tab
    # Use the shared `safe_kp` from src.ui.utils so app.py, domain_dashboard.py
    # and vue_lignes_echec.py all derive the SAME key fragment from the same
    # domain. Defining a local copy here is what previously caused
    # «Maintenance & Fiabilité» email links to land on the right page but
    # leave Attribut/Dimension on "Tous"/"Toutes" — app.py was clearing keys
    # under "MAINTENANCE_FIABILITE" while the dashboard was using
    # "MAINTENANCE_&_FIABILITÉ" (raw replace-space-with-underscore).
    from src.ui.utils import safe_kp as _safe_kp

    kp = _safe_kp(domain)
    st.session_state[f"active_tab_{kp}"] = "lignes"

    # 3. Reset the dashboard's outer filters so the deep-linked table
    #    cannot be trimmed out by a multiselect persisted from a prior
    #    visit.  Keys come from src/ui/pages/domain_dashboard.py:
    #        fkey = f"global_{kp}"
    #        sd_filter_{fkey}, obj_filter_{fkey}, source_filter_{fkey},
    #        tbl_filter_{fkey}, plus the _prev_* trackers used for
    #        cascade detection.
    _fkey = f"global_{kp}"
    for _k in (
        f"sd_filter_{_fkey}",
        f"obj_filter_{_fkey}",
        f"source_filter_{_fkey}",
        f"tbl_filter_{_fkey}",
        f"_prev_sd_{_fkey}",
        f"_prev_obj_{_fkey}",
        f"_prev_src_{_fkey}",
    ):
        st.session_state.pop(_k, None)

    # 4. Drop any stale vle_* widget values from a prior visit so they
    #    don't fight with the values vue_lignes_echec is about to apply.
    for _f in ("table", "col", "dim", "exp_req", "exp_data", "exp_sig"):
        st.session_state.pop(f"vle_{kp}_{_f}", None)

    # 5. Hand the payload to render_vue_lignes_echec.  It consumes this
    #    after the table is resolved (see vue_lignes_echec.py).
    st.session_state["_deep_link_apply"] = {
        "domain":    domain,
        "table":     payload.get("table", "")     or "",
        "column":    payload.get("column", "")    or "",
        "dimension": payload.get("dimension", "") or "",
    }
    try:
        from src.utils.logger import logger as _lg
        _lg.info(
            "DEEPLINK[route] domain=%r kp=%r fkey=%r set _deep_link_apply=%r",
            domain, kp, _fkey, st.session_state["_deep_link_apply"],
        )
    except Exception:
        pass


_route_deep_link()


def navigate_to(page: str, label: str | None = None) -> None:
    st.session_state.current_page = page
    if label:
        st.session_state.active_nav = label
    st.rerun()


st.sidebar.markdown(
    f"""
    <div style="padding:16px 16px 12px;border-bottom:1px solid #2A2E38;margin-bottom:4px;">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">
            <div style="background:{PRIMARY_GREEN};color:#fff;padding:4px 8px;font-weight:700;font-size:0.8rem;letter-spacing:0.5px;">OCP</div>
            <div>
                <div style="font-weight:600;font-size:0.82rem;color:#fff;">OCP Group</div>
                <div style="font-size:0.68rem;color:#6B7280;">Division Mining · DQ Platform</div>
            </div>
        </div>
        <div style="font-size:0.7rem;color:#6B7280;display:flex;align-items:center;gap:6px;">
            <span style="width:6px;height:6px;background:#009639;border-radius:50%;display:inline-block;flex-shrink:0;"></span>
            <span style="color:#9CA3AF;font-weight:500;">{st.session_state.get('username','')}</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)


def nav_button(label: str, target_page: str, icon: str = "") -> None:
    is_active = st.session_state.get("active_nav", "") == label
    if st.button(
        f"{icon} {label}",
        key=f"nav_{label}",
        use_container_width=True,
        type="primary" if is_active else "secondary",
    ):
        navigate_to(target_page, label)


with st.sidebar.expander("NAVIGATION", expanded=True):
    nav_button("Vue Domaines", "domain_selector")

with st.sidebar.expander("QUALITÉ & ACTIONS", expanded=True):
    nav_button("Corrections", "corrections")

if st.session_state.get("user_role") == "admin":
    with st.sidebar.expander("ADMINISTRATION", expanded=False):
        nav_button("Habilitations", "admin")

st.sidebar.markdown("<div style='flex-grow:1'></div>", unsafe_allow_html=True)
st.sidebar.divider()

if st.sidebar.button("Déconnexion", use_container_width=True):
    for k in _SESSION_KEYS:
        st.session_state.pop(k, None)
    st.rerun()


page = st.session_state.current_page

if page == "domain_dashboard":
    from src.ui.pages.domain_dashboard import render_domain_dashboard
    render_domain_dashboard(repo, engine, st.session_state.get("active_domain", "All"))

elif page == "domain_selector":
    from src.ui.pages.domain_selector import render_domain_selector
    render_domain_selector(repo, engine, navigate_to)

elif page == "corrections":
    from src.ui.pages.correction import render_correction_page
    render_correction_page(repo, correction_svc=correction_svc)

elif page == "admin":
    if st.session_state.get("user_role") == "admin":
        from src.ui.pages.admin import render_admin_page
        render_admin_page()
    else:
        st.error("Accès non autorisé.")

else:
    from src.ui.pages.domain_selector import render_domain_selector
    render_domain_selector(repo, engine, navigate_to)