"""Kendi Elo hesabimiz: ClubElo yoksa yedek ve backtest'teki 'basit Elo' kiyas cubugu.

Dunya Futbol Elo yontemi: K * gol farki carpani, ev avantaji Elo puani olarak eklenir.
"""

import math
from collections import defaultdict

START, K, HOME_ADV = 1500.0, 20.0, 65.0


def expected(diff: float) -> float:
    return 1 / (1 + 10 ** (-diff / 400))


def gd_mult(gd: int) -> float:
    gd = abs(gd)
    return 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8


def run(matches) -> tuple[dict[int, float], list[float]]:
    """matches: tarihe gore sirali (home_id, away_id, home_goals, away_goals, neutral).

    Donen: (son puanlar, her macin oncesindeki 'ev - deplasman + ev avantaji' farki).
    """
    r: dict[int, float] = defaultdict(lambda: START)
    pre_diffs = []
    for h, a, hg, ag, neutral in matches:
        diff = r[h] - r[a] + (0 if neutral else HOME_ADV)
        pre_diffs.append(diff)
        score = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
        delta = K * gd_mult(hg - ag) * (score - expected(diff))
        r[h] += delta
        r[a] -= delta
    return dict(r), pre_diffs


def to_goal_supremacy(diff: float, per_100: float) -> float:
    """Elo farkindan beklenen gol farki (dogrusal; katsayi veriden)."""
    return per_100 * diff / 100


def fit_per_100(diffs: list[float], goal_diffs: list[int]) -> float:
    """Gol farki ~ c * Elo farki / 100, sifirdan gecen en kucuk kareler."""
    sxx = sum((d / 100) ** 2 for d in diffs)
    sxy = sum(d / 100 * g for d, g in zip(diffs, goal_diffs, strict=True))
    return sxy / sxx if sxx else 0.0


assert math.isclose(expected(0), 0.5)
