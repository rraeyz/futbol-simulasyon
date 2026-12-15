"""Lig bazli piyasa agirligi, zaman sonumu (xi) ve global beraberlik duzeltmesi ayarlama.

Walk-forward orneklerinin ilk %60'inda (dogrulama) parametre secer, son %40'inda (gorulmemis test)
hem lig bazinda hem genel toplamda RPS iyilesiyorsa DATA_DIR/lig_parametreleri.yaml dosyasina yazar.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import UTC, datetime

import numpy as np
import yaml

from matchsim.eval import metrics, walkforward
from matchsim.model import dixon_coles, league_params, market_blend
from matchsim.sim import analytic

MIN_LEAGUE_SAMPLES = 300
SHRINK_PRIOR = 300.0
W_GRID = np.round(np.arange(0.0, 0.901, 0.05), 2)
DRAW_K_GRID = (0.0, 0.03, 0.06, 0.09, 0.12, 0.15)


def _linear_blend_rps(samples: list[dict], w: float) -> float:
    vals = []
    for s in samples:
        pm = np.asarray(s["model"]["p1x2"], float)
        pk = np.asarray(s["market"]["p1x2"], float)
        q = (1.0 - w) * pm + w * pk
        qs = q.sum()
        if qs > 0:
            q = q / qs
        vals.append(metrics.rps(q, int(s["outcome"])))
    return float(np.mean(vals)) if vals else 1.0


def _draw_k_rps(samples: list[dict], k: float) -> float:
    vals = []
    for s in samples:
        d = s["model"]
        m = analytic.score_matrix_uncertain(
            d["lh"], d["la"], d.get("rho", -0.06), d.get("sd_h", 0.0), d.get("sd_a", 0.0), draw_k=k
        )
        mk = analytic.markets(m)
        p = np.array([mk["1x2"]["1"], mk["1x2"]["X"], mk["1x2"]["2"]], float)
        vals.append(metrics.rps(p, int(s["outcome"])))
    return float(np.mean(vals)) if vals else 1.0


def _tune_draw_k(val: list[dict], test: list[dict]) -> tuple[float, dict]:
    if not val or not test or "lh" not in val[0]["model"]:
        return float(analytic.DRAW_K), {"enabled": False, "reason": "yetersiz veri"}
    base_val = _draw_k_rps(val, 0.0)
    best_k, best_val = 0.0, base_val
    for k in DRAW_K_GRID:
        r = _draw_k_rps(val, k)
        if r < best_val - 1e-6:
            best_k, best_val = float(k), r
    base_test = _draw_k_rps(test, 0.0)
    cand_test = _draw_k_rps(test, best_k)
    accepted = best_k > 0.0 and cand_test < base_test - 1e-5
    return (best_k if accepted else float(analytic.DRAW_K)), {
        "candidate": best_k,
        "accepted": accepted,
        "val_base": round(base_val, 5),
        "val_cand": round(best_val, 5),
        "test_base": round(base_test, 5),
        "test_cand": round(cand_test, 5),
    }


def run(
    conn: sqlite3.Connection | None,
    limit: int = 4000,
    save: bool = True,
    samples: list[dict] | None = None,
    xi_variants: dict[float, list[dict]] | None = None,
) -> dict:
    """Lig bazli parametreleri olcer; testte iyilestiren ligleri lig_parametreleri.yaml'a yazar."""
    if samples is None:
        if conn is None:
            raise ValueError("conn veya samples gerekli")
        samples = walkforward.collect(conn, limit=limit)
    n = len(samples)
    cut = int(n * 0.6)
    val, test = samples[:cut], samples[cut:]
    w_ab_global, w_cm_global = market_blend.DEFAULT_WEIGHT_AB, market_blend.DEFAULT_WEIGHT_CM

    by_comp_all: dict[int, list[dict]] = defaultdict(list)
    by_comp_val: dict[int, list[dict]] = defaultdict(list)
    by_comp_test: dict[int, list[dict]] = defaultdict(list)
    for s in samples:
        by_comp_all[int(s["comp"])].append(s)
    for s in val:
        by_comp_val[int(s["comp"])].append(s)
    for s in test:
        by_comp_test[int(s["comp"])].append(s)

    cand_leagues: dict[int, dict[str, float]] = {}
    league_reports: dict[int, dict] = {}

    for comp, all_rows in sorted(by_comp_all.items()):
        if len(all_rows) < MIN_LEAGUE_SAMPLES:
            continue
        v_rows = by_comp_val.get(comp, [])
        t_rows = by_comp_test.get(comp, [])
        if len(v_rows) < 60 or len(t_rows) < 40:
            continue

        # Lig ici A/B ornekleri uzerinden agirlik sec
        v_ab = [s for s in v_rows if not s.get("low_data")] or v_rows
        t_ab = [s for s in t_rows if not s.get("low_data")] or t_rows
        best_w = w_ab_global
        best_r = _linear_blend_rps(v_ab, w_ab_global)
        for w in W_GRID:
            r = _linear_blend_rps(v_ab, float(w))
            if r < best_r - 1e-6:
                best_r = r
                best_w = float(w)
        shrunk_w = round((len(v_ab) * best_w + SHRINK_PRIOR * w_ab_global) / (len(v_ab) + SHRINK_PRIOR), 3)
        base_test_r = _linear_blend_rps(t_ab, w_ab_global)
        cand_test_r = _linear_blend_rps(t_ab, shrunk_w)

        entry: dict[str, float] = {}
        rep_entry: dict = {
            "n_total": len(all_rows),
            "n_val": len(v_ab),
            "n_test": len(t_ab),
            "w_hat": best_w,
            "w_shrunk": shrunk_w,
            "test_rps_base": round(base_test_r, 5),
            "test_rps_cand": round(cand_test_r, 5),
        }
        if cand_test_r < base_test_r - 1e-5:
            entry["market_w_ab"] = shrunk_w
            rep_entry["w_accepted"] = True
        else:
            rep_entry["w_accepted"] = False

        # Opsiyonel: xi_variants verildiyse lig bazli xi sec
        if xi_variants and len(xi_variants) >= 2:
            best_xi = float(dixon_coles.XI)
            best_xi_val = 1e9
            base_xi_test = None
            cand_xi_test_map: dict[float, float] = {}
            for xi_val, v_samples in xi_variants.items():
                vc = [s for s in v_samples[: int(len(v_samples) * 0.6)] if int(s["comp"]) == comp]
                tc = [s for s in v_samples[int(len(v_samples) * 0.6) :] if int(s["comp"]) == comp]
                if not vc or not tc:
                    continue
                vr = float(np.mean([metrics.rps(s["model"]["p1x2"], int(s["outcome"])) for s in vc]))
                tr = float(np.mean([metrics.rps(s["model"]["p1x2"], int(s["outcome"])) for s in tc]))
                cand_xi_test_map[float(xi_val)] = tr
                if np.isclose(xi_val, dixon_coles.XI):
                    base_xi_test = tr
                if vr < best_xi_val:
                    best_xi_val = vr
                    best_xi = float(xi_val)
            if (
                base_xi_test is not None
                and best_xi in cand_xi_test_map
                and not np.isclose(best_xi, dixon_coles.XI)
                and cand_xi_test_map[best_xi] < base_xi_test - 1e-5
            ):
                entry["xi"] = best_xi
                rep_entry["xi_accepted"] = True
                rep_entry["xi"] = best_xi
                rep_entry["xi_test_base"] = round(base_xi_test, 5)
                rep_entry["xi_test_cand"] = round(cand_xi_test_map[best_xi], 5)

        if entry:
            cand_leagues[comp] = entry
        league_reports[comp] = rep_entry

    # Genel test kapisi: lig bazli agirliklar tum testte genel RPS'i iyilestiriyor mu?
    def _overall_w_rps(w_map: dict[int, dict[str, float]]) -> float:
        vals = []
        for s in test:
            comp = int(s["comp"])
            if s.get("low_data"):
                w = w_map.get(comp, {}).get("market_w_cm", w_cm_global)
            else:
                w = w_map.get(comp, {}).get("market_w_ab", w_ab_global)
            pm = np.asarray(s["model"]["p1x2"], float)
            pk = np.asarray(s["market"]["p1x2"], float)
            q = (1.0 - w) * pm + w * pk
            qs = q.sum()
            if qs > 0:
                q = q / qs
            vals.append(metrics.rps(q, int(s["outcome"])))
        return float(np.mean(vals)) if vals else 1.0

    overall_base = _overall_w_rps({})
    overall_cand = _overall_w_rps(cand_leagues)
    overall_improved = overall_cand < overall_base - 1e-6
    accepted_leagues = cand_leagues if overall_improved else {}

    draw_k_val, draw_k_rep = _tune_draw_k(val, test)
    enabled = bool(accepted_leagues or draw_k_rep.get("accepted"))

    payload = {
        "enabled": enabled,
        "global": {
            "draw_k": round(float(draw_k_val), 4),
            "fast_w": float(dixon_coles.FAST_W),
            "xi": float(dixon_coles.XI),
        },
        "leagues": {int(k): v for k, v in accepted_leagues.items()},
        "olcum": {
            "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "n_total": n,
            "n_test": len(test),
            "overall_test_rps_base": round(overall_base, 5),
            "overall_test_rps_cand": round(overall_cand, 5),
            "overall_improved": overall_improved,
            "draw_k": draw_k_rep,
            "leagues": league_reports,
        },
    }
    if save:
        p = league_params.params_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return payload
