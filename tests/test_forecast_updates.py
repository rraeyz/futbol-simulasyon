import json
from datetime import UTC, datetime, timedelta

import pytest

from matchsim import service
from matchsim.features.typical_xi import lineup_for
from matchsim.ingest import backup, fixtures, scheduler, sportmonks
from matchsim.ingest.providers.base import ProviderError
from matchsim.model.lambdas import Prediction
from tests.conftest import make_fixture
from tests.test_scheduler import FakeApi
from tests.test_sportmonks import _sample_sm_fixture


def future(hours):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat(timespec="seconds")


def fixed(*args, **kwargs):
    return Prediction(1.5, 1.0, -0.05, "test", {"home": ("M", ""), "away": ("C", "")})


def test_prediction_window_history_and_manual_parity(conn, monkeypatch):
    monkeypatch.setattr(service, "predict", fixed)
    ids = [
        fixtures.upsert_fixture(conn, make_fixture(i, date=future(h)))
        for i, h in enumerate([1, 24.5, 26, 47, 49], 1)
    ]
    assert [r["id"] for r in service.upcoming(conn, hours=25)] == ids[:2]
    for _ in range(2):
        assert service.refresh_predictions(conn)["updated"] == 4
    assert conn.execute("SELECT count(*) FROM forecast_history").fetchone()[0] == 4
    m = service.upcoming(conn)[0]
    res = service.run_fixture(conn, m)
    auto = conn.execute(
        "SELECT p_home,p_draw,p_away FROM predictions WHERE match_id=?", (m["id"],)
    ).fetchone()
    assert tuple(auto) == pytest.approx(tuple(res["markets"]["1x2"].values()))
    assert service.match_kind(848, "Final") == "cup"
    assert service.match_kind(848, "League Stage - 4") == "league"


def test_scenario_is_ephemeral(conn, monkeypatch):
    monkeypatch.setattr(service, "predict", fixed)
    fixtures.upsert_fixture(conn, make_fixture(1, date=future(2)))
    base = service.run_fixture(conn, service.upcoming(conn)[0])
    base["preview"] = {"text": "önceki"}
    base["mc"] = {"n": 1}
    changed = service.scenario(base, 0.20, 0, 0, 0)
    assert changed["mc"] is None and "preview" not in changed
    service.monte_carlo(conn, changed)
    json.dumps(changed)
    original = service.load(conn, base["id"])
    assert original["lambda_home"] == base["lambda_home"] and original["mc"] is None


def test_pre_match_provider_and_final_stats(conn):
    fx = _sample_sm_fixture()
    fx["starting_at"] = future(1).replace("T", " ")[:19]
    fx["state"] = {"developer_name": "NS"}
    out = backup.new_report() | dict(yeni_mac=0, guncellenen_skor=0, xg=0)

    def ingest():
        sportmonks._store_fixture(conn, sportmonks.parse_fixture(fx), out, {}, set())

    ingest()
    assert conn.execute("SELECT count(*) FROM lineups").fetchone()[0] == 0
    fx["metadata"] = [{"type_id": 572, "values": {"confirmed": True}}]
    ingest()
    assert conn.execute("SELECT count(*) FROM prematch_xi").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM player_match_stats").fetchone()[0] == 0
    fx["state"] = {"developer_name": "FT"}
    ingest()
    assert conn.execute("SELECT count(*) FROM player_match_stats WHERE xg IS NOT NULL").fetchone()[0] == 22
    mid, team, ko = conn.execute("SELECT id,home_team_id,kickoff_utc FROM matches").fetchone()
    conn.execute("UPDATE lineups SET fetched_at_utc=?", (future(3),))
    assert lineup_for(conn, team, ko, mid, as_of=True)["source"] == "Resmi 11"
    conn.execute("DELETE FROM prematch_xi")
    assert lineup_for(conn, team, ko, mid, as_of=True)["source"] is None


def test_prematch_independent_requests(conn, monkeypatch):
    monkeypatch.setattr(service, "predict", fixed)
    fixtures.upsert_fixture(conn, make_fixture(99, date=future(1)))
    api = FakeApi({})

    def no_odds(fid):
        raise ProviderError("offline")

    api.odds = no_odds
    scheduler.prematch_job(conn, api, 99)
    assert ("lineups", 99) in api.calls and ("injuries", 99) in api.calls
    assert conn.execute("SELECT count(*) FROM predictions").fetchone()[0] == 1


def test_forward_experiment_skips_unfinished_and_future_data():
    from matchsim.eval.experiment import evaluate

    records = [
        dict(
            status="FT",
            rps=0.2,
            created_at_utc="2026-01-01",
            kickoff_utc=f"2026-01-{i:02}T23:30",
            p_home=0.5,
            p_draw=0.3,
            p_away=0.2,
            home_goals=i % 3,
            away_goals=1,
        )
        for i in range(1, 18)
    ]
    assert evaluate(records) is None
    result = evaluate(records, min_train=4)
    assert result["first"] == "2026-01-06" and result["base"]["Maç"] == 12
    assert result["interval"] is not None
    assert (
        evaluate(
            records[::-1] + [records[-1] | {"status": "PEN"}, records[-1] | {"created_at_utc": "2027"}],
            min_train=4,
        )
        == result
    )


def test_backup_wal_and_weekly(tmp_path):
    import sqlite3

    from matchsim.db import snapshots

    path = tmp_path / "db.sqlite"
    c = sqlite3.connect(path)
    c.execute("pragma journal_mode=wal")
    c.execute("create table scores(goal integer)")
    c.execute("insert into scores values(3)")
    c.commit()
    dest = snapshots.save(path, automatic=True)
    assert snapshots.save(path, automatic=True) == dest
    assert snapshots.save(path) != dest
    result = sqlite3.connect(dest)
    assert result.execute("select goal from scores").fetchone()[0] == 3
    result.close()
    c.close()


def test_active_squad_club_national_and_transfer(conn):
    from matchsim.features.lineup_editor import squad

    conn.executemany(
        "INSERT INTO teams(id,name,national) VALUES(?,?,?)", [(1, "A", 0), (2, "B", 0), (3, "C", 1)]
    )
    conn.executemany(
        "INSERT INTO players(id,team_id,name,position) VALUES(?,1,?,'FW')",
        [(1, "A. Deniz"), (2, "Arda Deniz"), (3, "Eski"), (4, "Başka")],
    )
    for i, (team, pid, num) in enumerate([(1, 1, 9), (1, 2, 9), (1, 4, 11), (3, 2, 10), (2, 4, 7)], 1):
        ko = future(i - 10)
        conn.execute(
            "INSERT INTO matches(id,kickoff_utc,home_team_id,away_team_id) VALUES(?,?,?,?)",
            (i, ko, team, 2 if team == 1 else 1),
        )
        conn.execute(
            "INSERT INTO lineups(match_id,team_id,player_id,is_starter,source,fetched_at_utc,number)"
            " VALUES(?,?,?,1,'test',?,?)",
            (i, team, pid, ko, num),
        )
    assert [p["name"] for p in squad(conn, 1)] == ["Arda Deniz"]
    assert len(squad(conn, 1, include_former=True)) == 4


def test_opponents_cannot_be_collapsed(conn):
    from matchsim.db import aliases

    conn.executemany(
        "INSERT INTO teams(id,name,country) VALUES(?,?,'England')", [(1, "Town"), (2, "Town FC")]
    )
    conn.execute("INSERT INTO matches(kickoff_utc,home_team_id,away_team_id) VALUES(?,1,2)", (future(1),))
    aliases.merge_duplicates(conn)
    assert conn.execute("SELECT count(*) FROM teams").fetchone()[0] == 2


def test_two_full_providers_give_one_initial_eleven(conn):
    from tests.test_lineup import _db

    _db(conn)
    for provider in ["sportmonks", "api_football"]:
        conn.executemany(
            "INSERT INTO lineups(match_id,team_id,player_id,is_starter,source,fetched_at_utc,position)"
            " VALUES(20,1,?,1,?,'2026-02-09','FW')",
            [(i, provider) for i in range(100, 111)],
        )
    result = lineup_for(conn, 1, "2026-03-01T12:00:00+00:00", as_of=True)
    assert len(result["starters"]) == 11
    assert len({r["player_id"] for r in result["starters"]}) == 11
