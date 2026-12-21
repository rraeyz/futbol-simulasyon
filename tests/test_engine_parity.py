import numpy as np
from scipy.stats import poisson

from matchsim.model.dixon_coles import tau
from matchsim.sim import analytic, montecarlo


def test_score_matrix_matches_reference():
    goals = analytic.GOALS
    x, y = np.meshgrid(goals, goals, indexing="ij")
    for h, a, rho in [(0.0, 0.0, 0.0), (0.0, 2.0, -0.12), (0.7, 1.8, -0.1), (5.0, 4.0, 0.2)]:
        m = np.outer(poisson.pmf(goals, h), poisson.pmf(goals, a))
        m *= tau(x, y, np.full_like(m, h), np.full_like(m, a), rho)
        np.testing.assert_allclose(analytic.score_matrix(h, a, rho), m / m.sum(), rtol=1e-13)


def test_simulation_conserves_samples():
    for count in (3, 109):
        chunks = list(montecarlo.chunks(1.2, 1.5, count, 97))
        assert sum(len(h) for _, _, (h, _) in chunks) == count
    h, a = np.array([0, 13, 10, 1]), np.array([1, 20, 10, 1])
    m = montecarlo.to_matrix(h, a)
    assert m[10, 10] == 0.5 and m[0, 1] == 0.25 and m.sum() == 1


def test_convergence_and_bayesian_bounds():
    from matchsim.eval.league_lab import credible_interval

    assert not montecarlo.convergence([[1, 0, 0]])["stable"]
    assert montecarlo.convergence([[0.4, 0.3, 0.3]] * 10)["stable"]
    assert not montecarlo.convergence([[1, 0, 0], [0, 1, 0]] * 5)["stable"]
    lo, hi = credible_interval(5, 10)
    assert 0 < lo < 0.5 < hi < 1
    assert credible_interval(50, 100)[0] > lo


def test_league_experiment_excludes_late_results(conn):
    from datetime import UTC, datetime, timedelta

    from matchsim.eval import league_lab

    conn.executemany("INSERT INTO teams(id,name) VALUES (?,?)", [(i, str(i)) for i in range(1, 9)])
    rng = np.random.default_rng(42)
    for i in range(240):
        h, a = map(int, rng.choice(np.arange(1, 9), 2, replace=False))
        ko = (datetime(2021, 1, 1, tzinfo=UTC) + timedelta(days=i // 4)).isoformat()
        conn.execute(
            "INSERT INTO matches(competition,kickoff_utc,home_team_id,away_team_id,status,"
            "home_goals,away_goals) VALUES (39,?,?,?,'FT',?,?)",
            (ko, h, a, int(rng.poisson(1.6)), int(rng.poisson(1.2))),
        )
    report = league_lab.evaluate(conn, 39)
    assert len(report["grid"]) == 12
    conn.execute("UPDATE matches SET away_goals=6 WHERE kickoff_utc>=?", (report["first"],))
    changed = league_lab.evaluate(conn, 39)
    assert changed["grid"] == report["grid"]
    assert not changed["check"]["accepted"]
