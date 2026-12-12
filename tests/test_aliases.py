import pytest

from matchsim.db import aliases
from matchsim.db.aliases import UnmatchedTeamsError


def test_normalize_turkish_and_suffixes():
    assert aliases.normalize("Fenerbahçe") == "fenerbahce"
    assert aliases.normalize("İstanbul Başakşehir FK") == "istanbul basaksehir"
    assert aliases.normalize("Gaziantep F.K.") == "gaziantep"
    assert aliases.normalize("Beşiktaş JK") == aliases.normalize("Besiktas")
    assert aliases.normalize("Club Atlético de Madrid") == aliases.normalize("Atlético Madrid")
    assert aliases.normalize("1. FC Köln") == aliases.normalize("Köln")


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


def _team(conn, name, country):
    return conn.execute("INSERT INTO teams (name, country) VALUES (?, ?)", (name, country)).lastrowid


def _match(conn, home, away, ko, goals=(None, None), source="x"):
    return conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, home_goals,"
        " away_goals, source) VALUES (2, 2026, ?, ?, ?, ?, ?, ?)",
        (ko, home, away, *goals, source),
    ).lastrowid


def test_merge_duplicates_joins_same_club_and_its_matches(conn):
    from matchsim.ingest import free_sources as fs

    atm = _team(conn, "Atletico Madrid", "Spain")
    atm2 = _team(conn, "Atlético Madrid", None)  # UEFA macindan ulkesiz acilmis ikinci kayit
    sparta = _team(conn, "Sparta Praha", "Czech Republic")
    sparta2 = _team(conn, "Sparta Prague", "Czech Republic")  # elle eslemede ayni kulup
    other = _team(conn, "Arsenal", "England")
    athletic = _team(conn, "Athletic Club", "Spain")  # farkli kulup: dokunulmaz
    _match(conn, atm, other, "2026-12-09T20:00:00+00:00", (2, 1))
    m1 = _match(conn, atm, other, "2026-01-10T20:00:00+00:00")
    m2 = _match(conn, atm2, other, "2026-01-10T21:00:00+00:00", (1, 0))
    sim = conn.execute(
        "INSERT INTO simulations (created_at_utc, home_team_id, away_team_id, match_id, kickoff_utc,"
        " result_json)"
        " VALUES ('2026-01-01', ?, ?, ?, '2026-01-10T20:00:00+00:00', '{}')",
        (atm2, other, m2),
    ).lastrowid
    aliases.add(conn, atm2, "odds_api", "Atlético Madrid")
    assert aliases.merge_duplicates(conn) == 2
    names = {r[0] for r in conn.execute("SELECT name FROM teams")}
    assert names == {"Atletico Madrid", "Sparta Praha", "Arsenal", "Athletic Club"}
    assert aliases.lookup(conn, "odds_api", "Atlético Madrid") == atm
    # ayni mac tek kayitta, sonuc ikinci kayittan alindi; simulasyon baglantisi tasindi
    rows = conn.execute(
        "SELECT id, home_goals, away_goals FROM matches WHERE kickoff_utc LIKE '2026-01-10%'"
    ).fetchall()
    assert [tuple(r) for r in rows] == [(m1, 1, 0)]
    assert conn.execute("SELECT match_id FROM simulations WHERE id = ?", (sim,)).fetchone()[0] == m1
    assert fs._resolve_team(conn, "Sparta Prague") == sparta
    assert fs._resolve_team(conn, "Brighton and Hove Albion") is None  # takim yok: uydurma yok
    brighton = _team(conn, "Brighton", "England")
    assert fs._resolve_team(conn, "Brighton and Hove Albion") == brighton
    assert athletic and sparta2


def test_merge_duplicates_keeps_both_locked_matches(conn):
    a, a2, b = (
        _team(conn, "Inter Escaldes", "Andorra"),
        _team(conn, "Inter Escaldes", "Andorra"),
        _team(conn, "Arsenal", "England"),
    )
    ids = [_match(conn, a, b, "2026-08-01T18:00:00+00:00"), _match(conn, a2, b, "2026-08-01T18:00:00+00:00")]
    for mid in ids:
        conn.execute(
            "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, locked)"
            " VALUES (?, 'v', '2026-07-31', 1, 1)",
            (mid,),
        )
    aliases.merge_duplicates(conn)
    assert conn.execute("SELECT count(*) FROM teams WHERE name = 'Inter Escaldes'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM matches").fetchone()[0] == 2  # dondurulmus tahmin silinmez
