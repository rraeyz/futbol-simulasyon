"""Sizintisiz walk-forward model degerlendirme modulu (Saf model · Piyasa · Hibrit).

Her mac yalnizca baslama haftasinin Pazartesi 00:00 UTC'sine kadar olan verilerle (haftalik kova)
tahmin edilir; boylece hem veri sizintisi sifirdir hem de lig modelleri hafta basina bir kez
uyumlandigi icin binlerce macta hizli calisir.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from matchsim import config, service
from matchsim.eval import metrics
from matchsim.model import lambdas, market_blend
from matchsim.sim import analytic


def report_path() -> Path:
    return config.DATA_DIR / "model_karsilastirma.json"


def _week_asof(kickoff_utc: str) -> str:
    dt = datetime.fromisoformat(kickoff_utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    monday = (dt - timedelta(days=dt.weekday())).date()
    return f"{monday.isoformat()}T00:00:00+00:00"


def _matrix_stats(m: np.ndarray, lh: float, la: float, hg: int, ag: int) -> dict:
    mk = analytic.markets(m)
    tot = hg + ag
    max_g = m.shape[0] - 1
    p_exact = float(m[min(hg, max_g), min(ag, max_g)])
    p_total = 0.0
    for i in range(m.shape[0]):
        j = tot - i
        if 0 <= j < m.shape[1]:
            p_total += float(m[i, j])
    return {
        "p1x2": [float(mk["1x2"]["1"]), float(mk["1x2"]["X"]), float(mk["1x2"]["2"])],
        "double_chance": {
            "1X": float(mk["double_chance"]["1X"]),
            "X2": float(mk["double_chance"]["X2"]),
            "12": float(mk["double_chance"]["12"]),
        },
        "ou15_over": float(mk["over_under"]["1.5"]["ust"]),
        "ou25_over": float(mk["over_under"]["2.5"]["ust"]),
        "ou35_over": float(mk["over_under"]["3.5"]["ust"]),
        "btts_yes": float(mk["btts"]["var"]),
        "exp_goals": float(lh + la),
        "p_exact": p_exact,
        "p_total": p_total,
        "lh": float(lh),
        "la": float(la),
    }


def collect(
    conn: sqlite3.Connection,
    limit: int = 4000,
    since: str | None = None,
) -> list[dict]:
    """Son `limit` oranli bitmis kulup macini kronolojik olarak toplar ve tahminler."""
    nat_comps = list(config.settings().get("national_competitions") or [])
    nat_sql = ""
    params: list = []
    if nat_comps:
        ph = ",".join("?" * len(nat_comps))
        nat_sql = f" AND m.competition NOT IN ({ph})"
        params.extend(nat_comps)
    since_sql = ""
    if since:
        since_sql = " AND m.kickoff_utc >= ?"
        params.append(since)
    params.append(int(limit))

    rows = conn.execute(
        "SELECT m.id, m.kickoff_utc, m.competition, m.home_team_id, m.away_team_id,"
        " m.home_goals, m.away_goals, m.neutral"
        " FROM matches m"
        " JOIN teams th ON th.id = m.home_team_id"
        " JOIN teams ta ON ta.id = m.away_team_id"
        " WHERE m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL AND m.home_team_id<>m.away_team_id"
        " AND coalesce(th.national, 0) = 0 AND coalesce(ta.national, 0) = 0"
        " AND EXISTS ("
        "   SELECT 1 FROM odds o WHERE o.match_id = m.id"
        "   AND o.market = '1x2' AND o.minutes_before_kickoff >= 0"
        " )"
        f"{nat_sql}{since_sql}"
        " ORDER BY m.kickoff_utc DESC LIMIT ?",
        params,
    ).fetchall()
    rows = list(reversed(rows))

    samples: list[dict] = []
    for r in rows:
        mid = int(r[0])
        ko = str(r[1])
        comp = int(r[2])
        hid, aid = int(r[3]), int(r[4])
        hg, ag = int(r[5]), int(r[6])
        neutral = bool(r[7])

        mk = service.market_probs(conn, mid, before_utc=ko)
        if not mk or "1x2" not in mk:
            continue

        asof = _week_asof(ko)
        p = lambdas.predict(conn, hid, aid, asof, neutral=neutral)
        sd_h, sd_a = analytic.tier_lambda_sd(p.tiers, p.method)
        m_raw = analytic.score_matrix_uncertain(p.lambda_home, p.lambda_away, p.rho, sd_h, sd_a)
        mod_stats = _matrix_stats(m_raw, p.lambda_home, p.lambda_away, hg, ag)
        mod_stats["rho"] = float(p.rho)
        mod_stats["sd_h"] = float(sd_h)
        mod_stats["sd_a"] = float(sd_a)

        pc = copy.deepcopy(p)
        market_blend.apply(pc, mk, enabled=True, league_id=comp)
        m_hyb = analytic.score_matrix_uncertain(pc.lambda_home, pc.lambda_away, pc.rho, sd_h, sd_a)
        hyb_stats = _matrix_stats(m_hyb, pc.lambda_home, pc.lambda_away, hg, ag)

        m1, mx, m2 = (float(mk["1x2"][0]), float(mk["1x2"][1]), float(mk["1x2"][2]))
        mkt_stats = {
            "p1x2": [m1, mx, m2],
            "double_chance": {"1X": m1 + mx, "X2": mx + m2, "12": m1 + m2},
            "ou25_over": float(mk["ou"][0]) if "ou" in mk else None,
        }

        th = (p.tiers.get("home") or ("C",))[0]
        ta = (p.tiers.get("away") or ("C",))[0]
        tier = max(th, ta)
        outcome = 0 if hg > ag else 1 if hg == ag else 2

        samples.append(
            {
                "match_id": mid,
                "kickoff_utc": ko,
                "comp": comp,
                "home_goals": hg,
                "away_goals": ag,
                "total_goals": hg + ag,
                "outcome": outcome,
                "tier": tier,
                "low_data": market_blend.is_low_data(p.tiers, p.method),
                "model": mod_stats,
                "market": mkt_stats,
                "hybrid": hyb_stats,
            }
        )
    return samples


def _confidence_checks(s: dict, src: str) -> list[tuple[float, int]]:
    d = s[src]
    p1, _px, p2 = d["p1x2"]
    dc = d["double_chance"]
    o = s["outcome"]
    tot = s["total_goals"]
    btts = int(s["home_goals"] > 0 and s["away_goals"] > 0)
    checks: list[tuple[float, int]] = [
        (p1, int(o == 0)),
        (p2, int(o == 2)),
        (dc["1X"], int(o in (0, 1))),
        (dc["X2"], int(o in (1, 2))),
        (dc["12"], int(o != 1)),
    ]
    if d.get("ou15_over") is not None:
        v = float(d["ou15_over"])
        checks.append((v, int(tot >= 2)))
        checks.append((1.0 - v, int(tot <= 1)))
    if d.get("ou25_over") is not None:
        v = float(d["ou25_over"])
        checks.append((v, int(tot >= 3)))
        checks.append((1.0 - v, int(tot <= 2)))
    if d.get("ou35_over") is not None:
        v = float(d["ou35_over"])
        checks.append((v, int(tot >= 4)))
        checks.append((1.0 - v, int(tot <= 3)))
    if d.get("btts_yes") is not None:
        v = float(d["btts_yes"])
        checks.append((v, btts))
        checks.append((1.0 - v, 1 - btts))
    return checks


def _bucket(pairs: list[tuple[float, int]], threshold: float) -> dict:
    sub = [(p, h) for p, h in pairs if p >= threshold]
    if not sub:
        return {"n": 0, "mean_prob": None, "hit_rate": None}
    return {
        "n": len(sub),
        "mean_prob": round(float(np.mean([p for p, _ in sub])), 4),
        "hit_rate": round(float(np.mean([h for _, h in sub])), 4),
    }


def _eval_source(samples: list[dict], src: str) -> dict:
    if not samples:
        return {"n": 0}
    rps_l, ll_l, fav_l = [], [], []
    draw_pred, draw_act = [], []
    conf_pairs: list[tuple[float, int]] = []
    mae_l, sq_l = [], []
    ou25_brier, ou25_acc = [], []
    tot_ll, exact_ll = [], []

    for s in samples:
        d = s[src]
        p = np.asarray(d["p1x2"], float)
        ps = p.sum()
        if ps > 0:
            p = p / ps
        o = int(s["outcome"])
        rps_l.append(metrics.rps(p, o))
        ll_l.append(metrics.log_loss(p, o))
        fav_l.append(int(int(np.argmax(p)) == o))
        draw_pred.append(float(p[1]))
        draw_act.append(int(o == 1))
        conf_pairs.extend(_confidence_checks(s, src))

        if d.get("exp_goals") is not None:
            err = float(d["exp_goals"]) - float(s["total_goals"])
            mae_l.append(abs(err))
            sq_l.append(err * err)
        if d.get("ou25_over") is not None:
            po = float(d["ou25_over"])
            hit = s["total_goals"] >= 3
            ou25_brier.append(metrics.brier(po, hit))
            ou25_acc.append(int((po >= 0.5) == hit))
        if d.get("p_total") is not None:
            tot_ll.append(float(-np.log(max(float(d["p_total"]), 1e-12))))
        if d.get("p_exact") is not None:
            exact_ll.append(float(-np.log(max(float(d["p_exact"]), 1e-12))))

    dp = float(np.mean(draw_pred))
    da = float(np.mean(draw_act))
    return {
        "n": len(samples),
        "rps": round(float(np.mean(rps_l)), 5),
        "log_loss": round(float(np.mean(ll_l)), 5),
        "fav_acc": round(float(np.mean(fav_l)), 4),
        "conf_70": _bucket(conf_pairs, 0.70),
        "conf_80": _bucket(conf_pairs, 0.80),
        "goals": {
            "mae": round(float(np.mean(mae_l)), 4) if mae_l else None,
            "rmse": round(float(np.sqrt(np.mean(sq_l))), 4) if sq_l else None,
            "ou25_n": len(ou25_brier),
            "ou25_brier": round(float(np.mean(ou25_brier)), 5) if ou25_brier else None,
            "ou25_acc": round(float(np.mean(ou25_acc)), 4) if ou25_acc else None,
            "total_goals_ll": round(float(np.mean(tot_ll)), 5) if tot_ll else None,
            "exact_score_ll": round(float(np.mean(exact_ll)), 5) if exact_ll else None,
        },
        "draw": {
            "pred_rate": round(dp, 4),
            "actual_rate": round(da, 4),
            "diff_pp": round((dp - da) * 100.0, 2),
        },
    }


def _eval_block(samples: list[dict]) -> dict:
    return {
        "n": len(samples),
        "model": _eval_source(samples, "model"),
        "market": _eval_source(samples, "market"),
        "hybrid": _eval_source(samples, "hybrid"),
    }


def evaluate(samples: list[dict], split: float = 0.6) -> dict:
    """Kronolojik dogrulama (val) ve gorulmemis test (test) bolumlerinde tum metrikleri hesaplar."""
    n = len(samples)
    cut = int(n * split)
    val = samples[:cut]
    test = samples[cut:]
    ab_test = [s for s in test if not s.get("low_data")]
    cm_test = [s for s in test if s.get("low_data")]
    return {
        "n_total": n,
        "split": split,
        "date_range": [samples[0]["kickoff_utc"][:10], samples[-1]["kickoff_utc"][:10]] if n else [],
        "val": _eval_block(val),
        "test": _eval_block(test),
        "by_tier_test": {
            "ab": _eval_block(ab_test),
            "cm": _eval_block(cm_test),
        },
    }


def run(
    conn: sqlite3.Connection,
    limit: int = 4000,
    since: str | None = None,
    save: bool = True,
    samples: list[dict] | None = None,
) -> dict:
    """Walk-forward degerlendirmeyi calistirir ve istenirse DATA_DIR/model_karsilastirma.json'a yazar."""
    if samples is None:
        lambdas._model_entry.cache_clear()
        samples = collect(conn, limit=limit, since=since)
    rep = evaluate(samples)
    rep["date_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    rep["limit"] = int(limit)
    if save:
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
