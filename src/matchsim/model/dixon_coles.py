"""Zaman agirlikli Dixon-Coles (1997). NumPy + SciPy; L2 (ridge) duzenlilestirme.

log lambda_ev  = mu + gamma + att[ev]  - def[dep]
log lambda_dep = mu         + att[dep] - def[ev]
"""

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import gammaln

# 6 buyuk ligde 2025-26 kayan pencere testiyle dogrulandi (n=596 gorulmemis test: RPS 0,19894 -> 0,19848).
XI = 0.002  # gunluk zaman sonumu (~346 gun yari omur; kisa form gurultusune asiri uyum onlenir)
FAST_XI = 0.0077  # iki hizli guc icin kisa vadeli sonum (~90 gun yari omur)
# Walk-forward (n=4000, test n=1600): FAST_W=0,25/0,40 gol MAE'yi iyilestirdi (1,397 -> 1,388) ancak
# test 1-X-2 RPS'i kotulestirdi (0,20576 -> 0,20630, hibrit 0,19925 -> 0,20017); varsayilan 0,0 kaldi.
FAST_W = 0.0  # kisa vadeli guc payi (walk-forward ablasyonu ile belirlenir)
FAST_GOAL_W = 0.35  # kisa vadeli formda xG agirligi daha yuksek (%65 xG, %35 gol)
L2 = 5.0  # ridge cezasi; az maci olan takimi ortalamaya ceker
W_DC = 0.8  # lig icinde gol farkinin DC payi; kalani Elo (karma model)
# Karma gol farki fazla ortalamaya cekiliyordu (favoriler %65-69 denip %70-84 kazaniyordu): 6 lig 2024-25'te
# ayarlandi (1,20), 2025-26'da sinandi: RPS 0,20101 -> 0,20003, log-loss 0,9942 -> 0,9908, Alt/Ust ayni.
SUP_SCALE = 1.2
# egitim hedefi: GOAL_W * gol + (1 - GOAL_W) * gercek xG; yalniz isabetli sut vekili varsa GOAL_W_SOT
GOAL_W = 0.55  # gercek xG (Understat/FBref) olan liglerde
GOAL_W_SOT = 0.75  # yalniz isabetli sut vekili olan liglerde (or. Super Lig) asiri sisirmeyi onler
_LEARNED_CACHE: dict[str, object] = {"path": None, "mtime": None, "data": {}}


def _learned_param(key: str, default: float, lo: float, hi: float) -> float:
    from matchsim import config

    p = config.DATA_DIR / "ogrenilen_parametreler.yaml"
    if not p.exists():
        return float(default)
    mtime = p.stat().st_mtime
    if _LEARNED_CACHE["path"] != str(p) or _LEARNED_CACHE["mtime"] != mtime:
        import yaml

        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except Exception:
            data = {}
        _LEARNED_CACHE.update(
            path=str(p),
            mtime=mtime,
            data=data if isinstance(data, dict) else {},
        )
    data = _LEARNED_CACHE["data"]
    if isinstance(data, dict) and data.get("enabled") and data.get(key) is not None:
        return float(np.clip(float(data[key]), lo, hi))
    return float(default)


def tau(x, y, lh, la, rho):
    """Dusuk skor duzeltmesi; x, y, lh, la ayni boyutta diziler."""
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    # yuksek lambda ve pozitif rho'da 1 - lh*la*rho negatife duser: olasilik eksi olamaz
    return np.maximum(np.where((x == 1) & (y == 1), 1 - rho, t), 0.0)


@dataclass
class DixonColes:
    teams: list[int]
    att: np.ndarray
    defence: np.ndarray
    mu: float
    home: float
    rho: float
    n_matches: dict[int, int] = field(default_factory=dict)

    def index(self, team_id: int) -> int | None:
        try:
            return self.teams.index(team_id)
        except ValueError:
            return None

    def lambdas(self, home_id: int, away_id: int, neutral: bool = False) -> tuple[float, float]:
        h, a = self.index(home_id), self.index(away_id)
        g = 0.0 if neutral else self.home
        return (
            float(np.exp(self.mu + g + self.att[h] - self.defence[a])),
            float(np.exp(self.mu + self.att[a] - self.defence[h])),
        )


def objective(hi, ai, hg, ag, w, nh, n: int, l2: float):
    """Agirlikli negatif log-olabilirlik ve gradyani; p = [att(n), def(n), mu, gamma, rho]."""
    lg_h, lg_a = gammaln(hg + 1), gammaln(ag + 1)
    z00, z01 = (hg == 0) & (ag == 0), (hg == 0) & (ag == 1)
    z10, z11 = (hg == 1) & (ag == 0), (hg == 1) & (ag == 1)

    def nll(p):
        att, dfn, mu, gam, rho = p[:n], p[n : 2 * n], p[2 * n], p[2 * n + 1], p[2 * n + 2]
        llh = mu + gam * (1 - nh) + att[hi] - dfn[ai]
        lla = mu + att[ai] - dfn[hi]
        lh, la = np.exp(llh), np.exp(lla)
        raw = tau(hg, ag, lh, la, rho)
        t = np.clip(raw, 1e-10, None)
        ll = np.log(t) + hg * llh - lh - lg_h + ag * lla - la - lg_a
        f = -(w * ll).sum() + l2 * (att @ att + dfn @ dfn)
        # analitik gradyan: sayisal turevden ~2n kat hizli (L-BFGS-B her adimda 2n+3 kez cagiriyordu)
        live = raw > 1e-10
        dt_h = np.where(z00, -la * rho, np.where(z01, rho, 0.0)) * live
        dt_a = np.where(z00, -lh * rho, np.where(z10, rho, 0.0)) * live
        dt_r = np.where(z00, -lh * la, np.where(z01, lh, np.where(z10, la, np.where(z11, -1.0, 0.0)))) * live
        gh = w * (hg - lh + lh * dt_h / t)
        ga = w * (ag - la + la * dt_a / t)
        g = np.empty_like(p)
        g[:n] = -np.bincount(hi, gh, n) - np.bincount(ai, ga, n) + 2 * l2 * att
        g[n : 2 * n] = np.bincount(ai, gh, n) + np.bincount(hi, ga, n) + 2 * l2 * dfn
        g[2 * n] = -(gh + ga).sum()
        g[2 * n + 1] = -(gh * (1 - nh)).sum()
        g[2 * n + 2] = -(w * dt_r / t).sum()
        return f, g

    return nll


def fit_rho(lh, la, hg, ag, w) -> float:
    """rho, verilen lambdalarla yalnizca gercek skorlardan (agirlikli tau olabilirligi)."""
    hg, ag = np.asarray(hg, float), np.asarray(ag, float)
    low = (hg <= 1) & (ag <= 1)  # tau yalnizca 0-0, 1-0, 0-1, 1-1'de 1'den farkli

    def nll(rho):
        return -(w[low] * np.log(np.clip(tau(hg[low], ag[low], lh[low], la[low], rho), 1e-10, None))).sum()

    return float(minimize_scalar(nll, bounds=(-0.25, 0.25), method="bounded").x)


def fit(home, away, hg, ag, days_ago, neutral=None, xi: float = XI, l2: float = L2, goals=None) -> DixonColes:
    """goals=(ev, deplasman) gercek skorlar: hedef gol+xG harmaniysa rho bunlardan ayrica tahmin edilir.

    Harman hedef kesirlidir; 0-0, 1-1 gibi tam skorlar neredeyse hic olusmaz ve rho sinira kacar.
    """
    home, away = np.asarray(home), np.asarray(away)
    hg, ag = np.asarray(hg, float), np.asarray(ag, float)
    w = np.exp(-xi * np.asarray(days_ago, float))
    nh = np.zeros(len(hg)) if neutral is None else np.asarray(neutral, float)
    teams = sorted(set(home.tolist()) | set(away.tolist()))
    pos = {t: i for i, t in enumerate(teams)}
    hi = np.array([pos[t] for t in home])
    ai = np.array([pos[t] for t in away])
    n = len(teams)
    nll = objective(hi, ai, hg, ag, w, nh, n, l2)

    x0 = np.concatenate([np.zeros(2 * n), [np.log(max(hg.mean(), 0.1)), 0.2, -0.05]])
    bounds = [(None, None)] * (2 * n + 2) + [(-0.25, 0.25)]
    res = minimize(nll, x0, jac=True, method="L-BFGS-B", bounds=bounds)
    p = res.x
    rho = float(p[2 * n + 2])
    if goals is not None:
        att, dfn, mu, gam = p[:n], p[n : 2 * n], p[2 * n], p[2 * n + 1]
        lh = np.exp(mu + gam * (1 - nh) + att[hi] - dfn[ai])
        la = np.exp(mu + att[ai] - dfn[hi])
        rho = fit_rho(lh, la, goals[0], goals[1], w)
    counts = {t: int(((home == t) | (away == t)).sum()) for t in teams}
    return DixonColes(teams, p[:n], p[n : 2 * n], float(p[2 * n]), float(p[2 * n + 1]), rho, counts)


def combine(long: DixonColes, fast: DixonColes, w: float) -> DixonColes:
    """Uzun ve kisa vadeli Dixon-Coles guclerini birlestirir (mu, home, rho, n_matches long'dan)."""
    assert long.teams == fast.teams, "combine: takim listeleri eslesmeli"
    w = float(np.clip(w, 0.0, 1.0))
    return DixonColes(
        teams=long.teams,
        att=(1.0 - w) * long.att + w * fast.att,
        defence=(1.0 - w) * long.defence + w * fast.defence,
        mu=long.mu,
        home=long.home,
        rho=long.rho,
        n_matches=long.n_matches,
    )


def same_scale_xg(hg, ag, hxg, axg, src):
    """Farkli xG kaynaklarini (Understat, FBref, ...) tek olcege getirir.

    Ortak olcu gercek gollerdir: her kaynagin xG/gol orani bulunur, en cok macta olan kaynagin oranina
    esitlenir. Tek kaynak varsa xG degismez. Oranlar yalniz verilen (egitim) satirlarindan.
    """
    hxg = np.array([np.nan if v is None else v for v in hxg], float)
    axg = np.array([np.nan if v is None else v for v in axg], float)
    src = np.array(["?" if s is None else s for s in src], object)
    has = ~np.isnan(hxg) & ~np.isnan(axg)
    from matchsim.db.repo import XG_PRIORITY

    # en cok macta olan kaynak olcek olur; esitlikte daha iyi kaynak (sira her calismada ayni)
    kinds = sorted(set(src[has]), key=lambda k: (-(src[has] == k).sum(), XG_PRIORITY.get(k, 3), k))
    if len(kinds) < 2:
        return hxg, axg
    goals = np.asarray(hg, float) + np.asarray(ag, float)
    ratio = {}
    for k in kinds:
        m = has & (src == k)
        ratio[k] = (hxg[m] + axg[m]).sum() / max(goals[m].sum(), 1.0) if m.sum() >= 30 else None
    base = ratio[kinds[0]]
    for k in kinds[1:]:
        if base and ratio[k]:
            m = has & (src == k)
            hxg[m] *= base / ratio[k]
            axg[m] *= base / ratio[k]
    return hxg, axg


def targets(
    hg,
    ag,
    hxg,
    axg,
    hsot,
    asot,
    goal_w: float | None = None,
    xg_src=None,
    sot_floor: bool | None = None,
):
    """Gol + (xG ya da isabetli sut x lig gol/sut orani) harmani; ikisi de yoksa gol.

    Gol tek basina gurultulu; sut ve xG takimin gercek gucunu daha erken gosterir. Oran yalniz egitim
    satirlarindan hesaplanir (sizinti yok). Dizilerde eksik deger None. xg_src verilirse farkli xG
    kaynaklari once ayni olcege getirilir (same_scale_xg).
    """
    gw = _learned_param("goal_w", GOAL_W, 0.2, 0.85) if goal_w is None else float(goal_w)
    use_sot_floor = (goal_w is None) if sot_floor is None else bool(sot_floor)
    hg, ag = np.asarray(hg, float), np.asarray(ag, float)
    if xg_src is not None:
        hxg, axg = same_scale_xg(hg, ag, hxg, axg, xg_src)
    out = []
    for g, xg, sot in ((hg, hxg, hsot), (ag, axg, asot)):
        xg = np.array([np.nan if v is None else v for v in xg], float)
        sot = np.array([np.nan if v is None else v for v in sot], float)
        has = ~np.isnan(sot)
        rate = g[has].sum() / max(sot[has].sum(), 1.0)
        has_xg = ~np.isnan(xg)
        proxy = np.where(has_xg, xg, sot * rate)
        w_eff = np.where(has_xg, gw, max(gw, GOAL_W_SOT)) if use_sot_floor else gw
        out.append(np.where(np.isnan(proxy), g, w_eff * g + (1 - w_eff) * proxy))
    return out[0], out[1]


def blend_with_elo(
    lh: float,
    la: float,
    elo_supremacy: float,
    w_dc: float = W_DC,
    sup_scale: float | None = None,
) -> tuple[float, float]:
    """Karma model: toplam gol DC'den; gol farki DC ve Elo'nun agirlikli ortalamasi."""
    sc = _learned_param("sup_scale", SUP_SCALE, 0.85, 1.35) if sup_scale is None else float(sup_scale)
    total = lh + la
    sup = sc * (w_dc * (lh - la) + (1 - w_dc) * elo_supremacy)
    return max((total + sup) / 2, 0.15), max((total - sup) / 2, 0.15)
