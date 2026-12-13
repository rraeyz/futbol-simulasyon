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
    """Toplam gol marjinalini (i + j = k) koruyan skor matrisi sicaklik kalibrasyonu.

    Her toplam gol diyagonalinde M_ij^a yeniden normallestirilir; boylece beklenen toplam gol ve
    tum Alt/Ust piyasalari birebir korunurken 1-X-2 ustunluk keskinligi ayarlanir.
    """
    arr = np.asarray(m, float)
    if a == 1.0:
        return arr
    total = arr.sum()
    if total <= 0:
        return arr
    arr = arr / total
    out = np.zeros_like(arr)
    rows, cols = arr.shape
    for k in range(rows + cols - 1):
        i_min = max(0, k - (cols - 1))
        i_max = min(rows - 1, k)
        idx_i = np.arange(i_min, i_max + 1)
        idx_j = k - idx_i
        diag = arr[idx_i, idx_j]
        mass = float(diag.sum())
        if mass <= 0:
            continue
        scaled = np.power(np.maximum(diag, 0.0), a)
        s_sum = float(scaled.sum())
        out[idx_i, idx_j] = diag if s_sum <= 0 else (scaled / s_sum) * mass
    out_sum = float(out.sum())
    return out / out_sum if out_sum > 0 else arr


def _metrics(rows, a: float) -> tuple[float, float | None]:
    rps_vals = []
    ou_vals = []
    for row in rows:
        lh, la, rho, o = row[:4]
        ou_hit = row[4] if len(row) >= 5 else None
        mk = analytic.markets(power(analytic.score_matrix(lh, la, rho), a))
        k = mk["1x2"]
        rps_vals.append(metrics.rps([k["1"], k["X"], k["2"]], o))
        if ou_hit is not None:
            ou_vals.append(metrics.brier(mk["over_under"]["2.5"]["ust"], bool(ou_hit)))
    return float(np.mean(rps_vals)), (float(np.mean(ou_vals)) if ou_vals else None)


def _rps(rows, a: float) -> float:
    return _metrics(rows, a)[0]


def fit(rows: list[tuple]) -> dict:
    """rows: zaman sirasiyla (lambda_ev, lambda_dep, rho, sonuc 0/1/2[, over25_hit])."""
    if len(rows) < MIN_N:
        return {"a": 1.0, "n": len(rows), "active": False, "reason": f"{MIN_N} maç gerekli"}
    cut = len(rows) * 2 // 3
    train, test = rows[:cut], rows[cut:]
    best = min(GRID, key=lambda a: _rps(train, float(a)))
    raw, ou_raw = _metrics(test, 1.0)
    cal, ou_cal = _metrics(test, float(best))
    ou_ok = ou_raw is None or ou_cal is None or ou_cal <= ou_raw + 1e-4
    ok = cal < raw and best != 1.0 and ou_ok
    out = {
        "a": float(best) if ok else 1.0,
        "n": len(rows),
        "active": bool(ok),
        "rps_test_raw": raw,
        "rps_test_cal": cal,
        "reason": "" if ok else "görülmemiş maçlarda iyileştirmedi",
    }
    if ou_raw is not None and ou_cal is not None:
        out["brier_ou25_raw"] = ou_raw
        out["brier_ou25_cal"] = ou_cal
    return out


def refit(conn: sqlite3.Connection) -> dict:
    rows = [
        (
            r[0],
            r[1],
            r[2] or 0.0,
            0 if r[3] > r[4] else 1 if r[3] == r[4] else 2,
            int((r[3] + r[4]) > 2),
        )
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
