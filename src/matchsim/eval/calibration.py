"""Tahmin gunlugunden otomatik kalibrasyon duzeltmesi (yeterli kilitli tahmin birikince).

Skor matrisi tek bir us ile duzeltilir: M' = M^a / toplam. a < 1 asiri emin tahminleri yumusatir, a > 1
cekingen tahminleri keskinlestirir; tum pazarlar ayni matristen geldigi icin birbiriyle tutarli kalir.
a, kilitli tahminlerin ilk 2/3'unde secilir; son 1/3'te (gorulmemis maclar) RPS'i iyilestirmiyorsa
duzeltme uygulanmaz (a = 1). Kilitli tahminler degismez; duzeltme yalnizca sonraki tahminlere uygulanir.
"""

import json
import sqlite3
from datetime import UTC, datetime

import numpy as np

from matchsim import config
from matchsim.eval import metrics
from matchsim.sim import analytic

MIN_N = 300
GRID = np.round(np.arange(0.70, 1.301, 0.02), 2)
_cache: dict = {}


def _path():
    return config.DATA_DIR / "kalibrasyon.json"


def power(m: np.ndarray, a: float) -> np.ndarray:
    if a == 1.0:
        return m
    m = np.asarray(m, float) ** a
    return m / m.sum()


def _rps(rows, a: float) -> float:
    out = []
    for lh, la, rho, o in rows:
        k = analytic.markets(power(analytic.score_matrix(lh, la, rho), a))["1x2"]
        out.append(metrics.rps([k["1"], k["X"], k["2"]], o))
    return float(np.mean(out))


def fit(rows: list[tuple[float, float, float, int]]) -> dict:
    """rows: zaman sirasiyla (lambda_ev, lambda_dep, rho, sonuc 0/1/2)."""
    if len(rows) < MIN_N:
        return {"a": 1.0, "n": len(rows), "active": False, "reason": f"{MIN_N} maç gerekli"}
    cut = len(rows) * 2 // 3
    train, test = rows[:cut], rows[cut:]
    best = min(GRID, key=lambda a: _rps(train, float(a)))
    raw, cal = _rps(test, 1.0), _rps(test, float(best))
    ok = cal < raw and best != 1.0
    return {
        "a": float(best) if ok else 1.0,
        "n": len(rows),
        "active": bool(ok),
        "rps_test_raw": raw,
        "rps_test_cal": cal,
        "reason": "" if ok else "görülmemiş maçlarda iyileştirmedi",
    }


def refit(conn: sqlite3.Connection) -> dict:
    rows = [
        (r[0], r[1], r[2] or 0.0, 0 if r[3] > r[4] else 1 if r[3] == r[4] else 2)
        for r in conn.execute(
            "SELECT p.lambda_home, p.lambda_away, p.rho, m.home_goals, m.away_goals FROM predictions p"
            " JOIN matches m ON m.id = p.match_id WHERE p.locked = 1 AND m.home_goals IS NOT NULL"
            " AND p.lambda_home IS NOT NULL ORDER BY m.kickoff_utc"
        )
    ]
    res = fit(rows) | {"date_utc": datetime.now(UTC).isoformat(timespec="seconds")}
    _path().parent.mkdir(parents=True, exist_ok=True)
    _path().write_text(json.dumps(res), encoding="utf-8")
    return res


def fit_retrospective(conn: sqlite3.Connection) -> dict:
    """Geriye donuk (sizintisiz) simulasyonlar icin ayri kalibrasyon olcumu; predictions'a karismaz."""
    from matchsim import service

    rows = [
        (
            r["lambda_home"],
            r["lambda_away"],
            r["rho"] or 0.0,
            0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2,
        )
        for r in service.retrospective_log(conn)
    ]
    return fit(rows)


def status() -> dict | None:
    path = _path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if _cache.get("key") != (str(path), mtime):
        _cache.update(key=(str(path), mtime), value=json.loads(path.read_text(encoding="utf-8")))
    return _cache["value"]


def apply(m: np.ndarray) -> np.ndarray:
    s = status()
    return power(m, s["a"]) if s and s.get("active") else m
