from __future__ import annotations

import os
from datetime import datetime

__version__ = "3.1.0"

_VALID_DATA_MODES = ("dev", "production")


class Config:
    """Application-wide configuration loaded from environment variables."""

    EXCEL_RULES_PATH: str = os.getenv("DQ_RULES_PATH",    "dq_rules.xlsx")
    LOG_FILE:         str = os.getenv("DQ_LOG_FILE",      "app.log")
    CSS_PATH:         str = os.getenv("DQ_CSS_PATH",      "assets/style.css")
    EXTRACTS_DIR:     str = os.getenv("DQ_EXTRACTS_DIR",  "data/extracts")
    # B5/B6 parquet cache. Kept separate from EXTRACTS_DIR so the bronze tier
    # can stay read-only (immutable raw data) while derived parquet artifacts
    # live in a writable directory.  Defaults to a `_cache` sibling of
    # EXTRACTS_DIR; override with DQ_PARQUET_CACHE_DIR.
    PARQUET_CACHE_DIR: str = os.getenv(
        "DQ_PARQUET_CACHE_DIR",
        os.path.join(os.getenv("DQ_EXTRACTS_DIR", "data/extracts"), "_cache"),
    )

    DATA_MODE:   str = os.getenv("DQ_DATA_MODE", "dev")
    APP_ENV:     str = os.getenv("DQ_APP_ENV",   "dev")
    APP_VERSION: str = __version__
    APP_BUILD:   str = "2026.03.20"
    LOG_LEVEL:   str = os.getenv("DQ_LOG_LEVEL", "INFO")

    ICEBERG_CONNECTION_STRING: str = os.getenv("DQ_ICEBERG_CONNECTION",      "iceberg://localhost:8181/default")
    ICEBERG_WRITE_NAMESPACE:   str = os.getenv("DQ_ICEBERG_WRITE_NAMESPACE", "silver.corrections")

    PG_HOST:      str = os.getenv("DQ_PG_HOST",     "")
    PG_PORT:      str = os.getenv("DQ_PG_PORT",     "5432")
    PG_USER:      str = os.getenv("DQ_PG_USER",     "dqp")
    PG_PASSWORD:  str = os.getenv("DQ_PG_PASSWORD", "dqp")
    PG_DB:        str = os.getenv("DQ_PG_DB",       "dqp")
    DATABASE_URL: str = os.getenv("DQ_DATABASE_URL", "")

    AUTH_USERNAME: str = os.getenv("DQ_AUTH_USERNAME", "ocp")
    AUTH_PASSWORD: str = os.getenv("DQ_AUTH_PASSWORD", "ocp2026")

    CRON_SCHEDULE_TIME: str = os.getenv("DQ_CRON_TIME", "02:00")

    SMTP_HOST:     str = os.getenv("DQ_SMTP_HOST",      "smtp.gmail.com")
    SMTP_PORT:     int = int(os.getenv("DQ_SMTP_PORT",  "587"))
    SMTP_TIMEOUT:  int = int(os.getenv("DQ_SMTP_TIMEOUT", "10"))
    SMTP_USER:     str = os.getenv("DQ_SMTP_USER",      "")
    SMTP_PASSWORD: str = os.getenv("DQ_SMTP_PASSWORD",  "")
    SMTP_FROM:     str = os.getenv("DQ_SMTP_FROM",      "OCP DQ Platform")
    PLATFORM_URL:  str = os.getenv("DQ_PLATFORM_URL",   "http://localhost:8502")

    _DEFAULT_PURCHASE_ORGS: tuple[str, ...] = ("PK01", "PG01", "PO03")

    _DEFAULT_PLANTS: tuple[str, ...] = (
        "YC01", "KD01", "BMF1", "KMF1", "YMF1", "HE01", "KPP1", "BL01",
        "KL01", "KL03", "KL02", "YL01", "BMC1", "KMC1", "YMC1", "BM01",
        "KM01", "YM02", "KM04", "KM02", "YM01", "KM03", "BMG1", "KMG1",
        "YMG1", "CP01", "KS02", "KS01", "YS01", "ST01", "GP01", "BU01",
        "KU01", "YU01", "CM01", "CR01", "OC01", "YM03",
    )

    @classmethod
    def is_dev_mode(cls) -> bool:
        """True in 'dev' mode: CSV/Excel extracts + PostgreSQL."""
        return cls.DATA_MODE == "dev"

    @classmethod
    def is_production_mode(cls) -> bool:
        """True in 'production' mode: Iceberg + PostgreSQL."""
        return cls.DATA_MODE == "production"

    @classmethod
    def has_postgres_config(cls) -> bool:
        """True if PostgreSQL connection parameters are available."""
        return bool(cls.DATABASE_URL or cls.PG_HOST)

    @classmethod
    def alert_enabled(cls) -> bool:
        return bool(cls.SMTP_USER and cls.SMTP_PASSWORD)

    @classmethod
    def scope_purchase_orgs(cls) -> list[str]:
        raw = os.getenv("DQ_SCOPE_PURCHASE_ORGS", "").strip()
        if raw:
            return [x.strip() for x in raw.split(",") if x.strip()]
        return list(cls._DEFAULT_PURCHASE_ORGS)

    @classmethod
    def scope_plants(cls) -> list[str]:
        raw = os.getenv("DQ_SCOPE_PLANTS", "").strip()
        if raw:
            return [x.strip() for x in raw.split(",") if x.strip()]
        return list(cls._DEFAULT_PLANTS)

    @classmethod
    def validate(cls) -> None:
        """Raise EnvironmentError at startup if critical settings are invalid."""
        errors: list[str] = []

        if cls.DATA_MODE not in _VALID_DATA_MODES:
            raise EnvironmentError(
                f"Configuration DQP invalide :\n"
                f"  • DQ_DATA_MODE='{cls.DATA_MODE}' invalide. "
                f"Valeurs acceptées : {', '.join(_VALID_DATA_MODES)}"
            )

        if not cls.has_postgres_config():
            errors.append(
                f"DQ_DATA_MODE={cls.DATA_MODE} nécessite PostgreSQL. "
                "Définir DQ_PG_HOST ou DQ_DATABASE_URL."
            )

        if cls.is_production_mode() and not cls.ICEBERG_CONNECTION_STRING:
            errors.append("DQ_ICEBERG_CONNECTION requis en mode production.")

        if cls.APP_ENV == "prod" and cls.AUTH_PASSWORD in (
            "ocp2026", "CHANGE_ME_IN_PRODUCTION", "admin2026", ""
        ):
            errors.append(
                "DQ_AUTH_PASSWORD utilise une valeur par défaut "
                "(APP_ENV=prod). Définir un mot de passe fort."
            )

        raw_users = os.getenv("DQ_USERS", "").strip()
        if raw_users:
            _bcrypt_prefix = ("$2b$", "$2a$", "$2y$")
            plaintext_users: list[str] = []
            for entry in raw_users.split(","):
                parts = [p.strip() for p in entry.strip().split(":")]
                if len(parts) >= 2:
                    pwd = parts[1]
                    if pwd and not any(pwd.startswith(p) for p in _bcrypt_prefix):
                        plaintext_users.append(parts[0])
            if plaintext_users:
                msg = (
                    f"DQ_USERS contient des mots de passe en clair pour : "
                    f"{', '.join(plaintext_users)}. "
                    "Remplacer par des hashes bcrypt (python -c \"import bcrypt; "
                    "print(bcrypt.hashpw(b'motdepasse', bcrypt.gensalt()).decode())\")."
                )
                if cls.APP_ENV == "prod":
                    errors.append(msg)
                else:
                    import logging as _logging
                    _logging.getLogger("dqp").warning(f"[Config] {msg}")

        try:
            int(os.getenv("DQ_SMTP_PORT", "587"))
        except ValueError:
            errors.append("DQ_SMTP_PORT doit être un entier (ex: 587).")

        if errors:
            raise EnvironmentError(
                "Configuration DQP invalide — corriger .env avant de démarrer :\n  • "
                + "\n  • ".join(errors)
            )

    @classmethod
    def authenticate(cls, username: str, password: str) -> dict | None:
        """Verify credentials against dq_users; return user dict or None."""
        import json as _json
        import logging

        from src.db.repository import DQRepository
        from src.utils.password import hash_password, needs_rehash, verify_password

        try:
            repo = DQRepository()
            df = repo._read_sql(
                "SELECT username, full_name, email, role, domains, is_active, password_hash "
                "FROM dq_users WHERE username=%s AND is_active=1",
                [username],
            )
            if df.empty:
                return None
            row    = df.iloc[0]
            stored = row["password_hash"]
            if not verify_password(password, stored):
                return None
            now = datetime.now().isoformat()
            if needs_rehash(stored):
                repo._upd(
                    "UPDATE dq_users SET password_hash=%s, updated_at=%s WHERE username=%s",
                    [hash_password(password), now, username],
                )
            repo._upd(
                "UPDATE dq_users SET last_login=%s WHERE username=%s",
                [now, username],
            )
            raw_domains = row.get("domains", "[]") or "[]"
            try:
                parsed_domains = _json.loads(raw_domains) if isinstance(raw_domains, str) else raw_domains
            except Exception:
                parsed_domains = []
            return {
                "username":  row["username"],
                "full_name": row["full_name"],
                "email":     row["email"],
                "role":      row["role"],
                "domains":   parsed_domains,
            }
        except Exception as e:
            logging.getLogger(__name__).error(f"authenticate: {e}")
        return None