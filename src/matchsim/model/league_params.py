"""Lig bazli ve global ogrenilen model parametreleri (DATA_DIR/lig_parametreleri.yaml).

Dosya yoksa veya `enabled: false` ise tum sorgular guvenli kod varsayilanlarini dondurur.
Degerler her zaman sinirli araliklara kirpilir.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import yaml

from matchsim import config

BOUNDS: dict[str, tuple[float, float]] = {
    "xi": (0.001, 0.006),
    "fast_w": (0.0, 0.6),
    "draw_k": (0.0, 0.25),
    "market_w_ab": (0.0, 0.9),
    "market_w_cm": (0.0, 0.9),
}

_CACHE: dict[str, object] = {"path": None, "mtime": None, "data": {}}


def params_path() -> Path:
    return config.DATA_DIR / "lig_parametreleri.yaml"


def _load() -> dict:
    p = params_path()
    if not p.exists():
        _CACHE.update(path=str(p), mtime=None, data={})
        return {}
    mtime = p.stat().st_mtime
    if _CACHE["path"] != str(p) or _CACHE["mtime"] != mtime:
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except Exception:
            raw = {}
        _CACHE.update(path=str(p), mtime=mtime, data=raw if isinstance(raw, dict) else {})
    data = _CACHE["data"]
    return data if isinstance(data, dict) else {}


def _clip(key: str, val: float) -> float:
    lo, hi = BOUNDS.get(key, (-1e9, 1e9))
    return float(np.clip(float(val), lo, hi))


def global_get(key: str, default: float) -> float:
    data = _load()
    if not data.get("enabled"):
        return float(default)
    g = data.get("global")
    if isinstance(g, dict) and g.get(key) is not None:
        return _clip(key, float(g[key]))
    return float(default)


def get(comp: int | None, key: str, default: float) -> float:
    data = _load()
    if not data.get("enabled"):
        return float(default)
    if comp is not None:
        leagues = data.get("leagues")
        if isinstance(leagues, dict):
            entry = leagues.get(int(comp))
            if entry is None:
                entry = leagues.get(str(int(comp)))
            if isinstance(entry, dict) and entry.get(key) is not None:
                return _clip(key, float(entry[key]))
    return global_get(key, default)


def signature() -> tuple:
    """Onbellek gecersizlestirme imzasi: dosya mtime + aktif kod varsayilanlari."""
    from matchsim.model import dixon_coles

    p = params_path()
    mtime = p.stat().st_mtime if p.exists() else None
    return (
        str(p),
        mtime,
        float(dixon_coles.XI),
        float(dixon_coles.FAST_W),
        float(dixon_coles.FAST_XI),
        float(dixon_coles.FAST_GOAL_W),
    )
