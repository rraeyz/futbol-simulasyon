import numpy as np
import yaml

from matchsim import config
from matchsim.sim import tournament


def _rules():
    return yaml.safe_load((config.ROOT / "config" / "seasons" / "uefa_2026.yaml").read_text(encoding="utf-8"))


def test_tournament_counts_and_strength():
    T = 36
    strength = np.linspace(-0.6, 0.6, T)  # takim 35 en guclu
    total = 2.6
    sup = strength[:, None] - strength[None, :]
    lam = {
        k: (np.exp(sup / 2 + hfa) * total / 2, np.exp(-sup / 2) * total / 2)
        for k, hfa in (("home", 0.1), ("neutral", 0.0))
    }
    rng = np.random.default_rng(0)
    remaining = [(int(i), int(j)) for i in range(T) for j in rng.choice(T, 4, replace=False) if i != j]
    res = tournament.simulate(list(range(T)), [], remaining, lam, 4000, 1, _rules())
    expect = {"top8": 8, "top24": 24, "r16": 16, "qf": 8, "sf": 4, "final": 2, "winner": 1}
    for k, v in expect.items():
        assert abs(res.probs[k].sum() - v) < 1e-9, k
    assert res.probs["winner"][-1] > 5 * res.probs["winner"][0]
    assert np.all(res.probs["r16"] >= res.probs["qf"]) and np.all(res.probs["top8"] <= res.probs["top24"])


def test_played_results_fixed():
    """Takim 0 sekiz macini da kazanmis: puani sabit 24, her simulasyonda ilk 8."""
    T = 36
    lam = {k: (np.full((T, T), 1.3), np.full((T, T), 1.1)) for k in ("home", "neutral")}
    played = [(0, j, 3, 0) for j in range(1, 9)]
    remaining = [(i, (i + d) % T) for i in range(1, T) for d in (1, 2, 3) if (i + d) % T != 0]
    res = tournament.simulate(list(range(T)), played, remaining, lam, 2000, 3, _rules())
    assert res.current_points[0] == 24 and res.expected_points[0] == 24 and res.probs["top8"][0] == 1.0
