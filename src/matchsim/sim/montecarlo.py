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


def score_counts(hg: np.ndarray, ag: np.ndarray, max_goals: int = 10) -> np.ndarray:
    size = max_goals + 1
    index = np.minimum(hg, max_goals).astype(np.intp) * size + np.minimum(ag, max_goals)
    return np.bincount(index, minlength=size * size).reshape(size, size)


def to_matrix(hg: np.ndarray, ag: np.ndarray, max_goals: int = 10) -> np.ndarray:
    return score_counts(hg, ag, max_goals) / len(hg)


def convergence(parts, tolerance=0.01):
    """Bağımsız partilerin ortalamasının yaklaşık %95 hata payı, en geniş 1-X-2 aralığı."""
    from scipy.special import stdtrit

    n = len(parts)
    width = None
    if n >= 3:
        width = float(stdtrit(n - 1, 0.975) * np.std(parts, axis=0, ddof=1).max() / np.sqrt(n))
    return {
        "batches": n,
        "half_width": width,
        "target": tolerance,
        "stable": width is not None and width <= tolerance,
    }


def chunks(lh, la, n, seed, effects=DEFAULT, parts=10):
    """Ilerleme gostergesi icin parca parca simulasyon; her parca ayri tohumla tekrarlanabilir."""
    if n <= 0 or parts <= 0:
        raise ValueError("Simülasyon ve parça sayıları pozitif olmalı.")
    parts = min(parts, n)
    size, extra = divmod(n, parts)
    for i in range(parts):
        yield i + 1, parts, simulate(lh, la, size + int(i < extra), seed + i, effects)


def _play_rem(
    lh: float,
    la: float,
    n: int,
    rng: np.random.Generator,
    effects: Effects,
    rem_shares: list[tuple[int, float, float]],
    hg0: int,
    ag0: int,
    hr: int,
    ar: int,
    minute: int,
    cfg: dict,
) -> tuple[np.ndarray, np.ndarray]:
    total_slices = int(cfg["slices"])
    lh_n = np.full(n, lh, float)
    la_n = np.full(n, la, float)
    if effects.lambda_sd:
        s = effects.lambda_sd
        lh_n *= rng.lognormal(-s * s / 2, s, n)
        la_n *= rng.lognormal(-s * s / 2, s, n)

    hg_arr = np.full(n, hg0, np.int32)
    ag_arr = np.full(n, ag0, np.int32)
    mult_h = np.full(n, (cfg["red_card_own"] ** hr) * (cfg["red_card_opp"] ** ar), float)
    mult_a = np.full(n, (cfg["red_card_own"] ** ar) * (cfg["red_card_opp"] ** hr), float)
    p_red_base = cfg["red_card_per_match"] / total_slices
    sub_from = total_slices * 65 // 90
    subs_applied = minute >= 65

    for idx, w, slice_frac in rem_shares:
        if not subs_applied and idx >= sub_from and effects.subs != (1.0, 1.0):
            mult_h *= effects.subs[0]
            mult_a *= effects.subs[1]
            subs_applied = True
        gh = lh_n * w * mult_h
        ga = la_n * w * mult_a
        if effects.game_state:
            d = hg_arr - ag_arr
            gh = gh * np.where(
                d < 0, 1 + cfg["trailing_boost"], np.where(d > 0, 1 - cfg["leading_drop"], 1.0)
            )
            ga = ga * np.where(
                d > 0, 1 + cfg["trailing_boost"], np.where(d < 0, 1 - cfg["leading_drop"], 1.0)
            )
        hg_arr += rng.poisson(gh)
        ag_arr += rng.poisson(ga)
        if effects.red_cards:
            p_red = p_red_base * slice_frac
            rh, ra = rng.random(n) < p_red, rng.random(n) < p_red
            mult_h *= np.where(rh, cfg["red_card_own"], 1.0) * np.where(ra, cfg["red_card_opp"], 1.0)
            mult_a *= np.where(ra, cfg["red_card_own"], 1.0) * np.where(rh, cfg["red_card_opp"], 1.0)
    return hg_arr, ag_arr


def simulate_live(
    lh: float,
    la: float,
    minute: int,
    hg: int,
    ag: int,
    home_red: int = 0,
    away_red: int = 0,
    n: int = 20_000,
    seed: int = 0,
    effects: Effects = DEFAULT,
    remaining_minutes: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Canli durumdan (dakika, kalan sure, mevcut skor, kirmizi kartlar) kalan sureyi simule eder."""
    minute = max(0, min(90, int(minute)))
    hg0, ag0 = max(0, int(hg)), max(0, int(ag))
    hr, ar = max(0, int(home_red)), max(0, int(away_red))
    if remaining_minutes is None:
        if minute >= 90:
            return np.full(n, hg0, np.int32), np.full(n, ag0, np.int32)
        if minute == 0 and hg0 == 0 and ag0 == 0 and hr == 0 and ar == 0:
            return simulate(lh, la, n, seed, effects, minutes=90)
    elif remaining_minutes <= 0:
        return np.full(n, hg0, np.int32), np.full(n, ag0, np.int32)

    cfg = config.settings()["simulation"]
    total_slices = int(cfg["slices"])
    full_curve = curve(total_slices, cfg["first_half_share"])
    slice_len = 90.0 / total_slices

    # Kalan dakika araligindaki dilim agirliklari (kesirli baslangic + uzatma dakikaları dahil)
    rem_shares: list[tuple[int, float, float]] = []
    if remaining_minutes is not None:
        eff_rem = float(remaining_minutes)
        if minute >= 90:
            # 90+ uzatma: son dilimin gol hiziyla kalan uzatma suresi kadar dilim
            last_w = float(full_curve[-1])
            rem_left = eff_rem
            while rem_left > 1e-6:
                step = min(slice_len, rem_left)
                frac = step / slice_len
                rem_shares.append((total_slices - 1, last_w * frac, frac))
                rem_left -= step
        else:
            # Normal sure + varsa ek ilk yari uzatmasi
            base_rem = max(0.0, 90.0 - minute)
            extra_first = max(0.0, eff_rem - base_rem)
            if extra_first > 1e-6 and minute <= 45:
                first_idx = max(0, total_slices // 2 - 1)
                first_w = float(full_curve[first_idx])
                rem_left = extra_first
                while rem_left > 1e-6:
                    step = min(slice_len, rem_left)
                    frac = step / slice_len
                    rem_shares.append((first_idx, first_w * frac, frac))
                    rem_left -= step
            for idx in range(total_slices):
                s_start = idx * slice_len
                s_end = (idx + 1) * slice_len
                if s_end <= minute:
                    continue
                frac = (s_end - max(minute, s_start)) / slice_len
                rem_shares.append((idx, float(full_curve[idx]) * frac, frac))
            if extra_first > 1e-6 and minute > 45:
                last_w = float(full_curve[-1])
                rem_left = extra_first
                while rem_left > 1e-6:
                    step = min(slice_len, rem_left)
                    frac = step / slice_len
                    rem_shares.append((total_slices - 1, last_w * frac, frac))
                    rem_left -= step
    else:
        for idx in range(total_slices):
            s_start = idx * slice_len
            s_end = (idx + 1) * slice_len
            if s_end <= minute:
                continue
            frac = (s_end - max(minute, s_start)) / slice_len
            rem_shares.append((idx, float(full_curve[idx]) * frac, frac))

    if not rem_shares:
        return np.full(n, hg0, np.int32), np.full(n, ag0, np.int32)

    # Pilot kalibrasyon dogrudan kalan sure dilimi uzerinden (kosulsuz 0-0 akisi) yapilir
    if effects.game_state or effects.red_cards:
        total_w = sum(w for _, w, _ in rem_shares)
        eff = Effects(effects.game_state, effects.red_cards, 0.0)
        ph, pa = _play_rem(
            lh,
            la,
            PILOT,
            np.random.default_rng(seed + minute + 99991),
            eff,
            rem_shares,
            0,
            0,
            0,
            0,
            minute,
            cfg,
        )
        target_h, target_a = lh * total_w, la * total_w
        if ph.mean() > 1e-9:
            lh = lh * (target_h / float(ph.mean()))
        if pa.mean() > 1e-9:
            la = la * (target_a / float(pa.mean()))

    rng = np.random.default_rng(seed + minute)
    return _play_rem(lh, la, n, rng, effects, rem_shares, hg0, ag0, hr, ar, minute, cfg)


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
