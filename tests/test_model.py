import numpy as np
import pytest

from matchsim.model import dixon_coles, elo
from matchsim.sim import analytic


def synthetic_league(n_teams=12, seasons=3, seed=1):
    rng = np.random.default_rng(seed)
    att = rng.normal(0, 0.3, n_teams)
    att -= att.mean()
    dfn = rng.normal(0, 0.3, n_teams)
    dfn -= dfn.mean()
    mu, home = 0.15, 0.25
    rows = []
    for s in range(seasons):
        for h in range(n_teams):
            for a in range(n_teams):
                if h != a:
                    lh, la = np.exp(mu + home + att[h] - dfn[a]), np.exp(mu + att[a] - dfn[h])
                    rows.append((h, a, rng.poisson(lh), rng.poisson(la), (seasons - s) * 120))
    return att, dfn, mu, home, np.array(rows)


def test_dixon_coles_recovers_parameters():
    att, dfn, mu, home, r = synthetic_league()
    m = dixon_coles.fit(r[:, 0], r[:, 1], r[:, 2], r[:, 3], r[:, 4], xi=0.0, l2=0.01)
    assert abs(m.home - home) < 0.08
    assert abs(m.mu - mu) < 0.08
    assert np.corrcoef(m.att, att)[0, 1] > 0.8 and np.corrcoef(m.defence, dfn)[0, 1] > 0.8
    lh, la = m.lambdas(0, 1)
    assert lh > 0 and la > 0 and m.lambdas(0, 1, neutral=True)[0] < lh


def test_score_matrix_and_markets_consistent():
    m = analytic.score_matrix(1.6, 1.1, rho=-0.08)
    assert m.shape == (11, 11) and abs(m.sum() - 1) < 1e-12
    k = analytic.markets(m)
    assert abs(sum(k["1x2"].values()) - 1) < 1e-9
    assert k["1x2"]["1"] > k["1x2"]["2"]
    for v in k["over_under"].values():
        assert abs(v["alt"] + v["ust"] - 1) < 1e-9
    assert abs(k["exp_goals"][0] - 1.6) < 0.05  # rho sadece dusuk skorlari kaydirir
    ht = analytic.ht_ft(1.6, 1.1)
    assert abs(sum(ht.values()) - 1) < 1e-6
    mp = analytic.markets(analytic.score_matrix(1.6, 1.1))
    assert abs(ht["1/1"] + ht["X/1"] + ht["2/1"] - mp["1x2"]["1"]) < 1e-3


def test_rho_zero_is_independent_poisson():
    from scipy.stats import poisson

    m = analytic.score_matrix(1.3, 0.9, 0.0)
    assert m[2, 1] == pytest.approx(poisson.pmf(2, 1.3) * poisson.pmf(1, 0.9), rel=1e-6)


def test_shin_and_power_remove_margin():
    odds = [1.25, 6.0, 12.0]
    for f in (analytic.shin, analytic.power):
        p = f(odds)
        assert abs(sum(p) - 1) < 1e-9
        naive = np.array([1 / o for o in odds]) / sum(1 / o for o in odds)
        assert p[0] > naive[0] and p[2] < naive[2]  # favori-surpriz yanliligi duzeltilir
    assert analytic.fair_odds(0.25) == 4.0


def test_elo_updates_and_supremacy():
    r, diffs = elo.run([(1, 2, 3, 0, False), (2, 1, 1, 1, False)])
    assert r[1] > 1500 > r[2] and diffs[0] == elo.HOME_ADV
    assert elo.fit_per_100([100, -100, 200], [1, -1, 2]) == pytest.approx(1.0)


def test_league_offsets_from_euro_cups(conn):
    """A ulkesi takimlari Avrupa'da B'yi hep yenerse A'nin lig ofseti B'den buyuk olmali."""
    from matchsim.model import lambdas

    a = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'A')", (f"a{i}",)).lastrowid
        for i in range(6)
    ]
    b = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'B')", (f"b{i}",)).lastrowid
        for i in range(6)
    ]
    rows = [(a[i % 6], b[(i * 5) % 6], 2, 0, 0, "2024-01-01", 2) for i in range(40)]
    off = lambdas._league_offsets(conn, rows, [0.0] * 40, 0.3)
    assert off["A"] > 100 > -100 > off["B"]


def test_dixon_coles_gradient_matches_numeric():
    from scipy.optimize import approx_fprime

    _, _, _, _, r = synthetic_league()
    r = r[:300]
    rng = np.random.default_rng(1)
    hi, ai = r[:, 0].astype(int), r[:, 1].astype(int)
    n = int(max(hi.max(), ai.max())) + 1
    f = dixon_coles.objective(
        hi,
        ai,
        r[:, 2].astype(float),
        r[:, 3].astype(float),
        np.exp(-0.005 * r[:, 4]),
        np.zeros(len(r)),
        n,
        5.0,
    )
    p = np.concatenate([rng.normal(0, 0.2, 2 * n), [0.3, 0.25, -0.1]])
    num = approx_fprime(p, lambda q: f(q)[0], 1e-6)
    assert np.allclose(f(p)[1], num, rtol=1e-4, atol=1e-3)


def test_targets_blend_xg_then_shots_then_goals():
    hg, ag = dixon_coles.targets(
        [2, 1, 0], [0, 1, 3], [1.0, None, None], [0.5, None, None], [4, 3, None], [2, 5, None], goal_w=0.5
    )
    # ev: gol/sut orani (2+1)/(4+3); 1. mac xG, 2. mac sut*oran, 3. mac yalniz gol
    assert np.allclose(hg, [1.5, 0.5 * 1 + 0.5 * 3 * 3 / 7, 0.0])
    assert np.allclose(ag, [0.25, 0.5 * 1 + 0.5 * 5 * 1 / 7, 3.0])


def test_external_rating_used_only_across_countries(conn):
    from matchsim.model import lambdas

    t = {
        n: conn.execute("INSERT INTO teams (name, country) VALUES (?, ?)", (n, c)).lastrowid
        for n, c in (("A", "Turkey"), ("B", "Serbia"), ("C", "Turkey"))
    }
    for name, rating in (("A", 1500), ("B", 1900), ("C", 1900)):
        conn.execute(
            "INSERT INTO elo (team_id, date, elo, source) VALUES (?, '2026-12-11', ?, 'beyondelo')",
            (t[name], rating),
        )
    cross = lambdas.predict(conn, t["A"], t["B"], "2026-12-12T18:00:00+00:00")
    assert "beyondELO" in cross.method  # bos veritabaninda gol seviyesi yok; yalnizca yol denetlenir
    same = lambdas.predict(conn, t["A"], t["C"], "2026-12-12T18:00:00+00:00")  # ayni ulke: kendi Elo'muz
    assert "beyondELO" not in same.method
    old = lambdas.predict(
        conn, t["A"], t["B"], "2027-03-01T18:00:00+00:00"
    )  # 60 gunden eski puan kullanilmaz
    assert "beyondELO" not in old.method


def test_results_stamp_recounts_only_after_a_write(tmp_path):
    from matchsim.db import repo
    from matchsim.model import lambdas

    path = tmp_path / "m.sqlite"
    a, b = repo.connect(path), repo.connect(path)
    a.execute("INSERT INTO leagues (id, name) VALUES (1, 'L')")
    a.executemany("INSERT INTO teams (id, name, league_id) VALUES (?, ?, 1)", [(1, "A"), (2, "B")])
    a.commit()
    add = "INSERT INTO matches (competition, kickoff_utc, home_team_id, away_team_id, home_goals, away_goals)"
    a.execute(add + " VALUES (1, '2026-01-01T18:00:00+00:00', 1, 2, 1, 0)")
    a.commit()
    assert lambdas._results_stamp(a)[0] == 1
    a.execute(add + " VALUES (1, '2026-01-08T18:00:00+00:00', 2, 1, 2, 2)")  # ayni baglantidan yazma
    assert lambdas._results_stamp(a)[0] == 2
    a.commit()
    b.execute(add + " VALUES (1, '2026-01-15T18:00:00+00:00', 1, 2, 0, 0)")  # baska baglantidan
    b.commit()
    assert lambdas._results_stamp(a) == (3, "2026-01-15T18:00:00+00:00")


def test_corrected_score_changes_cached_model(conn, monkeypatch):
    from matchsim.model import lambdas

    conn.execute("INSERT INTO teams(id,name) VALUES(1,'A'),(2,'B')")
    conn.execute(
        "INSERT INTO matches(kickoff_utc,home_team_id,away_team_id,home_goals,away_goals)"
        " VALUES ('2026-01-10',1,2,2,0)"
    )
    monkeypatch.setattr(
        lambdas, "_elo_state", lambda c, day: c.execute("SELECT home_goals FROM matches").fetchone()[0]
    )
    assert lambdas._cached(conn, "elo", "2026-01-11") == 2
    conn.execute("UPDATE matches SET home_goals=3")
    assert lambdas._cached(conn, "elo", "2026-01-11") == 3
