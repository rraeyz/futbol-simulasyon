"""Lig sezonu simulasyonu: N sezon x M kalan mac ayni anda (NumPy matris carpimi).

Puan esitligi config/seasons/*.yaml sirasiyla: kendi aralarindaki puan ve gol farki (coklu
esitlikte mini tablo), genel averaj, atilan gol; hala esitse rastgele.
Takim gucu belirsizligi: her sezon icin takim basina bir guc sapmasi cekilir (uzak maclarda
belirsizlik yapay olarak kucuk gorunmesin).
"""

from dataclasses import dataclass

import numpy as np

KEYS = ("points", "h2h_points", "h2h_goal_difference", "goal_difference", "goals_for")


@dataclass
class SeasonResult:
    teams: list[int]
    position_probs: np.ndarray  # takim x sira
    expected_points: np.ndarray
    current_points: np.ndarray

    def prob(self, places: list[int]) -> np.ndarray:
        return self.position_probs[:, [p - 1 for p in places]].sum(axis=1)


def simulate(
    teams,
    played,
    remaining,
    n: int,
    seed: int,
    tiebreakers=KEYS[1:],
    strength_sd: float = 0.08,
    deductions: dict | None = None,
    pinned: dict | None = None,
) -> SeasonResult:
    """played: [(ev, dep, ev_gol, dep_gol)], remaining: [(ev, dep, lam_ev, lam_dep)].

    pinned: {kalan_mac_indeksi: (ev_gol, dep_gol)} -- kullanicinin sabitledigi senaryo.
    """
    rng = np.random.default_rng(seed)
    T = len(teams)
    ix = {t: i for i, t in enumerate(teams)}

    def onehots(rows):
        H = np.array([ix[r[0]] for r in rows], int)
        A = np.array([ix[r[1]] for r in rows], int)
        Ih, Ia = np.zeros((len(rows), T)), np.zeros((len(rows), T))
        Ih[np.arange(len(rows)), H] = 1
        Ia[np.arange(len(rows)), A] = 1
        P = np.zeros((len(rows), T * T))
        P[np.arange(len(rows)), H * T + A] = 1  # ev -> dep cifti
        Q = np.zeros((len(rows), T * T))
        Q[np.arange(len(rows)), A * T + H] = 1
        return H, A, Ih, Ia, P, Q

    def tally(gh, ga, Ih, Ia, P, Q):
        ph = 3 * (gh > ga) + (gh == ga)
        pa = 3 * (ga > gh) + (gh == ga)
        pts = ph @ Ih + pa @ Ia
        gf = gh @ Ih + ga @ Ia
        gag = ga @ Ih + gh @ Ia
        h2p = ph @ P + pa @ Q  # [i*T+j]: i'nin j'ye karsi puani
        h2d = (gh - ga) @ P + (ga - gh) @ Q
        return pts, gf, gag, h2p, h2d

    totals = [
        np.zeros((1, T)),
        np.zeros((1, T)),
        np.zeros((1, T)),
        np.zeros((1, T * T)),
        np.zeros((1, T * T)),
    ]
    if played:
        _, _, *mats = onehots(played)
        g = np.array([[r[2] for r in played]], float), np.array([[r[3] for r in played]], float)
        totals = list(tally(*g, *mats))
    if deductions:
        for t, d in deductions.items():
            if t in ix:
                totals[0][:, ix[t]] -= d
    current = totals[0][0].copy()

    if remaining:
        H, A, *mats = onehots(remaining)
        lh = np.array([r[2] for r in remaining])
        la = np.array([r[3] for r in remaining])
        s = rng.normal(0, strength_sd, (n, T))
        # s_H - s_A ~ N(0, 2 * strength_sd^2) icin E[exp(s_H - s_A - strength_sd^2)] = 1
        corr = strength_sd * strength_sd
        gh = rng.poisson(lh * np.exp(s[:, H] - s[:, A] - corr)).astype(float)
        ga = rng.poisson(la * np.exp(s[:, A] - s[:, H] - corr)).astype(float)
        for k, (x, y) in (pinned or {}).items():
            gh[:, k], ga[:, k] = x, y
        sim = tally(gh, ga, *mats)
        pts, gf, gag, h2p, h2d = (tot + add for tot, add in zip(totals, sim, strict=True))
    else:
        pts, gf, gag, h2p, h2d = (np.repeat(t, n, axis=0) for t in totals)

    tied = pts[:, :, None] == pts[:, None, :]  # ayni puandaki takimlar (mini tablo)
    vals = {
        "h2h_points": (h2p.reshape(n, T, T) * tied).sum(axis=2),
        "h2h_goal_difference": (h2d.reshape(n, T, T) * tied).sum(axis=2),
        "goal_difference": gf - gag,
        "goals_for": gf,
    }
    key = pts.astype(np.int64)
    for name in tiebreakers:  # sozluk sirasi: her kriter bir oncekinden kucuk basamakta
        key = key * 1000 + (vals[name] + 499).astype(np.int64)
    key = key * 1000 + rng.integers(0, 1000, (n, T))  # dogrulanmayan son esitlik: rastgele
    order = np.argsort(-key, axis=1)
    pos = np.empty_like(order)
    pos[np.arange(n)[:, None], order] = np.arange(T)
    probs = np.stack([(pos == p).mean(axis=0) for p in range(T)], axis=1)
    return SeasonResult(list(teams), probs, pts.mean(axis=0), current)
