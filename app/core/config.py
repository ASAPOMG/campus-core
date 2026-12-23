"""Runtime configuration. All secrets are supplied by the installation."""
import os
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit


def required(name, minimum=1):
    value = os.environ.get(name, "").strip()
    if len(value) < minimum:
        raise RuntimeError(f"Falta configurar {name} (mínimo {minimum} caracteres).")
    return value


@dataclass(frozen=True)
class Settings:
    app_name: str
    institution_name: str
    campus_timezone: str
    secret_key: str
    database_url: str
    evaluation_session_prepare_minutes: int
    evaluation_session_completion_minutes: int


@lru_cache
def get_settings() -> Settings:
    url = required("DATABASE_URL")
    if urlsplit(url).scheme != "postgresql+psycopg":
        raise RuntimeError("DATABASE_URL debe usar postgresql+psycopg.")
    return Settings(
        app_name=os.getenv("APP_NAME") or "Campus Core",
        institution_name=os.getenv("INSTITUTION_NAME") or "Mi universidad",
        campus_timezone=os.getenv("CAMPUS_TIMEZONE") or "America/Mexico_City",
        secret_key=required("APP_SECRET_KEY", 32),
        database_url=url,
        evaluation_session_prepare_minutes=int(os.getenv("EVALUATION_SESSION_PREPARE_MINUTES", "30")),
        evaluation_session_completion_minutes=int(os.getenv("EVALUATION_SESSION_COMPLETION_MINUTES", "60")),
    )


settings = get_settings()
