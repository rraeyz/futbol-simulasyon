import numpy as np

from matchsim.sim import analytic, montecarlo, season


def test_dynamic_off_matches_analytic():
    """En onemli birim testi: etkiler kapaliyken Monte Carlo = analitik (rho=0)."""
    hg, ag = montecarlo.simulate(1.7, 1.1, 200_000, seed=1, effects=montecarlo.OFF)
    mc = analytic.markets(montecarlo.to_matrix(hg, ag))
    an = analytic.markets(analytic.score_matrix(1.7, 1.1, 0.0))
    for k in ("1", "X", "2"):
        assert abs(mc["1x2"][k] - an["1x2"][k]) < 0.005
    assert abs(mc["over_under"]["2.5"]["ust"] - an["over_under"]["2.5"]["ust"]) < 0.005
    assert abs(hg.mean() - 1.7) < 0.01


def test_reproducible_with_seed():
    a = montecarlo.simulate(1.4, 1.2, 1000, seed=5)
    b = montecarlo.simulate(1.4, 1.2, 1000, seed=5)
    assert (a[0] == b[0]).all() and (a[1] == b[1]).all()


def test_effects_change_but_keep_scale():
    hg, ag = montecarlo.simulate(1.5, 1.5, 100_000, seed=2)
    assert abs(hg.mean() - ag.mean()) < 0.03  # simetrik
    # etkiler aciksa da beklenen gol lambda kalir (pilot duzeltme); dagilim degisir
    hg, ag = montecarlo.simulate(2.2, 0.7, 200_000, seed=4)
    assert abs(hg.mean() / 2.2 - 1) < 0.015 and abs(ag.mean() / 0.7 - 1) < 0.02
    off = montecarlo.simulate(2.2, 0.7, 200_000, seed=4, effects=montecarlo.OFF)
    assert (hg == ag).mean() != (off[0] == off[1]).mean()


def test_knockout():
    r = montecarlo.knockout_single(1.3, 1.3, 50_000, seed=3, effects=montecarlo.OFF)
    assert abs(r["advance_home"] - 0.5) < 0.01 and 0.2 < r["extra_time"] < 0.35
    strong = montecarlo.knockout_single(2.5, 0.6, 50_000, seed=3)
    assert strong["advance_home"] > 0.85
    two = montecarlo.knockout_two_legs((1.3, 1.3), (1.3, 1.3), 50_000, seed=4, effects=montecarlo.OFF)
    assert abs(two["advance_a"] - 0.5) < 0.01


def test_season_finished_table_and_h2h():
    # 3 takim, hepsi oynandi. 1 ve 2 esit puan (6); 1, 2'yi iki kez yendi -> ikili averajla 1 onde.
    played = [(1, 2, 1, 0), (2, 1, 0, 2), (1, 3, 0, 3), (3, 1, 2, 0), (2, 3, 5, 0), (3, 2, 0, 4)]
    r = season.simulate([1, 2, 3], played, [], n=10, seed=0)
    # uclu esitlik (6'sar puan): mini tablo averaji 2: +6, 1: -2, 3: -4
    assert list(r.current_points) == [6, 6, 6]
    assert r.position_probs[1, 0] == 1 and r.position_probs[0, 1] == 1 and r.position_probs[2, 2] == 1


def test_season_two_way_tie_uses_h2h_before_goal_difference():
    # puan: 1 = 4, 2 = 4, 3 = 9. Genel averaj 2 lehine (+3'e -1) ama ikili rekabeti 1 kazandi.
    played = [(1, 2, 1, 0), (2, 1, 0, 0), (1, 3, 0, 1), (3, 1, 1, 0), (2, 3, 5, 0), (3, 2, 1, 0)]
    r = season.simulate([1, 2, 3], played, [], n=5, seed=0)
    assert list(r.current_points) == [4, 4, 9]
    assert r.position_probs[2, 0] == 1 and r.position_probs[0, 1] == 1 and r.position_probs[1, 2] == 1
    g = season.simulate([1, 2, 3], played, [], n=5, seed=0, tiebreakers=("goal_difference",))
    assert g.position_probs[1, 1] == 1  # yalnizca genel averajla 2 onde olurdu


def test_season_simulation_probabilities():
    teams = list(range(18))
    rem = [(h, a, 1.4 + 0.05 * (a - h), 1.1 - 0.05 * (a - h)) for h in teams for a in teams if h != a]
    r = season.simulate(teams, [], rem, n=2000, seed=1)
    assert np.allclose(r.position_probs.sum(axis=0), 1) and np.allclose(r.position_probs.sum(axis=1), 1)
    assert r.prob([1])[0] > r.prob([1])[17]  # en guclu takim (0) en zayiftan (17) daha cok sampiyon
    pinned = season.simulate(teams[:2], [], [(0, 1, 1.0, 1.0)], n=100, seed=1, pinned={0: (3, 0)})
    assert pinned.position_probs[0, 0] == 1


def test_dynamic_with_rho_matches_analytic(monkeypatch):
    """rho != 0 iken de dinamik mod (etkiler kapali) analitik Dixon-Coles matrisiyle ortusur."""
    from matchsim import service

    monkeypatch.setattr(service.montecarlo, "Effects", lambda **k: montecarlo.OFF)
    res = {
        "lambda_home": 1.96,
        "lambda_away": 1.31,
        "rho": -0.2,
        "seed": 3,
        "tiers": {"home": "C", "away": "C"},
    }
    mc = service.monte_carlo(None, res)["mc"]["markets"]
    an = analytic.markets(analytic.score_matrix(1.96, 1.31, -0.2))
    for k in ("1", "X", "2"):
        assert abs(mc["1x2"][k] - an["1x2"][k]) < 0.006
