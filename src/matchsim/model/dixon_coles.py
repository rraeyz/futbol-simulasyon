"""Zaman agirlikli Dixon-Coles (1997). NumPy + SciPy; L2 (ridge) duzenlilestirme.

log lambda_ev  = mu + gamma + att[ev]  - def[dep]
log lambda_dep = mu         + att[dep] - def[ev]
"""

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize
from scipy.special import gammaln

# Super Lig 2023-24 kayan pencere backtest'iyle ayarlandi (2024-25 ayri test sezonu, Bolum 7).
XI = 0.005  # gunluk zaman sonumu (~140 gun yari omur)
L2 = 5.0  # ridge cezasi; az maci olan takimi ortalamaya ceker
W_DC = 0.4  # lig icinde gol farkinin DC payi; kalani Elo (karma model)


def tau(x, y, lh, la, rho):
    """Dusuk skor duzeltmesi; x, y, lh, la ayni boyutta diziler."""
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    return np.where((x == 1) & (y == 1), 1 - rho, t)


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


def fit(home, away, hg, ag, days_ago, neutral=None, xi: float = XI, l2: float = L2) -> DixonColes:
    home, away = np.asarray(home), np.asarray(away)
    hg, ag = np.asarray(hg, float), np.asarray(ag, float)
    w = np.exp(-xi * np.asarray(days_ago, float))
    nh = np.zeros(len(hg)) if neutral is None else np.asarray(neutral, float)
    teams = sorted(set(home.tolist()) | set(away.tolist()))
    pos = {t: i for i, t in enumerate(teams)}
    hi = np.array([pos[t] for t in home])
    ai = np.array([pos[t] for t in away])
    n = len(teams)
    lg_h, lg_a = gammaln(hg + 1), gammaln(ag + 1)

    def nll(p):
        att, dfn, mu, gam, rho = p[:n], p[n : 2 * n], p[2 * n], p[2 * n + 1], p[2 * n + 2]
        llh = mu + gam * (1 - nh) + att[hi] - dfn[ai]
        lla = mu + att[ai] - dfn[hi]
        lh, la = np.exp(llh), np.exp(lla)
        t = np.clip(tau(hg, ag, lh, la, rho), 1e-10, None)
        ll = np.log(t) + hg * llh - lh - lg_h + ag * lla - la - lg_a
        return -(w * ll).sum() + l2 * (att @ att + dfn @ dfn)

    x0 = np.concatenate([np.zeros(2 * n), [np.log(max(hg.mean(), 0.1)), 0.2, -0.05]])
    bounds = [(None, None)] * (2 * n + 2) + [(-0.25, 0.25)]
    res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds)
    p = res.x
    counts = {t: int(((home == t) | (away == t)).sum()) for t in teams}
    return DixonColes(
        teams, p[:n], p[n : 2 * n], float(p[2 * n]), float(p[2 * n + 1]), float(p[2 * n + 2]), counts
    )


def blend_with_elo(lh: float, la: float, elo_supremacy: float, w_dc: float = W_DC) -> tuple[float, float]:
    """Karma model: toplam gol DC'den; gol farki DC ve Elo'nun agirlikli ortalamasi."""
    total = lh + la
    sup = w_dc * (lh - la) + (1 - w_dc) * elo_supremacy
    return max((total + sup) / 2, 0.15), max((total - sup) / 2, 0.15)
