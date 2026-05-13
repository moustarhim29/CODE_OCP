
import os
import pandas as pd
import streamlit as st

from src.db.repository import DQRepository
from src.core.engine import DQEngine

_REGLES_PATH = os.path.join(os.path.dirname(__file__), "../../../regles.xlsx")

_EXPECTED_COLS = [
    "Data Object", "N°", "Attribut", "Description",
    "ID", "Complétude",
    "ID2", "Validité",
    "ID3", "Cohérence",
    "ID4", "Timeliness",
    "ID5", "Exactitude",
    "ID6", "Unicité",
]


@st.cache_data(ttl=3600, show_spinner=False)
def _load_regles() -> dict:
    """Load all sheets from regles.xlsx and return a dict sheet_name -> DataFrame.

    DataFrames are cleaned: column names stripped, fully-empty rows dropped.
    """
    path = os.path.abspath(_REGLES_PATH)
    if not os.path.exists(path):
        return {}
    # read all sheets
    all_sheets = pd.read_excel(path, sheet_name=None, dtype=str)
    cleaned = {}
    for name, df in all_sheets.items():
        if df is None:
            continue
        # try common header rows: if second row empty, keep header=0
        df.columns = [str(c).strip() for c in df.columns]
        df = df.dropna(how="all")
        # reset index
        df = df.reset_index(drop=True)
        cleaned[str(name).strip()] = df
    return cleaned


def render_vue_regles(
    repo: DQRepository,
    engine: DQEngine,
    domain: str,
) -> None:
    """Render the Règles tab — table view of regles.xlsx."""

    
    sheets = _load_regles()

    if not sheets:
        st.info("Aucune règle trouvée. Vérifiez que regles.xlsx est présent à la racine du projet.")
        return

    # try to find a sheet matching the domain (case-insensitive substring match)
    domain_lower = (domain or "").strip().lower()
    matched = [name for name in sheets.keys() if domain_lower and domain_lower in name.lower()]

    if matched:
        sheet_name = matched[0]
    else:
        # allow user to choose a sheet if no direct match
        sheet_name = st.selectbox("Feuille (domaine)", options=list(sheets.keys()))

    df = sheets.get(sheet_name, pd.DataFrame())

    if df.empty:
        st.warning(f"La feuille '{sheet_name}' est vide ou n'a pas pu être lue.")
        return

    st.subheader(f"Règles: {sheet_name}")
    st.dataframe(df, use_container_width=True, hide_index=True, height=600)
