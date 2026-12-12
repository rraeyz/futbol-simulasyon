from matchsim.ingest import fixtures as store
from tests.conftest import make_fixture

LINEUPS = [
    {
        "team": {"id": 10},
        "formation": "4-2-3-1",
        "startXI": [
            {"player": {"id": 1, "name": "Kaleci", "pos": "G"}},
            {"player": {"id": 2, "name": "Forvet", "pos": "F"}},
        ],
        "substitutes": [
            {"player": {"id": 3, "name": "Yedek", "pos": "M"}},
            {"player": {"id": None, "name": "Kimliksiz", "pos": "M"}},
        ],
    }
]

STATS = [
    {
        "team": {"id": 10},
        "players": [
            {
                "player": {"id": 2, "name": "Forvet"},
                "statistics": [
                    {
                        "games": {"minutes": 90, "position": "F"},
                        "goals": {"total": 1, "assists": None, "saves": None},
                        "shots": {"total": 4, "on": 2},
                        "cards": {"yellow": 1, "red": 0},
                    }
                ],
            }
        ],
    }
]

ODDS = [
    {
        "update": "2026-12-11T12:46:17+00:00",
        "bookmakers": [
            {
                "name": "Pinnacle",
                "bets": [
                    {
                        "name": "Match Winner",
                        "values": [
                            {"value": "Home", "odd": "2.38"},
                            {"value": "Draw", "odd": "3.30"},
                            {"value": "Away", "odd": "2.75"},
                        ],
                    },
                    {"name": "Exact Score", "values": [{"value": "1:0", "odd": "7.5"}]},
                ],
            }
        ],
    }
]


def test_upsert_fixture_idempotent(conn):
    a = store.upsert_fixture(conn, make_fixture())
    b = store.upsert_fixture(conn, make_fixture(status="FT", goals=(2, 1)))
    assert a == b
    m = conn.execute("SELECT * FROM matches").fetchone()
    assert (m["status"], m["home_goals"], m["away_goals"], m["kickoff_utc"]) == (
        "FT",
        2,
        1,
        "2026-12-11T17:00:00+00:00",
    )
    assert conn.execute("SELECT count(*) FROM teams").fetchone()[0] == 2


def test_live_score_is_not_a_result(conn):
    # canli macta (ilk yari / devre arasi) API-Football 'goals' anlik skordur: sonuc sayilmaz
    store.upsert_fixture(conn, make_fixture(status="HT", goals=(0, 1)))
    m = conn.execute("SELECT status, home_goals, away_goals FROM matches").fetchone()
    assert tuple(m) == ("HT", None, None)
    store.upsert_fixture(conn, make_fixture(status="FT", goals=(1, 1)))
    assert tuple(conn.execute("SELECT home_goals, away_goals FROM matches").fetchone()) == (1, 1)


def test_migrate_clears_live_scores_stored_by_old_version(conn):
    from matchsim.db import repo

    store.upsert_fixture(conn, make_fixture(status="FT", goals=(2, 0)))
    store.upsert_fixture(conn, make_fixture(fid=2, home=(30, "A"), away=(40, "B"), status="FT", goals=(0, 1)))
    conn.execute("UPDATE matches SET status = '2H' WHERE api_id = 2")  # eski surumun kaydi gibi
    repo.migrate(conn)
    rows = conn.execute("SELECT api_id, home_goals FROM matches ORDER BY api_id").fetchall()
    assert [tuple(r) for r in rows] == [(1, 2), (2, None)]


def test_kickoff_stored_in_utc(conn):
    store.upsert_fixture(conn, make_fixture(date="2026-12-11T20:00:00+03:00"))
    assert conn.execute("SELECT kickoff_utc FROM matches").fetchone()[0] == "2026-12-11T17:00:00+00:00"


def test_lineups_and_stats(conn):
    mid = store.upsert_fixture(conn, make_fixture())
    assert store.store_lineups(conn, mid, LINEUPS) == 3
    rows = conn.execute(
        "SELECT p.name, l.is_starter, l.position FROM lineups l JOIN players p"
        " ON p.id = l.player_id ORDER BY p.api_id"
    ).fetchall()
    assert [tuple(r) for r in rows] == [("Kaleci", 1, "GK"), ("Forvet", 1, "FW"), ("Yedek", 0, "MF")]
    assert store.store_player_stats(conn, mid, STATS) == 1
    s = conn.execute(
        "SELECT minutes, goals, shots, shots_on_target, cards, xg FROM player_match_stats"
    ).fetchone()
    assert tuple(s) == (90, 1, 4, 2, 1, None)


def test_odds_snapshot_and_missing(conn):
    mid = store.upsert_fixture(conn, make_fixture(date="2099-01-01T17:00:00+00:00"))
    assert store.store_odds(conn, mid, "2099-01-01T17:00:00+00:00", ODDS) == 3
    r = conn.execute(
        "SELECT market, outcome, price, source_updated_utc, missing FROM odds LIMIT 1"
    ).fetchone()
    assert tuple(r) == ("1x2", "Home", 2.38, "2026-12-11T12:46:17+00:00", 0)
    assert store.store_odds(conn, mid, "2099-01-01T17:00:00+00:00", []) == 0
    assert conn.execute("SELECT count(*) FROM odds WHERE missing = 1").fetchone()[0] == 1
