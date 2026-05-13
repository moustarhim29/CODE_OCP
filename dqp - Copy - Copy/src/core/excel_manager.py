
import json
import pandas as pd
from src.utils.logger import logger
from src.config import Config


REQUIRED_TABLE_COLS = [
    "zone", "table_name", "domain", "sub_domain",
    "data_owner", "data_steward", "criticality",
]

REQUIRED_RULE_COLS = [
    "zone", "table_name", "column_name", "dimension",
    "rule_type", "description", "threshold_pct", "severity",
    "GX_Expectation_Type", "GX_Parameters", "SQL_File_Path"
]


class ExcelManager:
    """Manages loading, validation, and saving of the DQ rules Excel file."""

    def __init__(self, file_path: str = None):
        self.file_path = file_path or Config.EXCEL_RULES_PATH

    def load_sheets(self) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
        """Loads the tables and rules sheets from the Excel file."""
        try:
            tables_df = pd.read_excel(self.file_path, sheet_name="tables")
            rules_df = pd.read_excel(self.file_path, sheet_name="rules")
            return tables_df, rules_df
        except FileNotFoundError:
            logger.error(f"Excel file not found: {self.file_path}")
            return None, None
        except Exception as e:
            logger.error(f"Error loading Excel: {e}")
            return None, None

    def load_registry(self) -> pd.DataFrame | None:
        """Loads the Expectations_Registry sheet."""
        try:
            return pd.read_excel(self.file_path, sheet_name="Expectations_Registry")
        except Exception:
            return None

    def save_sheets(
        self,
        tables_df: pd.DataFrame,
        rules_df: pd.DataFrame,
        registry_df: pd.DataFrame | None = None,
    ) -> bool:
        """
        Saves modified tables and rules dataframes back to the Excel file.
        Returns True on success.
        """
        try:
            with pd.ExcelWriter(self.file_path, engine="openpyxl") as writer:
                tables_df.to_excel(writer, sheet_name="tables", index=False)
                rules_df.to_excel(writer, sheet_name="rules", index=False)
                if registry_df is not None:
                    registry_df.to_excel(
                        writer, sheet_name="Expectations_Registry", index=False
                    )
            logger.info(f"Excel saved successfully to {self.file_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to save Excel: {e}")
            return False
# Schema Validation

    def validate_tables(self, df: pd.DataFrame) -> list[str]:
        """Returns list of missing required columns in the tables sheet."""
        return [c for c in REQUIRED_TABLE_COLS if c not in df.columns]

    def validate_rules(self, df: pd.DataFrame) -> list[str]:
        """Returns list of missing required columns in the rules sheet."""
        return [c for c in REQUIRED_RULE_COLS if c not in df.columns]
# Content Validation

    def validate_gx_parameters(self, df: pd.DataFrame) -> list[str]:
        """
        Validates that every GX_Parameters cell is valid JSON.
        Returns a list of error messages (empty = all valid).
        """
        errors = []
        if "GX_Parameters" not in df.columns:
            return errors

        for idx, row in df.iterrows():
            val = row.get("GX_Parameters", "{}")
            if pd.isna(val) or str(val).strip() == "":
                continue  # empty is OK — defaults to {}
            try:
                parsed = json.loads(str(val))
                if not isinstance(parsed, dict):
                    errors.append(
                        f"Row {idx + 2}: GX_Parameters must be a JSON object (dict), "
                        f"got {type(parsed).__name__}"
                    )
            except json.JSONDecodeError as e:
                col_name = row.get("column_name", "?")
                table_name = row.get("table_name", "?")
                errors.append(
                    f"Row {idx + 2} ({table_name}.{col_name}): "
                    f"Invalid JSON in GX_Parameters — {e}"
                )
        return errors

    def validate_expectation_types(
        self, rules_df: pd.DataFrame, registry_df: pd.DataFrame | None = None,
    ) -> list[str]:
        """
        Cross-checks GX_Expectation_Type against the Expectations_Registry sheet.
        Returns a list of error messages for unrecognized types.
        """
        errors = []
        if registry_df is None or registry_df.empty:
            return errors  # no registry to validate against

        if "GX_Expectation_Type" not in rules_df.columns:
            return errors
        if "GX_Expectation_Type" not in registry_df.columns:
            return errors

        valid_types = set(registry_df["GX_Expectation_Type"].dropna().unique())

        for idx, row in rules_df.iterrows():
            exp_type = row.get("GX_Expectation_Type")
            if pd.isna(exp_type) or str(exp_type).strip() == "":
                continue
            if str(exp_type).strip() not in valid_types:
                table_name = row.get("table_name", "?")
                col_name = row.get("column_name", "?")
                errors.append(
                    f"Row {idx + 2} ({table_name}.{col_name}): "
                    f"Unknown GX_Expectation_Type '{exp_type}'. "
                    f"Valid types: {', '.join(sorted(valid_types))}"
                )
        return errors
    
    def validate_engine_dispatch(self, rules_df: pd.DataFrame) -> list[str]:
        """Each rule must specify exactly ONE engine: SQL or GX, not both,
        not neither. This prevents ambiguous dispatch at scan time.
        """
        errors = []
        sql_col = "SQL_File_Path"
        gx_col = "GX_Expectation_Type"

        for col in (sql_col, gx_col):
            if col not in rules_df.columns:
                # Schema check is responsibility of validate_rules; if a
                # column is missing entirely, we silently skip XOR check.
                return errors

        for idx, row in rules_df.iterrows():
            sql_val = row.get(sql_col)
            gx_val = row.get(gx_col)
            has_sql = pd.notna(sql_val) and str(sql_val).strip() != ""
            has_gx = pd.notna(gx_val) and str(gx_val).strip() != ""

            tbl = row.get("table_name", "?")
            colname = row.get("column_name", "?")

            if not has_sql and not has_gx:
                errors.append(
                    f"Row {idx + 2} ({tbl}.{colname}): no engine configured "
                    f"— set either SQL_File_Path or GX_Expectation_Type."
                )
            elif has_sql and has_gx:
                errors.append(
                    f"Row {idx + 2} ({tbl}.{colname}): both SQL_File_Path "
                    f"and GX_Expectation_Type are set — only one engine "
                    f"per rule is allowed."
                )
        return errors

    def validate_all(
        self, tables_df: pd.DataFrame, rules_df: pd.DataFrame,
    ) -> list[str]:
        """
        Runs all validations: schema + JSON format + registry cross-check.
        Returns a combined list of error messages.
        """
        errors = []

        # Schema checks
        missing_t = self.validate_tables(tables_df)
        if missing_t:
            errors.append(f"Tables sheet missing columns: {', '.join(missing_t)}")

        missing_r = self.validate_rules(rules_df)
        if missing_r:
            errors.append(f"Rules sheet missing columns: {', '.join(missing_r)}")

        # Content validation (only if schema is OK)
        if not missing_r:
            errors.extend(self.validate_gx_parameters(rules_df))
            errors.extend(self.validate_engine_dispatch(rules_df))

            registry = self.load_registry()
            errors.extend(self.validate_expectation_types(rules_df, registry))

        return errors
