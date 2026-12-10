"""Settings read from environment variables (see .env.example). No secrets in code."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]  # forecast_service/


def _load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from .env into os.environ (real env vars win).
    Lets `python -m ml.train` etc. run locally without exporting variables."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


if "pytest" not in sys.modules:  # tests set their own environment
    _load_dotenv(ROOT / ".env")

# Default alert thresholds; editable at runtime through PUT /api/v1/mlops/config.
DEFAULT_THRESHOLDS: dict[str, float] = {
    "wape_ratio": 1.2,  # rolling 4-week WAPE / validation WAPE
    "rel_mase": 1.0,  # model worse than naive
    "bias": 0.05,  # |relative bias|
    "psi": 0.2,  # feature drift
    "nan_share_jump": 0.1,  # NaN share at inference minus training NaN share
    "consecutive_weeks": 2,  # a metric rule fires after this many bad weeks in a row
}


def _url_from_postgres_vars() -> str:
    """Build the DB URL from the same POSTGRES_* variables the db container uses,
    so the password lives in one place only."""
    user = quote(os.environ.get("POSTGRES_USER", "forecast"), safe="")
    password = quote(os.environ.get("POSTGRES_PASSWORD", "forecast"), safe="")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5432")
    db = os.environ.get("POSTGRES_DB", "forecast")
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


def _parse_keys(raw: str) -> dict[str, str]:
    """API_KEYS="user:key1,ml_engineer:key2" -> {key: role}."""
    keys: dict[str, str] = {}
    for part in filter(None, (p.strip() for p in raw.split(","))):
        role, _, key = part.partition(":")
        if role not in ("user", "ml_engineer") or not key:
            raise ValueError(f"bad API_KEYS entry {part!r}; expected role:key with role user|ml_engineer")
        keys[key] = role
    return keys


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL") or _url_from_postgres_vars())
    api_keys: dict[str, str] = field(default_factory=lambda: _parse_keys(os.environ.get("API_KEYS", "")))
    # a relative MODEL_DIR (e.g. ./artifacts in .env) is relative to forecast_service/
    model_dir: Path = field(default_factory=lambda: ROOT / os.environ.get("MODEL_DIR", "artifacts"))
    log_level: str = field(default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO"))
    demo_mode: bool = field(default_factory=lambda: os.environ.get("DEMO_MODE", "false").lower() in ("1", "true", "yes"))
    cors_origins: list[str] = field(
        default_factory=lambda: os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")
    )
    api_url: str = field(default_factory=lambda: os.environ.get("API_URL", "http://localhost:8000"))
    # Pipeline page (ML Console): Prefect API to read runs from, and the public UIs to link to. Empty = not deployed.
    prefect_api_url: str = field(default_factory=lambda: os.environ.get("PREFECT_API_URL", ""))
    prefect_api_auth: str = field(default_factory=lambda: os.environ.get("PREFECT_API_AUTH_STRING", ""))
    prefect_ui_url: str = field(default_factory=lambda: os.environ.get("PREFECT_UI_URL", ""))
    mlflow_ui_url: str = field(default_factory=lambda: os.environ.get("MLFLOW_UI_URL", ""))


@lru_cache
def get_settings() -> Settings:
    return Settings()
