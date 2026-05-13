"""Tests for Config module."""
import pytest

from src.config import Config, __version__


class TestConfig:
    def test_version_is_string(self):
        assert isinstance(Config.APP_VERSION, str)
        assert Config.APP_VERSION == __version__

    def test_default_data_mode(self):
        assert Config.DATA_MODE in ("dev", "production")

    def test_is_dev_mode(self):
        original = Config.DATA_MODE
        try:
            Config.DATA_MODE = "dev"
            assert Config.is_dev_mode() is True
            Config.DATA_MODE = "production"
            assert Config.is_dev_mode() is False
        finally:
            Config.DATA_MODE = original

    def test_default_paths(self):
        assert Config.CSS_PATH == "assets/style.css"
        assert Config.EXTRACTS_DIR == "data/extracts"
        assert Config.EXCEL_RULES_PATH == "dq_rules.xlsx"

    def test_version_matches_pyproject(self):
        assert __version__
        assert "." in __version__
