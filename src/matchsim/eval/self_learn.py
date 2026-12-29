"""Sizintisiz oz-ogrenme (self-learning) motoru.

Ham mac xG/skor gozlemlerini DEGISTIRMEZ (veri sizintisi ve gozlem bozulmasi yaratir).
Bunun yerine yalnizca gecmis veriden gerceklesen hatalari olcup su katmanlari sizintisiz
gorulmemis-test (out-of-sample) kapisiyla gunceller:
  1. Kilitli tahmin sicaklik kalibrasyonu (calibration.refit)
  2. Kadro katmani ablasyonu (lineup_calibration.auto)
  3. Baglam katmani ablasyonu (dinlenme gunu + Avrupa maci sonrasi)
  4. Model hiperparametre uyarlamasi (goal_w: gol/xG agirligi, sup_scale: ustunluk olcegi)
  5. Sonuclanan kilitli tahminlerde hata analizi ve ders ozeti
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import yaml

from matchsim import config
from matchsim.eval import calibration, journal, lineup_calibration, metrics
from matchsim.features import context
from matchsim.model import dixon_coles, elo
from matchsim.sim import analytic

_PARAM_CACHE: dict[str, object] = {"mtime": None, "path": None, "data": None}


def learned_path() -> Path:
    return config.DATA_DIR / "ogrenilen_parametreler.yaml"


def report_path() -> Path:
    return config.DATA_DIR / "oz_ogrenme_raporu.json"


def load_learned() -> dict:
    p = learned_path()
    if not p.exists():
        return {"enabled": False}
    mtime = p.stat().st_mtime
    if _PARAM_CACHE["path"] == str(p) and _PARAM_CACHE["mtime"] == mtime and _PARAM_CACHE["data"]:
        return dict(_PARAM_CACHE["data"])  # type: ignore[arg-type]
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    _PARAM_CACHE.update(path=str(p), mtime=mtime, data=data)
    return dict(data)


def active_goal_w(default: float = dixon_coles.GOAL_W) -> float:
    data = load_learned()
    if data.get("enabled") and data.get("goal_w") is not None:
        return float(np.clip(float(data["goal_w"]), 0.2, 0.85))
    return float(default)


def active_sup_scale(default: float = dixon_coles.SUP_SCALE) -> float:
    data = load_learned()
    if data.get("enabled") and data.get("sup_scale") is not None:
        return float(np.clip(float(data["sup_scale"]), 0.85, 1.35))
    return float(default)


def _league_rows(conn: sqlite3.Connection, comp_id: int) -> list:
    return conn.execute(
        """SELECT id, kickoff_utc, home_team_id, away_team_id, home_goals, away_goals,
                  home_xg, away_xg, home_sot, away_sot, xg_source, coalesce(neutral, 0) AS neutral
           FROM matches
           WHERE home_team_id<>away_team_id AND competition = ? AND home_goals IS NOT NULL
           AND away_goals IS NOT NULL AND status='FT'
           ORDER BY kickoff_utc, id""",
        (comp_id,),
    ).fetchall()


def _eval_league_combo(
    rows: list,
    elo_map: dict[int, float],
    goal_w: float,
    sup_scale: float,
    start_idx: int,
    end_idx: int,
    step: int = 10,
    cache=None,
) -> dict:
    """Kayan pencerede (sizintisiz) belirli [start_idx, end_idx) araliginin RPS listesi."""
    if end_idx <= start_idx:
        return {}
    dates = [datetime.fromisoformat(r["kickoff_utc"]) for r in rows]
    rps_vals = {}
    cache = {} if cache is None else cache
    dc = None
    last_fit = -(10**9)
    for i in range(start_idx, end_idx):
        if dc is None or (i - last_fit) >= step:
            stop = i
            while stop and (dates[i] - dates[stop - 1]).total_seconds() < 86400:
                stop -= 1
            tr = rows[max(0, stop - 600) : stop]
            if len(tr) < 40:
                continue
            key = (rows[i]["id"], goal_w)
            if key not in cache:
                d_i = dates[i]
                days = [
                    (d_i - dates[max(0, stop - 600) + k]).total_seconds() / 86400.0 for k in range(len(tr))
                ]
                hg = [r["home_goals"] for r in tr]
                ag = [r["away_goals"] for r in tr]
                th, ta = dixon_coles.targets(
                    hg,
                    ag,
                    [r["home_xg"] for r in tr],
                    [r["away_xg"] for r in tr],
                    [r["home_sot"] for r in tr],
                    [r["away_sot"] for r in tr],
                    goal_w=goal_w,
                    xg_src=[r["xg_source"] for r in tr],
                )
                cache[key] = dixon_coles.fit(
                    [r["home_team_id"] for r in tr],
                    [r["away_team_id"] for r in tr],
                    th,
                    ta,
                    days,
                    goals=(hg, ag),
                    neutral=[bool(r["neutral"]) for r in tr],
                )
            dc = cache[key]
            last_fit = i
        r = rows[i]
        if dc.index(r["home_team_id"]) is None or dc.index(r["away_team_id"]) is None:
            continue
        lh, la = dc.lambdas(r["home_team_id"], r["away_team_id"], bool(r["neutral"]))
        bh, ba = dixon_coles.blend_with_elo(lh, la, elo_map.get(r["id"], 0.0), sup_scale=sup_scale)
        k = analytic.markets(analytic.score_matrix(bh, ba, dc.rho))["1x2"]
        o = 0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2
        rps_vals[(r["kickoff_utc"][:10], r["id"])] = metrics.rps([k["1"], k["X"], k["2"]], o)
    return rps_vals


def paired_check(reference, trial):
    """Aynı günün maçlarını birlikte örnekleyerek adayın RPS farkını ölç."""
    if not reference or reference.keys() != trial.keys():
        return {"accepted": False, "reason": "Eşleşen test örneği yok."}
    daily = {}
    for key, loss in reference.items():
        daily.setdefault(key[0], []).append(trial[key] - loss)
    n = len(reference)
    report = {"accepted": False, "days": len(daily), "n": n}
    if n < 120 or len(daily) < 15:
        return report | {"reason": "En az 120 test maçı ve 15 farklı maç günü gerekiyor."}
    sums = np.array([sum(v) for v in daily.values()])
    counts = np.array([len(v) for v in daily.values()])
    ids = np.random.default_rng(42).integers(len(daily), size=(2000, len(daily)))
    diffs = sums[ids].sum(axis=1) / counts[ids].sum(axis=1)
    lo, hi = map(float, np.quantile(diffs, [0.025, 0.975]))
    ok = hi < 0 and sums.sum() / n < -0.0001
    return report | {
        "accepted": bool(ok),
        "interval": [lo, hi],
        "reason": "RPS düşüşü desteklendi." if ok else "RPS düşüşü için yeterli kanıt yok.",
    }


def fit_model_params(
    conn: sqlite3.Connection,
    min_matches: int = 120,
    max_leagues: int = 4,
    eval_window: int = 180,
    *,
    save=True,
) -> dict:
    """Ortak takvimde önce aday seç, sonra aynı maçlarda etkin ve varsayılan modelle karşılaştır."""
    current = (active_goal_w(), active_sup_scale())
    default = (float(dixon_coles.GOAL_W), float(dixon_coles.SUP_SCALE))
    prior = {
        "enabled": current != default,
        "goal_w": current[0],
        "sup_scale": current[1],
        "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "promoted": False,
        "n_test": 0,
    }
    comps = conn.execute(
        """SELECT competition FROM matches WHERE competition IS NOT NULL
        AND status='FT' AND home_team_id<>away_team_id AND home_goals IS NOT NULL AND away_goals IS NOT NULL
        AND (home_xg IS NOT NULL OR home_sot IS NOT NULL) GROUP BY competition
        HAVING count(*)>=? ORDER BY count(*) DESC, competition LIMIT ?""",
        (min_matches, max_leagues),
    )
    leagues = {cid: _league_rows(conn, cid) for (cid,) in comps}
    dates = sorted(
        r["kickoff_utc"][:10] for rows in leagues.values() for r in rows[max(80, len(rows) - eval_window) :]
    )
    if not dates:
        return prior | {"reason": "Yeterli xG veya şut verisi yok."}
    boundary = dates[len(dates) * 2 // 3]
    slices = []
    for cid, rows in leagues.items():
        start = max(80, len(rows) - eval_window)
        cut = next((i for i, r in enumerate(rows) if r["kickoff_utc"][:10] >= boundary), len(rows))
        if cut - start < 16 or len(rows) - cut < 10:
            continue
        _, diffs = elo.run(
            [
                (r["home_team_id"], r["away_team_id"], r["home_goals"], r["away_goals"], bool(r["neutral"]))
                for r in rows
            ]
        )
        scale = elo.fit_per_100(diffs[:start], [r["home_goals"] - r["away_goals"] for r in rows[:start]])
        elo_map = {r["id"]: elo.to_goal_supremacy(diffs[i], scale) for i, r in enumerate(rows)}
        slices.append((cid, rows, elo_map, start, cut))
    if not slices:
        return prior | {"reason": "Ortak test döneminde yeterli maç yok."}
    cache = {}

    def losses(pair, test):
        result = {}
        for _, rows, elo_map, start, cut in slices:
            left, right = (cut, len(rows)) if test else (start, cut)
            result.update(_eval_league_combo(rows, elo_map, *pair, left, right, step=15, cache=cache))
        return result

    def avg(values):
        return float(np.mean(list(values.values()))) if values else 9.9

    grid = list(
        dict.fromkeys([current, default] + [(w, s) for w in (0.35, 0.5, 0.65) for s in (1.0, 1.1, 1.2)])
    )
    validation = {pair: losses(pair, False) for pair in grid}
    if not validation[current] or any(
        scores.keys() != validation[current].keys() for scores in validation.values()
    ):
        return prior | {"reason": "Karşılaştırılabilir doğrulama örneği yok."}
    best = min(grid, key=lambda pair: avg(validation[pair]))
    test = {pair: losses(pair, True) for pair in dict.fromkeys([current, default, best])}
    if not test[current] or any(scores.keys() != test[current].keys() for scores in test.values()):
        return prior | {"reason": "Karşılaştırılabilir test örneği yok."}
    check = paired_check(test[current], test[best])
    control = paired_check(test[default], test[best])
    promote = best != current and check["accepted"] and (best == default or control["accepted"])
    active = best if promote else current
    reason = check["reason"]
    if best == current:
        reason = "Doğrulamada etkin model önde veya eşit."
    elif check["accepted"] and not promote:
        reason = "Varsayılan modele karşı yeterli üstünlük yok."
    out = prior | {
        "enabled": active != default,
        "promoted": promote,
        "goal_w": active[0],
        "sup_scale": active[1],
        "candidate_goal_w": best[0],
        "candidate_sup_scale": best[1],
        "previous": list(current),
        "rps_test_current": avg(test[current]),
        "rps_test_default": avg(test[default]),
        "rps_test_learned": avg(test[best]),
        "n_test": len(test[current]),
        "n_validation": len(validation[current]),
        "start": boundary,
        "end": max(test[current])[0],
        "check": check,
        "control": control,
        "reason": reason,
        "leagues": [x[0] for x in slices],
    }
    if save and promote:
        _save_learned(out)
    return out


def _save_learned(data: dict) -> None:
    p = learned_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile("w", dir=p.parent, encoding="utf-8", delete=False) as f:
        yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)
    Path(f.name).replace(p)
    _PARAM_CACHE.update(path=str(p), mtime=p.stat().st_mtime, data=dict(data))


def error_analysis(conn: sqlite3.Connection) -> dict:
    """Sonuclanan kilitli tahminlerden hata dagilimi ve ogrenme dersleri cikarir."""
    rows = conn.execute(
        """SELECT m.kickoff_utc, h.name AS home, a.name AS away,
                  m.home_goals, m.away_goals, p.p_home, p.p_draw, p.p_away, p.data_tier
           FROM predictions p
           JOIN matches m ON m.id = p.match_id
           JOIN teams h ON h.id = m.home_team_id
           JOIN teams a ON a.id = m.away_team_id
           WHERE p.locked = 1 AND p.created_at_utc<m.kickoff_utc AND m.status='FT'
           AND m.home_team_id<>m.away_team_id AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
           ORDER BY m.kickoff_utc DESC"""
    ).fetchall()
    if not rows:
        return {
            "n": 0,
            "avg_rps": None,
            "draw_bias": None,
            "favorite_overconf": None,
            "worst": [],
            "lessons": [],
        }

    rps_list: list[float] = []
    draw_pred: list[float] = []
    draw_hit: list[int] = []
    fav_pred: list[float] = []
    fav_hit: list[int] = []
    worst_items: list[dict] = []

    for r in rows:
        hg, ag = int(r["home_goals"]), int(r["away_goals"])
        o = 0 if hg > ag else 1 if hg == ag else 2
        probs = [float(r["p_home"]), float(r["p_draw"]), float(r["p_away"])]
        score = metrics.rps(probs, o)
        rps_list.append(score)
        draw_pred.append(probs[1])
        draw_hit.append(int(o == 1))
        top_i = int(np.argmax(probs))
        if probs[top_i] >= 0.55:
            fav_pred.append(probs[top_i])
            fav_hit.append(int(top_i == o))
        worst_items.append(
            {
                "mac": f"{r['home']} – {r['away']}",
                "skor": f"{hg}-{ag}",
                "tahmin": f"%{probs[0] * 100:.0f} / %{probs[1] * 100:.0f} / %{probs[2] * 100:.0f}",
                "rps": round(score, 4),
                "kademe": r["data_tier"] or "—",
            }
        )

    avg_rps = float(np.mean(rps_list))
    draw_bias = float(np.mean(draw_pred) - np.mean(draw_hit))
    fav_overconf = float(np.mean(fav_pred) - np.mean(fav_hit)) if len(fav_pred) >= 10 else None
    lessons: list[str] = []
    if len(rows) < 30:
        lessons.append(
            f"Henüz {len(rows)} sonuçlanan kilitli tahmin var; istatistiksel olarak güçlü "
            "dersler 100+ maçta olgunlaşır."
        )
    if fav_overconf is not None and fav_overconf > 0.05:
        lessons.append(
            f"Favori seçimler gerçekte beklenenden %{fav_overconf * 100:.1f} puan daha az tutuyor; "
            "sıcaklık kalibrasyonu (300 maç kapısı) aşırı güveni otomatik yumuşatacaktır."
        )
    elif fav_overconf is not None and fav_overconf < -0.05:
        lessons.append(
            f"Favori tahminler gerçekte beklenenden %{-fav_overconf * 100:.1f} puan daha sık tutuyor "
            "(model temkinli kalmış)."
        )
    if abs(draw_bias) > 0.05 and len(rows) >= 20:
        dir_txt = "fazla" if draw_bias > 0 else "az"
        lessons.append(
            f"Beraberlik olasılığı gerçekleşene göre %{abs(draw_bias) * 100:.1f} puan "
            f"{dir_txt} tahmin edilmiş."
        )
    if not lessons:
        lessons.append("Sonuçlanan kilitli tahminlerde belirgin yönlü sapma görünmüyor.")

    worst_items.sort(key=lambda item: -item["rps"])
    return {
        "n": len(rows),
        "avg_rps": round(avg_rps, 4),
        "draw_bias": round(draw_bias, 4),
        "favorite_overconf": round(fav_overconf, 4) if fav_overconf is not None else None,
        "worst": worst_items[:5],
        "lessons": lessons,
    }


def measure(conn):
    with journal.writer() as db:
        if db is None:
            return {"busy": True}
        previous = load_learned()
        result = fit_model_params(conn, save=False)
        journal.record(db, "Deneme", result, previous)
        return result


def undo_parameters(run_id: int):
    """Yalnızca son etkinleştirmenin gol ağırlığı ve üstünlük ölçeğini geri al."""
    with journal.writer() as db:
        if db is None:
            return False
        row = db.execute(
            "SELECT id,result,previous FROM runs WHERE mode IN ('Etkinleştirme','Geri alma') "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row or run_id != row[0]:
            return False
        change = json.loads(row[1])
        current = load_learned()
        if not change.get("promoted") or current != change:
            return False
        previous = json.loads(row[2])
        _save_learned(previous)
        journal.record(db, "Geri alma", {"reason": f"{run_id} numaralı ayar geri alındı."}, current)
        return True


def run_all(conn: sqlite3.Connection) -> dict:
    with journal.writer() as db:
        if db is None:
            return {"busy": True}
        previous = load_learned()
        from matchsim.eval import monitor

        report = _run_all(conn)
        result = report["model_params"]
        decision = monitor.guard(conn, db, previous, result)
        mode, change = decision or (("Etkinleştirme", result) if result.get("promoted") else ("Ölçüm", None))
        if change is not None:
            if mode == "Geri alma":
                result.update(
                    goal_w=change.get("goal_w", dixon_coles.GOAL_W),
                    sup_scale=change.get("sup_scale", dixon_coles.SUP_SCALE),
                    enabled=change.get("enabled", False),
                )
            _save_learned(change)
        journal.record(db, mode, result, previous)
        journal.atomic_json(report_path(), report)
        return report


def _run_all(conn: sqlite3.Connection) -> dict:
    """Tum sizintisiz oz-ogrenme katmanlarini tek seferde calistirir ve raporlar."""
    from matchsim import coupons
    from matchsim.eval import league_tuning, monitor, walkforward

    samples = []

    cal = calibration.refit(conn)
    lu = lineup_calibration.auto(conn)
    ctx = context.walk_forward_ablation(conn)
    params = fit_model_params(conn, save=False)
    coupon_prior: dict = {"n_matches": 0}
    try:
        # Aynı maçları aynı etkin ayarlarla yalnızca bir kez hesapla.
        samples = walkforward.collect(conn, limit=1500)
    except Exception as exc:
        lt = {"enabled": False, "error": str(exc)}
        wf = {"error": str(exc)}
    else:
        try:
            wf = walkforward.run(conn, limit=1500, save=True, samples=samples)
        except Exception as exc:
            wf = {"error": str(exc)}
        try:
            lt = league_tuning.run(conn, limit=1500, save=bool(samples), samples=samples)
        except Exception as exc:
            lt = {"enabled": False, "error": str(exc)}
        try:
            coupon_prior = coupons.fit_walkforward_prior(conn, samples=samples, save=bool(samples))
        except Exception as exc:
            coupon_prior = {"n_matches": 0, "error": str(exc)}
    err = error_analysis(conn)
    rep = {
        "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "calibration": cal,
        "lineup": lu,
        "context": ctx,
        "model_params": params,
        "league_tuning": lt,
        "coupon_prior": {
            "n_matches": coupon_prior.get("n_matches", 0),
            "date_range": coupon_prior.get("date_range"),
            "error": coupon_prior.get("error"),
        },
        "walkforward": {
            "n_total": wf.get("n_total"),
            "date_range": wf.get("date_range"),
            "test": wf.get("test"),
            "error": wf.get("error"),
        },
        "error_analysis": err,
        "challenger": monitor.challenger(samples),
    }
    return rep


def last_report() -> dict | None:
    rp = report_path()
    if not rp.exists():
        return None
    try:
        return json.loads(rp.read_text(encoding="utf-8"))
    except Exception:
        return None


def lineup_pairs(conn, done):
    """Aynı maç, model, piyasa modu ve başlama zamanı için son iki aşamayı eşleştir."""
    targets = {d["match_id"]: d for d in done if d["status"] == "FT"}
    if not targets:
        return []
    pending = {}
    pairs = {}
    for row in conn.execute("""SELECT * FROM forecast_history
        WHERE at_utc<kickoff_utc ORDER BY match_id,at_utc,id"""):
        mid = row["match_id"]
        d = targets.get(mid)
        if not d or (d["model_version"], d["kickoff_utc"], d["hybrid"]) != (
            row["model_version"],
            row["kickoff_utc"],
            row["blended"],
        ):
            continue
        home, away = d["home_goals"], d["away_goals"]
        loss = metrics.rps(
            [row["p_home"], row["p_draw"], row["p_away"]], 0 if home > away else 2 if home < away else 1
        )
        n = sum(row[k] == "Resmi 11" for k in ("source_home", "source_away"))
        if n == 0:
            pending[mid] = (row["at_utc"], loss)
            pairs.pop(mid, None)
        elif n == 2 and mid in pending and pending[mid][0] < row["at_utc"]:
            pairs[mid] = {"Maç": f"{d['home']} – {d['away']}", "Önce": pending[mid][1], "Sonra": loss}
    return list(pairs.values())
