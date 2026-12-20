"""Yollar, .env ve config/settings.yaml okuma."""

import copy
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

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_BASE_CACHE: tuple[tuple | None, dict] | None = None
_LOCAL_CACHE: tuple[tuple | None, dict] | None = None
_MERGED_CACHE: tuple[tuple | None, tuple | None, dict] | None = None
_ENV_CACHE: tuple[tuple | None, dict[str, str | None]] | None = None


def _file_sig(path: Path) -> tuple[str, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def clear_cache() -> None:
    """YAML ve .env bellek onbellegini temizler."""
    global _BASE_CACHE, _LOCAL_CACHE, _MERGED_CACHE, _ENV_CACHE
    _BASE_CACHE = None
    _LOCAL_CACHE = None
    _MERGED_CACHE = None
    _ENV_CACHE = None


def _load_yaml(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_YAML_LOADER) or {}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _base_settings_raw() -> tuple[tuple | None, dict]:
    global _BASE_CACHE
    sig = _file_sig(SETTINGS_PATH)
    if _BASE_CACHE is not None and _BASE_CACHE[0] == sig:
        return _BASE_CACHE
    data = _load_yaml(SETTINGS_PATH) if sig is not None else {}
    _BASE_CACHE = (sig, data)
    return _BASE_CACHE


def _local_settings_raw() -> tuple[tuple | None, dict]:
    global _LOCAL_CACHE
    sig = _file_sig(LOCAL_SETTINGS_PATH)
    if _LOCAL_CACHE is not None and _LOCAL_CACHE[0] == sig:
        return _LOCAL_CACHE
    data = _load_yaml(LOCAL_SETTINGS_PATH) if sig is not None else {}
    _LOCAL_CACHE = (sig, data)
    return _LOCAL_CACHE


def local_settings() -> dict:
    return copy.deepcopy(_local_settings_raw()[1])


def settings() -> dict:
    """Varsayilanlar (config/settings.yaml) + kullanicinin yerel ayarlari (data/settings.local.yaml)."""
    global _MERGED_CACHE
    b_sig, b_data = _base_settings_raw()
    l_sig, l_data = _local_settings_raw()
    if _MERGED_CACHE is not None and _MERGED_CACHE[0] == b_sig and _MERGED_CACHE[1] == l_sig:
        return copy.deepcopy(_MERGED_CACHE[2])
    merged = _merge(b_data, l_data)
    _MERGED_CACHE = (b_sig, l_sig, merged)
    return copy.deepcopy(merged)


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
    clear_cache()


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
    clear_cache()


def env(name: str) -> str | None:
    """Anahtar .env'den mtime onbellekli okunur: arayuzdeki degisikligi ayri surec de aninda gorur."""
    global _ENV_CACHE
    sig = _file_sig(ENV_PATH)
    if _ENV_CACHE is not None and _ENV_CACHE[0] == sig:
        saved = _ENV_CACHE[1]
    else:
        saved = dotenv_values(ENV_PATH) if sig is not None else {}
        _ENV_CACHE = (sig, saved)
    if name in saved:  # dosyadaki deger (bos = silinmis) ortamdakinden onceliklidir
        return saved[name] or None
    return os.environ.get(name) or None
