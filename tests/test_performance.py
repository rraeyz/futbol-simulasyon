"""Hiz hedefleri (CLAUDE.md 0.3). Isinma turundan sonra en iyi sure olculur."""

import time

from matchsim.sim import analytic, montecarlo, season


def best_of(fn, repeat=3):
    fn()
    best = float("inf")
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t)
    return best


def test_single_match_under_10ms():
    def one():
        analytic.markets(analytic.score_matrix(1.6, 1.2, -0.05))
        analytic.ht_ft(1.6, 1.2)

    assert best_of(one) < 0.010


def test_50k_matches_under_1s():
    assert best_of(lambda: montecarlo.simulate(1.6, 1.2, 50_000, seed=1)) < 1.0


def test_10k_seasons_under_3s():
    teams = list(range(18))
    played = [(h, a, 1, 1) for h in teams for a in teams if h < a]  # yarim sezon oynandi
    rem = [(a, h, 1.4, 1.1) for h in teams for a in teams if h < a]  # kalan 153 mac
    assert best_of(lambda: season.simulate(teams, played, rem, n=10_000, seed=1), repeat=1) < 3.0


def test_50k_matches_sqlite_queries_and_indexes(tmp_path):
    from datetime import UTC, datetime, timedelta

    from matchsim import explore, service
    from matchsim.db import repo

    conn = repo.connect(tmp_path / "big50k.sqlite")
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    for t in range(1, 201):
        conn.execute(
            "INSERT INTO teams (id, name, country, national) VALUES (?, ?, 'Turkey', 0)", (t, f"T{t}")
        )
    base = datetime(2020, 1, 1, tzinfo=UTC)
    now = datetime.now(UTC)
    rows = []
    for i in range(50_000):
        h = (i % 200) + 1
        a = ((i + 1 + (i // 200)) % 200) + 1
        if a == h:
            a = (h % 200) + 1
        ko = (base + timedelta(hours=i)).isoformat(timespec="seconds")
        rows.append((203, 2025, ko, h, a, i % 4, (i + 1) % 3, "football_data_uk"))
    # Son 12 saatte baslamis 10 mac + gelecekte 10 mac
    for j in range(10):
        past_ko = (now - timedelta(hours=j + 1)).isoformat(timespec="seconds")
        fut_ko = (now + timedelta(days=j + 1)).isoformat(timespec="seconds")
        rows.append((203, 2026, past_ko, j + 1, j + 2, None, None, "x"))
        rows.append((203, 2026, fut_ko, j + 1, j + 2, None, None, "x"))
    conn.executemany(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
        " home_goals, away_goals, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()

    t0 = time.perf_counter()
    opts = explore.options(conn)
    fopts = explore.fixture_options(
        conn, (now - timedelta(days=30)).isoformat(), (now + timedelta(days=30)).isoformat()
    )
    fx_up = explore.fixtures(conn, explore.Filter(), "upcoming", limit=100)
    rec = service.recent(conn, hours=48)
    lg = explore.leagues(conn, explore.Filter())
    tm = explore.teams(conn, explore.Filter(teams=[1, 2, 3]))
    elapsed = time.perf_counter() - t0

    assert len(opts["teams"]) == 200 and len(fopts["teams"]) > 0
    assert len(fx_up) >= 10 and len(rec) == 10 and lg[0]["games"] == 50_000 and len(tm) == 3
    assert elapsed < 1.5, f"50k mac sorgulari cok yavas: {elapsed:.2f}s"

    plan = " ".join(
        str(r[3])
        for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM matches WHERE home_goals IS NULL AND kickoff_utc >= ?",
            (now.isoformat(),),
        ).fetchall()
    )
    assert "INDEX" in plan and "idx_matches_goals_kickoff" in plan, plan
