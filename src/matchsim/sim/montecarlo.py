"""Dinamik Monte Carlo: 5 dakikalik dilimler, butun maclar ayni anda (NumPy vektoru).

Maclar tek tek dongude oynatilmaz; dongu yalnizca 18 zaman dilimi uzerindedir.
Etkiler kapaliyken toplam gol Poisson(lambda) olur ve analitik modla (rho=0) ortusur.
"""

from dataclasses import dataclass

import numpy as np

from matchsim import config


@dataclass
class Effects:
    game_state: bool = True
    red_cards: bool = True
    lambda_sd: float = 0.0
    subs: tuple[float, float] = (1.0, 1.0)  # oyuncu degisikligi sonrasi (65. dk) lambda carpanlari


OFF = Effects(game_state=False, red_cards=False, lambda_sd=0.0)
DEFAULT = Effects()


def curve(slices: int, first_half: float) -> np.ndarray:
    """Dilim basina gol payi; ilk yari toplami first_half."""
    half = slices // 2
    return np.r_[np.full(half, first_half / half), np.full(slices - half, (1 - first_half) / (slices - half))]


PILOT = 20000


def simulate(lh: float, la: float, n: int, seed: int, effects: Effects = DEFAULT, minutes: int = 90):
    """(ev_gol, dep_gol) dizileri. minutes=30: uzatma (lambda * 30/90).

    Skor durumu ve kirmizi kart golu ortalamada artirir; lambda'lar gercek mac sonu gollerinden
    ogrenildigi icin bir pilot kosuyla taban hiz duzeltilir: beklenen gol yine lambda olur.
    """
    cfg = config.settings()["simulation"]
    if effects.game_state or effects.red_cards:
        eff = Effects(effects.game_state, effects.red_cards, 0.0)  # degisiklik etkisi pilotta yok
        ph, pa = _play(lh, la, PILOT, np.random.default_rng(seed + 99991), eff, minutes, cfg)
        scale = minutes / 90
        lh, la = lh * lh * scale / max(ph.mean(), 1e-9), la * la * scale / max(pa.mean(), 1e-9)
    return _play(lh, la, n, np.random.default_rng(seed), effects, minutes, cfg)


def _play(lh, la, n, rng, effects, minutes, cfg):
    slices = max(1, cfg["slices"] * minutes // 90)
    share = (
        curve(cfg["slices"], cfg["first_half_share"])[-slices:]
        if minutes < 90
        else curve(slices, cfg["first_half_share"])
    )
    share = share / share.sum() * minutes / 90
    lh_n = np.full(n, lh, float)
    la_n = np.full(n, la, float)
    if effects.lambda_sd:  # parametre belirsizligi: her simulasyonda lambda yeniden cekilir
        s = effects.lambda_sd
        lh_n *= rng.lognormal(-s * s / 2, s, n)
        la_n *= rng.lognormal(-s * s / 2, s, n)
    hg = np.zeros(n, np.int32)
    ag = np.zeros(n, np.int32)
    mult_h = np.ones(n)
    mult_a = np.ones(n)
    p_red = cfg["red_card_per_match"] / cfg["slices"]
    sub_from = cfg["slices"] * 65 // 90 if minutes >= 90 else 0  # 55-75. dk degisikliklerinin ortasi
    for k in range(slices):
        if k == sub_from and effects.subs != (1.0, 1.0):
            mult_h, mult_a = mult_h * effects.subs[0], mult_a * effects.subs[1]
        gh, ga = lh_n * share[k] * mult_h, la_n * share[k] * mult_a
        if effects.game_state:
            d = hg - ag
            gh = gh * np.where(
                d < 0, 1 + cfg["trailing_boost"], np.where(d > 0, 1 - cfg["leading_drop"], 1.0)
            )
            ga = ga * np.where(
                d > 0, 1 + cfg["trailing_boost"], np.where(d < 0, 1 - cfg["leading_drop"], 1.0)
            )
        hg += rng.poisson(gh)
        ag += rng.poisson(ga)
        if effects.red_cards:
            rh, ra = rng.random(n) < p_red, rng.random(n) < p_red
            mult_h *= np.where(rh, cfg["red_card_own"], 1.0) * np.where(ra, cfg["red_card_opp"], 1.0)
            mult_a *= np.where(ra, cfg["red_card_own"], 1.0) * np.where(rh, cfg["red_card_opp"], 1.0)
    return hg, ag


def to_matrix(hg: np.ndarray, ag: np.ndarray, max_goals: int = 10) -> np.ndarray:
    m = np.zeros((max_goals + 1, max_goals + 1))
    np.add.at(m, (np.minimum(hg, max_goals), np.minimum(ag, max_goals)), 1)
    return m / len(hg)


def chunks(lh, la, n, seed, effects=DEFAULT, parts=10):
    """Ilerleme gostergesi icin parca parca simulasyon; her parca ayri tohumla tekrarlanabilir."""
    size = n // parts
    for i in range(parts):
        yield i + 1, parts, simulate(lh, la, size, seed + i, effects)


def knockout_single(lh, la, n, seed, effects=DEFAULT) -> dict:
    """Tek mac eleme: beraberlik -> 2x15 uzatma (lambda*30/90) -> penalti (%50)."""
    rng = np.random.default_rng(seed + 7)
    hg, ag = simulate(lh, la, n, seed, effects)
    eh, ea = simulate(lh, la, n, seed + 1, effects, minutes=30)
    tied = hg == ag
    et_h, et_a = hg + np.where(tied, eh, 0), ag + np.where(tied, ea, 0)
    pens = (et_h == et_a) & (rng.random(n) < 0.5)
    home_adv = (et_h > et_a) | pens
    return {
        "advance_home": float(home_adv.mean()),
        "extra_time": float(tied.mean()),
        "penalties": float((et_h == et_a).mean()),
    }


def knockout_two_legs(leg1: tuple, leg2: tuple, n, seed, effects=DEFAULT) -> dict:
    """Iki mac: A ilk maci evinde (leg1 = A ev lambdalari), B rovansi evinde. Deplasman golu yok."""
    rng = np.random.default_rng(seed + 7)
    a1, b1 = simulate(*leg1, n, seed, effects)
    b2, a2 = simulate(*leg2, n, seed + 1, effects)
    agg_a, agg_b = a1 + a2, b1 + b2
    tied = agg_a == agg_b
    eb, ea = simulate(*leg2, n, seed + 2, effects, minutes=30)  # uzatma rovansta
    agg_a, agg_b = agg_a + np.where(tied, ea, 0), agg_b + np.where(tied, eb, 0)
    pens = agg_a == agg_b
    a_adv = (agg_a > agg_b) | (pens & (rng.random(n) < 0.5))
    return {
        "advance_a": float(a_adv.mean()),
        "extra_time": float(tied.mean()),
        "penalties": float(pens.mean()),
    }
