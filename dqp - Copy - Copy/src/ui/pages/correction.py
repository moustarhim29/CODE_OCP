
import io
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from src.config import Config
from src.core.constants import (
    PRIMARY_GREEN, PRIMARY_BLUE, WARNING_COLOR, ERROR_COLOR, GRAY_COLOR,
)
from src.db.repository import DQRepository
from src.services.correction_service import CorrectionService
from src.utils.logger import logger

def _read_file(path: str) -> pd.DataFrame:
    """Read a CSV or XLSX file. All values read as str to preserve raw data."""
    ext = Path(path).suffix.lower()
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(path, engine="openpyxl", dtype=str)
    return pd.read_csv(path, dtype=str)


def _find_source_file(table_name: str) -> str | None:
    """Locate the source data file for a table.

    Search order (CSV tried before XLSX at each step):
      1. data/extracts/<zone>/<table>.csv  (all three zones)
      2. data/extracts/<zone>/<table>.xlsx (all three zones)
    """
    for zone_dir in ("bronze", "silver", "gold"):
        for ext in (".csv", ".xlsx", ".xls"):
            p = os.path.join(Config.EXTRACTS_DIR, zone_dir, f"{table_name}{ext}")
            if os.path.exists(p):
                return p
    return None


def _find_corrected_file(table_name: str) -> str | None:
    """Locate a steward-corrected snapshot if one exists (CSV or XLSX)."""
    base = Path(Config.EXTRACTS_DIR).parent / "corrected" / f"{table_name}_corrected"
    for ext in (".csv", ".xlsx"):
        candidate = str(base) + ext
        if os.path.exists(candidate):
            return candidate
    return None


def _load_source(table_name: str) -> pd.DataFrame:
    """Load original source data (CSV or XLSX)."""
    path = _find_source_file(table_name)
    if not path:
        return pd.DataFrame()
    try:
        return _read_file(path)
    except Exception as e:
        logger.error(f"_load_source {path}: {e}")
        return pd.DataFrame()


def _load_current(table_name: str) -> pd.DataFrame:
    """Load corrected snapshot if available, otherwise original source."""
    corrected = _find_corrected_file(table_name)
    if corrected:
        try:
            return _read_file(corrected)
        except Exception as e:
            logger.warning(f"Could not read corrected file {corrected}: {e}")
    return _load_source(table_name)


def _source_format(table_name: str) -> str:
    """Return the file extension of the source file, e.g. '.csv' or '.xlsx'."""
    path = _find_source_file(table_name)
    return Path(path).suffix.lower() if path else ".csv"

def _resolve_row_mask(df: pd.DataFrame, pk_col: str, row_pk: str) -> pd.Series:
    rp = str(row_pk)
    if rp.startswith("srcidx__"):
        int_part = rp[len("srcidx__"):].split("__")[0]
        try:
            int_idx = int(int_part)
            mask = pd.Series(False, index=df.index)
            if int_idx in df.index:
                mask.loc[int_idx] = True
            return mask
        except (ValueError, KeyError):
            pass
    return df[pk_col].astype(str) == rp

def _apply_corrections(
    source_df: pd.DataFrame,
    saved_corrections: pd.DataFrame,
) -> pd.DataFrame:
    """Apply saved corrections onto the source DataFrame."""
    if source_df.empty or saved_corrections.empty:
        return source_df.copy()
    result = source_df.copy()
    pk_col = source_df.columns[0]
    for _, corr in saved_corrections.iterrows():
        action = str(corr.get("correction_action", "UPDATE"))
        row_pk = str(corr.get("row_pk", ""))
        mask   = _resolve_row_mask(result, pk_col, row_pk)
        if not mask.any():
            continue
        col = str(corr.get("column_name", ""))
        if action == "UPDATE" and col in result.columns:
            result.loc[mask, col] = corr.get("corrected_value", "")
        elif action == "DELETE":
            result = result[~mask]
    return result.reset_index(drop=True)

def _save_corrections(
    correction_svc: CorrectionService,
    table_name: str,
    corrections: list,
) -> bool:
    ok = correction_svc.save_standalone(corrections)
    if ok:
        try:
            src       = _load_source(table_name)
            all_saved = correction_svc.get_standalone(table_name)
            corrected = _apply_corrections(src, all_saved)
            dest      = correction_svc.persist_corrected_snapshot(table_name, corrected)
            logger.info(f"Corrected snapshot written to: {dest}")
        except Exception as e:
            logger.warning(f"persist_corrected_snapshot failed: {e}")
    return ok

def _df_to_xlsx_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
    return buf.getvalue()

def render_correction_page(
    repo: DQRepository,
    correction_svc: CorrectionService = None,
) -> None:
    if correction_svc is None:
        correction_svc = CorrectionService(repo)
    user_role = st.session_state.get("user_role", "viewer")
    if user_role == "viewer":
        st.warning(" Accès réservé aux Data Stewards et Administrateurs.")
        return

    st.markdown(
        f'<h2 style="margin-bottom:4px"> Correction des données</h2>'
        f'<p style="color:{GRAY_COLOR};margin-top:0">'
        f'Corrigez les lignes en erreur. Sauvegardez colonne par colonne.</p>',
        unsafe_allow_html=True,
    )
    
    st.markdown("##### Étape 1: Choisir la zone et la table à corriger")

    latest = correction_svc.get_latest_results()

    all_zone_table_pairs: list = []
    steward_map: dict = {}

    # Stewards see only tables where steward_email matches their account.
    # Owners see only tables where owner_email matches their account.
    # Admins see all tables.
    current_email = st.session_state.get("user_email", "").strip().lower()
    current_role  = st.session_state.get("user_role", "viewer")

    try:
        tbl_meta = pd.read_excel(Config.EXCEL_RULES_PATH, sheet_name="tables")
        for _, row in tbl_meta.iterrows():
            tname = str(row.get("table_name", "")).strip()
            zname = str(row.get("zone", "Bronze")).strip()
            if not tname:
                continue

            # Email-based access control
            if current_role == "steward":
                row_email = str(row.get("steward_email", "")).strip().lower()
                if current_email and row_email != current_email:
                    continue
            elif current_role == "owner":
                row_email = str(row.get("owner_email", "")).strip().lower()
                if current_email and row_email != current_email:
                    continue
            # admin sees all tables (no filter)

            if Config.is_production_mode():
                if latest.empty or tname not in latest["table_name"].values:
                    continue
            else:
                # Accept table if a CSV or XLSX source file exists
                if not _find_source_file(tname):
                    continue
            pair = (zname, tname)
            if pair not in [p[:2] for p in all_zone_table_pairs]:
                fail_count = 0
                if not latest.empty and "table_name" in latest.columns:
                    fail_count = int(
                        latest[
                            (latest["table_name"] == tname)
                            & (latest["status"].isin(["FAIL", "WARN"]))
                        ].shape[0]
                    )
                all_zone_table_pairs.append((zname, tname, fail_count))
                steward_map[(zname, tname)] = {
                    "steward": row.get("data_steward", "—"),
                    "email":   row.get("steward_email", "—"),
                }
    except Exception as e:
        st.warning(f"Impossible de charger les métadonnées : {e}")
        return

    if not all_zone_table_pairs:
        if Config.is_production_mode():
            st.info("Aucune table avec anomalies trouvée dans le dernier scan.")
        else:
            st.info("Aucune table avec fichier source (CSV ou XLSX) disponible.")
        return

    zone_options = sorted({p[0] for p in all_zone_table_pairs})
    col1, col2 = st.columns(2)
    with col1:
        selected_zone = st.selectbox("Zone", zone_options)
    with col2:
        tables_in_zone = [(p[1], p[2]) for p in all_zone_table_pairs if p[0] == selected_zone]
        table_display  = {
            t: f"{t}  ({f} anomalies)" if f else t
            for t, f in tables_in_zone
        }
        selected_table = st.selectbox(
            "Table",
            list(table_display.keys()),
            format_func=lambda x: table_display.get(x, x),
        )

    if not selected_table:
        return  # Show source file format badge
    

    st.divider()
    st.markdown("##### Étape 2: Lignes en échec")

    failed_rows = correction_svc.get_failed_rows(selected_table, limit=500)
    src         = _load_current(selected_table) if Config.is_dev_mode() else pd.DataFrame()
    existing    = correction_svc.get_standalone(selected_table)

    if failed_rows.empty:
        st.success(" Aucune ligne en échec pour cette table dans le dernier scan.")
        return

    col_options = ["Toutes les colonnes"] + sorted(
        failed_rows["column_name"].unique().tolist()
        if "column_name" in failed_rows.columns else []
    )
    selected_col = st.selectbox("Filtrer par colonne", col_options)
    if selected_col != "Toutes les colonnes":
        failed_rows = failed_rows[failed_rows["column_name"] == selected_col]

    st.markdown(f"**{len(failed_rows)}** lignes affichées")
    st.markdown("##### Étape 3: Saisir les corrections")

    pk_col = src.columns[0] if not src.empty else "id"

    for idx, frow in failed_rows.iterrows():
        row_pk     = str(frow.get("row_pk", ""))
        col_name   = str(frow.get("column_name", ""))
        orig_value = str(frow.get("row_value", ""))
        rule_type  = str(frow.get("rule_type", ""))
        error_msg  = str(frow.get("error_reason", ""))

        existing_row = pd.DataFrame()
        if not existing.empty and "row_pk" in existing.columns:
            existing_row = existing[
                (existing["row_pk"] == row_pk)
                & (existing["column_name"] == col_name)
            ]

        prev_action = str(
            existing_row.iloc[0]["correction_action"]
            if not existing_row.empty else "KEEP"
        )
        prev_value = str(
            existing_row.iloc[0]["corrected_value"]
            if not existing_row.empty else orig_value
        )
        prev_note = str(
            existing_row.iloc[0].get("correction_note", "")
            if not existing_row.empty else ""
        )

        with st.expander(
            f" `{col_name}` | ligne {row_pk} | valeur actuelle : `{orig_value}`",
            expanded=False,
        ):
            st.caption(f"Règle : {rule_type} — {error_msg}")

            # Source context (works for both CSV and XLSX)
            if not src.empty:
                mask = _resolve_row_mask(src, pk_col, row_pk)
                if mask.any():
                    st.dataframe(
                        src[mask].T.rename(columns={src[mask].index[0]: "Valeur source"}),
                        use_container_width=True,
                    )

            c1, c2, c3 = st.columns([1, 2, 2])
            with c1:
                action = st.radio(
                    "Action",
                    ["UPDATE", "DELETE", "KEEP"],
                    index=["UPDATE", "DELETE", "KEEP"].index(prev_action),
                    key=f"action_{idx}_{row_pk}_{col_name}",
                    horizontal=True,
                )
            with c2:
                new_val = st.text_input(
                    "Nouvelle valeur",
                    value=prev_value if action == "UPDATE" else orig_value,
                    key=f"val_{idx}_{row_pk}_{col_name}",
                    disabled=(action != "UPDATE"),
                )
            with c3:
                note = st.text_input(
                    "Note",
                    value=prev_note,
                    key=f"note_{idx}_{row_pk}_{col_name}",
                )

            if st.button(" Sauvegarder cette ligne", key=f"save_{idx}_{row_pk}_{col_name}"):
                corr = {
                    "table_name":        selected_table,
                    "column_name":       col_name,
                    "row_pk":            row_pk,
                    "original_value":    orig_value,
                    "corrected_value":   new_val if action == "UPDATE" else orig_value,
                    "correction_note":   note,
                    "corrected_by":      st.session_state.get("username", "steward"),
                    "correction_action": action,
                }
                if _save_corrections(correction_svc, selected_table, [corr]):
                    st.success(" Ligne sauvegardée.")
                else:
                    st.error(" Erreur lors de la sauvegarde.")
    st.divider()
    st.markdown("##### Étape 4: Exporter le patch")

    all_saved = correction_svc.get_standalone(selected_table)
    if all_saved.empty:
        st.info("Aucune correction saisie pour cette table.")
        return

    st.success(f" **{len(all_saved)}** corrections enregistrées pour `{selected_table}`.")

    # Corrected dataset download (CSV + XLSX)
    if Config.is_dev_mode() and not src.empty:
        corrected_df = _apply_corrections(src, all_saved)
        with st.expander("Aperçu du dataset corrigé", expanded=False):
            st.dataframe(corrected_df.head(50), use_container_width=True)

        dl1, dl2, dl3 = st.columns(3)
        with dl1:
            st.download_button(
                "⬇ Dataset corrigé (CSV)",
                data=corrected_df.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"{selected_table}_corrected.csv",
                mime="text/csv",
            )
        with dl2:
            st.download_button(
                "⬇ Dataset corrigé (XLSX)",
                data=_df_to_xlsx_bytes(corrected_df),
                file_name=f"{selected_table}_corrected.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        with dl3:
            if st.button(" Publier vers la Data Platform", type="primary"):
                with st.spinner("Publication en cours..."):
                    dest = correction_svc.persist_corrected_snapshot(selected_table, corrected_df)
                st.success(f" Données publiées → `{dest}`")

    # Patch CSV/XLSX for Custodians
    st.markdown("**Fichier patch pour les Custodians** (instructions UPDATE / DELETE / KEEP) :")
    patch_cols = [
        c for c in ["row_pk", "column_name", "original_value", "corrected_value",
                     "correction_action", "correction_note", "corrected_by", "corrected_at"]
        if c in all_saved.columns
    ]
    patch_df = all_saved[patch_cols].copy()
    action_order = {"UPDATE": 0, "DELETE": 1, "KEEP": 2}
    patch_df["_sort"] = patch_df["correction_action"].map(action_order).fillna(9)
    patch_df = patch_df.sort_values("_sort").drop(columns=["_sort"])

    pa, pb = st.columns(2)
    with pa:
        st.download_button(
            "⬇ Patch CSV",
            data=patch_df.to_csv(index=False, encoding="utf-8-sig"),
            file_name=f"{selected_table}_patch_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
            mime="text/csv",
        )
    with pb:
        st.download_button(
            "⬇ Patch XLSX",
            data=_df_to_xlsx_bytes(patch_df),
            file_name=f"{selected_table}_patch_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
