"""Kilitli tahminler için ileri zamanlı, gün bazlı kalibrasyon deneyi."""

from itertools import groupby

import numpy as np
from scipy.optimize import minimize
from scipy.special import softmax


def _loss(p, y):
    target = np.eye(3)[y]
    return ((p[:, [0, 2]] - target[:, [0, 2]]) ** 2).mean(axis=1)


def summarize(p, y):
    idx = np.arange(len(y))
    return {
        "Maç": len(y),
        "İsabet": float((p.argmax(axis=1) == y).mean()),
        "RPS": float(_loss(p, y).mean()),
        "Log loss": float(-np.log(p[idx, y].clip(1e-12)).mean()),
        "Brier (1-X-2)": float(((p - np.eye(3)[y]) ** 2).sum(axis=1).mean()),
    }


def _transform(logp, params):
    scale, draw = params
    return softmax(logp * scale + np.array([0, draw, 0]), axis=1)


def evaluate(rows, min_train=100):
    ordered = sorted(
        (
            r
            for r in rows
            if r.get("status") == "FT"
            and r.get("rps") is not None
            and r.get("created_at_utc", "") < r["kickoff_utc"]
        ),
        key=lambda r: r["kickoff_utc"],
    )
    if not ordered:
        return None
    p = np.array([[r[k] for k in ("p_home", "p_draw", "p_away")] for r in ordered], float)
    y = np.array(
        [
            0 if r["home_goals"] > r["away_goals"] else 2 if r["home_goals"] < r["away_goals"] else 1
            for r in ordered
        ]
    )
    logp = np.log(p.clip(1e-10))
    dates = np.array([r["kickoff_utc"][:10] for r in ordered], dtype="datetime64[D]")
    candidate = []
    start = 0
    for day, group in groupby(dates):
        end = start + len(list(group))
        # Bir önceki UTC gününü de dışarıda tut. Gece yarısına yakın maçlar bitmemiş olabilir.
        n = int(dates.searchsorted(day - np.timedelta64(1, "D")))
        if n >= min_train:

            def objective(params, n=n):
                pred = _transform(logp[:n], params)
                return -np.log(pred[np.arange(n), y[:n]]).sum() + 10 * ((params - [1.0, 0.0]) ** 2).sum()

            fit = minimize(objective, [1.0, 0.0], bounds=[(0.5, 1.5), (-0.4, 0.4)], method="L-BFGS-B")
            params = fit.x if fit.success else np.array([1.0, 0.0])
            candidate.extend(_transform(logp[start:end], params))
        start = end
    if not candidate:
        return None
    n = len(candidate)
    actual, baseline, trial = y[-n:], p[-n:], np.array(candidate)
    gaps = _loss(trial, actual) - _loss(baseline, actual)
    days, indices = np.unique(dates[-n:], return_inverse=True)
    interval = None
    if len(days) >= 10:
        sample = np.random.default_rng(42).integers(0, len(days), size=(1000, len(days)))
        changes = np.bincount(indices, weights=gaps)[sample].sum(axis=1) / np.bincount(indices)[sample].sum(
            axis=1
        )
        interval = tuple(np.quantile(changes, [0.025, 0.975]))
    return {
        "base": summarize(baseline, actual),
        "trial": summarize(trial, actual),
        "first": str(days[0]),
        "last": str(days[-1]),
        "days": len(days),
        "interval": interval,
    }
