"""Tests for Config.validate() — configuration guard at startup."""
import pytest
from unittest.mock import patch


def _validate_with(**env_overrides):
    """Helper: patch env vars then reload Config and call validate()."""
    import importlib
    import src.config as config_mod
    defaults = {
        "DQ_DATA_MODE":        "dev",
        "DQ_APP_ENV":          "dev",
        "DQ_AUTH_PASSWORD":    "some_password",
        "DQ_PG_HOST":          "localhost",
        "DQ_DATABASE_URL":     "",
        "DQ_ICEBERG_CONNECTION": "",
        "DQ_SMTP_PORT":        "587",
    }
    defaults.update(env_overrides)
    with patch.dict("os.environ", defaults, clear=False):
        importlib.reload(config_mod)
        config_mod.Config.validate()


def test_valid_dev_mode_with_pg():
    """dev mode with DQ_PG_HOST set — should not raise."""
    _validate_with(DQ_DATA_MODE="dev", DQ_PG_HOST="localhost")


def test_valid_production_mode():
    """production mode with PG and Iceberg — should not raise."""
    _validate_with(
        DQ_DATA_MODE="production",
        DQ_PG_HOST="localhost",
        DQ_ICEBERG_CONNECTION="iceberg://host:8181/default",
    )


def test_invalid_data_mode():
    with pytest.raises(EnvironmentError, match="invalide"):
        _validate_with(DQ_DATA_MODE="staging")


def test_test_mode_rejected():
    """'test' is no longer a valid mode — must raise."""
    with pytest.raises(EnvironmentError, match="invalide"):
        _validate_with(DQ_DATA_MODE="test")


def test_dev_mode_without_pg_raises():
    with pytest.raises(EnvironmentError, match="PostgreSQL"):
        _validate_with(DQ_DATA_MODE="dev", DQ_PG_HOST="", DQ_DATABASE_URL="")


def test_production_without_pg_raises():
    with pytest.raises(EnvironmentError, match="PostgreSQL"):
        _validate_with(DQ_DATA_MODE="production", DQ_PG_HOST="", DQ_DATABASE_URL="")


def test_production_without_iceberg_raises():
    with pytest.raises(EnvironmentError, match="ICEBERG"):
        _validate_with(
            DQ_DATA_MODE="production",
            DQ_PG_HOST="localhost",
            DQ_ICEBERG_CONNECTION="",
        )


def test_default_password_in_prod_raises():
    with pytest.raises(EnvironmentError, match="mot de passe"):
        _validate_with(
            DQ_DATA_MODE="dev",
            DQ_APP_ENV="prod",
            DQ_AUTH_PASSWORD="admin2026",
        )


def test_invalid_smtp_port_raises():
    with pytest.raises(EnvironmentError, match="SMTP_PORT"):
        _validate_with(DQ_SMTP_PORT="not_a_number")
