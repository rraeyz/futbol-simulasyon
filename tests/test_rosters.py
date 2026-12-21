from matchsim.db import rosters
from matchsim.ingest import backup, fixtures
from tests.conftest import make_fixture


def test_transfer_and_reports(conn):
    first = fixtures.upsert_fixture(conn, make_fixture(status="FT", goals=(1, 0)))
    second = fixtures.upsert_fixture(
        conn, make_fixture(fid=2, date="2027-01-03T17:00:00+00:00", status="FT", goals=(2, 0))
    )
    home, away = conn.execute("SELECT home_team_id,away_team_id FROM matches WHERE id=?", (first,)).fetchone()
    players = [dict(name=f"İsim {i}", external_id=i, starter=True) for i in range(1, 12)]
    out = backup.new_report()
    assert backup.store_team(conn, first, home, "espn", players, None, out)
    pid = rosters.resolve(conn, "espn", players[0])
    players[0]["name"] = "Yeni yazım"
    assert not backup.store_team(conn, first, away, "espn", players, None, out)
    assert backup.store_team(conn, second, away, "espn", players, None, out)
    assert len(rosters.spells(conn, pid)) == 2
    assert len(rosters.season(conn, home, 2026)) == 11
    assert not rosters.season(conn, home, 2025)
    assert conn.execute("SELECT count(*) FROM players").fetchone()[0] == 11
    ids = [rosters.resolve(conn, "espn", p) for p in players]
    rosters.observe(conn, first, home, "sportmonks", [*ids[1:], 999])
    assert [r["Uyum (%)"] for r in rosters.agreement(conn)] == [90.9, 90.9]


def test_cross_team_and_duplicate_starters(conn):
    mid = fixtures.upsert_fixture(conn, make_fixture())
    lineup = [{"player": {"id": i, "name": f"P {i}"}} for i in range(1, 12)]
    side = {"team": {"id": 10}, "startXI": lineup, "substitutes": [lineup[0]]}
    assert fixtures.store_lineups(conn, mid, [side]) == 11
    assert not fixtures.store_lineups(conn, mid, [dict(side, team={"id": 20})])
    assert not fixtures.store_lineups(conn, mid, [dict(side, startXI=lineup + [lineup[0]])])
    assert conn.execute("SELECT sum(is_starter) FROM lineups").fetchone()[0] == 11


def test_prematch_audit(conn, monkeypatch):
    from matchsim.db import prematch

    mid = fixtures.upsert_fixture(conn, make_fixture())
    lineup = [{"player": {"id": i, "name": f"P {i}"}} for i in range(1, 12)]
    side = {"team": {"id": 10}, "startXI": lineup}
    monkeypatch.setattr(fixtures, "now_utc", lambda: "2026-12-11T16:30:00+00:00")
    fixtures.store_lineups(conn, mid, [side])
    assert prematch.audit(conn)[0]["Kilitli tahmin"] == "Kayıt yok"
    conn.execute(
        "INSERT INTO predictions(match_id,model_version,created_at_utc,seed,lineup_json,locked)"
        " VALUES(?,'test','2026-12-11T16:32:00+00:00',1,?,1)",
        (mid, '{"sources":{"home":"Resmi 11"}}'),
    )
    monkeypatch.setattr(fixtures, "now_utc", lambda: "2026-12-11T19:30:00+00:00")
    fixtures.store_lineups(conn, mid, [side])
    row = prematch.audit(conn)[0]
    assert row["Kilitli tahmin"] == "Resmî 11"
    assert row["Maç sonrası ortak oyuncu"] == "11/11"
