"""football-data.co.uk ve milli mac arsivi: ag yok, elle yazilmis CSV ornekleri."""

import pytest

from matchsim.db import aliases
from matchsim.ingest import fixtures as store
from matchsim.ingest import free_sources as fs
from tests.conftest import make_fixture

FD_CSV = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,HTHG,HTAG,HST,AST,HR,AR,HxG,AxG,PSCH,PSCD,PSCA,AvgCH,AvgCD,AvgCA\n"
    "T1,08/08/2026,19:00,Karagumruk,Fenerbahce,1,2,0,1,3,6,1,0,0.9,1.8,4.5,3.9,1.8,4.2,3.8,1.75\n"
    "T1,09/08/2026,18:30,Galatasaray,Amedspor,3,0,,,,,,,,,1.2,7,13,1.2,6.5,12\n"
)
INTL_CSV = (
    "date,home_team,away_team,home_score,away_score,tournament,city,country,neutral\n"
    "2024-06-18,Turkey,Georgia,3,1,UEFA Euro,Dortmund,Germany,TRUE\n"
    "2026-12-20,Turkey,Spain,NA,NA,Friendly,Istanbul,Turkey,FALSE\n"
)


def _seed_api_teams(conn):
    for api_id, name in ((611, "Fenerbahçe"), (645, "Galatasaray"), (66, "Fatih Karagümrük"), (58, "Amed")):
        aliases.ensure_api_football_team(conn, api_id, name, "Turkey")


def test_name_matching_across_sources(conn):
    _seed_api_teams(conn)
    ids = {
        n: aliases.find_or_create(conn, "football_data_uk", n, n, "Turkey")
        for n in ("Fenerbahce", "Karagumruk", "Amedspor", "Galatasaray")
    }
    api = {
        n: aliases.lookup(conn, "api_football", i)
        for n, i in (("Fenerbahce", 611), ("Karagumruk", 66), ("Amedspor", 58), ("Galatasaray", 645))
    }
    assert ids == api
    # ayni ulkede bilinmeyen takim yeni takim olur, var olana yapistirilmaz
    new = aliases.find_or_create(conn, "football_data_uk", "Kocaelispor", "Kocaelispor", "Turkey")
    assert new not in ids.values()


def test_load_rows_dedup_and_closing_odds(conn, monkeypatch):
    _seed_api_teams(conn)
    monkeypatch.setattr(fs, "_download", lambda *a, **k: FD_CSV)
    real = fs.config.settings()
    fd = {
        "seasons_back": 0,
        "refresh_hours": 1,
        "divisions": {"T1": [203, "Turkey", "Süper Lig"]},
        "extra": {},
    }
    monkeypatch.setattr(fs.config, "settings", lambda: {**real, "free_sources": {"football_data_uk": fd}})
    monkeypatch.setattr(fs, "season_start", lambda today=None: 2026)
    # ayni mac API-Football'dan zaten gelmis olsun (saat farki 0)
    store.upsert_fixture(
        conn,
        make_fixture(
            fid=9,
            date="2026-08-08T18:00:00+00:00",
            status="FT",
            home=(66, "Fatih Karagümrük"),
            away=(611, "Fenerbahçe"),
            goals=(1, 2),
        ),
    )
    assert fs.load_football_data_uk(conn) == {"T1-2026": 1}  # biri tekrar, biri yeni
    assert conn.execute("SELECT count(*) FROM matches").fetchone()[0] == 2
    xg = conn.execute("SELECT home_xg, away_xg FROM matches WHERE api_id = 9").fetchone()
    assert tuple(xg) == (0.9, 1.8)
    st = conn.execute(
        "SELECT home_ht, away_ht, home_sot, away_sot, home_red, away_red FROM matches WHERE api_id = 9"
    )
    assert tuple(st.fetchone()) == (0, 1, 3, 6, 1, 0)
    pin = conn.execute(
        "SELECT outcome, price FROM odds WHERE bookmaker = 'Pinnacle' ORDER BY outcome"
    ).fetchall()
    assert [tuple(r) for r in pin][:3] == [("Away", 1.8), ("Away", 13.0), ("Draw", 3.9)]
    assert fs.load_football_data_uk(conn) == {"T1-2026": 0}  # ikinci yukleme bir sey eklemez


def test_kickoff_uk_time_to_utc():
    assert fs._kickoff("08/08/2026", "19:00") == "2026-08-08T18:00:00+00:00"  # BST = UTC+1
    assert fs._kickoff("10/01/23", "19:00") == "2023-01-10T19:00:00+00:00"


def test_international(conn, monkeypatch):
    monkeypatch.setattr(fs, "_download", lambda *a, **k: INTL_CSV)
    assert fs.load_international(conn) == {"new": 1, "known": 0}
    m = conn.execute("SELECT competition, neutral, home_goals FROM matches").fetchone()
    assert tuple(m) == (4, 1, 3)
    # API-Football'daki 'Türkiye' adi ayni milli takima baglanir, kulup takimina degil
    tid = aliases.ensure_api_football_team(conn, 777, "Türkiye", None, national=True)
    assert tid == aliases.lookup(conn, "intl", "Turkey")


def test_uefa_team_without_country_links_to_league_team(conn):
    fd = aliases.find_or_create(conn, "football_data_uk", "Arsenal", "Arsenal", "England")
    assert aliases.ensure_api_football_team(conn, 42, "Arsenal", None) == fd  # UEFA maci: ulke yok


def test_merge_moves_matches(conn):
    # yaml'daki elle esleme sayesinde 'Man City' dogrudan 'Manchester City' olarak eslesir
    assert aliases.find_or_create(conn, "football_data_uk", "Man City", "x", "England") == (
        aliases.ensure_api_football_team(conn, 50, "Manchester City", None)
    )
    keep = aliases.find_or_create(conn, "football_data_uk", "Wolves", "Wolves", "England")
    drop = aliases.ensure_api_football_team(conn, 51, "Wolverhampton Wanderers", None)
    other = aliases.find_or_create(conn, "football_data_uk", "Chelsea", "Chelsea", "England")
    fs.store_match(conn, 39, 2024, "2024-09-01T15:00:00+00:00", drop, other, 1, 0, "x")
    aliases.merge(conn, keep, drop)
    assert conn.execute("SELECT home_team_id FROM matches").fetchone()[0] == keep
    assert aliases.lookup(conn, "api_football", 51) == keep  # silinen takimin adlari tasinir


def test_football_data_org_champions_league(conn, monkeypatch):
    import json

    teams = {
        "teams": [
            {"id": 1, "name": "Galatasaray SK", "area": {"name": "Turkey"}},
            {"id": 2, "name": "FC Barcelona", "area": {"name": "Spain"}},
        ]
    }
    match = {
        "season": {"startDate": "2026-09-01"},
        "stage": "LEAGUE_STAGE",
        "matchday": 7,
        "homeTeam": {"id": 1, "name": "Galatasaray SK"},
        "awayTeam": {"id": 2, "name": "FC Barcelona"},
    }
    games = {
        "matches": [
            {
                **match,
                "utcDate": "2026-10-01T19:00:00Z",
                "status": "FINISHED",
                "score": {"fullTime": {"home": 2, "away": 1}, "regularTime": None},
            },
            {
                **match,
                "utcDate": "2027-01-20T20:00:00Z",
                "status": "TIMED",
                "score": {"fullTime": {"home": None, "away": None}},
            },
        ]
    }
    monkeypatch.setattr(fs, "_download", lambda url, *a, **k: json.dumps(teams if "teams" in url else games))
    monkeypatch.delenv("FOOTBALL_DATA_ORG_KEY", raising=False)
    assert fs.load_football_data_org(conn) == {}  # anahtar yoksa istek yok
    monkeypatch.setenv("FOOTBALL_DATA_ORG_KEY", "x")
    assert fs.load_football_data_org(conn) == {"CL": 2}
    rows = conn.execute("SELECT round, home_goals, status FROM matches ORDER BY kickoff_utc").fetchall()
    assert [tuple(r) for r in rows] == [("League Stage - 7", 2, "FT"), ("League Stage - 7", None, "NS")]
    assert fs.load_football_data_org(conn) == {"CL": 0}  # ikinci yukleme tekrar eklemez


def test_odds_api_links_existing_teams_and_stores_odds(conn, monkeypatch):
    import json

    gs = aliases.find_or_create(conn, "football_data_uk", "Galatasaray", "Galatasaray", "Turkey")
    fb = aliases.find_or_create(conn, "football_data_uk", "Fenerbahce", "Fenerbahçe", "Turkey")
    ev = {
        "commence_time": "2099-01-20T20:00:00Z",
        "home_team": "Galatasaray",
        "away_team": "Fenerbahce",
        "bookmakers": [
            {
                "title": "Pinnacle",
                "last_update": "2099-01-19T10:00:00Z",
                "markets": [
                    {
                        "key": "h2h",
                        "outcomes": [
                            {"name": "Galatasaray", "price": 2.0},
                            {"name": "Draw", "price": 3.5},
                            {"name": "Fenerbahce", "price": 3.8},
                        ],
                    },
                    {
                        "key": "totals",
                        "outcomes": [
                            {"name": "Over", "price": 1.9, "point": 2.5},
                            {"name": "Under", "price": 1.95, "point": 2.5},
                        ],
                    },
                ],
            }
        ],
    }
    unknown = {**ev, "home_team": "Bilinmeyen FK", "bookmakers": []}
    monkeypatch.setattr(fs, "ODDS_SPORTS", {"soccer_uefa_europa_league": 3})
    monkeypatch.setattr(fs, "_download", lambda *a, **k: json.dumps([ev, unknown]))
    monkeypatch.setenv("ODDS_API_KEY", "x")
    r = fs.load_odds_api(conn)
    assert r["fikstur"] == 1 and r["oran"] == 5 and r["eslesmeyen"] == ["Bilinmeyen FK"]
    m = conn.execute("SELECT competition, home_team_id, away_team_id, status FROM matches").fetchone()
    assert tuple(m) == (3, gs, fb, "NS")
    assert conn.execute("SELECT count(*) FROM teams").fetchone()[0] == 2  # yeni takim acilmadi
    assert fs.load_odds_api(conn)["oran"] == 0  # ayni oran ikinci kez yazilmaz


def test_odds_scores_fill_results_only_when_needed(conn, monkeypatch):
    import json
    from datetime import UTC, datetime, timedelta

    gs = aliases.find_or_create(conn, "football_data_uk", "Galatasaray", "Galatasaray", "Turkey")
    fb = aliases.find_or_create(conn, "football_data_uk", "Fenerbahce", "Fenerbahçe", "Turkey")
    ko = (datetime.now(UTC) - timedelta(days=1)).replace(microsecond=0)
    calls = []
    ev = {
        "commence_time": ko.isoformat().replace("+00:00", "Z"),
        "completed": True,
        "home_team": "Galatasaray",
        "away_team": "Fenerbahce",
        "scores": [{"name": "Galatasaray", "score": "2"}, {"name": "Fenerbahce", "score": "1"}],
    }
    monkeypatch.setattr(fs, "ODDS_SPORTS", {"soccer_uefa_europa_league": 3})
    monkeypatch.setattr(fs, "_download", lambda *a, **k: calls.append(a[0]) or json.dumps([ev]))
    monkeypatch.setenv("ODDS_API_KEY", "x")
    assert fs.load_odds_scores(conn)["sonuc"] == 0 and not calls  # sonucu eksik mac yok: istek yok
    conn.execute(
        "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (3, 2026, 'League Stage', ?, ?, ?, 'NS')",
        (ko.isoformat(), gs, fb),
    )
    assert fs.load_odds_scores(conn)["sonuc"] == 1 and len(calls) == 1
    row = conn.execute("SELECT home_goals, away_goals, status FROM matches").fetchone()
    assert tuple(row) == (2, 1, "FT")


def test_blocked_site_page_is_not_cached_as_data(conn, monkeypatch, tmp_path):
    """Erisim engelinde gelen HTML sayfasi veri sayilmaz ve onbellege girmez."""

    class Resp:
        status_code, ok = 200, True
        content = b"<!DOCTYPE html><html><body>Bu siteye erisim engellenmistir</body></html>"

    monkeypatch.setattr(fs.config, "RAW_DIR", tmp_path)
    monkeypatch.setattr(fs.requests, "get", lambda *a, **k: Resp())
    with pytest.raises(RuntimeError, match="web sayfası"):
        fs._download("https://example.invalid/T1.csv", "T1_2526.csv", None, conn, "football_data_uk")
    assert not (tmp_path / "football_data_uk" / "T1_2526.csv").exists()
    cached = tmp_path / "football_data_uk" / "T1_2425.csv"  # eski surumun kaydettigi engel sayfasi silinir
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(Resp.content)
    Resp.content = b"Div,Date,HomeTeam\nT1,01/01/2025,A\n"
    assert fs._download(
        "https://example.invalid/T1.csv", "T1_2425.csv", None, conn, "football_data_uk"
    ).startswith("Div")


def test_free_job_reports_errors_without_urls(conn, monkeypatch, tmp_path):
    from matchsim.ingest import scheduler

    def boom(conn):
        raise fs.requests.ConnectionError("https://site/?apiKey=GIZLI")

    for name in (
        "load_football_data_uk",
        "load_international",
        "load_fixtures",
        "load_football_data_org",
        "load_odds_api",
        "load_odds_scores",
    ):
        monkeypatch.setattr(fs, name, boom)
    monkeypatch.setattr(scheduler, "LAST_FREE_JOB", tmp_path / "son.json")
    rep = scheduler.free_job(conn)
    assert rep["kulup"] == "HATA: ConnectionError" and "GIZLI" not in (tmp_path / "son.json").read_text()


def test_ssl_error_explains_without_key(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(fs.config, "RAW_DIR", tmp_path)

    def bad_cert(*a, **k):
        raise fs.requests.exceptions.SSLError("cert verify failed https://x/?apiKey=GIZLI")

    monkeypatch.setattr(fs.requests, "get", bad_cert)
    monkeypatch.setattr(fs.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("195.175.254.2", 443))])
    with pytest.raises(RuntimeError) as e:
        fs._download("https://www.example.com/a.csv?apiKey=GIZLI", "a.csv", 1, conn, "fdu")
    msg = str(e.value)
    assert "www.example.com" in msg and "195.175.254.2" in msg and "DNS" in msg and "GIZLI" not in msg


def test_beyondelo_pages_results_ratings_and_unmatched(conn, monkeypatch):
    import json

    gs = aliases.find_or_create(conn, "football_data_uk", "Galatasaray", "Galatasaray", "Turkey")
    fb = aliases.find_or_create(conn, "football_data_uk", "Fenerbahce", "Fenerbahçe", "Turkey")
    aliases.find_or_create(conn, "football_data_uk", "Kasimpasa", "Kasimpasa", "Turkey")
    conn.execute(  # Turkiye'nin lig verisi var: benzer adli takim varken yeni takim acilmaz
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, home_goals,"
        " away_goals) VALUES (203, 2026, '2026-09-01T17:00:00+00:00', ?, ?, 1, 1)",
        (gs, fb),
    )
    conn.execute(  # football-data.org'dan gelmis, sonucu henuz yok: guncellenir, ikinci kayit acilmaz
        "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (3, 2026, 'League Stage - 1', '2026-10-02T16:45:00+00:00', ?, ?, 'NS')",
        (fb, gs),
    )

    def match(home, away, day, hs, as_, stage="League Phase", md=1):
        return {
            "date": day,
            "stage": stage,
            "matchday": md,
            "home": home,
            "away": away,
            "home_score": hs,
            "away_score": as_,
            "home_elo_before": 1800,
            "away_elo_before": 1700,
        }

    pages = {
        1: [
            match("Galatasaray", "Fenerbahce", "2026-11-06", 2, 1, md=4),
            match("Fenerbahce", "Galatasaray", "2026-10-02", 0, 0),
        ],
        2: [
            match("Kizilyildiz", "Galatasaray", "2026-12-11", 1, 1, md=6),
            match("Uzak Kulup", "Kasimpasa Istanbul", "2026-12-11", 2, 2, md=6),
        ],
    }
    csv_text = (
        "rank,country_rank,slug,name,country_code,elo,rd,hfa,is_ranked,last_match_date,as_of\n"
        "1,1,gs,Galatasaray,TUR,1833,70,40,true,2026-12-08,2026-12-12\n"
        "2,1,kz,Kizilyildiz,SRB,1650,70,40,true,2026-12-11,2026-12-12\n"
        "3,2,ks,Kasimpasa Istanbul,TUR,1400,70,40,true,2026-12-11,2026-12-12\n"
    )
    calls = []

    def fake(url, name, *a, **k):
        calls.append((url, a[-1]))
        if "club-ratings" in url:
            return csv_text
        page = int(url.split("page=")[1].split("&")[0])
        comp = url.split("competition=")[1].split("&")[0]
        rows = pages[page] if comp == "uel" else []
        meta = {"total": 4 if comp == "uel" else 0, "page": page, "per_page": 2 if comp == "uel" else 100}
        return json.dumps({"data": rows, "meta": meta})

    monkeypatch.setattr(fs, "_download", fake)
    monkeypatch.setattr(fs, "season_start", lambda *a: 2026)
    monkeypatch.delenv("BEYONDELO_KEY", raising=False)
    assert fs.load_beyondelo(conn) == {} and not calls  # anahtar yoksa istek yok
    monkeypatch.setenv("BEYONDELO_KEY", "x")
    out = fs.load_beyondelo(conn)
    # Sirbistan'da benzer takim yok: yeni takim acildi; Kasimpasa'ya benzeyen ad elle eslenir, listelenir
    assert (out["sonuc"], out["yeni_takim"], out["eslesmeyen"]) == (
        3,
        1,
        ["Kasimpasa Istanbul", "Uzak Kulup"],
    )
    assert all(h == {"X-API-Key": "x"} for _, h in calls) and len(calls) == 5  # puanlar + uel 2 + ucl + uecl
    rows = conn.execute(
        "SELECT round, kickoff_utc, home_team_id, home_goals, away_goals, source FROM matches"
        " WHERE competition = 3 ORDER BY kickoff_utc"
    ).fetchall()
    kz = conn.execute("SELECT id FROM teams WHERE name = 'Kizilyildiz'").fetchone()[0]
    assert [tuple(r) for r in rows] == [
        ("League Stage - 1", "2026-10-02T16:45:00+00:00", fb, 0, 0, None),
        ("League Stage - 4", "2026-11-06T23:00:00+00:00", gs, 2, 1, "beyondelo"),
        ("League Stage - 6", "2026-12-11T23:00:00+00:00", kz, 1, 1, "beyondelo"),
    ]
    elo = dict(conn.execute("SELECT date, elo FROM elo WHERE team_id = ? AND source = 'beyondelo'", (gs,)))
    assert elo["2026-11-05"] == 1800 and elo["2026-12-12"] == 1833  # mac oncesi puan bir gun once tarihli


def test_football_data_org_links_league_teams_for_crests(conn, monkeypatch):
    import json

    from matchsim import service

    team = conn.execute("INSERT INTO teams (name, country) VALUES ('Man United', 'England')").lastrowid
    other = conn.execute("INSERT INTO teams (name, country) VALUES ('Everton', 'England')").lastrowid
    conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status, source)"
        " VALUES (39, ?, '2026-10-01T19:00:00+00:00', ?, ?, 'FT', 'football_data_uk')",
        (fs.season_start(), team, other),
    )
    teams = {"teams": [{"id": 66, "name": "Manchester United FC", "shortName": "Man United"}]}
    monkeypatch.setattr(fs, "_download", lambda url, *a, **k: json.dumps(teams) if "/PL/" in url else "{}")
    monkeypatch.setattr(fs.time, "sleep", lambda s: None)
    monkeypatch.setenv("FOOTBALL_DATA_ORG_KEY", "x")
    assert fs.load_football_data_org(conn)["arma"] == 1
    assert service.team_info(conn, team)["crest_id"] == 66
    assert service.team_info(conn, other)["crest_id"] is None
