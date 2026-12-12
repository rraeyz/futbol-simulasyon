import pytest

from matchsim.eval import metrics


def test_rps_known_values():
    assert metrics.rps([1, 0, 0], 0) == 0
    assert metrics.rps([1 / 3] * 3, 0) == pytest.approx(5 / 18)
    assert metrics.rps([0, 0, 1], 0) == 1
    # sirali skor: ev bekleyip deplasman cikmasi, beraberlikten daha kotu
    assert metrics.rps([0.8, 0.1, 0.1], 2) > metrics.rps([0.8, 0.1, 0.1], 1)


def test_log_loss_and_brier():
    assert metrics.log_loss([0.5, 0.3, 0.2], 1) == pytest.approx(1.2039728)
    assert metrics.brier(0.7, True) == pytest.approx(0.09)


def test_calibration_bins():
    bins = metrics.calibration([0.1, 0.15, 0.9, 0.95], [0, 0, 1, 1], bins=2)
    assert bins == [(0.125, 0.0, 2), (0.925, 1.0, 2)]


def test_calibration_sharpens_too_timid_predictions(monkeypatch, tmp_path):
    """Gercek sonuclar daha keskin bir dagilimdan geliyorsa (model cekingen) a > 1 secilir ve uygulanir."""
    import numpy as np

    from matchsim.eval import calibration
    from matchsim.sim import analytic

    monkeypatch.setattr(calibration.config, "DATA_DIR", tmp_path)
    rng = np.random.default_rng(1)
    rows = []
    for _ in range(1200):
        lh, la = rng.uniform(0.6, 2.4, 2)
        k = analytic.markets(calibration.power(analytic.score_matrix(lh, la, 0.0), 1.5))["1x2"]
        o = int(rng.choice(3, p=[k["1"], k["X"], k["2"]]))
        rows.append((lh, la, 0.0, o))
    res = calibration.fit(rows)
    assert res["active"] and res["a"] > 1.1
    assert calibration.fit(rows[:100]) == {"a": 1.0, "n": 100, "active": False, "reason": "300 maç gerekli"}
    m = analytic.score_matrix(1.5, 1.0, 0.0)
    assert calibration.apply(m) is m  # dosya yok: duzeltme yok
    (tmp_path / "kalibrasyon.json").write_text('{"a": 1.2, "active": true}')
    assert abs(calibration.apply(m).sum() - 1) < 1e-9 and calibration.apply(m).max() > m.max()
