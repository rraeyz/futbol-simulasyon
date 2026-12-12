"""WhoScored, FBref, Sofascore (soccerdata): ag yok, sahte soccerdata modulu, kutuphanenin veri yapisinda."""

import json
import sys
import types

import pandas as pd
import pytest

from matchsim import config
from matchsim.ingest import backup
from matchsim.ingest import free_sources as fs
from matchsim.ingest import soccerdata_adapter as sda

BJK = [
    "Ersin Destanoğlu",
    "Amir Murillo",
    "Emmanuel Agbadou",
    "Tiago Djaló",
    "Rıdvan Yılmaz",
    "Wilfred Ndidi",
    "Orkun Kökçü",
    "Milot Rashica",
    "Salih Özcan",
    "Vaclav Cerny",
    "Tammy Abraham",
    "Cengiz Ünder",
]
SAM = [
    "Okan Kocuk",
    "Zeki Yavru",
    "Lubomir Satka",
    "Rick van Drongelen",
    "Logi Tomasson",
    "Soner Gönül",
    "Olivier Ntcham",
    "Carlo Holse",
    "Emre Kılınç",
    "Anthony Musaba",
    "Marius Mouandilmadji",
    "Celil Yüksel",
]
LG = "TUR-Süper Lig"


def _schedule(extra=None):
    s = fs.season_start()
    row = {
        "league": LG,
        "season": sda._season(s),
        "game": "2026-12-06 Besiktas-Samsunspor",
        "game_id": 1820,
        "home_team": "Besiktas",
        "away_team": "Samsunspor",
        "date": pd.Timestamp("2026-12-06 13:00:00"),
    }
    return pd.DataFrame([{**row, **(extra or {})}]).set_index(["league", "season", "game"])


def _ws_team(team_id, name, names):
    players = []
    for i, n in enumerate(names):
        p = {
            "playerId": team_id * 100 + i,
            "name": n,
            "shirtNo": i + 1,
            "position": "GK" if i == 0 else ("Sub" if i == 11 else "MC"),
            "stats": {"ratings": {"0": 6.0, "45": 6.5, "96": 7.0 + i / 10}},
        }
        if i < 11:
            p["isFirstEleven"] = True
        if i == 10:
            p["subbedOutExpandedMinute"] = 64
        if i == 11:
            p["subbedInExpandedMinute"] = 64
        players.append(p)
    return {"teamId": team_id, "name": name, "formations": [{"formationName": "4231"}], "players": players}


MATCH_CENTRE = {
    "expandedMaxMinute": 96,
    "home": _ws_team(1, "Besiktas", BJK),
    "away": _ws_team(2, "Samsunspor", SAM),
    "events": [
        {"teamId": 1, "playerId": 110, "isShot": True, "isGoal": True, "type": {"displayName": "Goal"}},
        {"teamId": 1, "playerId": 110, "isShot": True, "type": {"displayName": "SavedShot"}},
        {
            "teamId": 2,
            "playerId": 103,
            "isShot": True,
            "isGoal": True,
            "isOwnGoal": True,
            "type": {"displayName": "Goal"},
        },
    ],
}


def _fbref_frames():
    lineup = pd.DataFrame(
        [
            {
                "league": LG,
                "season": "2627",
                "game": "2026-12-06 Besiktas-Samsunspor",
                "team": team,
                "player": n,
                "jersey_number": i + 1,
                "is_starter": i < 11,
                "position": "GK" if i == 0 else "CM",
                "minutes_played": 90 if i < 11 else 0,
            }
            for team, names in (("Beşiktaş", BJK), ("Samsunspor", SAM))
            for i, n in enumerate(names)
        ]
    ).set_index(["league", "season", "game"])
    cols = pd.MultiIndex.from_tuples(
        [
            ("game", ""),
            ("team", ""),
            ("player", ""),
            ("Performance", "Gls"),
            ("Performance", "Ast"),
            ("Performance", "Sh"),
            ("Performance", "SoT"),
            ("Performance", "CrdY"),
            ("Performance", "CrdR"),
            ("Expected", "xG"),
        ]
    )
    stats = pd.DataFrame(
        [["2026-12-06 Besiktas-Samsunspor", "Beşiktaş", BJK[10], 1, 0, 4, 2, 1, 0, 0.83]], columns=cols
    )
    return lineup, stats


@pytest.fixture
def db(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setenv("SOCCERDATA_DIR", str(tmp_path / "data" / "soccerdata"))
    switches = {"whoscored": True, "fbref": True, "sofascore": True}
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {**switches, "leagues": {LG: 203}}})
    monkeypatch.setattr(sda, "installed", lambda: True)

    class WhoScored:
        def __init__(self, data_dir, **kw):
            self.data_dir = data_dir

        def read_schedule(self):
            return _schedule()

        def read_events(self, match_id, output_fmt, on_error):  # kutuphane sayfayi onbellege yazar
            path = self.data_dir / "events" / f"{LG}_{sda._season(fs.season_start())}" / f"{match_id[0]}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(MATCH_CENTRE), encoding="utf-8")

    class FBref:
        def __init__(self, data_dir, **kw):
            pass

        def read_schedule(self):
            return _schedule({"game_id": "abc123"})

        def read_lineup(self, match_id):
            return _fbref_frames()[0]

        def read_player_match_stats(self, stat_type, match_id):
            return _fbref_frames()[1]

    class Sofascore:
        def __init__(self, data_dir, **kw):
            pass

        def read_schedule(self):
            return _schedule({"home_score": 6, "away_score": 2})

    monkeypatch.setitem(
        sys.modules,
        "soccerdata",
        types.SimpleNamespace(WhoScored=WhoScored, FBref=FBref, Sofascore=Sofascore),
    )
    ids = {}
    for name, players in (("Beşiktaş", BJK), ("Samsunspor", SAM)):
        ids[name] = conn.execute("INSERT INTO teams (name, country) VALUES (?, 'Turkey')", (name,)).lastrowid
        for i, p in enumerate(players):
            conn.execute(
                "INSERT INTO players (api_id, team_id, name, position) VALUES (?, ?, ?, ?)",
                (ids[name] * 1000 + i, ids[name], p, "GK" if i == 0 else "MF"),
            )
    mid, _ = fs.store_match(
        conn,
        203,
        fs.season_start(),
        "2026-12-06T13:00:00+00:00",
        ids["Beşiktaş"],
        ids["Samsunspor"],
        6,
        2,
        "football_data_uk",
    )
    conn.commit()
    return conn, mid, ids, switches


def _rows(conn, mid, table="lineups"):
    return {
        tuple(r)
        for r in conn.execute(f"SELECT DISTINCT team_id, source FROM {table} WHERE match_id = ?", (mid,))
    }


def test_whoscored_writes_lineups_and_ratings_replacing_espn(db):
    conn, mid, ids, _ = db
    espn_players = [{"name": n, "starter": i < 11, "minutes": 90 if i < 11 else 0} for i, n in enumerate(BJK)]
    assert backup.store_team(conn, mid, ids["Beşiktaş"], "espn", espn_players, None, backup.new_report())
    rep = sda.load_whoscored(conn)
    assert rep["kadro"] == 2 and rep["eslesmeyen_oyuncu"] == []
    assert _rows(conn, mid) == {(ids["Beşiktaş"], "whoscored"), (ids["Samsunspor"], "whoscored")}
    s = {
        r["name"]: dict(r)
        for r in conn.execute(
            "SELECT p.name, s.minutes, s.rating, s.goals, s.shots, s.shots_on_target, s.substitute"
            " FROM player_match_stats s JOIN players p ON p.id = s.player_id WHERE s.match_id = ?",
            (mid,),
        )
    }
    abraham = s["Tammy Abraham"]
    assert abraham["minutes"] == 60 and abraham["rating"] == 8.0  # 64/96*90; son puan
    assert (abraham["goals"], abraham["shots"], abraham["shots_on_target"]) == (1, 2, 2)
    assert s["Cengiz Ünder"]["minutes"] == 30 and s["Cengiz Ünder"]["substitute"] == 1
    assert s["Soner Gönül"]["goals"] == 0  # kendi kalesine gol oyuncuya yazilmaz
    assert sda.load_whoscored(conn)["kadro"] == 0  # ikinci calisma tekrar yazmaz


def test_fbref_writes_xg_and_yields_to_whoscored(db):
    conn, mid, ids, _ = db
    rep = sda.load_fbref(conn)
    assert rep["kadro"] == 2
    xg = conn.execute(
        "SELECT s.xg, s.goals, s.cards FROM player_match_stats s JOIN players p ON p.id = s.player_id"
        " WHERE s.match_id = ? AND p.name = 'Tammy Abraham'",
        (mid,),
    ).fetchone()
    assert tuple(xg) == (0.83, 1, 1)
    sda.load_whoscored(conn)  # daha oncelikli yedek FBref'in yerini alir
    assert {s for _, s in _rows(conn, mid)} == {"whoscored"}
    assert sda.load_fbref(conn)["kadro"] == 0  # FBref artik WhoScored'u ezmez


def test_main_source_is_never_touched(db):
    conn, mid, ids, _ = db
    pid = conn.execute("SELECT id FROM players WHERE team_id = ? LIMIT 1", (ids["Beşiktaş"],)).fetchone()[0]
    conn.execute(
        "INSERT INTO lineups (match_id, team_id, player_id, is_starter, source, fetched_at_utc)"
        " VALUES (?, ?, ?, 1, 'api_football', 'x')",
        (mid, ids["Beşiktaş"], pid),
    )
    sda.load_whoscored(conn)
    assert (ids["Beşiktaş"], "api_football") in _rows(conn, mid)
    assert (ids["Beşiktaş"], "whoscored") not in _rows(conn, mid)
    assert (ids["Samsunspor"], "whoscored") in _rows(conn, mid)


def test_sofascore_fills_only_missing_score(db):
    conn, mid, _, _ = db
    assert sda.load_sofascore(conn)["sonuc"] == 0  # skor zaten var
    conn.execute("UPDATE matches SET home_goals = NULL, away_goals = NULL WHERE id = ?", (mid,))
    assert sda.load_sofascore(conn)["sonuc"] == 1
    assert tuple(
        conn.execute("SELECT home_goals, away_goals FROM matches WHERE id = ?", (mid,)).fetchone()
    ) == (6, 2)


def test_switched_off_source_does_nothing(db):
    conn, mid, _, switches = db
    switches["whoscored"] = False
    assert sda.load_whoscored(conn) == {}
    assert _rows(conn, mid) == set()


def test_custom_league_dict_written_for_library(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        config, "settings", lambda: {"soccerdata": {"custom_leagues": {LG: {"FBref": "Süper Lig"}}}}
    )
    sda._import()
    path = tmp_path / "data" / "soccerdata" / "config" / "league_dict.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {LG: {"FBref": "Süper Lig"}}
