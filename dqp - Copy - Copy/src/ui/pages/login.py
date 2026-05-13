
import time
import base64
import streamlit as st
from pathlib import Path
from src.config import Config


def image_to_base64(path):
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def render_login_page():
    logo_path = Path("assets/OCP-logo.png")
    logo_base64 = image_to_base64(logo_path)

    _, col, _ = st.columns([1, 1.6, 1])
    with col:
        st.markdown(f"""
        <div style="text-align:center;margin-top:50px;margin-bottom:32px">
          <img src="data:image/png;base64,{logo_base64}"
               style="height:200px;margin-bottom:12px;" />
          <h1 style="color:#007A30;font-size:1.8rem;margin:12px 0 4px">
            Plateforme de qualité des données
          </h1>
        </div>
        """, unsafe_allow_html=True)

        with st.form("login_form"):
            username = st.text_input("Identifiant", placeholder="Votre identifiant")
            password = st.text_input(
                "Mot de passe",
                type="password",
                placeholder="Votre mot de passe"
            )

            st.markdown("<br>", unsafe_allow_html=True)

            submitted = st.form_submit_button(
                "Se connecter",
                use_container_width=True,
                type="primary"
            )

            if submitted:
                user = Config.authenticate(username.strip(), password.strip())

                if user:
                    now = time.time()
                    st.session_state.authenticated = True
                    st.session_state.username = user["username"]
                    st.session_state.user_role = user["role"]
                    st.session_state.user_email = user.get("email", "")
                    st.session_state.user_domains = user.get("domains", [])
                    st.session_state.login_time = now
                    st.session_state.last_active = now
                    st.rerun()
                else:
                    st.error("Identifiant ou mot de passe incorrect.")

        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown("""
        <div style="background:white;border:1px solid #E5E7EB;border-top:2px solid #009639;
                    padding:14px 18px;font-size:.78rem;color:#6B7280">
          <div style="font-size:0.68rem;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:10px;color:#374151">Rôles disponibles</div>
          <div><strong style="color:#111827;">Data Steward</strong> : Analyse les anomalies, propose des corrections</div>
          <div style="margin-top:6px"><strong style="color:#111827;">Data Owner</strong> : Valide et approuve</div>
          <div style="margin-top:6px"><strong style="color:#111827;">Administrateur</strong> : Accès complet</div>
        </div>""", unsafe_allow_html=True)

        st.markdown(
            f'<div style="text-align:center;margin-top:24px;color:#9CA3AF;font-size:.72rem">',
            unsafe_allow_html=True)
