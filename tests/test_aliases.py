import pytest

from matchsim.db import aliases
from matchsim.db.aliases import UnmatchedTeamsError


def test_normalize_turkish_and_suffixes():
    assert aliases.normalize("Fenerbahçe") == "fenerbahce"
    assert aliases.normalize("İstanbul Başakşehir FK") == "istanbul basaksehir"
    assert aliases.normalize("Gaziantep F.K.") == "gaziantep"
    assert aliases.normalize("Beşiktaş JK") == aliases.normalize("Besiktas")


@pytest.fixture
def teams(conn):
    ids = {
        n: aliases.ensure_api_football_team(conn, i, n, "Turkey")
        for i, n in [(611, "Fenerbahçe"), (645, "Galatasaray"), (549, "Beşiktaş")]
    }
    conn.commit()
    return ids


def test_resolve_matches_and_stores_alias(conn, teams):
    out = aliases.resolve(conn, "clubelo", ["Fenerbahce", "Besiktas"])
    assert out == {"Fenerbahce": teams["Fenerbahçe"], "Besiktas": teams["Beşiktaş"]}
    assert aliases.lookup(conn, "clubelo", "Fenerbahce") == teams["Fenerbahçe"]


def test_unmatched_is_error_never_null(conn, teams):
    with pytest.raises(UnmatchedTeamsError) as e:
        aliases.resolve(conn, "clubelo", ["Fenerbahce", "Rizespor", "Galatasray"])
    assert set(e.value.unmatched) == {"Rizespor", "Galatasray"}
    assert e.value.unmatched["Galatasray"] == ["galatasaray"]  # oneri, otomatik esleme degil
    # hata varsa hicbir alias yazilmaz
    assert aliases.lookup(conn, "clubelo", "Fenerbahce") is None


def test_manual_mapping(conn, teams, tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("clubelo:\n  Rizespor: 645\n", encoding="utf-8")
    aliases.load_manual(conn, f)
    assert aliases.resolve(conn, "clubelo", ["Rizespor"]) == {"Rizespor": teams["Galatasaray"]}
    f.write_text("clubelo:\n  X: 999999\n", encoding="utf-8")
    with pytest.raises(LookupError):
        aliases.load_manual(conn, f)


def test_unique_source_key(conn, teams):
    aliases.add(conn, teams["Galatasaray"], "odds", "GS")
    aliases.add(conn, teams["Fenerbahçe"], "odds", "GS")  # ayni anahtar ikinci takima baglanamaz
    assert aliases.lookup(conn, "odds", "GS") == teams["Galatasaray"]


def test_contains_allows_one_extra_word_only():
    from matchsim.db.aliases import _contains

    assert _contains("karagumruk", "fatih karagumruk")
    assert not _contains("lincoln", "lincoln red imps")  # Lincoln City != Lincoln Red Imps


def test_migrate_drops_loose_alias_and_its_uefa_matches(conn):
    from matchsim.db import aliases, repo

    lincoln = aliases.find_or_create(conn, "football_data_uk", "Lincoln", "Lincoln", "England")
    other = aliases.find_or_create(conn, "football_data_uk", "Celje", "Celje", "Slovenia")
    aliases.add(conn, lincoln, "odds_api", "Lincoln Red Imps FC")  # eski surumun yanlis eslemesi
    conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, source)"
        " VALUES (848, 2026, '2026-12-17T17:45:00+00:00', ?, ?, 'odds_api')",
        (lincoln, other),
    )
    repo.migrate(conn)
    assert aliases.lookup(conn, "odds_api", "Lincoln Red Imps FC") is None
    assert conn.execute("SELECT count(*) FROM matches WHERE competition = 848").fetchone()[0] == 0


def test_page_opens_while_collector_holds_write_lock(tmp_path):
    from matchsim.db import repo

    db = tmp_path / "kilit.sqlite"
    writer = repo.connect(db)
    writer.execute("INSERT INTO teams (name, country) VALUES ('Yazan', 'Turkey')")  # commit edilmedi
    reader = repo.connect(db)  # eskiden gocte UPDATE deneyip 'database is locked' veriyordu
    assert reader.execute("SELECT count(*) FROM teams").fetchone()[0] == 0
    writer.commit()
    assert reader.execute("SELECT count(*) FROM teams").fetchone()[0] == 1
