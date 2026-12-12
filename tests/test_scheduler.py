from datetime import UTC, datetime, timedelta
from pathlib import Path

from matchsim.ingest import scheduler
from tests.conftest import make_fixture
from tests.test_fixtures_store import ODDS, STATS


class FakeApi:
    raw_dir = Path("/olmayan/onbellek")

    def __init__(self, by_day):
        self.by_day, self.calls = by_day, []

    def match(self, fid, cache=True, bulk=False):  # fixtures?id: mac + ilk 11 + oyuncu istatistigi
        self.calls.append(("stats", fid))
        known = [fx for day in self.by_day.values() for fx in day if fx["fixture"]["id"] == fid]
        fx = known[0] if known else make_fixture(fid, season=2024, status="FT", goals=(1, 0))
        return {**fx, "lineups": [], "players": STATS}

    def fixtures_on(self, day):
        self.calls.append(("fixtures", day))
        return self.by_day.get(day, [])

    def fixtures(self, league, season):  # sezon doldurma: plan izin veriyormus gibi
        self.calls.append(("season", league, season))
        return []

    def player_stats(self, fid):
        self.calls.append(("stats", fid))
        return STATS

    def odds(self, fid):
        self.calls.append(("odds", fid))
        return ODDS

    def lineups(self, fid, cache=True):
        self.calls.append(("lineups", fid))
        return []

    def injuries(self, fid):
        self.calls.append(("injuries", fid))
        return []


class FakeSched:
    def __init__(self):
        self.jobs = []

    def add_job(self, fn, trigger, run_date, args, **kw):
        self.jobs.append((run_date, args[2]))


def test_daily_job(conn):
    now = datetime.now(UTC)
    today, yday = now.date().isoformat(), (now.date() - timedelta(days=1)).isoformat()
    later = (now + timedelta(hours=3)).isoformat()
    api = FakeApi(
        {
            yday: [
                make_fixture(1, status="FT", goals=(1, 0), date=(now - timedelta(days=1)).isoformat()),
                make_fixture(
                    2, league=2, status="FT", goals=(0, 0), date=(now - timedelta(days=1)).isoformat()
                ),
                make_fixture(9, league=999, status="FT"),
            ],  # takip edilmeyen lig
            today: [make_fixture(3, status="NS", date=later)],
        }
    )
    sched = FakeSched()
    rep = scheduler.daily_job(conn, api, sched)
    assert rep == {
        "onbellek": 0,
        "matches": 3,
        "scheduled": 1,
        "stats": 2,
        "missed": 0,
        "backfill_203": 0,
        "history": 0,
    }
    assert ("season", 203, 2026) in api.calls
    assert ("season", 39, 2022) in api.calls and ("season", 210, 2024) in api.calls  # gecmis ligler
    assert ("stats", 1) in api.calls and ("stats", 2) in api.calls  # Super Lig ve Sampiyonlar Ligi
    assert ("stats", 9) not in api.calls  # takip edilmeyen lig
    run_at, fid = sched.jobs[0]
    assert fid == 3 and abs((datetime.fromisoformat(later) - run_at).total_seconds() - 45 * 60) < 1
    # oran toplanmamis biten maclar 'missing' olarak isaretlenir
    assert conn.execute("SELECT count(*) FROM odds WHERE missing = 1").fetchone()[0] == 2
    scheduler.prematch_job(conn, api, 3)
    assert conn.execute("SELECT count(*) FROM odds WHERE missing = 0").fetchone()[0] == 3
    # ikinci calisma ayni istatistigi tekrar cekmez
    scheduler.daily_job(conn, api, sched)
    assert api.calls.count(("stats", 1)) == 1


def test_player_backfill_resumes_after_quota(conn):
    from matchsim.ingest import backfill
    from matchsim.ingest import fixtures as store
    from matchsim.ingest.providers.base import QuotaExceededError

    for fid, day in ((77, "01"), (78, "08")):
        store.upsert_fixture(
            conn,
            make_fixture(fid, season=2024, status="FT", goals=(1, 0), date=f"2024-10-{day}T17:00:00+00:00"),
        )

    class Limited(FakeApi):
        def match(self, fid, cache=True, bulk=False):
            if len([c for c in self.calls if c[0] == "stats"]) >= 1:
                raise QuotaExceededError("toplu kota doldu")
            return super().match(fid, cache, bulk)

    r = backfill.load_player_stats(conn, Limited({}), 203, 2024)
    assert r == {"matches": 1, "left": 1, "complete": False}
    api = FakeApi({})
    assert backfill.load_player_stats(conn, api, 203, 2024) == {"matches": 1, "left": 0, "complete": True}
    assert api.calls == [("stats", 78)]  # ilk mac tekrar cekilmez


def test_catch_up_runs_daily_job_once_a_day_when_key_appears(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "daily_job", lambda conn, api, sched: calls.append(1))
    keys = {}
    monkeypatch.setattr(scheduler.config, "env", lambda name: keys.get(name))
    state = {}
    scheduler.catch_up(None, None, None, state)
    assert calls == []  # anahtar yok
    keys["API_FOOTBALL_KEY"] = "k"  # kullanici sonradan girdi
    scheduler.catch_up(None, None, None, state)
    scheduler.catch_up(None, None, None, state)
    assert calls == [1]  # ayni gun bir kez


def test_from_cache_recovers_lineups_and_stats_without_requests(conn, tmp_path):
    import json

    from matchsim.ingest import backfill
    from tests.test_fixtures_store import LINEUPS

    fx = make_fixture(55, status="FT", goals=(2, 1))
    raw = tmp_path / "api_football"
    raw.mkdir()
    body = {
        "get": "fixtures",
        "parameters": {"id": "55"},
        "response": [{**fx, "lineups": LINEUPS, "players": STATS}],
    }
    (raw / "a.json").write_text(json.dumps(body), encoding="utf-8")
    (raw / "b.json").write_text(
        json.dumps({"get": "odds", "parameters": {"fixture": "55"}}), encoding="utf-8"
    )
    (raw / "c.json").write_text("bozuk", encoding="utf-8")
    api = FakeApi({})
    api.raw_dir = raw
    assert backfill.from_cache(conn, api, {999}) == 0  # takip edilmeyen lig
    assert backfill.from_cache(conn, api, {203}) == 1
    assert conn.execute("SELECT count(*) FROM lineups").fetchone()[0] > 0
    assert conn.execute("SELECT count(*) FROM player_match_stats").fetchone()[0] > 0
    assert backfill.from_cache(conn, api, {203}) == 0  # ikinci kez islenmez
    # ayni mac yalniz ESPN yedegiyle kayitliysa API-Football verisi onun yerini alir
    conn.execute("UPDATE lineups SET source = 'espn'")
    conn.execute("UPDATE player_match_stats SET source = 'espn'")
    assert backfill.from_cache(conn, api, {203}) == 1
    for t in ("lineups", "player_match_stats"):
        assert conn.execute(f"SELECT DISTINCT coalesce(source, 'api') FROM {t}").fetchall() != [("espn",)]
        assert conn.execute(f"SELECT count(*) FROM {t} WHERE source = 'espn'").fetchone()[0] == 0
    assert api.calls == []


def test_problems_surface_every_error_and_mismatch():
    from matchsim.ingest import scheduler as sch

    errors, warnings = sch.problems(
        {
            "kulup": {"E0": 10},
            "milli": "HATA: ConnectionError",
            "understat_xg": {"durum": "soccerdata/Understat yanıt vermedi"},
            "whoscored": {
                "kadro": 3,
                "hatalar": ["WhoScored TUR-Süper Lig: TimeoutError"],
                "notlar": ["ad düzeltildi"],
                "eslesmeyen_takim": ["A", "B"],
            },
        }
    )
    assert errors == [
        "milli: ConnectionError",
        "understat_xg: soccerdata/Understat yanıt vermedi",
        "whoscored: WhoScored TUR-Süper Lig: TimeoutError",
    ]
    assert "whoscored: 2 eşleşmeyen takım (A, B)" in warnings and "whoscored: ad düzeltildi" in warnings
