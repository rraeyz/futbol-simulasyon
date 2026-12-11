"""Yollar, .env ve config/settings.yaml okuma."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("MATCHSIM_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "matchsim.sqlite"
ENV_PATH = ROOT / ".env"
SETTINGS_PATH = ROOT / "config" / "settings.yaml"

load_dotenv(ENV_PATH)


def settings() -> dict:
    return yaml.safe_load(SETTINGS_PATH.read_text(encoding="utf-8"))


def env(name: str) -> str | None:
    return os.environ.get(name) or None
