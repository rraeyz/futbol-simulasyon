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
