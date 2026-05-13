
import json
from datetime import datetime

import pandas as pd
import streamlit as st

from src.config import Config
from src.utils.logger import logger
from src.utils.password import hash_password as _hash

_GREEN  = "#009639"
_BLUE   = "#0054A6"
_AMBER  = "#F59E0B"
_RED    = "#EF4444"
_PURPLE = "#7C3AED"
_GRAY   = "#6B7280"

ROLE_CFG = {
    "admin":   {"label": "Administrateur", "color": _PURPLE, "icon": ""},
    "steward": {"label": "Data Steward",   "color": _AMBER,  "icon": ""},
    "owner":   {"label": "Data Owner",     "color": _GREEN,  "icon": ""},
    "viewer":  {"label": "Lecteur",        "color": _BLUE,   "icon": ""},
}

ALL_PERMISSIONS = [
    ("view_all",             "Voir tous les tableaux de bord"),
    ("edit_rules",           "Modifier les règles DQ"),
    ("manage_users",         "Gérer les utilisateurs"),
    ("run_scan",             "Lancer un scan DQ"),
    ("approve_corrections",  "Approuver les corrections"),
    ("propose_corrections",  "Proposer des corrections"),
    ("view_issues",          "Voir les issues"),
    ("view_audit",           "Voir le journal d'audit"),
    ("manage_settings",      "Configurer la plateforme"),
]

ALL_DOMAINS = [
    "industrial iot", "finance", "hse",
    "maintenance & fiabilité", "supply chain", "procurement",
]

def _repo():
    """Return the shared DQRepository from session_state."""
    return st.session_state["repo"]


def _audit(action: str, target: str, performed_by: str, details: str = "") -> None:
    try:
        _repo()._upd(
            "INSERT INTO dq_admin_audit (action,target_user,performed_by,details,timestamp)"
            " VALUES (%s,%s,%s,%s,%s)",
            [action, target, performed_by, details, datetime.now().isoformat()],
        )
    except Exception as e:
        logger.warning(f"Audit log failed: {e}")


def _load_users() -> pd.DataFrame:
    try:
        df = _repo()._read_sql(
            "SELECT id,username,full_name,email,role,domains,is_active,"
            "created_at,updated_at,last_login,created_by,notes"
            " FROM dq_users ORDER BY role,username",
        )
        df["domains"] = df["domains"].apply(lambda x: json.loads(x) if x else [])
        return df
    except Exception:
        return pd.DataFrame()


def _load_roles() -> pd.DataFrame:
    try:
        df = _repo()._read_sql("SELECT * FROM dq_roles ORDER BY role_name")
        df["permissions"] = df["permissions"].apply(lambda x: json.loads(x) if x else [])
        return df
    except Exception:
        return pd.DataFrame()


def _load_audit(limit: int = 500) -> pd.DataFrame:
    try:
        return _repo()._read_sql(
            "SELECT * FROM dq_admin_audit ORDER BY timestamp DESC LIMIT %s",
            [limit],
        )
    except Exception:
        return pd.DataFrame()

def _create_user(username, password, full_name, email, role, domains, notes, by) -> tuple:
    if not username or not password:
        return False, "Identifiant et mot de passe requis."
    try:
        ok = _repo()._upd(
            "INSERT INTO dq_users"
            " (username,password_hash,full_name,email,role,domains,notes,created_by)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            [username, _hash(password), full_name, email, role,
             json.dumps(domains), notes, by],
        )
        if not ok:
            return False, f"L'identifiant **{username}** est déjà utilisé."
        _audit("CREATE_USER", username, by, f"role={role} domains={domains}")
        return True, f"Utilisateur **{username}** créé avec succès."
    except Exception as e:
        return False, str(e)


def _update_user(uid, full_name, email, role, domains, notes, is_active, by) -> tuple:
    try:
        ok = _repo()._upd(
            "UPDATE dq_users SET full_name=%s,email=%s,role=%s,domains=%s,notes=%s,"
            "is_active=%s,updated_at=%s WHERE id=%s",
            [full_name, email, role, json.dumps(domains), notes,
             int(is_active), datetime.now().isoformat(), uid],
        )
        if not ok:
            return False, "Échec de la mise à jour (erreur base de données). Vérifiez les logs."
        _audit("UPDATE_USER", str(uid), by, f"role={role} domains={domains} active={is_active}")
        return True, "Modifications sauvegardées."
    except Exception as e:
        return False, str(e)


def _reset_password(uid, new_password, by) -> tuple:
    try:
        rows = _repo()._read_sql("SELECT username FROM dq_users WHERE id=%s", [uid])
        uname = rows.iloc[0]["username"] if not rows.empty else str(uid)
        ok = _repo()._upd(
            "UPDATE dq_users SET password_hash=%s,updated_at=%s WHERE id=%s",
            [_hash(new_password), datetime.now().isoformat(), uid],
        )
        if not ok:
            return False, "Échec de la mise à jour du mot de passe (erreur base de données)."
        _audit("RESET_PASSWORD", uname, by)
        return True, "Mot de passe réinitialisé."
    except Exception as e:
        return False, str(e)


def _toggle_user(uid, activate: bool, by) -> tuple:
    try:
        rows = _repo()._read_sql("SELECT username FROM dq_users WHERE id=%s", [uid])
        uname = rows.iloc[0]["username"] if not rows.empty else str(uid)
        ok = _repo()._upd(
            "UPDATE dq_users SET is_active=%s,updated_at=%s WHERE id=%s",
            [int(activate), datetime.now().isoformat(), uid],
        )
        if not ok:
            return False, "Échec de la mise à jour du statut (erreur base de données)."
        action = "ACTIVATE_USER" if activate else "DEACTIVATE_USER"
        _audit(action, uname, by)
        label = "activé" if activate else "désactivé"
        return True, f"Utilisateur **{uname}** {label}."
    except Exception as e:
        return False, str(e)


def _update_role_permissions(role_name, permissions, by) -> tuple:
    try:
        ok = _repo()._upd(
            "UPDATE dq_roles SET permissions=%s WHERE role_name=%s",
            [json.dumps(permissions), role_name],
        )
        if not ok:
            return False, "Échec de la mise à jour des permissions (erreur base de données)."
        _audit("UPDATE_ROLE", role_name, by, f"permissions={permissions}")
        return True, f"Permissions du rôle **{role_name}** mises à jour."
    except Exception as e:
        return False, str(e)

def _role_badge(role: str) -> str:
    cfg = ROLE_CFG.get(role, {"label": role, "color": _GRAY, "icon": "?"})
    col = cfg["color"]
    return (
        f'<span style="background:{col}18;color:{col};border:1px solid {col}50;'
        f'padding:2px 8px;font-size:0.68rem;font-weight:700;letter-spacing:0.04em;">'
        f'{cfg["label"]}</span>'
    )


def _status_badge(active: int) -> str:
    if active:
        return '<span style="background:#D1FAE5;color:#065F46;padding:2px 8px;font-size:0.68rem;font-weight:700;letter-spacing:0.04em;">● Actif</span>'
    return '<span style="background:#FEE2E2;color:#991B1B;padding:2px 8px;font-size:0.68rem;font-weight:700;letter-spacing:0.04em;">○ Inactif</span>'

def render_admin_page() -> None:
    current_user = st.session_state.get("username", "admin")
    current_role = st.session_state.get("user_role", "viewer")

    if current_role != "admin":
        st.error(" Accès refusé — cette page est réservée aux administrateurs.")
        return

    st.markdown(
        f'<div style="display:flex;align-items:center;gap:14px;margin-bottom:4px;">'
        f'<div style="background:#1A1D23;color:#fff;padding:10px 16px;'
        f'font-size:1.4rem;"></div>'
        f'<div>'
        f'<h1 style="margin:0;font-size:1.6rem;color:#1F2937;">Administration de la Plateforme</h1>'
        f'<p style="margin:0;color:{_GRAY};font-size:0.85rem;">Gestion des habilitations · Rôles & Accès · Journal d\'audit</p>'
        f'</div></div>',
        unsafe_allow_html=True,
    )
    st.markdown("<br>", unsafe_allow_html=True)
    users_df = _load_users()
    if not users_df.empty:
        total    = len(users_df)
        active   = int(users_df["is_active"].sum())
        inactive = total - active
        by_role  = users_df[users_df["is_active"] == 1]["role"].value_counts()

        k_cols = st.columns(5)
        for col, (lbl, val, color) in zip(k_cols, [
            ("Utilisateurs total", total,    _BLUE),
            ("Actifs",             active,   _GREEN),
            ("Inactifs",           inactive, _RED),
            ("Admins",             int(by_role.get("admin",   0)), _PURPLE),
            ("Stewards",           int(by_role.get("steward", 0)), _AMBER),
        ]):
            col.markdown(
                f'<div style="background:white;border:1px solid #E5E7EB;border-top:2px solid {color};'
                f'border-top:3px solid {color};padding:14px 16px;text-align:center;">'
                f'<div style="font-size:0.65rem;color:{_GRAY};text-transform:uppercase;font-weight:700;'
                f'letter-spacing:.05em;margin-bottom:4px;">{lbl}</div>'
                f'<div style="font-size:1.8rem;font-weight:800;color:{color};line-height:1;">{val}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

    st.markdown("<br>", unsafe_allow_html=True)

    tab_users, tab_create, tab_roles, tab_audit = st.tabs([
        " Utilisateurs", " Nouvel Utilisateur",
        " Rôles & Permissions", " Journal d'Audit",
    ])

    with tab_users:
        if users_df.empty:
            st.info("Aucun utilisateur trouvé.")
        else:
            fc1, fc2, fc3 = st.columns([1, 1, 2])
            with fc1:
                role_filter = st.selectbox(
                    "Filtrer par rôle",
                    ["Tous les rôles"] + list(ROLE_CFG.keys()),
                    key="uf_role",
                )
            with fc2:
                status_filter = st.selectbox("Statut", ["Tous", "Actifs", "Inactifs"], key="uf_status")
            with fc3:
                search = st.text_input(" Rechercher", placeholder="Nom, email, identifiant…", key="uf_search")

            disp = users_df.copy()
            if role_filter != "Tous les rôles":
                disp = disp[disp["role"] == role_filter]
            if status_filter == "Actifs":
                disp = disp[disp["is_active"] == 1]
            elif status_filter == "Inactifs":
                disp = disp[disp["is_active"] == 0]
            if search:
                mask = (
                    disp["username"].str.contains(search, case=False, na=False) |
                    disp["full_name"].str.contains(search, case=False, na=False) |
                    disp["email"].str.contains(search, case=False, na=False)
                )
                disp = disp[mask]

            st.caption(f"{len(disp)} utilisateur(s) affiché(s)")
            st.markdown("<br>", unsafe_allow_html=True)

            COLS = 2
            rows_list = list(disp.iterrows())
            for ri in range(0, len(rows_list), COLS):
                cols = st.columns(COLS)
                for ci, (_, row) in enumerate(rows_list[ri: ri + COLS]):
                    with cols[ci]:
                        cfg  = ROLE_CFG.get(row["role"], {"color": _GRAY, "icon": "?", "label": row["role"]})
                        color = cfg["color"]
                        domains_str = ", ".join(row["domains"]) if row["domains"] else "Tous les domaines"
                        last_login  = str(row.get("last_login", "") or "Jamais connecté")[:16]

                        with st.container(border=True):
                            st.markdown(
                                f'<div style="display:flex;justify-content:space-between;align-items:flex-start;">'
                                f'<div>'
                                f'<div style="font-weight:800;font-size:1rem;color:#1F2937;">'
                                f'{row["full_name"] or row["username"]}</div>'
                                f'<div style="font-size:0.72rem;color:{_GRAY};font-family:monospace;">'
                                f'@{row["username"]}</div>'
                                f'</div>'
                                f'<div style="display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;">'
                                f'{_role_badge(row["role"])}'
                                f'{_status_badge(row["is_active"])}'
                                f'</div></div>',
                                unsafe_allow_html=True,
                            )
                            st.markdown(
                                f'<div style="margin-top:10px;font-size:0.78rem;color:{_GRAY};">'
                                f' {row["email"] or "—"}<br>'
                                f' {domains_str}<br>'
                                f' Dernière connexion : {last_login}'
                                f'</div>',
                                unsafe_allow_html=True,
                            )

                            b1, b2, b3 = st.columns(3)
                            with b1:
                                if st.button(" Modifier", key=f"edit_{row['id']}",
                                             use_container_width=True):
                                    st.session_state["admin_edit_uid"] = int(row["id"])
                                    st.session_state["admin_edit_tab"] = "edit"
                                    st.rerun()
                            with b2:
                                if st.button(" MDP", key=f"pwd_{row['id']}",
                                             use_container_width=True):
                                    st.session_state["admin_edit_uid"] = int(row["id"])
                                    st.session_state["admin_edit_tab"] = "pwd"
                                    st.rerun()
                            with b3:
                                is_me = row["username"] == current_user
                                lbl  = "⏸ Désact." if row["is_active"] else "▶ Activer"
                                if st.button(lbl, key=f"tog_{row['id']}",
                                             use_container_width=True,
                                             disabled=is_me and bool(row["is_active"]),
                                             help="Vous ne pouvez pas vous désactiver vous-même." if is_me else ""):
                                    ok, msg = _toggle_user(int(row["id"]), not row["is_active"], current_user)
                                    (st.success if ok else st.error)(msg)
                                    st.rerun()
            edit_uid = st.session_state.get("admin_edit_uid")
            edit_tab = st.session_state.get("admin_edit_tab", "edit")

            if edit_uid is not None:
                edit_row = users_df[users_df["id"] == edit_uid]
                if edit_row.empty:
                    st.session_state.pop("admin_edit_uid", None)
                else:
                    row = edit_row.iloc[0]
                    st.divider()

                    if edit_tab == "edit":
                        st.markdown(f"####  Modifier — **{row['full_name'] or row['username']}**")
                        with st.form(f"edit_form_{edit_uid}"):
                            e1, e2 = st.columns(2)
                            with e1:
                                fn  = st.text_input("Nom complet", value=row.get("full_name") or "")
                                em  = st.text_input("Email",       value=row.get("email")     or "")
                            with e2:
                                rl  = st.selectbox("Rôle", list(ROLE_CFG.keys()),
                                    index=list(ROLE_CFG.keys()).index(row["role"])
                                          if row["role"] in ROLE_CFG else 0)
                                act = st.checkbox("Compte actif", value=bool(row["is_active"]))
                            cur_doms = row["domains"] if isinstance(row["domains"], list) else []
                            doms = st.multiselect("Accès aux domaines (vide = tous)", ALL_DOMAINS, default=cur_doms)
                            nt   = st.text_area("Notes", value=row.get("notes") or "", height=60)
                            sc1, sc2 = st.columns(2)
                            with sc1:
                                save = st.form_submit_button(" Sauvegarder", type="primary", use_container_width=True)
                            with sc2:
                                cancel = st.form_submit_button(" Annuler", use_container_width=True)
                            if save:
                                ok, msg = _update_user(edit_uid, fn, em, rl, doms, nt, act, current_user)
                                if ok:
                                    st.success(msg)
                                    st.session_state.pop("admin_edit_uid", None)
                                    # If admin edited their own account, refresh session data immediately
                                    if row["username"] == current_user:
                                        st.session_state["user_role"]    = rl
                                        st.session_state["user_email"]   = em
                                        st.session_state["user_domains"] = doms
                                    st.rerun()
                                else:
                                    st.error(msg)
                            if cancel:
                                st.session_state.pop("admin_edit_uid", None)
                                st.rerun()

                    elif edit_tab == "pwd":
                        st.markdown(f"####  Réinitialisation MDP — **{row['full_name'] or row['username']}**")
                        with st.form(f"pwd_form_{edit_uid}"):
                            p1 = st.text_input("Nouveau mot de passe",   type="password")
                            p2 = st.text_input("Confirmer mot de passe", type="password")
                            pc1, pc2 = st.columns(2)
                            with pc1:
                                sub = st.form_submit_button(" Réinitialiser", type="primary", use_container_width=True)
                            with pc2:
                                can = st.form_submit_button(" Annuler", use_container_width=True)
                            if sub:
                                if not p1:
                                    st.error("Le mot de passe ne peut pas être vide.")
                                elif p1 != p2:
                                    st.error("Les mots de passe ne correspondent pas.")
                                else:
                                    ok, msg = _reset_password(edit_uid, p1, current_user)
                                    if ok:
                                        st.success(msg)
                                        st.session_state.pop("admin_edit_uid", None)
                                        st.rerun()
                                    else:
                                        st.error(msg)
                            if can:
                                st.session_state.pop("admin_edit_uid", None)
                                st.rerun()

    with tab_create:
        st.markdown("####  Créer un nouvel utilisateur")
        with st.form("create_user_form", clear_on_submit=True):
            cr1, cr2 = st.columns(2)
            with cr1:
                new_username  = st.text_input("Identifiant *",  placeholder="ex: steward3")
                new_fullname  = st.text_input("Nom complet",    placeholder="Prénom NOM")
                new_email     = st.text_input("Email",          placeholder="user@ocp.ma")
            with cr2:
                new_role      = st.selectbox("Rôle *", list(ROLE_CFG.keys()),
                                              format_func=lambda r: ROLE_CFG[r]["label"])
                new_password  = st.text_input("Mot de passe *",  type="password")
                new_password2 = st.text_input("Confirmer MDP *", type="password")

            new_domains = st.multiselect("Accès aux domaines (laisser vide = tous)", ALL_DOMAINS)
            new_notes   = st.text_area("Notes / remarques", height=60)

            role_cfg = ROLE_CFG.get(new_role, {})
            st.markdown(
                f'<div style="background:{role_cfg.get("color","#374151")}12;'
                f'border-left:3px solid {role_cfg.get("color","#374151")};'
                f'padding:8px 12px;font-size:0.8rem;margin:8px 0;">'
                f'<b>{role_cfg.get("label","")}</b>'
                f'</div>',
                unsafe_allow_html=True,
            )

            submitted = st.form_submit_button(" Créer l'utilisateur", type="primary", use_container_width=True)
            if submitted:
                if new_password != new_password2:
                    st.error(" Les mots de passe ne correspondent pas.")
                elif len(new_password) < 6:
                    st.error(" Le mot de passe doit contenir au moins 6 caractères.")
                else:
                    ok, msg = _create_user(new_username, new_password, new_fullname,
                                           new_email, new_role, new_domains, new_notes, current_user)
                    (st.success if ok else st.error)(f"{'' if ok else ''} {msg}")
                    if ok:
                        st.rerun()

    with tab_roles:
        st.markdown("####  Matrice des Rôles & Permissions")
        roles_df = _load_roles()

        if roles_df.empty:
            st.warning("Aucun rôle défini en base de données.")
            st.info("Vérifiez que les migrations DB ont bien été appliquées (init_db).")
        else:
            role_names = roles_df["role_name"].tolist()
            matrix_rows = []
            for perm_key, perm_label in ALL_PERMISSIONS:
                row_data = {"Permission": perm_label}
                for _, rrow in roles_df.iterrows():
                    row_data[rrow["role_name"]] = "" if perm_key in rrow["permissions"] else "—"
                matrix_rows.append(row_data)

            matrix_df = pd.DataFrame(matrix_rows)

            def _style_matrix(val):
                if val == "":
                    return "background:#D1FAE5;color:#065F46;font-weight:700;text-align:center;"
                if val == "—":
                    return "color:#D1D5DB;text-align:center;"
                return "font-weight:600;"

            st.dataframe(
                matrix_df.style.applymap(
                    _style_matrix,
                    subset=[r for r in role_names if r in matrix_df.columns],
                ),
                use_container_width=True,
                hide_index=True,
                column_config={"Permission": st.column_config.TextColumn("Permission", width="large")},
                height=min(80 + len(matrix_df) * 38, 500),
            )

            st.divider()
            st.markdown("####  Modifier les permissions d'un rôle")

            edit_role = st.selectbox(
                "Choisir un rôle à modifier",
                role_names,
                format_func=lambda r: ROLE_CFG.get(r, {}).get("label", r),
                key="perm_edit_role",
            )

            role_row  = roles_df[roles_df["role_name"] == edit_role].iloc[0]
            cur_perms = role_row["permissions"]

            with st.form(f"role_perm_form_{edit_role}"):
                st.markdown(f"**Permissions pour** {_role_badge(edit_role)}", unsafe_allow_html=True)
                st.markdown("<br>", unsafe_allow_html=True)

                selected_perms = []
                p_cols = st.columns(2)
                for pi, (perm_key, perm_label) in enumerate(ALL_PERMISSIONS):
                    with p_cols[pi % 2]:
                        if st.checkbox(perm_label, value=(perm_key in cur_perms),
                                       key=f"perm_{edit_role}_{perm_key}"):
                            selected_perms.append(perm_key)

                save_perms = st.form_submit_button(
                    " Sauvegarder les permissions", type="primary", use_container_width=True
                )
                if save_perms:
                    ok, msg = _update_role_permissions(edit_role, selected_perms, current_user)
                    (st.success if ok else st.error)(f"{'' if ok else ''} {msg}")
                    if ok:
                        st.rerun()
            st.divider()
            st.markdown("####  Modifier le rôle d'un utilisateur")
            st.caption("Change le rôle de l'utilisateur, ce qui modifie immédiatement ses permissions.")

            if not users_df.empty:
                active_users = users_df[users_df["is_active"] == 1].copy()
                user_options = active_users["username"].tolist()

                sel_user = st.selectbox(
                    "Utilisateur",
                    user_options,
                    format_func=lambda u: f"{active_users[active_users['username']==u].iloc[0]['full_name'] or u} (@{u})",
                    key="role_change_user",
                )
                u_row = active_users[active_users["username"] == sel_user].iloc[0]

                with st.form(f"user_role_form_{sel_user}"):
                    new_role = st.selectbox(
                        "Nouveau rôle",
                        list(ROLE_CFG.keys()),
                        index=list(ROLE_CFG.keys()).index(u_row["role"])
                              if u_row["role"] in ROLE_CFG else 0,
                        format_func=lambda r: ROLE_CFG[r]["label"],
                        key=f"new_role_{sel_user}",
                    )
                    new_doms = st.multiselect(
                        "Accès aux domaines (vide = tous)",
                        ALL_DOMAINS,
                        default=u_row["domains"] if isinstance(u_row["domains"], list) else [],
                        key=f"new_doms_{sel_user}",
                    )
                    apply_btn = st.form_submit_button(" Appliquer", type="primary", use_container_width=True)
                    if apply_btn:
                        ok, msg = _update_user(
                            int(u_row["id"]),
                            u_row.get("full_name") or "",
                            u_row.get("email") or "",
                            new_role,
                            new_doms,
                            u_row.get("notes") or "",
                            True,
                            current_user,
                        )
                        (st.success if ok else st.error)(f"{'' if ok else ''} {msg}")
                        if ok:
                            st.rerun()

    with tab_audit:
        st.markdown("####  Journal d'Audit des Actions Administratives")
        audit_df = _load_audit(limit=500)

        if audit_df.empty:
            st.info("Aucune action enregistrée.")
        else:
            ac1, ac2 = st.columns([1, 2])
            with ac1:
                action_types = ["Toutes les actions"] + sorted(audit_df["action"].unique().tolist())
                audit_action_filter = st.selectbox("Action", action_types, key="audit_action_f")
            with ac2:
                audit_search = st.text_input(" Rechercher", placeholder="utilisateur, détails…", key="audit_search")

            disp_audit = audit_df.copy()
            if audit_action_filter != "Toutes les actions":
                disp_audit = disp_audit[disp_audit["action"] == audit_action_filter]
            if audit_search:
                mask = (
                    disp_audit["target_user"].astype(str).str.contains(audit_search, case=False, na=False) |
                    disp_audit["performed_by"].str.contains(audit_search, case=False, na=False) |
                    disp_audit["details"].astype(str).str.contains(audit_search, case=False, na=False)
                )
                disp_audit = disp_audit[mask]

            st.caption(f"{len(disp_audit)} entrée(s)")

            ACTION_COLORS = {
                "CREATE_USER":     _GREEN,  "UPDATE_USER":   _BLUE,
                "DEACTIVATE_USER": _RED,    "ACTIVATE_USER": _GREEN,
                "RESET_PASSWORD":  _AMBER,  "UPDATE_ROLE":   _PURPLE,
            }

            disp_audit_display = disp_audit[
                ["timestamp", "action", "target_user", "performed_by", "details"]
            ].copy()
            disp_audit_display.columns = ["Horodatage", "Action", "Cible", "Effectué par", "Détails"]

            st.dataframe(
                disp_audit_display.style.applymap(
                    lambda v: f'background:{ACTION_COLORS.get(v, _GRAY)}15;color:{ACTION_COLORS.get(v, _GRAY)};',
                    subset=["Action"],
                ),
                use_container_width=True,
                hide_index=True,
                height=min(80 + len(disp_audit_display) * 38, 500),
                column_config={
                    "Horodatage": st.column_config.TextColumn(width="medium"),
                    "Action":     st.column_config.TextColumn(width="medium"),
                    "Détails":    st.column_config.TextColumn(width="large"),
                },
            )
            st.download_button(
                "⬇ Exporter le journal (CSV)",
                disp_audit.to_csv(index=False).encode(),
                file_name="audit_log_admin.csv", mime="text/csv",
                key="audit_export",
            )
