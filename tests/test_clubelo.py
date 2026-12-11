from datetime import date

from matchsim.ingest.providers import clubelo

CSV = (
    b"Rank,Club,Country,Level,Elo,From,To\n"
    b"1,Bayern,GER,1,1985.3,2026-12-08,2026-12-12\n"
    b"60,Galatasaray,TUR,1,1750.1,2026-12-08,2026-12-12\n"
    b"None,Bodrumspor,TUR,2,1350.0,2026-12-08,2026-12-12\n"
)


def test_parse():
    rows = clubelo.parse(CSV)
    assert [r["club"] for r in rows] == ["Bayern", "Galatasaray", "Bodrumspor"]
    assert rows[1] == {
        "club": "Galatasaray",
        "country": "TUR",
        "level": 1,
        "elo": 1750.1,
        "from": "2026-12-08",
        "to": "2026-12-12",
    }


def test_coverage():
    cov = clubelo.coverage(clubelo.parse(CSV), ["Galatasaray", "Palmeiras"])
    assert list(cov["found"]) == ["Galatasaray"] and cov["missing"] == ["Palmeiras"]


def test_store_elo(conn):
    from matchsim.db import aliases

    gs = aliases.ensure_api_football_team(conn, 645, "Galatasaray", "Turkey")
    ids = aliases.resolve(conn, "clubelo", ["Galatasaray"])
    clubelo.store_elo(conn, clubelo.parse(CSV), date(2026, 12, 10), ids)
    assert conn.execute("SELECT team_id, elo FROM elo").fetchall()[0][:] == (gs, 1750.1)
