"""Pazar olasiliklarinin matematiksel tutarliligi: rastgele lambda/rho ile ozellik testi."""

import numpy as np

from matchsim.eval import calibration
from matchsim.sim import analytic


def test_market_probabilities_are_consistent():
    rng = np.random.default_rng(7)
    for _ in range(300):
        lh, la, rho = rng.uniform(0.2, 4.0), rng.uniform(0.2, 4.0), rng.uniform(-0.2, 0.1)
        for a in (1.0, rng.uniform(0.7, 1.3)):  # kalibrasyon usu dahil
            m = calibration.power(analytic.score_matrix(lh, la, rho), a)
            assert (m >= 0).all() and abs(m.sum() - 1) < 1e-9
            k = analytic.markets(m)
            p = k["1x2"]
            assert abs(p["1"] + p["X"] + p["2"] - 1) < 1e-9
            dc = k["double_chance"]
            assert abs(dc["1X"] - p["1"] - p["X"]) < 1e-9 and abs(dc["X2"] - p["X"] - p["2"]) < 1e-9
            assert abs(dc["12"] - p["1"] - p["2"]) < 1e-9
            assert abs(k["btts"]["var"] + k["btts"]["yok"] - 1) < 1e-9
            ups = [k["over_under"][line]["ust"] for line in ("0.5", "1.5", "2.5", "3.5", "4.5")]
            assert all(x >= y - 1e-12 for x, y in zip(ups, ups[1:], strict=False))  # cizgi artinca ust azalir
            for line in k["over_under"].values():
                assert abs(line["ust"] + line["alt"] - 1) < 1e-9
            assert k["btts"]["var"] <= k["over_under"]["1.5"]["ust"] + 1e-12  # iki takim atarsa en az 2 gol
            tops = [s[-1] for s in k["top_scores"]]
            assert tops == sorted(tops, reverse=True)


def test_shin_and_power_remove_margin_and_keep_order():
    rng = np.random.default_rng(3)
    for _ in range(200):
        true = rng.dirichlet([3, 2, 2])
        odds = list(1 / (true * rng.uniform(1.02, 1.10)))
        for f in (analytic.shin, analytic.power):
            q = np.array(f(odds))
            assert abs(q.sum() - 1) < 1e-6 and (q > 0).all()
            assert list(np.argsort(q)) == list(np.argsort(-np.array(odds)))  # dusuk oran = yuksek olasilik
