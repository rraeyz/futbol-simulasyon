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
from matchsim.eval import journal, metrics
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
    # Diyagonalleri toplam gol sayısıyla grupla. Tek geçişte her grubun kütlesini koru.
    group = np.add.outer(np.arange(arr.shape[0]), np.arange(arr.shape[1])).ravel()
    mass = np.bincount(group, weights=arr.ravel())
    scaled = np.maximum(arr, 0).ravel() ** a
    sums = np.bincount(group, weights=scaled)
    denom = sums[group]
    out = np.divide(scaled, denom, out=np.zeros_like(scaled), where=denom > 0) * mass[group]
    out = np.where(denom > 0, out, arr.ravel()).reshape(arr.shape)
    out_sum = float(out.sum())
    return out / out_sum if out_sum > 0 else arr


def _metrics(rows, a: float) -> tuple[float, float | None, float | None]:
    rps_vals = []
    ou_vals = []
    dc12_vals = []
    for row in rows:
        lh, la, rho, o = row[:4]
        ou_hit = row[4] if len(row) >= 5 else None
        dc12_hit = row[5] if len(row) >= 6 else (o != 1)
        mk = analytic.markets(power(analytic.score_matrix(lh, la, rho), a))
        k = mk["1x2"]
        rps_vals.append(metrics.rps([k["1"], k["X"], k["2"]], o))
        dc12_vals.append(metrics.brier(mk["double_chance"]["12"], bool(dc12_hit)))
        if ou_hit is not None:
            ou_vals.append(metrics.brier(mk["over_under"]["2.5"]["ust"], bool(ou_hit)))
    return (
        float(np.mean(rps_vals)),
        (float(np.mean(ou_vals)) if ou_vals else None),
        (float(np.mean(dc12_vals)) if dc12_vals else None),
    )


def _rps(rows, a: float) -> float:
    return _metrics(rows, a)[0]


def fit(rows: list[tuple]) -> dict:
    """rows: zaman sirasiyla (lambda_ev, lambda_dep, rho, sonuc 0/1/2[, over25_hit[, dc12_hit]])."""
    if len(rows) < MIN_N:
        return {"a": 1.0, "n": len(rows), "active": False, "reason": f"{MIN_N} maç gerekli"}
    cut = len(rows) * 2 // 3
    train, test = rows[:cut], rows[cut:]
    if len(rows[0]) > 6:
        first_day = rows[cut][6][:10]
        train = [row for row in train if row[6][:10] < first_day]
        test = [row for row in rows if row[6][:10] >= first_day]
        if len(train) < MIN_N // 2:
            return {"a": 1.0, "n": len(rows), "active": False, "reason": "Farklı maç günleri gerekiyor."}
    best = min(GRID, key=lambda a: _rps(train, float(a)))
    raw, ou_raw, dc_raw = _metrics(test, 1.0)
    cal, ou_cal, dc_cal = _metrics(test, float(best))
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
    if dc_raw is not None and dc_cal is not None:
        out["brier_dc12_raw"] = dc_raw
        out["brier_dc12_cal"] = dc_cal
    return out


def market_diagnostics(rows: list[tuple]) -> dict:
    """1-X-2, 2.5 Alt/Ust, Cifte Sans 12 ve yuksek guven dilimleri icin ayrintili kalibrasyon denetimi.

    rows: (lambda_ev, lambda_dep, rho, home_goals, away_goals)
    """
    if not rows:
        return {"n": 0, "buckets": []}
    rps_list, ou_brier, dc12_brier = [], [], []
    ou_preds, ou_hits, dc12_preds, dc12_hits = [], [], [], []
    pairs: list[tuple[float, int]] = []
    for lh, la, rho, hg, ag in rows:
        o = 0 if hg > ag else 1 if hg == ag else 2
        m = apply(analytic.score_matrix(float(lh), float(la), float(rho or 0.0)))
        mk = analytic.markets(m)
        k = mk["1x2"]
        rps_list.append(metrics.rps([k["1"], k["X"], k["2"]], o))
        ou_p = float(mk["over_under"]["2.5"]["ust"])
        ou_h = int((hg + ag) > 2)
        dc_p = float(mk["double_chance"]["12"])
        dc_h = int(hg != ag)
        ou_brier.append(metrics.brier(ou_p, bool(ou_h)))
        dc12_brier.append(metrics.brier(dc_p, bool(dc_h)))
        ou_preds.append(ou_p)
        ou_hits.append(ou_h)
        dc12_preds.append(dc_p)
        dc12_hits.append(dc_h)
        pairs.extend(
            [
                (float(k["1"]), int(o == 0)),
                (float(k["2"]), int(o == 2)),
                (dc_p, dc_h),
                (ou_p, ou_h),
                (float(mk["over_under"]["2.5"]["alt"]), 1 - ou_h),
            ]
        )
    buckets = []
    for lo, hi, label in (
        (0.60, 0.70, "%60–70"),
        (0.70, 0.80, "%70–80"),
        (0.80, 0.90, "%80–90"),
        (0.90, 1.01, "%90+"),
    ):
        sub = [(p, h) for p, h in pairs if lo <= p < hi]
        if sub:
            avg_p = float(np.mean([p for p, _ in sub]))
            avg_h = float(np.mean([h for _, h in sub]))
            buckets.append(
                {
                    "dilim": label,
                    "adet": len(sub),
                    "tahmin": avg_p,
                    "gercek": avg_h,
                    "sapma": avg_h - avg_p,
                    "asiri_emin": len(sub) >= 10 and (avg_p - avg_h) > 0.06,
                }
            )
    return {
        "n": len(rows),
        "rps": float(np.mean(rps_list)),
        "brier_ou25": float(np.mean(ou_brier)),
        "ou25_pred": float(np.mean(ou_preds)),
        "ou25_actual": float(np.mean(ou_hits)),
        "brier_dc12": float(np.mean(dc12_brier)),
        "dc12_pred": float(np.mean(dc12_preds)),
        "dc12_actual": float(np.mean(dc12_hits)),
        "buckets": buckets,
    }


def refit(conn: sqlite3.Connection) -> dict:
    rows = [
        (
            r[0],
            r[1],
            r[2] or 0.0,
            0 if r[3] > r[4] else 1 if r[3] == r[4] else 2,
            int((r[3] + r[4]) > 2),
            int(r[3] != r[4]),
            r[5],
        )
        for r in conn.execute(
            "SELECT p.lambda_home, p.lambda_away, p.rho, m.home_goals, m.away_goals,m.kickoff_utc"
            " FROM predictions p"
            " JOIN matches m ON m.id = p.match_id WHERE p.locked = 1 AND m.home_goals IS NOT NULL"
            " AND m.status='FT' AND m.away_goals IS NOT NULL AND m.home_team_id<>m.away_team_id"
            " AND p.created_at_utc<m.kickoff_utc AND p.lambda_home IS NOT NULL AND p.lambda_away IS NOT NULL"
            " ORDER BY m.kickoff_utc,m.id"
        )
    ]
    res = fit(rows) | {"date_utc": datetime.now(UTC).isoformat(timespec="seconds")}
    if "rps_test_raw" not in res and (status() or {}).get("active"):
        return res | {"preserved": True}
    journal.atomic_json(_path(), res)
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
