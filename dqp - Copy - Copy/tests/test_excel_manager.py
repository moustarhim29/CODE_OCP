"""Tests for ExcelManager — load, validate, and save dq_rules.xlsx."""

import os
import json
import tempfile

import pytest
import pandas as pd

from src.core.excel_manager import ExcelManager, REQUIRED_TABLE_COLS, REQUIRED_RULE_COLS


@pytest.fixture
def excel_path():
    path = os.path.join(tempfile.gettempdir(), "test_excel_mgr.xlsx")
    yield path
    if os.path.exists(path):
        os.remove(path)


@pytest.fixture
def valid_tables_df():
    return pd.DataFrame({
        "zone": ["Bronze"],
        "table_name": ["t1"],
        "domain": ["D1"],
        "sub_domain": ["SD1"],
        "data_owner": ["owner"],
        "data_steward": ["steward"],
        "criticality": ["high"],
    })


@pytest.fixture
def valid_rules_df():
    return pd.DataFrame({
        "zone": ["Bronze"],
        "table_name": ["t1"],
        "column_name": ["col1"],
        "dimension": ["Completeness"],
        "rule_type": ["NOT_NULL"],
        "description": ["Must not be null"],
        "threshold_pct": [0.9],
        "severity": ["critical"],
        "GX_Expectation_Type": ["expect_column_values_to_not_be_null"],
        "GX_Parameters": ["{}"],
        "SQL_File_Path": [""],
    })


@pytest.fixture
def excel_mgr(excel_path, valid_tables_df, valid_rules_df):
    """Creates an ExcelManager with a valid test Excel file."""
    with pd.ExcelWriter(excel_path) as writer:
        valid_tables_df.to_excel(writer, sheet_name="tables", index=False)
        valid_rules_df.to_excel(writer, sheet_name="rules", index=False)
    return ExcelManager(file_path=excel_path)

class TestLoadSheets:
    def test_load_valid_file(self, excel_mgr):
        tables, rules = excel_mgr.load_sheets()
        assert tables is not None
        assert rules is not None
        assert len(tables) == 1
        assert len(rules) == 1

    def test_load_missing_file(self):
        mgr = ExcelManager(file_path="/nonexistent/path.xlsx")
        tables, rules = mgr.load_sheets()
        assert tables is None
        assert rules is None

    def test_load_registry_missing(self, excel_mgr):
        result = excel_mgr.load_registry()
        assert result is None  # No Expectations_Registry sheet

    def test_load_registry_present(self, excel_path):
        registry = pd.DataFrame({"GX_Expectation_Type": ["expect_column_values_to_not_be_null"]})
        with pd.ExcelWriter(excel_path) as writer:
            pd.DataFrame({"zone": ["Bronze"]}).to_excel(writer, sheet_name="tables", index=False)
            pd.DataFrame({"zone": ["Bronze"]}).to_excel(writer, sheet_name="rules", index=False)
            registry.to_excel(writer, sheet_name="Expectations_Registry", index=False)
        mgr = ExcelManager(file_path=excel_path)
        result = mgr.load_registry()
        assert result is not None
        assert len(result) == 1

class TestSaveSheets:
    def test_save_roundtrip(self, excel_path, valid_tables_df, valid_rules_df):
        mgr = ExcelManager(file_path=excel_path)
        assert mgr.save_sheets(valid_tables_df, valid_rules_df)
        tables, rules = mgr.load_sheets()
        assert len(tables) == 1
        assert len(rules) == 1

    def test_save_with_registry(self, excel_path, valid_tables_df, valid_rules_df):
        registry = pd.DataFrame({"GX_Expectation_Type": ["expect_column_values_to_not_be_null"]})
        mgr = ExcelManager(file_path=excel_path)
        assert mgr.save_sheets(valid_tables_df, valid_rules_df, registry)

    def test_save_to_invalid_path(self, valid_tables_df, valid_rules_df):
        mgr = ExcelManager(file_path="/nonexistent/dir/file.xlsx")
        assert mgr.save_sheets(valid_tables_df, valid_rules_df) is False

class TestSchemaValidation:
    def test_valid_tables(self, excel_mgr, valid_tables_df):
        assert excel_mgr.validate_tables(valid_tables_df) == []

    def test_missing_table_columns(self, excel_mgr):
        df = pd.DataFrame({"zone": ["Bronze"]})  # Missing most cols
        missing = excel_mgr.validate_tables(df)
        assert "table_name" in missing
        assert "domain" in missing

    def test_valid_rules(self, excel_mgr, valid_rules_df):
        assert excel_mgr.validate_rules(valid_rules_df) == []

    def test_missing_rule_columns(self, excel_mgr):
        df = pd.DataFrame({"zone": ["Bronze"], "table_name": ["t1"]})
        missing = excel_mgr.validate_rules(df)
        assert "column_name" in missing
        assert "dimension" in missing

class TestContentValidation:
    def test_valid_gx_parameters(self, excel_mgr, valid_rules_df):
        errors = excel_mgr.validate_gx_parameters(valid_rules_df)
        assert errors == []

    def test_invalid_json_gx_parameters(self, excel_mgr):
        df = pd.DataFrame({
            "table_name": ["t1"],
            "column_name": ["col1"],
            "GX_Parameters": ["{invalid json}"],
        })
        errors = excel_mgr.validate_gx_parameters(df)
        assert len(errors) == 1
        assert "Invalid JSON" in errors[0]

    def test_non_dict_gx_parameters(self, excel_mgr):
        df = pd.DataFrame({
            "table_name": ["t1"],
            "column_name": ["col1"],
            "GX_Parameters": ['[1, 2, 3]'],
        })
        errors = excel_mgr.validate_gx_parameters(df)
        assert len(errors) == 1
        assert "must be a JSON object" in errors[0]

    def test_empty_gx_parameters_ok(self, excel_mgr):
        df = pd.DataFrame({
            "GX_Parameters": ["", None],
        })
        errors = excel_mgr.validate_gx_parameters(df)
        assert errors == []

    def test_no_gx_parameters_column(self, excel_mgr):
        df = pd.DataFrame({"zone": ["Bronze"]})
        errors = excel_mgr.validate_gx_parameters(df)
        assert errors == []

class TestExpectationTypeValidation:
    def test_valid_type_against_registry(self, excel_mgr, valid_rules_df):
        registry = pd.DataFrame({"GX_Expectation_Type": ["expect_column_values_to_not_be_null"]})
        errors = excel_mgr.validate_expectation_types(valid_rules_df, registry)
        assert errors == []

    def test_unknown_type_against_registry(self, excel_mgr):
        rules = pd.DataFrame({
            "table_name": ["t1"],
            "column_name": ["col1"],
            "GX_Expectation_Type": ["expect_totally_invalid"],
        })
        registry = pd.DataFrame({"GX_Expectation_Type": ["expect_column_values_to_not_be_null"]})
        errors = excel_mgr.validate_expectation_types(rules, registry)
        assert len(errors) == 1
        assert "Unknown GX_Expectation_Type" in errors[0]

    def test_no_registry_returns_no_errors(self, excel_mgr, valid_rules_df):
        errors = excel_mgr.validate_expectation_types(valid_rules_df, None)
        assert errors == []

    def test_empty_registry_returns_no_errors(self, excel_mgr, valid_rules_df):
        errors = excel_mgr.validate_expectation_types(valid_rules_df, pd.DataFrame())
        assert errors == []

class TestValidateAll:
    def test_all_valid(self, excel_mgr, valid_tables_df, valid_rules_df):
        errors = excel_mgr.validate_all(valid_tables_df, valid_rules_df)
        assert errors == []

    def test_schema_errors_skip_content(self, excel_mgr):
        tables = pd.DataFrame({"zone": ["Bronze"]})  # incomplete
        rules = pd.DataFrame({"zone": ["Bronze"]})    # incomplete
        errors = excel_mgr.validate_all(tables, rules)
        assert any("Tables sheet missing" in e for e in errors)
        assert any("Rules sheet missing" in e for e in errors)
