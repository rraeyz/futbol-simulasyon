"""Yollar, .env ve config/settings.yaml okuma."""

import os
from pathlib import Path

import yaml
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("MATCHSIM_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "matchsim.sqlite"
# Kurulu surumde anahtarlar veri klasorunde (program klasoru guncellemede degisir).
ENV_PATH = DATA_DIR.parent / ".env" if "MATCHSIM_DATA_DIR" in os.environ else ROOT / ".env"
SETTINGS_PATH = ROOT / "config" / "settings.yaml"
LOCAL_SETTINGS_PATH = DATA_DIR / "settings.local.yaml"  # Ayarlar sekmesinin yazdigi, git disi

load_dotenv(ENV_PATH)


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def local_settings() -> dict:
    if LOCAL_SETTINGS_PATH.exists():
        return yaml.safe_load(LOCAL_SETTINGS_PATH.read_text(encoding="utf-8")) or {}
    return {}


def settings() -> dict:
    """Varsayilanlar (config/settings.yaml) + kullanicinin yerel ayarlari (data/settings.local.yaml)."""
    return _merge(yaml.safe_load(SETTINGS_PATH.read_text(encoding="utf-8")), local_settings())


def save_local(path: str, value) -> None:
    """Noktali yol ('simulation.n_match') ile tek bir yerel ayari yazar."""
    data = local_settings()
    node = data
    *parents, last = path.split(".")
    for key in parents:
        node = node.setdefault(key, {})
    node[last] = value
    LOCAL_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_SETTINGS_PATH.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def reset_local(path: str) -> None:
    data = local_settings()
    node = data
    *parents, last = path.split(".")
    for key in parents:
        node = node.get(key, {})
    node.pop(last, None)
    LOCAL_SETTINGS_PATH.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def env(name: str) -> str | None:
    """Anahtar her cagrida .env'den okunur: arayuzde kaydedilen anahtari ayri surecteki toplayici da gorur."""
    saved = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    if name in saved:  # dosyadaki deger (bos = silinmis) ortamdakinden onceliklidir
        return saved[name] or None
    return os.environ.get(name) or None
