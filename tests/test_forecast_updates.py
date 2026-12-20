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
