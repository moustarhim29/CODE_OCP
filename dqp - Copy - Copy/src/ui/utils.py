import re as _re
import unicodedata as _u

import streamlit as st


def safe_kp(s: str) -> str:
    """Build a Streamlit-safe widget-key fragment from an arbitrary domain name.

    This is the SINGLE SOURCE OF TRUTH for translating a domain name into a
    key fragment used in `st.session_state` and in widget `key=` parameters.
    Every module that builds a key from a domain MUST import this function
    rather than defining its own — otherwise `app.py` (the deep-link router)
    and the dashboard end up reading and writing different keys for the same
    domain, which is exactly what broke email pre-selection on
    «Maintenance & Fiabilité» (the `&` and the `É` survived in the dashboard's
    key but were stripped in app.py's key, so the router cleared one slot
    while the widget read another).

    Transformation:
      • NFKD-normalise to split combining characters (É → E + ◌́)
      • drop everything that doesn't survive ASCII encoding (the combining
        accents, NBSP, ZWSP, …)
      • collapse runs of non-alphanumerics into a single underscore
        (this is what removes "&", " ", "-", "/", etc.)
      • return "domain" if the result would otherwise be empty.

    Examples:
      safe_kp("Maintenance & Fiabilité") == "Maintenance_Fiabilite"
      safe_kp("Procurement")             == "Procurement"
      safe_kp("Finance / RH")            == "Finance_RH"
      safe_kp("All")                     == "All"
    """
    t = _u.normalize("NFKD", str(s or ""))
    t = t.encode("ascii", "ignore").decode("ascii")
    t = t.strip().replace(" ", "_")
    t = _re.sub(r"[^A-Za-z0-9_]+", "_", t)
    t = _re.sub(r"_+", "_", t).strip("_")
    return t or "domain"


def _get_scan_svc():
    """Return the ScanService for the current session (stored by app.py)."""
    return st.session_state["scan_svc"]


def _get_scan_result_svc():
    """Return the ScanResultService for the current session (stored by app.py)."""
    return st.session_state["scan_result_svc"]


def _get_correction_svc():
    """Return the CorrectionService for the current session (stored by app.py)."""
    return st.session_state["correction_svc"]


def show_no_scan_data(
    message: str = "Aucune donnée de scan disponible.",
    hint: str = "Lancez un scan pour voir les résultats.",
) -> bool:
    """Show empty-state with one-click scan trigger. Returns True."""
    st.info(f"{message}  \n{hint}")
    if st.button(" Lancer un scan maintenant", key="empty_state_scan_btn"):
        with st.spinner(f"Scan en cours sur {_scan_scope_label()}…"):
            _run_scan_for_current_user()
        st.rerun()
    return True

def _run_scan_for_current_user() -> list:
    """Run a DQ scan scoped to the current user's permissions.

    - Admin (or any user with empty user_domains): full scan, all domains.
    - Restricted user (steward/viewer with user_domains set): scan limited
      to those domains. Saves CPU and aligns scan scope with UI scope.

    Centralized here so every "Lancer un scan" button in the app shares
    the same scope logic. Do NOT reimplement the role check at button
    sites — call this instead.
    """
    role = st.session_state.get("user_role", "viewer")
    user_domains = st.session_state.get("user_domains", []) or []

    # Admin always gets full scope, regardless of whether user_domains
    # happens to be set (it should be empty for admins, but defensive).
    if role == "admin":
        return _get_scan_svc().run()

    # Non-admin: restrict to user_domains. If a non-admin has no domains
    # assigned, they have no scope to scan — surface this clearly.
    if not user_domains:
        st.warning(
            "Aucun domaine ne vous est assigné. Contactez un administrateur "
            "pour obtenir des accès."
        )
        return []

    return _get_scan_svc().run(domains=user_domains)


def _scan_scope_label() -> str:
    """Human-readable label describing what the next scan will cover.
    Used to make button labels and spinner text honest about scope.
    """
    role = st.session_state.get("user_role", "viewer")
    user_domains = st.session_state.get("user_domains", []) or []
    if role == "admin" or not user_domains:
        return "tous les domaines"
    if len(user_domains) == 1:
        return f"domaine «{user_domains[0]}»"
    return f"{len(user_domains)} domaines (" + ", ".join(user_domains) + ")"

def show_no_failed_rows() -> None:
    """Empty state when an issue has no real failed rows yet."""
    st.info(
        "Aucune ligne en erreur enregistrée pour cette issue.  \n"
        "Les lignes en erreur sont capturées automatiquement lors du prochain scan."
    )