"""Adim 3: ESPN onbellek muafiyeti, Understat XHR fallback, Sofascore fail-fast ve scanned_empty testleri."""

import json
import sys
import types
from datetime import date

import pandas as pd
import pytest

from matchsim import config, live
from matchsim.ingest import espn, scheduler
from matchsim.ingest import free_sources as fs
from matchsim.ingest import soccerdata_adapter as sda


def test_espn_league_labels_complete():
    missing = [code for code in espn.LEAGUES if code not in espn.LEAGUE_LABELS]
    assert missing == []


def test_espn_cached_summaries_do_not_consume_batch_limit(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "RAW_DIR", tmp_path)
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {"espn": {"enabled": True, "leagues": ["tur.1"], "batch_limit": 1}},
    )
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Beşiktaş', 'Turkey')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Samsunspor', 'Turkey')").lastrowid
    bjk_names = [f"BJK {i}" for i in range(11)]
    sam_names = [f"SAM {i}" for i in range(11)]
    for t, names in ((h, bjk_names), (a, sam_names)):
        for i, n in enumerate(names):
            conn.execute(
                "INSERT INTO players (team_id, name, position) VALUES (?, ?, ?)",
                (t, n, "GK" if i == 0 else "MF"),
            )
    fs.store_match(conn, 203, 2026, "2026-12-01T15:00:00+00:00", h, a, 2, 1, "football_data_uk")
    fs.store_match(conn, 203, 2026, "2026-12-02T15:00:00+00:00", a, h, 1, 1, "football_data_uk")
    conn.commit()

    def _roster(names, side):
        return {
            "homeAway": side,
            "formation": "4-4-2",
            "roster": [
                {
                    "starter": True,
                    "jersey": str(i + 1),
                    "athlete": {"displayName": n},
                    "position": {"abbreviation": "G" if i == 0 else "CM"},
                    "subbedIn": False,
                    "subbedOut": False,
                    "plays": [],
                    "stats": [{"name": "totalGoals", "value": 0.0}],
                }
                for i, n in enumerate(names)
            ],
        }

    espn_dir = tmp_path / "espn"
    espn_dir.mkdir(parents=True, exist_ok=True)
    # Iki macin de ozet JSON'u diskte hazir; batch_limit=1 olmasina ragmen ikisi de islenmeli
    for ev_id, hs, as_ in (("ev1", bjk_names, sam_names), ("ev2", sam_names, bjk_names)):
        (espn_dir / f"summary_{ev_id}.json").write_text(
            json.dumps({"rosters": [_roster(hs, "home"), _roster(as_, "away")]}),
            encoding="utf-8",
        )
    boards = {
        "20261201": {
            "events": [
                {
                    "id": "ev1",
                    "date": "2026-12-01T15:00Z",
                    "status": {"type": {"completed": True}},
                    "competitions": [
                        {
                            "competitors": [
                                {"homeAway": "home", "score": "2", "team": {"displayName": "Besiktas"}},
                                {"homeAway": "away", "score": "1", "team": {"displayName": "Samsunspor"}},
                            ]
                        }
                    ],
                }
            ]
        },
        "20261202": {
            "events": [
                {
                    "id": "ev2",
                    "date": "2026-12-02T15:00Z",
                    "status": {"type": {"completed": True}},
                    "competitions": [
                        {
                            "competitors": [
                                {"homeAway": "home", "score": "1", "team": {"displayName": "Samsunspor"}},
                                {"homeAway": "away", "score": "1", "team": {"displayName": "Besiktas"}},
                            ]
                        }
                    ],
                }
            ]
        },
    }
    for d, payload in boards.items():
        (espn_dir / f"tur.1_{d}.json").write_text(json.dumps(payload), encoding="utf-8")

    rep = espn.load_lineups(conn, date(2026, 12, 10))
    assert rep["kadro"] == 4
    assert rep["ag_istegi"] == 0


def test_understat_xhr_fallback_and_never_caches_broken_html(monkeypatch, tmp_path):
    import requests

    monkeypatch.setattr(config, "RAW_DIR", tmp_path)
    calls = []

    class Resp:
        def __init__(self, text="", data=None, status=200):
            self.text = text
            self._data = data
            self.status_code = status

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(f"HTTP {self.status_code}")

        def json(self):
            if self._data is None:
                raise ValueError("not json")
            return self._data

    class BrokenSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None, timeout=30):
            calls.append((url, headers))
            if "getLeagueData" in url:
                return Resp(text="<p>We will come back soon</p>", data=None)
            return Resp(text="<html><p>We will come back soon</p></html>")

    monkeypatch.setattr(requests, "Session", BrokenSession)
    with pytest.raises(ValueError):
        sda._understat_http_fallback("ENG-Premier League", 2026)
    # Bozuk HTML asla diske yazilmaz
    assert not list((tmp_path / "understat").glob("*")) if (tmp_path / "understat").exists() else True

    # Simdi gecerli XHR JSON yaniti dondugunde basarili olmali ve .json olarak onbellege yazilmali
    calls.clear()

    class GoodSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None, timeout=30):
            calls.append((url, headers))
            if "getLeagueData" in url:
                return Resp(
                    data={
                        "dates": [
                            {
                                "isResult": True,
                                "h": {"title": "Arsenal"},
                                "a": {"title": "Chelsea"},
                                "xG": {"h": "1.82", "a": "0.65"},
                                "datetime": "2026-09-01 16:00:00",
                            }
                        ]
                    }
                )
            return Resp(text="<html><body>ok</body></html>")

    monkeypatch.setattr(requests, "Session", GoodSession)
    rows = sda._understat_http_fallback("ENG-Premier League", 2026)
    assert len(rows) == 1 and rows[0]["home_team"] == "Arsenal" and rows[0]["home_xg"] == 1.82
    assert any(h.get("X-Requested-With") == "XMLHttpRequest" for u, h in calls if "getLeagueData" in u)
    assert (tmp_path / "understat" / "ENG_Premier_League_2026.json").exists()


def test_understat_runs_http_fallback_when_soccerdata_not_installed(conn, monkeypatch):
    s = fs.season_start()
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Arsenal', 'England')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Chelsea', 'England')").lastrowid
    mid, _ = fs.store_match(conn, 39, s, f"{s}-09-01T15:00:00+00:00", h, a, 2, 0, "football_data_uk")
    conn.commit()
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"enabled": True}})
    monkeypatch.setattr(sda, "installed", lambda: False)
    monkeypatch.setattr(
        sda,
        "_understat_embedded",
        lambda league, year: (
            [
                {
                    "league": league,
                    "is_result": True,
                    "home_team": "Arsenal",
                    "away_team": "Chelsea",
                    "home_xg": 2.3,
                    "away_xg": 0.4,
                    "date": f"{s}-09-01 16:00:00",
                }
            ]
            if league == "ENG-Premier League"
            else []
        ),
    )
    rep = sda.load_understat_xg(conn)
    assert rep["xg"] == 1
    assert conn.execute("SELECT home_xg, xg_source FROM matches WHERE id = ?", (mid,)).fetchone()[:] == (
        2.3,
        "understat",
    )


def test_sofascore_fail_fast_on_403_first_request(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    leagues = {f"LG-{i}": {"id": 1000 + i} for i in range(10)}
    table = {k: {"Sofascore": f"League {i}"} for i, k in enumerate(leagues)}
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"sofascore": True, "leagues": leagues}})
    monkeypatch.setattr(sda, "installed", lambda: True)

    calls = {"read_leagues": 0, "read_schedule": 0}

    class FakeHTTPError(Exception):
        pass

    FakeHTTPError.__name__ = "HTTPError"

    class Sofascore:
        def __init__(self, **kw):
            pass

        def read_leagues(self):
            calls["read_leagues"] += 1
            raise FakeHTTPError("403 Client Error: Forbidden")

        def read_schedule(self):
            calls["read_schedule"] += 1
            return pd.DataFrame()

    fake = types.SimpleNamespace(Sofascore=Sofascore, _config=types.SimpleNamespace(LEAGUE_DICT=table))
    monkeypatch.setitem(sys.modules, "soccerdata", fake)

    rep = sda.load_sofascore(conn)
    assert calls["read_leagues"] == 1
    assert calls["read_schedule"] == 0
    assert len(rep["hatalar"]) == 1 and "403" in rep["hatalar"][0]


def test_scanned_empty_not_set_after_fill_gaps_and_respects_setting(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Beşiktaş', 'Turkey')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Samsunspor', 'Turkey')").lastrowid
    pid = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (1, ?, 'Tammy Abraham', 'FW')", (h,)
    ).lastrowid
    mid, _ = fs.store_match(
        conn, 203, fs.season_start(), "2026-12-06T13:00:00+00:00", h, a, 2, 1, "football_data_uk"
    )
    conn.execute(
        "INSERT INTO lineups (match_id, team_id, player_id, is_starter, source, fetched_at_utc)"
        " VALUES (?, ?, ?, 1, 'api_football', 'x')",
        (mid, h, pid),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, minutes, goals, rating, xg, team_id, source)"
        " VALUES (?, ?, 90, 1, 7.5, NULL, ?, 'api_football')",
        (mid, pid, h),
    )
    conn.commit()

    # scanned_empty_cache = False iken bos tarama yazilmaz
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"scanned_empty_cache": False}})
    sda._record_scan(conn, mid, "fbref", True)
    assert (
        conn.execute(
            "SELECT count(*) FROM soccerdata_scans WHERE match_id = ? AND status = 'scanned_empty'", (mid,)
        ).fetchone()[0]
        == 0
    )

    # fill_gaps ile xG dolduruldugunda mac 'scanned' (bos degil) olarak isaretlenmeli
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {
            "soccerdata": {
                "fbref": True,
                "scanned_empty_cache": True,
                "browser_leagues": [203],
                "leagues": {"TUR-Süper Lig": {"id": 203, "country": "Turkey"}},
            }
        },
    )
    monkeypatch.setattr(sda, "installed", lambda: True)
    quit_called = {"n": 0}

    class FakeDriver:
        def quit(self):
            quit_called["n"] += 1

    class FBref:
        def __init__(self, data_dir, **kw):
            self.data_dir = data_dir
            self._driver = FakeDriver()

        def read_leagues(self):
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / "leagues.html").write_text(
                '<table><tr><th data-stat="league_name"><a>Süper Lig</a></th></tr></table>',
                encoding="utf-8",
            )

        def read_schedule(self):
            return pd.DataFrame(
                [
                    {
                        "league": "TUR-Süper Lig",
                        "season": sda._season(fs.season_start()),
                        "game": "2026-12-06 Besiktas-Samsunspor",
                        "game_id": "g1",
                        "home_team": "Beşiktaş",
                        "away_team": "Samsunspor",
                        "date": pd.Timestamp("2026-12-06 13:00:00"),
                        "score": "2–1",
                    }
                ]
            ).set_index(["league", "season", "game"])

        def read_lineup(self, match_id):
            return pd.DataFrame(
                [
                    {
                        "league": "TUR-Süper Lig",
                        "season": "2627",
                        "game": "2026-12-06 Besiktas-Samsunspor",
                        "team": "Beşiktaş",
                        "player": "Tammy Abraham",
                        "jersey_number": 9,
                        "is_starter": True,
                        "position": "FW",
                        "minutes_played": 90,
                    }
                ]
            ).set_index(["league", "season", "game"])

        def read_player_match_stats(self, stat_type, match_id):
            cols = pd.MultiIndex.from_tuples(
                [("game", ""), ("team", ""), ("player", ""), ("Expected", "xG")]
            )
            return pd.DataFrame(
                [["2026-12-06 Besiktas-Samsunspor", "Beşiktaş", "Tammy Abraham", 0.77]],
                columns=cols,
            )

    fake = types.SimpleNamespace(
        FBref=FBref,
        _config=types.SimpleNamespace(LEAGUE_DICT={"TUR-Süper Lig": {"FBref": "Süper Lig"}}),
    )
    monkeypatch.setitem(sys.modules, "soccerdata", fake)
    sda.reset_browser_batch()
    rep = sda.load_fbref(conn)
    assert rep["bosluk"] >= 1
    status = conn.execute(
        "SELECT status FROM soccerdata_scans WHERE match_id = ? AND source = 'fbref'", (mid,)
    ).fetchone()[0]
    assert status == "scanned"
    assert quit_called["n"] >= 1


def test_scheduler_unmatched_teams_collects_all_names():
    rep = {
        "espn_kadro": {"eslesmeyen_takim": [f"Takım {i}" for i in range(8)]},
        "beyondelo": {"eslesmeyen": ["FC X", "FC Y"]},
    }
    rows = scheduler.unmatched_teams(rep)
    assert len(rows) == 10
    assert rows[0]["kaynak"] == "beyondelo" and rows[0]["takim_adi"] == "FC X"


def test_live_fetch_uses_espn_headers(conn, monkeypatch):
    seen_headers = []

    class Resp:
        ok = True
        status_code = 200

        def json(self):
            return {"events": []}

    def fake_get(url, headers=None, timeout=15):
        seen_headers.append(headers)
        return Resp()

    monkeypatch.setattr(live, "ESPN_LIVE_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(live.requests, "get", fake_get)
    live.fetch_espn_live(conn, leagues=["tur.1"])
    assert seen_headers and seen_headers[0] == espn.HEADERS
