"""Analitik mod: lambda'lardan Dixon-Coles skor matrisi (0-10 x 0-10) ve tum pazarlar."""

import numpy as np
from scipy.special import gammaln, xlogy

MAX_GOALS = 10
GOALS = np.arange(MAX_GOALS + 1)
_LOG_FACT = gammaln(GOALS + 1)
_GH_X, _GH_W = np.polynomial.hermite.hermgauss(5)
_GH_Z = np.sqrt(2.0) * _GH_X
_GH_P = _GH_W / np.sqrt(np.pi)
# Walk-forward (n=4000, test n=1600): beraberlik tahmini %24,46 vs gercek %23,56 (+0,89p);
# draw_k=0,06 test RPS'i kotulestirdi (0,20576 -> 0,20591), bu nedenle varsayilan 0,0 birakildi.
DRAW_K = 0.0  # beraberlik diyagonal duzeltmesi (yalnizca score_matrix_uncertain icinde uygulanir)


def _draw_k() -> float:
    from matchsim.model import league_params

    return league_params.global_get("draw_k", DRAW_K)


def _apply_draw_k(m: np.ndarray, k: float) -> np.ndarray:
    if k <= 0.0:
        return m
    out = m.copy()
    idx = np.arange(min(out.shape))
    out[idx, idx] *= 1.0 + float(k)
    s = float(out.sum())
    return out / s if s > 0 else m


def score_matrix(lh: float, la: float, rho: float = 0.0) -> np.ndarray:
    # Poisson log PMF. xlogy(0, 0) = 0, sıfır gol beklentisi de geçerli.
    home = np.exp(xlogy(GOALS, lh) - _LOG_FACT - lh)
    away = np.exp(xlogy(GOALS, la) - _LOG_FACT - la)
    m = np.outer(home, away)
    if rho:
        m[0, 0] *= max(1 - lh * la * rho, 0)
        m[0, 1] *= max(1 + lh * rho, 0)
        m[1, 0] *= max(1 + la * rho, 0)
        m[1, 1] *= max(1 - rho, 0)
    return m / m.sum()


def score_matrices_batch(lh: np.ndarray, la: np.ndarray, rho: float = 0.0) -> np.ndarray:
    """Vektorize N adet (11x11) Dixon-Coles skor matrisi; saf NumPy, scipy dongusunden ~30x hizli."""
    lh = np.maximum(np.asarray(lh, float), 1e-6)
    la = np.maximum(np.asarray(la, float), 1e-6)
    ph = np.exp(GOALS[None, :] * np.log(lh[:, None]) - lh[:, None] - _LOG_FACT[None, :])
    pa = np.exp(GOALS[None, :] * np.log(la[:, None]) - la[:, None] - _LOG_FACT[None, :])
    m = ph[:, :, None] * pa[:, None, :]
    if rho != 0.0:
        m[:, 0, 0] *= np.maximum(1.0 - lh * la * rho, 0.0)
        m[:, 0, 1] *= np.maximum(1.0 + lh * rho, 0.0)
        m[:, 1, 0] *= np.maximum(1.0 + la * rho, 0.0)
        m[:, 1, 1] *= max(1.0 - rho, 0.0)
    s = m.sum(axis=(1, 2), keepdims=True)
    return np.divide(m, s, out=m, where=s > 0)


def tier_lambda_sd(tiers: dict | None, method: str = "") -> tuple[float, float]:
    """Veri kademesi ve model yontemine gore log-normal lambda belirsizligi (ev, deplasman)."""
    from matchsim import config

    sd_map = (config.settings().get("simulation") or {}).get(
        "lambda_sd", {"A": 0.06, "B": 0.08, "C": 0.12, "M": 0.18}
    )
    t_home = ((tiers or {}).get("home") or ("C",))[0]
    t_away = ((tiers or {}).get("away") or ("C",))[0]
    extra = 0.04 if "Elo köprüsü" in (method or "") else 0.0
    return float(sd_map.get(t_home, 0.12)) + extra, float(sd_map.get(t_away, 0.12)) + extra


def score_matrix_uncertain(
    lh: float,
    la: float,
    rho: float = 0.0,
    sd_h: float = 0.0,
    sd_a: float = 0.0,
    draw_k: float | None = None,
) -> np.ndarray:
    """Parametre belirsizligini (log-normal lambda) 5 noktali Gauss-Hermite ile vektorize entegre eder.

    Sonunda istege bagli beraberlik diyagonal duzeltmesi (DRAW_K) uygulanir.
    Not: Dinamik Monte Carlo simulasyonu beraberlik duzeltmesi icermez (score_matrix ile tutarli kalir).
    """
    k = _draw_k() if draw_k is None else float(draw_k)
    if sd_h <= 1e-9 and sd_a <= 1e-9:
        return _apply_draw_k(score_matrix(lh, la, rho), k)
    lh_nodes = (
        np.maximum(lh * np.exp(-0.5 * sd_h * sd_h + sd_h * _GH_Z), 0.05) if sd_h > 1e-9 else np.array([lh])
    )
    la_nodes = (
        np.maximum(la * np.exp(-0.5 * sd_a * sd_a + sd_a * _GH_Z), 0.05) if sd_a > 1e-9 else np.array([la])
    )
    wh = _GH_P if sd_h > 1e-9 else np.array([1.0])
    wa = _GH_P if sd_a > 1e-9 else np.array([1.0])
    gh, ga = np.meshgrid(lh_nodes, la_nodes, indexing="ij")
    gw = np.outer(wh, wa).ravel()
    mats = score_matrices_batch(gh.ravel(), ga.ravel(), rho)
    out = np.tensordot(gw, mats, axes=([0], [0]))
    s = float(out.sum())
    base = out / s if s > 0 else score_matrix(lh, la, rho)
    return _apply_draw_k(base, k)


def markets(m: np.ndarray) -> dict:
    x, y = np.meshgrid(GOALS, GOALS, indexing="ij")
    tot = x + y
    p_home, p_draw, p_away = m[x > y].sum(), m[x == y].sum(), m[x < y].sum()
    order = np.argsort(m, axis=None)[::-1][:10]
    return {
        "1x2": {"1": p_home, "X": p_draw, "2": p_away},
        "double_chance": {"1X": p_home + p_draw, "12": p_home + p_away, "X2": p_draw + p_away},
        "over_under": {f"{k}.5": {"alt": m[tot <= k].sum(), "ust": m[tot > k].sum()} for k in range(5)},
        "btts": {"var": m[(x > 0) & (y > 0)].sum(), "yok": m[(x == 0) | (y == 0)].sum()},
        "top_scores": [(int(i // m.shape[1]), int(i % m.shape[1]), float(m.flat[i])) for i in order],
        "home_goals": m.sum(axis=1),
        "away_goals": m.sum(axis=0),
        "exp_goals": (float((m.sum(axis=1) * GOALS).sum()), float((m.sum(axis=0) * GOALS).sum())),
    }


def ht_ft(lh: float, la: float, first_half: float = 0.446) -> dict:
    """Ilk yari / mac sonucu (yarilar bagimsiz Poisson kabul edilir; DC duzeltmesi uygulanmaz)."""
    h1 = score_matrix(lh * first_half, la * first_half)
    h2 = score_matrix(lh * (1 - first_half), la * (1 - first_half))
    x, y = np.meshgrid(GOALS, GOALS, indexing="ij")
    res = lambda d: np.where(d > 0, 0, np.where(d == 0, 1, 2))  # noqa: E731 0=1, 1=X, 2=2
    r1 = res(x - y)
    out = np.zeros((3, 3))
    for i in range(3):
        a = np.where(r1 == i, h1, 0)  # ilk yari skor dagilimi, bu sonucla
        d1 = np.array([a[x - y == d].sum() for d in range(-MAX_GOALS, MAX_GOALS + 1)])
        d2 = np.array([h2[x - y == d].sum() for d in range(-MAX_GOALS, MAX_GOALS + 1)])
        total = np.convolve(d1, d2)  # mac sonu gol farki dagilimi
        diffs = np.arange(-2 * MAX_GOALS, 2 * MAX_GOALS + 1)
        out[i] = [total[diffs > 0].sum(), total[diffs == 0].sum(), total[diffs < 0].sum()]
    labels = ["1", "X", "2"]
    return {f"{labels[i]}/{labels[j]}": float(out[i, j]) for i in range(3) for j in range(3)}


def fair_odds(p: float) -> float | None:
    return round(1 / p, 2) if p > 0 else None


def shin(odds: list[float]) -> list[float]:
    """Shin (1993) yontemiyle marjdan arindirilmis olasiliklar (Jullien-Salanie cozumu)."""
    pi = 1 / np.asarray(odds, float)
    s = pi.sum()
    if s <= 1:
        return (pi / s).tolist()
    lo, hi = 0.0, 0.5
    for _ in range(100):  # z icin ikiye bolme: olasiliklarin toplami 1 olmali
        z = (lo + hi) / 2
        p = (np.sqrt(z**2 + 4 * (1 - z) * pi**2 / s) - z) / (2 * (1 - z))
        lo, hi = (z, hi) if p.sum() > 1 else (lo, z)
    return (p / p.sum()).tolist()


def power(odds: list[float]) -> list[float]:
    """Power yontemi (duyarlilik kontrolu): p_i = pi_i^k, toplam 1."""
    pi = 1 / np.asarray(odds, float)
    lo, hi = 1.0, 10.0
    for _ in range(100):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if (pi**k).sum() > 1 else (lo, k)
    return (pi**k / (pi**k).sum()).tolist()
