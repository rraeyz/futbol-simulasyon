"""Adim 2: Veritabani onarim gocu, cift oyuncu tekillestirmesi ve bilesik indeks testleri."""

from matchsim.db import aliases, repo


def _team(conn, name: str, country: str | None = None) -> int:
    return conn.execute(
        "INSERT INTO teams (name, country, national) VALUES (?, ?, 0)",
        (name, country),
    ).lastrowid


def _match(conn, comp: int, home: int, away: int, ko: str, source: str = "beyondelo") -> int:
    return conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, source)"
        " VALUES (?, 2026, ?, ?, ?, ?)",
        (comp, ko, home, away, source),
    ).lastrowid


def test_new_composite_indexes_exist(conn):
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert "idx_odds_closing" in indexes
    assert "idx_players_team_pos" in indexes
    assert conn.execute("PRAGMA user_version").fetchone()[0] >= repo.SCHEMA_VERSION


def test_repair_splits_inter_uecl_and_cross_aliases(conn):
    inter = _team(conn, "Inter", "Italy")
    dundee = _team(conn, "Dundee", "Scotland")
    dundee_utd = _team(conn, "Dundee Utd", "Scotland")
    tokyo_verdy = _team(conn, "Tokyo Verdy", "Japan")
    independiente = _team(conn, "Independiente", "Argentina")
    craiova_1948 = _team(conn, "U Craiova 1948", "Romania")
    univ_craiova = _team(conn, "Univ. Craiova", "Romania")
    lausanne = _team(conn, "Lausanne", "Switzerland")
    kauno = _team(conn, "Kauno Žalgiris", "Lithuania")
    slavia = _team(conn, "SK Slavia Praha", "Czech Republic")
    opp = _team(conn, "Celje", "Slovenia")

    # Bozulmus takma adlar
    aliases.add(conn, inter, "beyondelo", "Inter")
    aliases.add(conn, inter, "beyondelo", "Inter Escaldes")
    aliases.add(conn, inter, "espn", "Inter D'Escaldes")
    aliases.add(conn, inter, "beyondelo", "Inter Turku")
    aliases.add(conn, dundee, "football_data_uk", "Dundee United")
    aliases.add(conn, dundee_utd, "football_data_uk", "Dundee")
    aliases.add(conn, tokyo_verdy, "espn", "FC Tokyo")
    aliases.add(conn, independiente, "espn", "Independiente Rivadavia")
    aliases.add(conn, craiova_1948, "beyondelo", "U. Craiova")
    aliases.add(conn, lausanne, "espn", "Lausanne Ouchy")
    aliases.add(conn, kauno, "beyondelo", "Žalgiris")

    # Inter uzerine yanlis yazilmis 5 UECL maci + 1 gercek UCL maci
    ucl_m = _match(conn, 2, inter, opp, "2026-09-17T19:00:00+00:00")
    uecl_ids = [
        _match(conn, 848, inter, opp, f"2026-10-{1 + i * 7:02d}T17:45:00+00:00") for i in range(5)
    ]
    craiova_uecl = _match(conn, 848, craiova_1948, opp, "2026-10-10T17:45:00+00:00")
    conn.commit()

    stats = aliases.repair_corrupted_merges(conn)
    assert stats["moved_aliases"] >= 9
    assert stats["moved_matches"] == 6

    # Inter Escaldes & Inter Turku ayrildi
    esc_id = aliases.lookup(conn, "beyondelo", "Inter Escaldes")
    assert esc_id is not None and esc_id != inter
    assert aliases.lookup(conn, "espn", "Inter D'Escaldes") == esc_id
    turku_id = aliases.lookup(conn, "beyondelo", "Inter Turku")
    assert turku_id is not None and turku_id not in (inter, esc_id)
    assert aliases.lookup(conn, "beyondelo", "Inter") == inter

    # 5 UECL maci Inter Escaldes'e tasindi, UCL maci Inter'de kaldi
    for mid in uecl_ids:
        h = conn.execute("SELECT home_team_id FROM matches WHERE id = ?", (mid,)).fetchone()[0]
        assert h == esc_id
    assert conn.execute("SELECT home_team_id FROM matches WHERE id = ?", (ucl_m,)).fetchone()[0] == inter

    # Craiova UECL maci Univ. Craiova'ya tasindi
    assert (
        conn.execute("SELECT home_team_id FROM matches WHERE id = ?", (craiova_uecl,)).fetchone()[0]
        == univ_craiova
    )
    assert aliases.lookup(conn, "beyondelo", "U. Craiova") == univ_craiova

    # Capraz Dundee, Tokyo, Independiente, Lausanne, Zalgiris ayrildi
    assert aliases.lookup(conn, "football_data_uk", "Dundee United") == dundee_utd
    assert aliases.lookup(conn, "football_data_uk", "Dundee") == dundee
    assert aliases.lookup(conn, "espn", "FC Tokyo") not in (None, tokyo_verdy)
    assert aliases.lookup(conn, "espn", "Independiente Rivadavia") not in (None, independiente)
    assert aliases.lookup(conn, "espn", "Lausanne Ouchy") not in (None, lausanne)
    assert aliases.lookup(conn, "beyondelo", "Žalgiris") not in (None, kauno)

    # Sparta Praha Cekya takimi olarak acildi ve Slavia'dan bagimsiz
    sparta = conn.execute(
        "SELECT id, country FROM teams WHERE name = 'Sparta Praha'"
    ).fetchone()
    assert sparta is not None and sparta["id"] != slavia and sparta["country"] == "Czech Republic"

    # Idempotent: ikinci calismada sifir degisiklik
    stats2 = aliases.repair_corrupted_merges(conn)
    assert stats2["moved_aliases"] == 0
    assert stats2["moved_matches"] == 0
    assert stats2["created_teams"] == 0


def test_merge_split_koln_teams_across_iso_and_full_country(conn):
    k1 = _team(conn, "1. FC Köln", "Germany")
    k2 = _team(conn, "FC Koln", "DEU")
    opp = _team(conn, "Bayern Munich", "Germany")
    _match(conn, 78, k1, opp, "2026-08-20T13:30:00+00:00", source="football_data_uk")
    _match(conn, 78, k2, opp, "2026-08-20T14:00:00+00:00", source="espn")
    aliases.add(conn, k2, "espn", "FC Cologne")
    conn.commit()

    merged = aliases.merge_duplicates(conn)
    assert merged == 1
    assert conn.execute("SELECT count(*) FROM teams WHERE name LIKE '%K%ln%'").fetchone()[0] == 1
    assert aliases.lookup(conn, "espn", "FC Cologne") == k1
    assert conn.execute("SELECT count(*) FROM matches").fetchone()[0] == 1


def test_repair_duplicate_players_merges_stats_and_fills_position(conn):
    arsenal = _team(conn, "Arsenal FC", "England")
    opp = _team(conn, "Chelsea", "England")
    m1 = _match(conn, 39, arsenal, opp, "2026-08-22T14:00:00+00:00", source="espn")
    m2 = _match(conn, 39, arsenal, opp, "2026-08-29T14:00:00+00:00", source="espn")

    # Ana kayit (api_id ve position dolu) + mukerrer kayit (position NULL)
    p_main = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (1460, ?, 'Bukayo Saka', 'FW')",
        (arsenal,),
    ).lastrowid
    p_dup = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (NULL, ?, 'Bukayo Saka', NULL)",
        (arsenal,),
    ).lastrowid
    # Pozisyonu bos tekil oyuncu (lineups uzerinden dolmali)
    p_gk = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (NULL, ?, 'David Raya', NULL)",
        (arsenal,),
    ).lastrowid

    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, minutes, goals, xg, team_id)"
        " VALUES (?, ?, 90, 1, NULL, ?)",
        (m1, p_main, arsenal),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, minutes, goals, xg, team_id)"
        " VALUES (?, ?, 90, 1, 0.65, ?)",
        (m1, p_dup, arsenal),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, minutes, goals, xg, team_id)"
        " VALUES (?, ?, 80, 0, 0.30, ?)",
        (m2, p_dup, arsenal),
    )
    conn.execute(
        "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source, fetched_at_utc)"
        " VALUES (?, ?, ?, 1, 'G', 'espn', '2026-08-22T13:00:00+00:00')",
        (m1, arsenal, p_gk),
    )
    conn.commit()

    res = aliases.repair_duplicate_players(conn)
    assert res["merged_players"] == 1
    assert res["filled_positions"] == 1

    players = conn.execute(
        "SELECT id, name, position FROM players WHERE team_id = ? ORDER BY name", (arsenal,)
    ).fetchall()
    assert [(r["name"], r["position"]) for r in players] == [
        ("Bukayo Saka", "FW"),
        ("David Raya", "GK"),
    ]
    # m1 satirinda eksik xG drop'tan tamamlandi ve m2 satiri ana oyuncuya tasindi
    s_rows = conn.execute(
        "SELECT match_id, xg FROM player_match_stats WHERE player_id = ? ORDER BY match_id", (p_main,)
    ).fetchall()
    assert [(r["match_id"], r["xg"]) for r in s_rows] == [(m1, 0.65), (m2, 0.30)]

    # Idempotent
    res2 = aliases.repair_duplicate_players(conn)
    assert res2 == {"merged_players": 0, "filled_positions": 0}
