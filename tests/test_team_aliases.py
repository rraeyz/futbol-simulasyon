"""Takim isim normalizasyonu, team_variants cift yonlu eslemesi ve yanlis eslesme korumalari."""

import pytest

from matchsim.db import aliases
from matchsim.ingest import free_sources as fs

ALL_SOURCES = ("espn", "odds_api", "beyondelo", "whoscored", "fbref", "understat")


def _insert_team(conn, name: str, country: str | None) -> int:
    return conn.execute("INSERT INTO teams (name, country) VALUES (?, ?)", (name, country)).lastrowid


def test_normalize_european_letters_apostrophes_and_ampersand():
    assert aliases.normalize("FK Bodø/Glimt") == "bodo glimt"
    assert aliases.normalize("F.C. København") == "kobenhavn"
    assert aliases.normalize("Widzew Łódź") == "widzew lodz"
    assert aliases.normalize("Jagiellonia Białystok") == "jagiellonia bialystok"
    assert aliases.normalize("Preußen Münster") == "preussen munster"
    assert aliases.normalize("Næstved") == "naestved"
    assert aliases.normalize("Cœur") == "coeur"
    assert aliases.normalize("Đorđe") == "dorde"

    assert aliases.normalize("Brighton & Hove Albion") == aliases.normalize("Brighton and Hove Albion")
    assert aliases.normalize("Hapoel Be'er Sheva") == "hapoel beer sheva"
    assert aliases.normalize("Hapoel Be’er Sheva") == "hapoel beer sheva"
    assert aliases.normalize("M'gladbach") == "mgladbach"
    assert aliases.normalize("Inter Club d'Escaldes") == aliases.normalize("Inter D'Escaldes")
    assert aliases._key("Cote d'Ivoire") == "ivory coast"


def test_manual_name_reads_team_variants_across_all_sources():
    for source in ALL_SOURCES:
        assert aliases._manual_name(source, "FC Cologne") is not None
        assert aliases._manual_name(source, "1. FC Köln") is not None
        assert aliases._manual_name(source, "Brighton & Hove Albion") == "Brighton"
        assert aliases._manual_name(source, "Brighton and Hove Albion") == "Brighton"
        assert aliases._manual_name(source, "Hapoel Be'er Sheva") is not None
        assert aliases._manual_name(source, "Inter Club d'Escaldes") == "Inter Escaldes"
        assert aliases._manual_name(source, "Sparta Prague") is not None
        assert aliases._manual_name(source, "Sparta Praha") is not None
        assert aliases._manual_name(source, "FC Bayern München") is not None
        assert aliases._manual_name(source, "Real Madrid CF") == "Real Madrid"


@pytest.mark.parametrize(
    ("canonical", "country", "variants"),
    [
        ("Atletico Madrid", "Spain", ["Atlético Madrid", "Atletico Madrid", "Club Atlético de Madrid"]),
        ("Sparta Praha", "Czech Republic", ["Sparta Praha", "Sparta Prague", "AC Sparta Praha"]),
        ("Brighton", "England", ["Brighton", "Brighton & Hove Albion", "Brighton and Hove Albion"]),
        (
            "H. Beer-Sheva",
            "Israel",
            ["H. Beer-Sheva", "Hapoel Be'er Sheva", "Hapoel Be'er", "Hapoel Beer Sheva"],
        ),
        (
            "Inter Escaldes",
            "Andorra",
            ["Inter Escaldes", "Inter Club d'Escaldes", "Inter D'Escaldes"],
        ),
        ("Real Madrid", "Spain", ["Real Madrid", "Real Madrid CF"]),
        ("Barcelona", "Spain", ["Barcelona", "FC Barcelona"]),
        ("Manchester City", "England", ["Manchester City", "Manchester City FC"]),
        ("Aston Villa", "England", ["Aston Villa", "Aston Villa FC"]),
        ("1. FC Köln", "Germany", ["1. FC Köln", "FC Cologne", "FC Koln"]),
        ("Bayern Munich", "Germany", ["Bayern Munich", "FC Bayern München", "Bayern München"]),
    ],
)
def test_ten_club_groups_resolve_to_single_team_across_all_sources(conn, canonical, country, variants):
    tid = _insert_team(conn, canonical, country)
    # Inter Escaldes testinde Italyan Inter'in varligi yanlis eslesme yaratmamali
    if canonical == "Inter Escaldes":
        _insert_team(conn, "Inter", "Italy")
    if canonical == "Sparta Praha":
        _insert_team(conn, "SK Slavia Praha", "Czech Republic")

    for source in ALL_SOURCES:
        for variant in variants:
            # Her varyanti onceki aliaslar olmadan soguk olarak da dogrula
            conn.execute("DELETE FROM team_aliases")
            resolved = fs._resolve_team(conn, variant, source=source)
            assert resolved == tid, f"{source}: {variant!r} -> {resolved} != {tid} ({canonical})"


def test_fc_cologne_resolves_when_db_has_fc_koln(conn):
    tid = _insert_team(conn, "FC Koln", "Germany")
    for source in ALL_SOURCES:
        assert fs._resolve_team(conn, "FC Cologne", source=source) == tid
        assert fs._resolve_team(conn, "1. FC Köln", source=source) == tid


def test_espn_missing_25_clubs_resolve_cleanly(conn):
    clubs = [
        ("Inter", "Italy", "Internazionale"),
        ("Rennes", "France", "Stade Rennais"),
        ("La Coruna", "Spain", "Deportivo"),
        ("Hull", "England", "Hull City"),
        ("Ajax", "Netherlands", "Ajax Amsterdam"),
        ("Gent", "Belgium", "KAA Gent"),
        ("Genk", "Belgium", "Racing Genk"),
        ("Charleroi", "Belgium", "Royal Charleroi SC"),
        ("St. Truiden", "Belgium", "Sint-Truidense"),
        ("SK Slavia Praha", "Czech Republic", "Slavia Prague"),
        ("Omonia", "Cyprus", "Omonia Nicosia"),
        ("FC Copenhagen", "Denmark", "F.C. København"),
        ("Aarhus", "Denmark", "AGF"),
        ("Borac Banja Luka", "Bosnia and Herzegovina", "Borac Banja Luka"),
        ("Iberia 1999", "Georgia", "Iberia 1999"),
    ]
    ids = {canonical: _insert_team(conn, canonical, country) for canonical, country, _ in clubs}
    for canonical, _, espn_name in clubs:
        assert fs._resolve_team(conn, espn_name, source="espn") == ids[canonical], (
            f"ESPN {espn_name!r} -> {canonical!r} eslesmedi"
        )


def test_contains_rejects_distinct_club_tokens():
    assert aliases._contains("karagumruk", "fatih karagumruk")
    assert aliases._contains("kasimpasa", "kasimpasa istanbul")
    assert not aliases._contains("inter", "inter escaldes")
    assert not aliases._contains("inter", "inter turku")
    assert not aliases._contains("dundee", "dundee utd")
    assert not aliases._contains("dundee", "dundee united")
    assert not aliases._contains("tokyo", "tokyo verdy")
    assert not aliases._contains("independiente", "independiente rivadavia")
    assert not aliases._contains("lausanne", "lausanne ouchy")
    assert not aliases._contains("zalgiris", "kauno zalgiris")
    assert not aliases._contains("u craiova", "u craiova 1948")
    assert not aliases._contains("barcelona", "barcelona b")
    assert not aliases._contains("manchester", "manchester city")


def test_distinct_clubs_never_cross_resolve(conn):
    inter = _insert_team(conn, "Inter", "Italy")
    inter_esc = _insert_team(conn, "Inter Escaldes", "Andorra")
    dundee = _insert_team(conn, "Dundee", "Scotland")
    dundee_utd = _insert_team(conn, "Dundee Utd", "Scotland")
    fc_tokyo = _insert_team(conn, "FC Tokyo", "Japan")
    tokyo_verdy = _insert_team(conn, "Tokyo Verdy", "Japan")
    slavia = _insert_team(conn, "SK Slavia Praha", "Czech Republic")
    sparta = _insert_team(conn, "Sparta Praha", "Czech Republic")

    assert fs._resolve_team(conn, "Inter", source="beyondelo") == inter
    assert fs._resolve_team(conn, "Inter Escaldes", source="beyondelo") == inter_esc
    assert fs._resolve_team(conn, "Inter Turku", source="beyondelo") is None
    assert fs._resolve_team(conn, "Dundee", source="football_data_uk") == dundee
    assert fs._resolve_team(conn, "Dundee United", source="football_data_uk") != dundee
    assert fs._resolve_team(conn, "Dundee Utd", source="football_data_uk") == dundee_utd
    assert fs._resolve_team(conn, "FC Tokyo", source="espn") == fc_tokyo
    assert fs._resolve_team(conn, "Tokyo Verdy", source="espn") == tokyo_verdy
    assert fs._resolve_team(conn, "Slavia Prague", source="espn") == slavia
    assert fs._resolve_team(conn, "Sparta Prague", source="espn") == sparta


def test_resolve_team_blocks_second_fuzzy_alias_for_same_source_and_wrong_country(conn):
    # Ayni kaynakta zaten bir takma adi olan takima bulanik ikinci farkli kulup baglanamaz
    inter = _insert_team(conn, "Inter", "Italy")
    aliases.add(conn, inter, "beyondelo", "Inter")
    assert fs._resolve_team(conn, "Inter Milanoo", source="beyondelo") is None

    # Ulke biliniyorsa farkli ulkedeki takima bulanik esleme yapilmaz
    _insert_team(conn, "Dinamo", "Croatia")
    assert fs._resolve_team(conn, "Dinamo Minsk", source="beyondelo", country="Belarus") is None


def test_beyondelo_creates_sparta_praha_despite_slavia_praha(conn):
    slavia = _insert_team(conn, "SK Slavia Praha", "Czech Republic")
    dundee = _insert_team(conn, "Dundee", "Scotland")
    kasimpasa = _insert_team(conn, "Kasimpasa", "Turkey")
    galatasaray = _insert_team(conn, "Galatasaray", "Turkey")
    assert galatasaray

    ratings = {
        "Sparta Praha": ("CZE", 1620.0, "2026-12-12"),
        "Dundee Utd": ("SCO", 1420.0, "2026-12-12"),
        "Kasimpasa Istanbul": ("TUR", 1400.0, "2026-12-12"),
        "Galatasary": ("TUR", 1800.0, "2026-12-12"),
    }

    sparta = fs._beyondelo_team(conn, "Sparta Praha", ratings, [])
    assert sparta is not None and sparta != slavia

    dundee_utd = fs._beyondelo_team(conn, "Dundee Utd", ratings, [])
    assert dundee_utd is not None and dundee_utd != dundee

    # Ayni ilk kelimeli belirsiz turev veya >=0.90 yazim hatasi hala engellenir
    assert fs._beyondelo_team(conn, "Kasimpasa Istanbul", ratings, []) is None
    assert fs._beyondelo_team(conn, "Galatasary", ratings, []) is None
    assert kasimpasa
