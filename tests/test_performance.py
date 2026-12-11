"""Hiz hedefleri (CLAUDE.md 0.3). Isinma turundan sonra en iyi sure olculur."""

import time

from matchsim.sim import analytic, montecarlo, season


def best_of(fn, repeat=3):
    fn()
    best = float("inf")
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t)
    return best


def test_single_match_under_10ms():
    def one():
        analytic.markets(analytic.score_matrix(1.6, 1.2, -0.05))
        analytic.ht_ft(1.6, 1.2)

    assert best_of(one) < 0.010


def test_50k_matches_under_1s():
    assert best_of(lambda: montecarlo.simulate(1.6, 1.2, 50_000, seed=1)) < 1.0


def test_10k_seasons_under_3s():
    teams = list(range(18))
    played = [(h, a, 1, 1) for h in teams for a in teams if h < a]  # yarim sezon oynandi
    rem = [(a, h, 1.4, 1.1) for h in teams for a in teams if h < a]  # kalan 153 mac
    assert best_of(lambda: season.simulate(teams, played, rem, n=10_000, seed=1), repeat=1) < 3.0
