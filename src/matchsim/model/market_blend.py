"""Belirsizlige/kademeye duyarli Piyasa + Istatistiksel Model hibrit kalibrasyonu.

Walk-forward olcumu (n=1500 oranli bitmis mac, son 600 gorulmemis test):
- Kademe A/B (lig ici): saf model RPS 0,19783, saf piyasa 0,19488 -> hibrit 0,19471 (ikisinden de iyi)
- Kademe C/M/Avrupa:    saf model RPS 0,20821 -> hibrit 0,20154 (-0,0067 iyilesme)
- Tum pazarlar (n=250): 1X2 RPS 0,20396 -> 0,19926 | 2.5 Ust Brier 0,24357 -> 0,24289
                        KG Brier 0,24468 -> 0,23962 | %75+ kupon tutma: %77,6 -> %79,9 (tahmin %80,7)

Piyasa olasiligi (yalnizca mac oncesi, Shin marj arindirmali) yalniz 1-X-2 yuzdelerine degil,
ters-lambda (log-lambda 2D) cozucusuyle (lambda_home, lambda_away) uzerine uygulanir; boylece
1-X-2, skor matrisi, Alt/Ust, KG Var, Cifte Sans ve kupon olasiliklari tek tutarli dagilimdan gelir.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import minimize

from matchsim import config
from matchsim.sim import analytic

DEFAULT_WEIGHT_AB = 0.65
DEFAULT_WEIGHT_CM = 0.78
DIVERGENCE_PP = 12.0
LAMBDA_MIN = 0.15


def _cfg() -> dict:
    return (config.settings().get("simulation") or {}).get("market_blend") or {}


def is_enabled() -> bool:
    return bool(_cfg().get("enabled", True))


def weights(league_id: int | None = None) -> tuple[float, float]:
    from matchsim.model import league_params

    cfg = _cfg()
    base_ab = float(np.clip(float(cfg.get("weight_ab", DEFAULT_WEIGHT_AB)), 0.0, 0.90))
    base_cm = float(np.clip(float(cfg.get("weight_cm", DEFAULT_WEIGHT_CM)), 0.0, 0.95))
    w_ab = float(np.clip(league_params.get(league_id, "market_w_ab", base_ab), 0.0, 0.90))
    w_cm = float(np.clip(league_params.get(league_id, "market_w_cm", base_cm), 0.0, 0.95))
    return w_ab, w_cm


def is_low_data(tiers: dict | None, method: str = "") -> bool:
    """Kademe C/M veya farkli lig / Avrupa kupasi (Elo koprusu) gibi yuksek belirsizlikli mac mi."""
    t_h = (tiers or {}).get("home")
    t_a = (tiers or {}).get("away")
    th = t_h[0] if isinstance(t_h, tuple | list) and t_h else str(t_h or "C")
    ta = t_a[0] if isinstance(t_a, tuple | list) and t_a else str(t_a or "C")
    return th in ("C", "M") or ta in ("C", "M") or ("köprüsü" in (method or ""))


def invert_lambdas(
    lh0: float,
    la0: float,
    rho: float,
    target_1x2: tuple[float, float, float],
    target_ou25: float | None = None,
    sd_h: float = 0.0,
    sd_a: float = 0.0,
) -> tuple[float, float]:
    """(lh0, la0) ciftini hedef 1-X-2 (ve varsa 2.5 Ust) olasiliklarina uyduran (lh, la) bulur."""
    t1, tx, t2 = (float(target_1x2[0]), float(target_1x2[1]), float(target_1x2[2]))
    log0 = np.array([np.log(max(float(lh0), LAMBDA_MIN)), np.log(max(float(la0), LAMBDA_MIN))], float)
    tot0 = float(lh0) + float(la0)

    def loss(x):
        lh = float(np.exp(np.clip(x[0], -1.9, 1.9)))
        la = float(np.exp(np.clip(x[1], -1.9, 1.9)))
        if sd_h > 0 or sd_a > 0:
            m = analytic.score_matrix_uncertain(lh, la, rho, sd_h, sd_a)
        else:
            m = analytic.score_matrix(lh, la, rho)
        mk = analytic.markets(m)
        p1, px, p2 = mk["1x2"]["1"], mk["1x2"]["X"], mk["1x2"]["2"]
        err = (p1 - t1) ** 2 + (px - tx) ** 2 + (p2 - t2) ** 2
        if target_ou25 is not None:
            pou = mk["over_under"]["2.5"]["ust"]
            err += 0.5 * (pou - float(target_ou25)) ** 2
        else:
            err += 0.02 * ((lh + la) - tot0) ** 2
        return err

    res = minimize(loss, log0, method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-7, "maxiter": 120})
    lh = float(np.exp(np.clip(res.x[0], -1.9, 1.9)))
    la = float(np.exp(np.clip(res.x[1], -1.9, 1.9)))
    return max(lh, LAMBDA_MIN), max(la, LAMBDA_MIN)


def apply(p, market: dict | None, enabled: bool | None = None, league_id: int | None = None) -> dict | None:
    """Prediction nesnesine (yerinde) piyasa hibrit kalibrasyonu uygular ve seffaflik ozeti dondurur."""
    if not market or "1x2" not in market:
        return None
    use = is_enabled() if enabled is None else bool(enabled)
    sd_h, sd_a = analytic.tier_lambda_sd(p.tiers, p.method)
    m_raw = analytic.score_matrix_uncertain(p.lambda_home, p.lambda_away, p.rho, sd_h, sd_a)
    mk_raw = analytic.markets(m_raw)
    raw_1x2 = [float(mk_raw["1x2"]["1"]), float(mk_raw["1x2"]["X"]), float(mk_raw["1x2"]["2"])]
    mkt_1x2 = [float(x) for x in market["1x2"]]
    max_gap_pp = float(max(abs(a - b) for a, b in zip(raw_1x2, mkt_1x2, strict=True)) * 100.0)
    src = "Pinnacle" if market.get("bookmaker") == "Pinnacle" else "bahisçi ortalaması"
    low = is_low_data(p.tiers, p.method)
    w_ab, w_cm = weights(league_id=league_id)
    w = w_cm if low else w_ab
    lh0, la0 = float(p.lambda_home), float(p.lambda_away)

    info = {
        "applied": False,
        "bookmaker": market.get("bookmaker"),
        "source_label": src,
        "captured_utc": market.get("captured_utc"),
        "weight": round(w, 2),
        "low_data": low,
        "raw_lambda": [round(lh0, 4), round(la0, 4)],
        "raw_1x2": raw_1x2,
        "raw_ou25": float(mk_raw["over_under"]["2.5"]["ust"]),
        "market_1x2": mkt_1x2,
        "market_ou25": float(market["ou"][0]) if "ou" in market else None,
        "max_gap_pp": round(max_gap_pp, 1),
        "divergent": max_gap_pp >= DIVERGENCE_PP,
    }
    if not use or w <= 0.0:
        return info

    t_1x2 = [(1.0 - w) * r + w * m for r, m in zip(raw_1x2, mkt_1x2, strict=True)]
    s_t = sum(t_1x2)
    t_1x2 = [x / s_t for x in t_1x2] if s_t > 0 else raw_1x2
    t_ou = (
        (1.0 - w) * info["raw_ou25"] + w * info["market_ou25"]
        if info["market_ou25"] is not None
        else None
    )
    lh_new, la_new = invert_lambdas(lh0, la0, p.rho, tuple(t_1x2), t_ou, sd_h, sd_a)
    p.lambda_home, p.lambda_away = lh_new, la_new
    lbl = f"Piyasa kalibrasyonu ({src}, %{int(round(w * 100))})"
    p.contributions.setdefault("home", []).append((lbl, float(lh_new - lh0)))
    p.contributions.setdefault("away", []).append((lbl, float(la_new - la0)))
    p.method = f"{p.method} + piyasa ({src})"
    info["applied"] = True
    return info
