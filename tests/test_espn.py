"""ESPN Super Lig kadro kaynagi: ag yok, gercek yanit yapisinda (2026-12-12) elle yazilmis ornekler."""

import json
from datetime import date

import pytest

from matchsim import config
from matchsim.ingest import espn
from matchsim.ingest import fixtures as store
from matchsim.ingest import free_sources as fs

DAY = date(2026, 12, 7)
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
]
POS = ["G", "RB", "CD-R", "CD-L", "LB", "DM", "CM-R", "RM", "CM-L", "LM", "F"]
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
]


def _player(name, pos, starter=True, sub_out=None, sub_in=None, goals=0):
    plays = [{"clock": {"displayValue": f"{m}'"}, "substitution": True} for m in (sub_in, sub_out) if m]
    return {
        "starter": starter,
        "jersey": "9",
        "athlete": {"displayName": name},
        "position": {"abbreviation": pos},
        "subbedIn": bool(sub_in),
        "subbedOut": bool(sub_out),
        "plays": plays,
        "stats": [
            {"name": "totalGoals", "value": float(goals)},
            {"name": "totalShots", "value": 3.0},
            {"name": "shotsOnTarget", "value": 2.0},
            {"name": "yellowCards", "value": 1.0},
        ],
    }


def _ascii(name):
    return name.translate(str.maketrans("ğıöüşçĞİÖÜŞÇ", "giousçGIOUSC")).replace("ç", "c")


BOARD = {
    "events": [
        {
            "id": "401888230",
            "date": "2026-12-06T13:00Z",
            "status": {"type": {"completed": True}},
            "competitions": [
                {
                    "competitors": [
                        {"homeAway": "home", "team": {"displayName": "Besiktas"}},
                        {"homeAway": "away", "team": {"displayName": "Samsunspor"}},
                    ]
                }
            ],
        },
        {
            "id": "401888231",
            "date": "2026-12-06T16:00Z",
            "status": {"type": {"completed": True}},
            "competitions": [
                {
                    "competitors": [
                        {"homeAway": "home", "team": {"displayName": "Bilinmeyen Kulup"}},
                        {"homeAway": "away", "team": {"displayName": "Samsunspor"}},
                    ]
                }
            ],
        },
    ]
}
home = [_player(_ascii(n), p, goals=int(n == "Tammy Abraham")) for n, p in zip(BJK, POS, strict=True)]
home[7] = _player(_ascii(BJK[7]), "RM", sub_out=70)
home.append(_player("Cengiz Ünder", "SUB", starter=False, sub_in=70))
home.append(_player("Yedek Oyuncu", "SUB", starter=False))
SUMMARY = {
    "rosters": [
        {"homeAway": "home", "formation": "4-2-3-1", "roster": home},
        {
            "homeAway": "away",
            "formation": "4-4-2",
            "roster": [_player(n, p) for n, p in zip(SAM, POS, strict=True)],
        },
    ]
}


@pytest.fixture
def db(conn, monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"espn": {"enabled": True}})

    def download(url, name, max_age, conn, source, headers=None):
        if "summary?event=401888230" in url:
            return json.dumps(SUMMARY)
        return json.dumps(BOARD) if "dates=20261206" in url else "{}"

    monkeypatch.setattr(espn, "_download", download)
    ids = {}
    for name, players in (
        ("Beşiktaş", BJK + ["Cengiz Ünder"]),
        ("Samsunspor", SAM[:10]),
    ):  # Samsun'da 1 eksik
        ids[name] = conn.execute("INSERT INTO teams (name, country) VALUES (?, 'Turkey')", (name,)).lastrowid
        for i, p in enumerate(players):
            conn.execute(
                "INSERT INTO players (api_id, team_id, name, position) VALUES (?, ?, ?, ?)",
                (ids[name] * 1000 + i, ids[name], p, "GK" if i == 0 else "MF"),
            )
    mid, _ = fs.store_match(
        conn,
        203,
        2026,
        "2026-12-06T13:00:00+00:00",
        ids["Beşiktaş"],
        ids["Samsunspor"],
        6,
        2,
        "football_data_uk",
    )
    conn.commit()
    return conn, mid, ids


def test_fills_missing_lineup_and_stats(db):
    conn, mid, ids = db
    rep = espn.load_lineups(conn, DAY)
    assert rep["kadro"] == 2 and rep["atlanan_kadro"] == 0
    assert rep["eslesmeyen_takim"] == ["Bilinmeyen Kulup"]
    assert rep["yeni_oyuncu"] == 2  # kadroda olmayan Mouandilmadji ve yedek oyuncu acildi (api_id bos)
    new = conn.execute("SELECT name FROM players WHERE api_id IS NULL ORDER BY name").fetchall()
    assert [r[0] for r in new] == ["Marius Mouandilmadji", "Yedek Oyuncu"]
    rows = conn.execute(
        "SELECT team_id, sum(is_starter), count(*), min(source) FROM lineups"
        " WHERE match_id = ? GROUP BY team_id",
        (mid,),
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        (ids["Beşiktaş"], 11, 13, "espn"),
        (ids["Samsunspor"], 11, 11, "espn"),
    ]
    stats = dict(
        conn.execute(
            "SELECT p.name, s.minutes FROM player_match_stats s JOIN players p ON p.id = s.player_id"
            " WHERE s.match_id = ?",
            (mid,),
        ).fetchall()
    )
    assert stats["Milot Rashica"] == 70 and stats["Cengiz Ünder"] == 20 and stats["Tammy Abraham"] == 90
    assert len(stats) == 23  # sahaya cikanlar: 12 + 11
    assert espn.load_lineups(conn, DAY)["kadro"] == 0  # ikinci calisma tekrar yazmaz


def test_does_not_touch_existing_lineup(db):
    conn, mid, ids = db
    pid = conn.execute("SELECT id FROM players WHERE team_id = ? LIMIT 1", (ids["Beşiktaş"],)).fetchone()[0]
    conn.execute(
        "INSERT INTO lineups (match_id, team_id, player_id, is_starter, source, fetched_at_utc)"
        " VALUES (?, ?, ?, 1, 'api_football', 'x')",
        (mid, ids["Beşiktaş"], pid),
    )
    espn.load_lineups(conn, DAY)
    q = "SELECT count(*) FROM lineups WHERE source = 'espn' AND team_id = ?"
    assert conn.execute(q, (ids["Beşiktaş"],)).fetchone()[0] == 0  # API-Football kadrosuna dokunulmaz
    assert conn.execute(q, (ids["Samsunspor"],)).fetchone()[0] == 11


def test_api_football_replaces_espn_rows(db):
    conn, mid, ids = db
    espn.load_lineups(conn, DAY)
    conn.execute(
        "INSERT INTO team_aliases (team_id, source, source_key) VALUES (?, 'api_football', '549')",
        (ids["Beşiktaş"],),
    )
    store.store_lineups(
        conn,
        mid,
        [
            {
                "team": {"id": 549},
                "formation": "4-3-3",
                "startXI": [{"player": {"id": 77, "name": "Ersin Destanoğlu", "pos": "G"}}],
                "substitutes": [],
            }
        ],
    )
    store.store_player_stats(
        conn,
        mid,
        [
            {
                "team": {"id": 549},
                "players": [
                    {
                        "player": {"id": 77, "name": "Ersin Destanoğlu"},
                        "statistics": [{"games": {"minutes": 90, "rating": "7.1"}}],
                    }
                ],
            }
        ],
    )
    # Kısmi yanıt iki takımın da mevcut tam kadrosunu silmemeli.
    sql = "SELECT count(*) FROM lineups WHERE source='espn' AND team_id=? AND is_starter=1"
    for team in ids.values():
        assert conn.execute(sql, (team,)).fetchone()[0] == 11
    assert conn.execute("SELECT count(*) FROM player_match_stats WHERE source='espn'").fetchone()[0] >= 21
    full = [{"player": {"id": 77 + i, "name": f"Tam {i}", "pos": "D"}} for i in range(11)]
    store.store_lineups(conn, mid, [{"team": {"id": 549}, "startXI": full}])
    assert conn.execute(sql, (ids["Beşiktaş"],)).fetchone()[0] == 0
    assert conn.execute(sql, (ids["Samsunspor"],)).fetchone()[0] == 11
    assert conn.execute("SELECT count(*) FROM lineups WHERE source='api_football'").fetchone()[0] == 11


def test_disabled_does_nothing(conn, monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"espn": {"enabled": False}})
    assert espn.load_lineups(conn, DAY) == {}


def test_position_and_minutes():
    assert [espn.position(a) for a in ("G", "CD-L", "LB", "DM", "AM-R", "F", "SUB")] == [
        "GK",
        "DF",
        "DF",
        "MF",
        "MF",
        "FW",
        None,
    ]
    assert (
        espn.minutes(
            {
                "starter": True,
                "subbedOut": True,
                "plays": [{"substitution": True, "clock": {"displayValue": "90'+3'"}}],
            }
        )
        == 93
    )
    assert espn.minutes({"starter": False, "subbedIn": False}) == 0


def test_espn_date_windows_and_request_headers(monkeypatch, conn):
    assert espn._date_range(DAY, 203, {"window": "Son 7 gün + gelecek fikstür"}) == (
        date(2026, 11, 30),
        date(2026, 12, 21),
    )
    assert espn._date_range(DAY, 203, {"window": "Tüm aktif sezon"}) == (
        date(2026, 7, 1),
        date(2027, 6, 30),
    )
    assert espn._date_range(DAY, 203, {"window": "Özel gün aralığı", "past_days": 10, "future_days": 5}) == (
        date(2026, 11, 27),
        date(2026, 12, 12),
    )
    seen = {}

    def download(url, name, max_age, connection, source, headers=None):
        seen.update(headers or {})
        return "{}"

    monkeypatch.setattr(
        espn,
        "_download",
        lambda url, name, age, connection, source, headers=None: download(
            url, name, age, connection, source, headers
        ),
    )
    espn._request("https://site.api.espn.com/test", "test.json", 1, conn)
    assert seen["Accept"] == "application/json"
    assert seen["Referer"] == "https://www.espn.com/"
    assert "Mozilla" in seen["User-Agent"]


def test_espn_error_isolation_and_duration(db, monkeypatch):
    conn, *_ = db
    monkeypatch.setattr(espn, "_download", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("ağ koptu")))
    rep = espn.load_lineups(conn, DAY)
    assert rep["hatalar"] and "RuntimeError" in rep["hatalar"][0]
    assert isinstance(rep["sure_sn"], float)
