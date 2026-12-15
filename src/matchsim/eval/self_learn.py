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
from matchsim.eval import calibration, lineup_calibration, metrics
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
           WHERE competition = ? AND home_goals IS NOT NULL AND away_goals IS NOT NULL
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
) -> list[float]:
    """Kayan pencerede (sizintisiz) belirli [start_idx, end_idx) araliginin RPS listesi."""
    if end_idx <= start_idx:
        return []
    dates = [datetime.fromisoformat(r["kickoff_utc"]) for r in rows]
    rps_vals: list[float] = []
    dc = None
    last_fit = -10**9
    for i in range(start_idx, end_idx):
        if dc is None or (i - last_fit) >= step:
            tr = rows[max(0, i - 600) : i]
            if len(tr) < 40:
                continue
            d_i = dates[i]
            days = [(d_i - dates[max(0, i - 600) + k]).total_seconds() / 86400.0 for k in range(len(tr))]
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
            dc = dixon_coles.fit(
                [r["home_team_id"] for r in tr],
                [r["away_team_id"] for r in tr],
                th,
                ta,
                days,
                goals=(hg, ag),
            )
            last_fit = i
        r = rows[i]
        if dc.index(r["home_team_id"]) is None or dc.index(r["away_team_id"]) is None:
            continue
        lh, la = dc.lambdas(r["home_team_id"], r["away_team_id"])
        bh, ba = dixon_coles.blend_with_elo(lh, la, elo_map.get(r["id"], 0.0), sup_scale=sup_scale)
        k = analytic.markets(analytic.score_matrix(bh, ba, dc.rho))["1x2"]
        o = 0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2
        rps_vals.append(metrics.rps([k["1"], k["X"], k["2"]], o))
    return rps_vals


def fit_model_params(
    conn: sqlite3.Connection,
    min_matches: int = 120,
    max_leagues: int = 4,
    eval_window: int = 180,
) -> dict:
    """Kayan pencerede goal_w ve sup_scale degerlerini sizintisiz optimize eder.

    Her ligin son `eval_window` maci kronolojik olarak 2/3 ayar (validation) + 1/3 gorulmemis test
    olarak bolunur. Yalnizca gorulmemis testte varsayilan (GOAL_W, SUP_SCALE) ciftinden en az
    0.0001 RPS daha iyi sonuc veren kombinasyon kaydedilip etkinlestirilir.
    """
    comp_rows = conn.execute(
        """SELECT competition, count(*) AS n
           FROM matches
           WHERE competition IS NOT NULL
             AND home_goals IS NOT NULL AND away_goals IS NOT NULL
             AND (home_xg IS NOT NULL OR home_sot IS NOT NULL)
           GROUP BY competition
           HAVING n >= ?
           ORDER BY n DESC
           LIMIT ?""",
        (min_matches, max_leagues),
    ).fetchall()
    if not comp_rows:
        out = {
            "enabled": False,
            "goal_w": float(dixon_coles.GOAL_W),
            "sup_scale": float(dixon_coles.SUP_SCALE),
            "n_test": 0,
            "reason": f"xG/şut verili en az {min_matches} maçlı lig yok",
            "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        _save_learned(out)
        return out

    league_slices: list[tuple[int, list, dict[int, float], int, int, int]] = []
    for cr in comp_rows:
        cid = int(cr["competition"])
        rows = _league_rows(conn, cid)
        if len(rows) < min_matches:
            continue
        n = len(rows)
        win = min(eval_window, max(60, n - 80))
        start = max(60, n - win)
        cut = start + (n - start) * 2 // 3
        if cut <= start + 15 or n <= cut + 10:
            continue
        _, diffs = elo.run(
            [
                (r["home_team_id"], r["away_team_id"], r["home_goals"], r["away_goals"], bool(r["neutral"]))
                for r in rows
            ]
        )
        per_100 = elo.fit_per_100(diffs[:cut], [r["home_goals"] - r["away_goals"] for r in rows[:cut]])
        elo_map = {rows[i]["id"]: elo.to_goal_supremacy(diffs[i], per_100) for i in range(n)}
        league_slices.append((cid, rows, elo_map, start, cut, n))

    if not league_slices:
        out = {
            "enabled": False,
            "goal_w": float(dixon_coles.GOAL_W),
            "sup_scale": float(dixon_coles.SUP_SCALE),
            "n_test": 0,
            "reason": "yeterli kayan pencere kesiti oluşmadı",
            "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        _save_learned(out)
        return out

    grid = [
        (gw, sc)
        for gw in (0.35, 0.50, 0.65)
        for sc in (1.0, 1.1, 1.2)
    ]

    def _score_split(gw: float, sc: float, split: str) -> tuple[float, int]:
        vals: list[float] = []
        for _, rows, elo_map, start, cut, end in league_slices:
            s0, s1 = (start, cut) if split == "val" else (cut, end)
            vals.extend(_eval_league_combo(rows, elo_map, gw, sc, s0, s1, step=15))
        return (float(np.mean(vals)) if vals else 9.9, len(vals))

    val_scores = {pair: _score_split(pair[0], pair[1], "val") for pair in grid}
    best_pair = min(grid, key=lambda p: val_scores[p][0])
    base_pair = (float(dixon_coles.GOAL_W), float(dixon_coles.SUP_SCALE))

    base_test_rps, n_test = _score_split(base_pair[0], base_pair[1], "test")
    best_test_rps, _ = (
        (base_test_rps, n_test)
        if best_pair == base_pair
        else _score_split(best_pair[0], best_pair[1], "test")
    )
    improved = best_pair != base_pair and (base_test_rps - best_test_rps) > 1e-4

    out = {
        "enabled": bool(improved),
        "goal_w": float(best_pair[0] if improved else base_pair[0]),
        "sup_scale": float(best_pair[1] if improved else base_pair[1]),
        "candidate_goal_w": float(best_pair[0]),
        "candidate_sup_scale": float(best_pair[1]),
        "rps_test_default": round(base_test_rps, 5),
        "rps_test_learned": round(best_test_rps, 5),
        "n_test": int(n_test),
        "leagues": [cid for cid, *_ in league_slices],
        "reason": (
            ""
            if improved
            else "varsayılan parametreler görülmemiş testte zaten en iyi ya da fark önemsiz"
        ),
        "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    _save_learned(out)
    return out


def _save_learned(data: dict) -> None:
    p = learned_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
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
           WHERE p.locked = 1 AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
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
    fav_overconf = (
        float(np.mean(fav_pred) - np.mean(fav_hit)) if len(fav_pred) >= 10 else None
    )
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


def run_all(conn: sqlite3.Connection) -> dict:
    """Tum sizintisiz oz-ogrenme katmanlarini tek seferde calistirir ve raporlar."""
    from matchsim.eval import league_tuning, walkforward

    cal = calibration.refit(conn)
    lu = lineup_calibration.auto(conn)
    ctx = context.walk_forward_ablation(conn)
    params = fit_model_params(conn)
    try:
        lt = league_tuning.run(conn, limit=1500, save=True)
    except Exception as e:
        lt = {"enabled": False, "error": str(e)}
    try:
        wf = walkforward.run(conn, limit=1500, save=True)
    except Exception as e:
        wf = {"error": str(e)}
    err = error_analysis(conn)
    rep = {
        "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "calibration": cal,
        "lineup": lu,
        "context": ctx,
        "model_params": params,
        "league_tuning": lt,
        "walkforward": {
            "n_total": wf.get("n_total"),
            "date_range": wf.get("date_range"),
            "test": wf.get("test"),
            "error": wf.get("error"),
        },
        "error_analysis": err,
    }
    rp = report_path()
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return rep


def last_report() -> dict | None:
    rp = report_path()
    if not rp.exists():
        return None
    try:
        return json.loads(rp.read_text(encoding="utf-8"))
    except Exception:
        return None
