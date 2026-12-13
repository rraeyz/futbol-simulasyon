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


# sitelerin lig listesi (kutuphane read_leagues ile indirir); WhoScored'da ad ayardakinden farkli yazilmis
SITE_LISTS = {
    "WhoScored": ("tiers.json", json.dumps([{"name": "Turkey", "tournaments": [{"name": "Süper Lig"}]}])),
    "FBref": ("leagues.html", '<table><tr><th data-stat="league_name"><a>Süper Lig</a></th></tr></table>'),
    "Sofascore": ("leagues.json", json.dumps({"uniqueTournaments": [{"name": "Trendyol Süper Lig"}]})),
}
LEAGUE_DICT = {
    LG: {"WhoScored": "Turkey - Super Lig", "FBref": "Süper Lig", "Sofascore": "Trendyol Süper Lig"}
}


class _Reader:
    def __init__(self, data_dir, leagues=None, seasons=None, **kw):
        self.data_dir, self.leagues, self._driver = data_dir, leagues, object()

    def read_leagues(self):
        name, text = SITE_LISTS[type(self).__name__]
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / name).write_text(text, encoding="utf-8")


@pytest.fixture
def db(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setenv("SOCCERDATA_DIR", str(tmp_path / "data" / "soccerdata"))
    switches = {"whoscored": True, "fbref": True, "sofascore": True}
    leagues = {LG: {"id": 203, "country": "Turkey"}}
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {**switches, "leagues": leagues}})
    monkeypatch.setattr(sda, "installed", lambda: True)

    class WhoScored(_Reader):
        def read_schedule(self):
            return _schedule()

        def read_events(self, match_id, output_fmt, on_error):  # kutuphane sayfayi onbellege yazar
            path = self.data_dir / "events" / f"{LG}_{sda._season(fs.season_start())}" / f"{match_id[0]}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(MATCH_CENTRE), encoding="utf-8")

    class FBref(_Reader):
        def read_schedule(self):
            return _schedule({"game_id": "abc123", "score": "6–2", "home_xg": 2.4, "away_xg": 0.9})

        def read_lineup(self, match_id):
            return _fbref_frames()[0]

        def read_player_match_stats(self, stat_type, match_id):
            return _fbref_frames()[1]

    class Sofascore(_Reader):
        def read_schedule(self):
            return _schedule({"home_score": 6, "away_score": 2})

    table = {k: dict(v) for k, v in LEAGUE_DICT.items()}
    fake = types.SimpleNamespace(
        WhoScored=WhoScored,
        FBref=FBref,
        Sofascore=Sofascore,
        _config=types.SimpleNamespace(LEAGUE_DICT=table),
    )
    monkeypatch.setitem(sys.modules, "soccerdata", fake)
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
    return conn, mid, ids, switches, leagues, table


def _rows(conn, mid, table="lineups"):
    return {
        tuple(r)
        for r in conn.execute(f"SELECT DISTINCT team_id, source FROM {table} WHERE match_id = ?", (mid,))
    }


def test_whoscored_writes_lineups_and_ratings_replacing_espn(db):
    conn, mid, ids, *_ = db
    espn_players = [{"name": n, "starter": i < 11, "minutes": 90 if i < 11 else 0} for i, n in enumerate(BJK)]
    assert backup.store_team(conn, mid, ids["Beşiktaş"], "espn", espn_players, None, backup.new_report())
    rep = sda.load_whoscored(conn)
    assert rep["kadro"] == 2 and rep["eslesmeyen_oyuncu"] == []
    assert _rows(conn, mid) == {(ids["Beşiktaş"], "whoscored"), (ids["Samsunspor"], "whoscored")}
    s = {
        r["name"]: dict(r)
        for r in conn.execute(
            "SELECT p.name, s.minutes, s.rating_ws AS rating, s.goals, s.shots, s.shots_on_target,"
            " s.substitute"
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
    conn, mid, ids, *_ = db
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
    conn, mid, ids, *_ = db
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
    conn, mid, *_ = db
    assert sda.load_sofascore(conn)["sonuc"] == 0  # skor zaten var
    conn.execute("UPDATE matches SET home_goals = NULL, away_goals = NULL WHERE id = ?", (mid,))
    assert sda.load_sofascore(conn)["sonuc"] == 1
    assert tuple(
        conn.execute("SELECT home_goals, away_goals FROM matches WHERE id = ?", (mid,)).fetchone()
    ) == (6, 2)


def test_switched_off_source_does_nothing(db):
    conn, mid, _, switches, *_ = db
    switches["whoscored"] = False
    assert sda.load_whoscored(conn) == {}
    assert _rows(conn, mid) == set()


def test_site_league_name_corrected_or_reported(db):
    conn, mid, _, switches, _, table = db
    rep = sda.load_whoscored(conn)
    assert table[LG]["WhoScored"] == "Turkey - Süper Lig"  # sitedeki yazilisa duzeltildi
    assert any("kullanıldı" in n for n in rep["notlar"]) and rep["hatalar"] == []
    table[LG]["FBref"] = "Bambaşka Lig"
    switches["whoscored"] = False
    rep = sda.load_fbref(conn)
    assert rep["kadro"] == 0 and any("sitede bulunamadı" in h for h in rep["hatalar"])


def test_errors_are_reported_not_silent(db, monkeypatch):
    conn, *_ = db

    def boom(self):
        raise TimeoutError("Just a moment... robot doğrulaması")

    monkeypatch.setattr(sys.modules["soccerdata"].WhoScored, "read_schedule", boom)
    rep = sda.load_whoscored(conn)
    assert rep["hatalar"] and "TimeoutError" in rep["hatalar"][0]


def test_league_without_other_source_gets_matches_teams_and_players(db, monkeypatch):
    conn, mid, ids, switches, leagues, table = db
    leagues.clear()
    leagues["TUR-1. Lig"] = {"id": 204, "country": "Turkey", "name": "TFF 1. Lig", "create": True}
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {"soccerdata": {**switches, "leagues": leagues, "browser_leagues": [204]}},
    )
    table["TUR-1. Lig"] = {"FBref": "Süper Lig"}  # ad sitenin listesinde olsun diye
    game = "2026-12-06 Bandirmaspor-Erokspor"
    home, away = [f"Bandırma {i}" for i in range(12)], [f"Erok {i}" for i in range(12)]
    fb = sys.modules["soccerdata"].FBref
    monkeypatch.setattr(
        fb,
        "read_schedule",
        lambda self: _schedule(
            {
                "game": game,
                "game_id": "x1",
                "home_team": "Bandirmaspor",
                "away_team": "Erokspor",
                "score": "1–0",
            }
        ),
    )
    lineup = pd.DataFrame(
        [
            {
                "league": "TUR-1. Lig",
                "season": "2627",
                "game": game,
                "team": team,
                "player": n,
                "jersey_number": i + 1,
                "is_starter": i < 11,
                "position": "GK" if i == 0 else "CM",
                "minutes_played": 90 if i < 11 else 0,
            }
            for team, names in (("Bandirmaspor", home), ("Erokspor", away))
            for i, n in enumerate(names)
        ]
    ).set_index(["league", "season", "game"])
    monkeypatch.setattr(fb, "read_lineup", lambda self, match_id: lineup)
    monkeypatch.setattr(fb, "read_player_match_stats", lambda self, stat_type, match_id: None)
    rep = sda.load_fbref(conn)
    assert rep["yeni_mac"] == 1 and rep["kadro"] == 2 and rep["yeni_oyuncu"] == 24
    new = conn.execute("SELECT id, home_goals, away_goals FROM matches WHERE competition = 204").fetchone()
    assert (new["home_goals"], new["away_goals"]) == (1, 0)
    assert conn.execute("SELECT name FROM leagues WHERE id = 204").fetchone()[0] == "TFF 1. Lig"
    assert sda.load_fbref(conn)["kadro"] == 0  # ikinci calisma tekrar yazmaz


def test_fills_gaps_in_api_football_rows(db):
    conn, mid, ids, *_ = db
    pid = conn.execute("SELECT id FROM players WHERE name = 'Tammy Abraham'").fetchone()[0]
    conn.execute(
        "INSERT INTO lineups (match_id, team_id, player_id, is_starter, source, fetched_at_utc)"
        " VALUES (?, ?, ?, 1, 'api_football', 'x')",
        (mid, ids["Beşiktaş"], pid),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, minutes, goals, rating, xg, team_id, source)"
        " VALUES (?, ?, 90, 1, 7.4, NULL, ?, 'api_football')",
        (mid, pid, ids["Beşiktaş"]),
    )
    rep = sda.load_fbref(conn)
    row = conn.execute(
        "SELECT rating, xg, goals, source FROM player_match_stats WHERE player_id = ?", (pid,)
    ).fetchone()
    assert tuple(row) == (7.4, 0.83, 1, "api_football")  # bos xG doldu, dolu puan ve gol ezilmedi
    assert rep["bosluk"] >= 1


def test_api_football_adopts_player_opened_by_backup(conn):
    from matchsim.ingest import fixtures as store

    team = conn.execute("INSERT INTO teams (name, country) VALUES ('Bandırmaspor', 'Turkey')").lastrowid
    loose = conn.execute("INSERT INTO players (team_id, name) VALUES (?, 'Orkun Kökçü')", (team,)).lastrowid
    pid = store._player(conn, {"id": 999, "name": "O. Kökçü"}, team, "M")
    assert pid == loose and conn.execute("SELECT count(*) FROM players").fetchone()[0] == 1


def test_api_football_keeps_whoscored_rating_for_scale_calibration(db):
    """API-Football yedek satirlari silerken WhoScored puani ve FBref xG'si korunur."""
    from matchsim.db import aliases
    from matchsim.ingest import fixtures as store

    conn, mid, ids, *_ = db
    sda.load_whoscored(conn)
    team = ids["Beşiktaş"]
    aliases.add(conn, team, "api_football", 549)
    pid = conn.execute("SELECT id FROM players WHERE name = 'Tammy Abraham'").fetchone()[0]
    conn.execute("UPDATE players SET api_id = 77 WHERE id = ?", (pid,))
    item = {
        "player": {"id": 77, "name": "Tammy Abraham"},
        "statistics": [{"games": {"minutes": 60, "rating": "7.6"}}],
    }
    store.store_player_stats(conn, mid, [{"team": {"id": 549}, "players": [item]}])
    row = conn.execute(
        "SELECT rating, rating_ws, source FROM player_match_stats WHERE match_id = ? AND player_id = ?",
        (mid, pid),
    ).fetchone()
    assert tuple(row) == (7.6, 8.0, None)


def test_whoscored_missing_players_feed_estimated_xi(db, monkeypatch):
    """Yaklasan macin sakat/cezali listesi WhoScored'dan yazilir; tahmini 11 onu kullanir."""
    from datetime import UTC, datetime, timedelta

    from matchsim.features.typical_xi import lineup_for

    conn, mid, ids, *_ = db
    sda.load_whoscored(conn)  # gecmis macin 11'i (tahmini 11'in temeli)
    ko = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    nxt, _ = fs.store_match(
        conn, 203, fs.season_start(), ko.isoformat(), ids["Beşiktaş"], ids["Samsunspor"], 0, 0, "x"
    )
    conn.execute(
        "UPDATE matches SET home_goals = NULL, away_goals = NULL, status = 'NS' WHERE id = ?", (nxt,)
    )
    ws = sys.modules["soccerdata"].WhoScored
    monkeypatch.setattr(
        ws,
        "read_schedule",
        lambda self: _schedule({"game_id": 1821, "date": pd.Timestamp(ko).tz_localize(None)}),
    )
    seen = {}

    def read_missing_players(self, match_id):
        seen["ids"] = match_id
        return pd.DataFrame(
            [
                {
                    "game_id": 1821,
                    "team": "Besiktas",
                    "player": "Tammy Abraham",
                    "reason": "Injury",
                    "status": "Out",
                },
                {
                    "game_id": 1821,
                    "team": "Samsunspor",
                    "player": "Yeni Oyuncu",
                    "reason": "Suspension",
                    "status": "Doubtful",
                },
            ]
        )

    monkeypatch.setattr(ws, "read_missing_players", read_missing_players, raising=False)
    rep = sda.load_whoscored_missing(conn)
    assert seen["ids"] == [1821] and rep["eksik"] == 2 and not rep["hatalar"]
    rows = conn.execute(
        "SELECT p.name, u.kind, u.source FROM unavailable u JOIN players p ON p.id = u.player_id"
        " WHERE u.match_id = ? ORDER BY p.name",
        (nxt,),
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("Tammy Abraham", "missing", "whoscored"),
        ("Yeni Oyuncu", "doubtful", "whoscored"),
    ]
    lu = lineup_for(conn, ids["Beşiktaş"], ko.isoformat(), nxt)
    assert lu["source"] == "Tahmini 11" and "Tammy Abraham" not in [r["name"] for r in lu["starters"]]
    assert sda.load_whoscored_missing(conn)["eksik"] == 2  # ikinci gun: eski satirlar silinip yenilenir
    assert conn.execute("SELECT count(*) FROM unavailable WHERE match_id = ?", (nxt,)).fetchone()[0] == 2


def test_available_browsers_includes_edge_vivaldi_opera(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"browser_path": ""}})
    fake_bins = {}
    for name in ("microsoft-edge", "vivaldi", "opera"):
        p = tmp_path / name
        p.write_text("", encoding="utf-8")
        fake_bins[name] = str(p)
    monkeypatch.setattr(sda.shutil, "which", lambda n: fake_bins.get(n))
    fake_paths = {sda.Path(v) for v in fake_bins.values()}
    monkeypatch.setattr(sda.Path, "exists", lambda self: self in fake_paths)
    found = sda.available_browsers()
    names = [b["name"] for b in found]
    assert "Microsoft Edge" in names and "Vivaldi" in names and "Opera" in names
    path, msg = sda.find_browser()
    assert path == fake_bins["microsoft-edge"] and "Microsoft Edge" in msg

    monkeypatch.setattr(sda.shutil, "which", lambda n: None)
    monkeypatch.setattr(sda.Path, "exists", lambda self: False)
    path_none, msg_none = sda.find_browser()
    assert path_none is None and "Firefox desteklenmez" in msg_none


def test_soccerdata_date_window_and_newest_first(conn, monkeypatch):
    from datetime import date

    sda.reset_browser_batch()
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {"soccerdata": {"window": "Son 7 gün", "browser_leagues": [203], "browser_batch_limit": 1}},
    )
    assert sda._date_cutoff(date(2026, 12, 13)) == "2026-12-06"

    monkeypatch.setattr(
        config,
        "settings",
        lambda: {"soccerdata": {"window": "Özel gün aralığı", "past_days": 14}},
    )
    assert sda._date_cutoff(date(2026, 12, 13)) == "2026-11-29"

    # En guncel mac onceligi ve tarih siniri
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Takım A', 'Turkey')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Takım B', 'Turkey')").lastrowid
    m_old, _ = fs.store_match(conn, 203, 2026, "2026-08-20T18:00:00+00:00", h, a, 1, 0, "t")
    m_mid, _ = fs.store_match(conn, 203, 2026, "2026-12-08T18:00:00+00:00", h, a, 2, 1, "t")
    m_new, _ = fs.store_match(conn, 203, 2026, "2026-12-12T18:00:00+00:00", h, a, 0, 0, "t")
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {
            "soccerdata": {
                "window": "Özel gün aralığı",
                "past_days": 30,
                "browser_leagues": [203],
                "browser_batch_limit": 1,
            }
        },
    )
    monkeypatch.setattr(sda, "_date_cutoff", lambda today=None: "2026-11-15")
    out = {}
    chosen = sda._browser_candidates(
        conn,
        "whoscored",
        {"id": 203},
        [({}, m_old, h, a), ({}, m_mid, h, a), ({}, m_new, h, a)],
        out,
    )
    assert [m for _, m, _, _ in chosen] == [m_new]
    sda.reset_browser_batch()
