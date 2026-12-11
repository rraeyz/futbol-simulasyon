"""UEFA turnuvasi (36 takimli lig asamasi + play-off + eleme agaci), N turnuva ayni anda (NumPy).

Kurallar config/seasons/uefa_*.yaml'dan. Lig asamasi esitlikleri: averaj, atilan gol, deplasmanda atilan
gol, galibiyet, deplasman galibiyeti; rakiplerin puani ve sonrasi simule edilmez (rastgele).
Eleme: cift mac (seri basi rovansi evinde), esitlikte rovansta 30 dk uzatma (lambda*30/90), penalti %50.
Kura: her seri basi ciftinde kimin hangi tarafa dusecegi rastgele (Madde 19); agacin kalani yaml'da.
"""

from dataclasses import dataclass

import numpy as np

ROUNDS = ("top8", "top24", "r16", "qf", "sf", "final", "winner")


@dataclass
class TournamentResult:
    teams: list[int]
    probs: dict[str, np.ndarray]  # tur adi -> takim basina olasilik
    expected_points: np.ndarray
    current_points: np.ndarray


def _tie(rng, a, b, lam_home, n, neutral=None):
    """Iki macli eleme: a ilk maci evinde, b rovansi evinde. a, b: (n,) takim indeksleri. Kazanan dondurur."""
    lh, la = lam_home
    a1 = rng.poisson(lh[a, b])
    b1 = rng.poisson(la[a, b])
    b2 = rng.poisson(lh[b, a])
    a2 = rng.poisson(la[b, a])
    agg_a, agg_b = a1 + a2, b1 + b2
    tied = agg_a == agg_b
    agg_b = agg_b + np.where(tied, rng.poisson(lh[b, a] / 3), 0)  # uzatma rovansta, b evinde
    agg_a = agg_a + np.where(tied, rng.poisson(la[b, a] / 3), 0)
    pens = rng.random(n) < 0.5
    a_wins = (agg_a > agg_b) | ((agg_a == agg_b) & pens)
    return np.where(a_wins, a, b)


def _single(rng, a, b, lam_neutral, n):
    lh, la = lam_neutral
    ga, gb = rng.poisson(lh[a, b]), rng.poisson(la[a, b])
    tied = ga == gb
    ga = ga + np.where(tied, rng.poisson(lh[a, b] / 3), 0)
    gb = gb + np.where(tied, rng.poisson(la[a, b] / 3), 0)
    a_wins = (ga > gb) | ((ga == gb) & (rng.random(n) < 0.5))
    return np.where(a_wins, a, b)


def simulate(teams, played, remaining, lam, n: int, seed: int, rules: dict, base=None) -> TournamentResult:
    """played: [(ev, dep, ev_gol, dep_gol)] lig asamasi; remaining: [(ev, dep)] lig asamasi kalan maclar.

    base: {takim: (puan, atilan, yenilen, galibiyet)} elle girilen puan durumu (played'e eklenir).

    lam: {"home": (LH, LA), "neutral": (NH, NA)} takim indeksine gore matrisler (lambdas.pair_matrix).
    """
    rng = np.random.default_rng(seed)
    T = len(teams)
    ix = {t: i for i, t in enumerate(teams)}
    pts, gf, ga, agf, wins, awins = (np.zeros((n, T)) for _ in range(6))

    def add(h, a, hg, ag):
        np.add.at(pts.T, h, (3 * (hg > ag) + (hg == ag)).T)
        np.add.at(pts.T, a, (3 * (ag > hg) + (hg == ag)).T)
        np.add.at(gf.T, h, hg.T)
        np.add.at(gf.T, a, ag.T)
        np.add.at(ga.T, h, ag.T)
        np.add.at(ga.T, a, hg.T)
        np.add.at(agf.T, a, ag.T)
        np.add.at(wins.T, h, (hg > ag).T)
        np.add.at(wins.T, a, (ag > hg).T)
        np.add.at(awins.T, a, (ag > hg).T)

    if played:
        h = np.array([ix[r[0]] for r in played])
        a = np.array([ix[r[1]] for r in played])
        add(h, a, np.tile([r[2] for r in played], (n, 1)), np.tile([r[3] for r in played], (n, 1)))
    for t, (p, f, g, w) in (base or {}).items():  # deplasman golu/galibiyeti bilinmiyor: 0 sayilir
        pts[:, ix[t]] += p
        gf[:, ix[t]] += f
        ga[:, ix[t]] += g
        wins[:, ix[t]] += w
    current = pts[0].copy()
    if remaining:
        h = np.array([ix[r[0]] for r in remaining])
        a = np.array([ix[r[1]] for r in remaining])
        lh, la = lam["home"]
        add(h, a, rng.poisson(lh[h, a], (n, len(h))), rng.poisson(la[h, a], (n, len(h))))

    key = pts.astype(np.int64)  # karisik taban: int64'e sigar (24 puan x 1e12)
    for v, base in ((gf - ga + 200, 1000), (gf, 100), (agf, 100), (wins, 10), (awins, 10)):  # Madde 18.01
        key = key * base + v.astype(np.int64)
    key = key * 1000 + rng.integers(0, 1000, (n, T))
    order = np.argsort(-key, axis=1)  # order[s, p-1] = p. siradaki takim
    at = lambda p: order[:, p - 1]  # noqa: E731

    reached = {r: np.zeros((n, T), bool) for r in ROUNDS}
    rows = np.arange(n)[:, None]
    reached["top8"][rows, order[:, :8]] = True
    reached["top24"][rows, order[:, :24]] = True

    # Play-off: seri basi cifti (9/10 ...) x seri basi olmayan cift (23/24 ...); kura cift icinde rastgele.
    po_winner = {}
    for (s1, s2), (u1, u2) in rules["playoff_pairs"]:
        flip = rng.random(n) < 0.5
        ua, ub = np.where(flip, at(u1), at(u2)), np.where(flip, at(u2), at(u1))
        po_winner[(s1, s2)] = (_tie(rng, ua, at(s1), lam["home"], n), _tie(rng, ub, at(s2), lam["home"], n))

    # Son 16: seri basi cifti (1/2 ...) <- play-off grubu (yaml). Kimin hangi tarafa dustugu rastgele.
    slot = {}
    for pair, po in rules["round_of_16"]:
        s1, s2 = pair
        flip = rng.random(n) < 0.5
        left, right = np.where(flip, at(s1), at(s2)), np.where(flip, at(s2), at(s1))
        w1, w2 = po_winner[tuple(po)]
        flip2 = rng.random(n) < 0.5
        pl, pr = np.where(flip2, w1, w2), np.where(flip2, w2, w1)
        for t in (left, right, pl, pr):
            reached["r16"][np.arange(n), t] = True
        slot[(s1, s2, "L")] = _tie(rng, pl, left, lam["home"], n)  # seri basi rovansi evinde
        slot[(s1, s2, "R")] = _tie(rng, pr, right, lam["home"], n)

    def advance(pairs, name):
        out = {}
        for k, (x, y) in pairs.items():
            a, b = slot[tuple(x)], slot[tuple(y)]  # b: ust seri basi yolunun sahibi, rovansi evinde
            for t in (a, b):
                reached[name][np.arange(n), t] = True
            out[k] = _tie(rng, a, b, lam["home"], n)
        return out

    qf = advance({f"q{i}": (y, x) for i, (x, y) in enumerate(rules["quarter_finals"])}, "qf")
    slot.update({k: v for k, v in qf.items()})
    sf = {}
    for i, (x, y) in enumerate(rules["semi_finals"]):
        a, b = qf[f"q{y}"], qf[f"q{x}"]
        for t in (a, b):
            reached["sf"][np.arange(n), t] = True
        sf[i] = _tie(rng, a, b, lam["home"], n)
    for t in sf.values():
        reached["final"][np.arange(n), t] = True
    champ = _single(rng, sf[0], sf[1], lam["neutral"], n)
    reached["winner"][np.arange(n), champ] = True
    return TournamentResult(
        list(teams), {k: v.mean(axis=0) for k, v in reached.items()}, pts.mean(axis=0), current
    )
