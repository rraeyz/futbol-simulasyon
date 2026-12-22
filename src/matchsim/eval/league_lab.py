"""Lig bazında zaman sıralı Dixon-Coles ve Elo deneyi. Canlı ayarlara yazmaz."""

from datetime import datetime
from itertools import product

import numpy as np
from scipy.stats import beta

from matchsim.eval import metrics, self_learn
from matchsim.model import dixon_coles as dc
from matchsim.model import elo
from matchsim.sim import analytic


def credible_interval(hits, n):
    """Bernoulli isabeti için Jeffreys önseliyle %95 sonsal aralık."""
    if not 0 <= hits <= n:
        raise ValueError("İsabet sayısı örneklemle uyumsuz.")
    return tuple(map(float, beta.ppf([0.025, 0.975], hits + 0.5, n - hits + 0.5)))


def _models(train, now, weight):
    def col(k):
        return [r[k] for r in train]

    ages = [(now - datetime.fromisoformat(x)).total_seconds() / 86400 for x in col("kickoff_utc")]
    goals = (col("home_goals"), col("away_goals"))
    th, ta = dc.targets(
        *goals,
        col("home_xg"),
        col("away_xg"),
        col("home_sot"),
        col("away_sot"),
        goal_w=weight,
        xg_src=col("xg_source"),
    )

    def fit(xi, l2):
        return dc.fit(
            col("home_team_id"), col("away_team_id"), th, ta, ages, col("neutral"), xi=xi, l2=l2, goals=goals
        )

    base = fit(dc.XI, dc.L2)
    recent = fit(dc.FAST_XI, dc.L2)
    return {
        "Temel": base,
        "Uzun dönem": fit(0.001, 8.0),
        "Kısa dönem": fit(0.004, 4.0),
        "İki dönem": dc.combine(base, recent, 0.30),
    }


def evaluate(conn, competition, window=360, *, tune_rho=False):
    """Haftalık yeniden tahmin et. Son üçte biri aday seçimi sırasında kullanma."""
    rows = self_learn._league_rows(conn, competition)
    if len(rows) < 200:
        return None
    goal_w = self_learn.active_goal_w()
    scale = self_learn.active_sup_scale()
    start = max(120, len(rows) - window)
    keys = list(
        product(
            ("Temel", "Uzun dönem", "Kısa dönem", "İki dönem"),
            (0.6, 0.8, 1.0),
            (1.0, 0.5, 0.0) if tune_rho else (1.0,),
        )
    )
    base = ("Temel", 0.8, 1.0)
    losses = {key: {} for key in keys}
    hits = {key: {} for key in keys}
    no_rho = {}
    last = None
    for i in range(start, len(rows)):
        row = rows[i]
        now = datetime.fromisoformat(row["kickoff_utc"])
        week = now.isocalendar()[:2]
        if week != last:
            train = [
                r
                for r in rows[max(0, i - 900) : i]
                if (now - datetime.fromisoformat(r["kickoff_utc"])).total_seconds() >= 86400
            ]
            models = _models(train, now, goal_w)
            ratings, diffs = elo.run(
                [
                    (
                        r["home_team_id"],
                        r["away_team_id"],
                        r["home_goals"],
                        r["away_goals"],
                        bool(r["neutral"]),
                    )
                    for r in train
                ]
            )
            slope = elo.fit_per_100(diffs, [r["home_goals"] - r["away_goals"] for r in train])
            last = week
        h, a = row["home_team_id"], row["away_team_id"]
        if h not in ratings or a not in ratings:
            continue
        diff = ratings[h] - ratings[a] + (0 if row["neutral"] else elo.HOME_ADV)
        sup = elo.to_goal_supremacy(diff, slope)
        y = int(np.sign(row["away_goals"] - row["home_goals"])) + 1
        match = (row["kickoff_utc"][:10], row["id"])

        def probabilities(lh, la, rho):
            m = analytic.score_matrix(lh, la, rho)
            return [np.tril(m, -1).sum(), np.trace(m), np.triu(m, 1).sum()]

        for key in keys:
            name, w, strength = key
            model = models[name]
            rates = model.lambdas(h, a, bool(row["neutral"]))
            lh, la = dc.blend_with_elo(*rates, sup, w_dc=w, sup_scale=scale)
            p = probabilities(lh, la, model.rho * strength)
            losses[key][match] = metrics.rps(p, y)
            hits[key][match] = int(np.argmax(p) == y)
            if key == base:
                no_rho[match] = metrics.rps(probabilities(lh, la, 0), y)
    matches = sorted(losses[base])
    if len(matches) < 60:
        return None
    boundary = matches[len(matches) * 2 // 3][0]
    validation = [x for x in matches if x[0] < boundary]
    test = [x for x in matches if x[0] >= boundary]
    if not validation:
        return None

    def mean(data, ids):
        return float(np.mean([data[x] for x in ids]))

    chosen = min([base, *keys], key=lambda k: mean(losses[k], validation))

    def subset(data):
        return {k: data[k] for k in test}

    check = self_learn.paired_check(subset(losses[base]), subset(losses[chosen]))
    n_hits = sum(hits[chosen][k] for k in test)
    return dict(
        competition=competition,
        n=len(test),
        validation=len(validation),
        first=boundary,
        last=test[-1][0],
        choice=chosen[0],
        elo=round(1 - chosen[1], 2),
        rho_share=chosen[2],
        baseline=mean(losses[base], test),
        candidate=mean(losses[chosen], test),
        check=check,
        hit_rate=n_hits / len(test),
        interval=credible_interval(n_hits, len(test)),
        components={
            "Aday": mean(losses[chosen], test),
            "Aday · Elo kapalı": mean(losses[(chosen[0], 1.0, chosen[2])], test),
            "Temel · Aday Elo payı": mean(losses[("Temel", chosen[1], chosen[2])], test),
            "Temel": mean(losses[base], test),
            "Aday · Tam düşük skor düzeltmesi": mean(losses[(chosen[0], chosen[1], 1.0)], test),
            "Temel · Düşük skor düzeltmesi kapalı": mean(no_rho, test),
        },
        grid=[
            dict(
                model=name,
                elo=round(1 - w, 2),
                rho_share=factor,
                rps=mean(losses[(name, w, factor)], validation),
            )
            for name, w, factor in keys
        ],
    )
