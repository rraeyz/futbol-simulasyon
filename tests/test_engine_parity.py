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
