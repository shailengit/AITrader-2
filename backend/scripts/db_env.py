"""Shared database credentials for TradeCraft's data-update scripts.

The daily (1d) batch, the intraday (1m) updater, and the ad-hoc research
scripts all read DB_USER / DB_PASSWORD / DB_HOST / DB_PORT from the repository
.env file -- the same one the FastAPI backend loads. No credentials are
hard-coded here.

Usage:

    from db_env import load_env
    load_env()                      # populate os.environ from <repo>/.env

    from db_env import database_url
    engine = create_engine(database_url())          # DB_NAME (default sp1500_1d)
    engine = create_engine(database_url("sp1500_1m"))

Precedence: variables already exported in the shell always win, so a one-off
run against another database only needs `DB_NAME=... ./venv/bin/python ...`.
"""

import os
from pathlib import Path
from typing import Optional, Union

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = REPO_ROOT / ".env"

DEFAULTS = {
    "DB_USER": "postgres",
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "5431",
    "DB_NAME": "sp1500_1d",
}


def _load_env_fallback(path: Path) -> None:
    """Minimal KEY=VALUE parser, used only when python-dotenv is missing."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_env(path: Optional[Union[str, Path]] = None) -> bool:
    """Load <repo>/.env into os.environ without overwriting existing values.

    Returns True when a DB_PASSWORD is available afterwards.
    """
    if os.getenv("DB_PASSWORD"):
        return True

    env_path = Path(path) if path is not None else ENV_PATH
    if not env_path.exists():
        return False

    try:
        from dotenv import load_dotenv
    except ImportError:
        _load_env_fallback(env_path)
    else:
        load_dotenv(dotenv_path=env_path, override=False)

    return bool(os.getenv("DB_PASSWORD"))


def database_url(db_name: Optional[str] = None) -> str:
    """Return a SQLAlchemy URL for `db_name` (defaults to DB_NAME)."""
    load_env()
    user = os.getenv("DB_USER", DEFAULTS["DB_USER"])
    password = os.getenv("DB_PASSWORD", "")
    host = os.getenv("DB_HOST", DEFAULTS["DB_HOST"])
    port = os.getenv("DB_PORT", DEFAULTS["DB_PORT"])
    name = db_name or os.getenv("DB_NAME", DEFAULTS["DB_NAME"])
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"
