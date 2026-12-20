"""Kayan pencere (walk-forward) backtest: her hafta yalnizca o haftadan onceki veriyle egitilir.

Kiyas cubuklari: ev sahibi ortalamasi, basit Elo, Katman 1 (Dixon-Coles) ve kapanis oranlari
(Pinnacle, Shin ile marjdan arindirilmis; ayni maclar uzerinde karma modelle karsilastirilir).
"""

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

from matchsim.eval import metrics
from matchsim.model import dixon_coles, elo
from matchsim.sim import analytic

YEARS_BACK = 3


def _probs(lh, la, rho=0.0):
    m = analytic.score_matrix(lh, la, rho)
    k = analytic.markets(m)
    return [k["1x2"]["1"], k["1x2"]["X"], k["1x2"]["2"]], k["over_under"]["2.5"]["ust"]


def run(
    conn: sqlite3.Connection,
    league: int,
    start: str,
    end: str,
    xi: float = dixon_coles.XI,
    l2: float = dixon_coles.L2,
    w_dc: float = dixon_coles.W_DC,
    goal_w: float = dixon_coles.GOAL_W,
    per_match: list | None = None,
    rho_from_goals: bool = True,
) -> dict:
    """per_match verilirse her test maci eklenir: (mac, ev, dep, saat, lh, la, rho, ev golu, dep golu)."""
    rows = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals, neutral, kickoff_utc, competition, id,"
        " home_xg, away_xg, home_sot, away_sot, xg_source FROM matches WHERE home_goals IS NOT NULL"
        " AND home_team_id<>away_team_id ORDER BY kickoff_utc"
    ).fetchall()
    # Elo: butun maclar sirayla; her macin ONCESINDEKI fark kaydedilir (sizinti yok)
    _, diffs = elo.run([(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows])
    train_elo = [(d, r[2] - r[3]) for d, r in zip(diffs, rows, strict=True) if r[5] < start]
    per_100 = elo.fit_per_100([d for d, _ in train_elo], [g for _, g in train_elo])

    tests = [(i, r) for i, r in enumerate(rows) if r[6] == league and start <= r[5] < end]
    weeks = defaultdict(list)
    for i, r in tests:
        d = datetime.fromisoformat(r[5])
        weeks[(d - timedelta(days=d.weekday())).date().isoformat()].append((i, r))

    out = {"home_avg": [], "elo": [], "dixon_coles": [], "hybrid": []}
    ou = {"elo": [], "dixon_coles": [], "hybrid": []}
    calib = {"p": [], "hit": []}
    closing = defaultdict(dict)
    for mid, outcome, price in conn.execute(
        "SELECT o.match_id, o.outcome, o.price FROM odds o JOIN matches m ON m.id = o.match_id"
        " WHERE o.bookmaker = 'Pinnacle' AND o.market = '1x2' AND o.minutes_before_kickoff = 0"
        " AND m.competition = ? AND m.kickoff_utc >= ? AND m.kickoff_utc < ?",
        (league, start, end),
    ):
        closing[mid][outcome] = price
    vs_market = {"hybrid": [], "market": [], "market_power": []}
    scores = {"p_top": [], "hit": []}
    for wk in sorted(weeks):
        cutoff = f"{wk}T00:00:00+00:00"
        t0 = datetime.fromisoformat(cutoff)
        since = (t0 - timedelta(days=365 * YEARS_BACK)).isoformat()
        tr = [r for r in rows if r[6] == league and since <= r[5] < cutoff]
        if len(tr) < 100:
            continue
        res = np.array([0 if r[2] > r[3] else 1 if r[2] == r[3] else 2 for r in tr])
        base = np.bincount(res, minlength=3) / len(res)
        mean_goals = np.mean([r[2] + r[3] for r in tr])
        cols = list(zip(*tr, strict=True))
        days = [(t0 - datetime.fromisoformat(r[5])).days for r in tr]
        hg, ag = dixon_coles.targets(
            cols[2], cols[3], cols[8], cols[9], cols[10], cols[11], goal_w, xg_src=cols[12]
        )
        goals = (cols[2], cols[3]) if rho_from_goals else None
        dc = dixon_coles.fit(cols[0], cols[1], hg, ag, days, cols[4], xi=xi, l2=l2, goals=goals)
        for i, r in weeks[wk]:
            o = 0 if r[2] > r[3] else 1 if r[2] == r[3] else 2
            over = r[2] + r[3] > 2.5
            out["home_avg"].append((base, o))
            s = elo.to_goal_supremacy(diffs[i], per_100)
            pe, oe = _probs(max((mean_goals + s) / 2, 0.15), max((mean_goals - s) / 2, 0.15))
            out["elo"].append((pe, o))
            ou["elo"].append((oe, over))
            if dc.index(r[0]) is not None and dc.index(r[1]) is not None:
                lh, la = dc.lambdas(r[0], r[1], bool(r[4]))
            else:  # yeni cikan takim: lig ortalamasi
                lh, la = np.exp(dc.mu + dc.home), np.exp(dc.mu)
            pd, od = _probs(lh, la, dc.rho)
            out["dixon_coles"].append((pd, o))
            ou["dixon_coles"].append((od, over))
            bh, ba = dixon_coles.blend_with_elo(lh, la, s, w_dc)
            ph, oh = _probs(bh, ba, dc.rho)
            if per_match is not None:
                per_match.append((r[7], r[0], r[1], r[5], bh, ba, dc.rho, r[2], r[3]))
            sm = analytic.score_matrix(bh, ba, dc.rho)
            top = np.unravel_index(sm.argmax(), sm.shape)
            scores["p_top"].append(float(sm[top]))
            scores["hit"].append(top == (min(r[2], 10), min(r[3], 10)))
            out["hybrid"].append((ph, o))
            ou["hybrid"].append((oh, over))
            c = closing.get(r[7], {})
            if len(c) == 3:
                prices = [c["Home"], c["Draw"], c["Away"]]
                vs_market["market"].append((analytic.shin(prices), o))
                vs_market["market_power"].append((analytic.power(prices), o))  # duyarlilik kontrolu
                vs_market["hybrid"].append((ph, o))
            calib["p"].extend(ph)
            calib["hit"].extend(np.eye(3)[o])

    summary = {}
    for name, preds in out.items():
        summary[name] = {
            "rps": float(np.mean([metrics.rps(p, o) for p, o in preds])),
            "log_loss": float(np.mean([metrics.log_loss(p, o) for p, o in preds])),
            "isabet": float(np.mean([int(np.argmax(p)) == o for p, o in preds])) if preds else 0.0,
            "n": len(preds),
        }
        if name in ou:
            summary[name]["brier_ou25"] = float(np.mean([metrics.brier(p, h) for p, h in ou[name]]))
    if vs_market["market"]:
        summary["piyasa_kiyasi"] = (
            {k: float(np.mean([metrics.rps(p, o) for p, o in v])) for k, v in vs_market.items()}
            | {
                f"{k}_isabet": float(np.mean([int(np.argmax(p)) == o for p, o in v]))
                for k, v in vs_market.items()
            }
            | {"n": len(vs_market["market"])}
        )
    summary["calibration"] = metrics.calibration(calib["p"], calib["hit"])
    if scores["hit"]:  # en olasi skor: verilen olasilik ve gerceklesme orani (iyi kalibrasyonda esit)
        summary["skor"] = {
            "en_olasi_skor_olasiligi": float(np.mean(scores["p_top"])),
            "en_olasi_skor_tuttu": float(np.mean(scores["hit"])),
            "n": len(scores["hit"]),
        }
    return summary
