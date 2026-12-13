"""v0.15.0 testleri: Understat oyuncu xG, takim ici oyuncu ad eslestirici ve tablolarda None -> —."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from matchsim.db import aliases, repo
from matchsim.features import lineup_editor
from matchsim.ingest import soccerdata_adapter


def _seed_match_with_players(conn):
    t1 = conn.execute(
        "INSERT INTO teams (name, country) VALUES ('Galatasaray SK', 'Turkey')"
    ).lastrowid
    t2 = conn.execute(
        "INSERT INTO teams (name, country) VALUES ('Real Madrid CF', 'Spain')"
    ).lastrowid
    m1 = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
        " home_goals, away_goals, status) VALUES (140, 2026, '2026-10-10T18:00:00+00:00', ?, ?, 2, 1, 'FT')",
        (t1, t2),
    ).lastrowid
    return t1, t2, m1


def test_repair_duplicate_players_merges_initial_abbreviation(tmp_path):
    conn = repo.connect(tmp_path / "m.sqlite")
    t1, _t2, m1 = _seed_match_with_players(conn)
    p_short = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (501, ?, 'A. Bardakci', 'DF')",
        (t1,),
    ).lastrowid
    p_full = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Abdülkerim Bardakcı', NULL)",
        (t1,),
    ).lastrowid
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, shots, rating, source)"
        " VALUES (?, ?, ?, 90, 1, 2, 6.82, 'api-football')",
        (m1, p_short, t1),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, xg, source)"
        " VALUES (?, ?, ?, 90, 0.45, 'fbref')",
        (m1, p_full, t1),
    )
    conn.commit()

    rep = aliases.repair_duplicate_players(conn)
    assert rep["merged_players"] == 1

    rows = conn.execute("SELECT id, api_id, name, position FROM players WHERE team_id = ?", (t1,)).fetchall()
    assert len(rows) == 1
    assert rows[0]["api_id"] == 501
    assert rows[0]["name"] == "Abdülkerim Bardakcı"
    assert rows[0]["position"] == "DF"

    st_row = conn.execute(
        "SELECT rating, xg FROM player_match_stats WHERE match_id = ? AND player_id = ?",
        (m1, rows[0]["id"]),
    ).fetchone()
    assert st_row["rating"] == 6.82
    assert st_row["xg"] == 0.45


def test_repair_duplicate_players_skips_ambiguous_same_initial(tmp_path):
    conn = repo.connect(tmp_path / "m.sqlite")
    t1, _t2, _m1 = _seed_match_with_players(conn)
    conn.execute("INSERT INTO players (team_id, name) VALUES (?, 'Andre Ayew')", (t1,))
    conn.execute("INSERT INTO players (team_id, name) VALUES (?, 'Abdullah Ayew')", (t1,))
    conn.execute("INSERT INTO players (team_id, name) VALUES (?, 'A. Ayew')", (t1,))
    conn.commit()

    rep = aliases.repair_duplicate_players(conn)
    assert rep["merged_players"] == 0
    cnt = conn.execute("SELECT count(*) FROM players WHERE team_id = ?", (t1,)).fetchone()[0]
    assert cnt == 3


def test_lineup_editor_initial_matching_and_disambiguation():
    squad = [
        {"player_id": 1, "name": "Abdülkerim Bardakcı", "position": "DF"},
        {"player_id": 2, "name": "Andre Ayew", "position": "FW"},
        {"player_id": 3, "name": "Jordan Ayew", "position": "FW"},
    ]
    res = {r["input"]: r for r in lineup_editor.match_text("A. Bardakci\nA. Ayew\nJ. Ayew", squad)}
    assert res["A. Bardakci"]["status"] == "ok"
    assert res["A. Bardakci"]["player"]["player_id"] == 1
    assert res["A. Ayew"]["status"] == "ok"
    assert res["A. Ayew"]["player"]["player_id"] == 2
    assert res["J. Ayew"]["status"] == "ok"
    assert res["J. Ayew"]["player"]["player_id"] == 3


def test_understat_load_fills_player_xg_without_overwriting(tmp_path, monkeypatch):
    conn = repo.connect(tmp_path / "m.sqlite")
    t1 = conn.execute("INSERT INTO teams (name, country) VALUES ('Real Madrid CF', 'Spain')").lastrowid
    t2 = conn.execute("INSERT INTO teams (name, country) VALUES ('FC Barcelona', 'Spain')").lastrowid
    season = soccerdata_adapter.season_start()
    mid = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
        " home_goals, away_goals, status) VALUES (140, ?, ?, ?, ?, 2, 1, 'FT')",
        (season, f"{season}-10-20T19:00:00+00:00", t1, t2),
    ).lastrowid
    p_arda = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Arda Güler', 'MF')", (t1,)
    ).lastrowid
    p_yamal = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Lamine Yamal', 'FW')", (t2,)
    ).lastrowid
    # Arda'nin xG'si bos, Yamal'in mevcut xG'si dolu (ezilmemeli)
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, shots, source)"
        " VALUES (?, ?, ?, 78, 1, 3, 'espn')",
        (mid, p_arda, t1),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, shots, xg, source)"
        " VALUES (?, ?, ?, 90, 0, 2, 0.77, 'fbref')",
        (mid, p_yamal, t2),
    )
    conn.commit()

    sched_df = pd.DataFrame(
        [
            {
                "league": "ESP-La Liga",
                "game_id": 99001,
                "is_result": True,
                "home_team": "Real Madrid",
                "away_team": "Barcelona",
                "home_xg": 1.85,
                "away_xg": 1.12,
                "date": f"{season}-10-20 19:00:00",
            }
        ]
    )

    monkeypatch.setattr(
        soccerdata_adapter,
        "_cfg",
        lambda: {"enabled": True, "understat_leagues": [140], "window": "Tüm aktif sezon"},
    )
    monkeypatch.setattr(soccerdata_adapter, "installed", lambda: True)
    monkeypatch.setattr(
        soccerdata_adapter,
        "_call",
        lambda reader, method, init=None, **kw: (sched_df, None)
        if method == "read_schedule"
        else (None, None),
    )
    monkeypatch.setattr(
        soccerdata_adapter,
        "_fetch_understat_match_players",
        lambda league, yr, gid, use_sd: [
            {"side": "h", "player": "A. Guler", "xg": 0.42},
            {"side": "a", "player": "Lamine Yamal", "xg": 0.15},
        ],
    )

    rep = soccerdata_adapter.load_understat_xg(conn)
    assert rep["xg"] == 1
    assert rep["oyuncu_xg"] == 1

    arda_xg = conn.execute(
        "SELECT xg FROM player_match_stats WHERE match_id = ? AND player_id = ?", (mid, p_arda)
    ).fetchone()[0]
    yamal_xg = conn.execute(
        "SELECT xg FROM player_match_stats WHERE match_id = ? AND player_id = ?", (mid, p_yamal)
    ).fetchone()[0]
    assert abs(arda_xg - 0.42) < 1e-6
    assert abs(yamal_xg - 0.77) < 1e-6


def test_kesfet_and_oyuncu_show_dash_instead_of_none(tmp_path, monkeypatch):
    from matchsim import config

    db = tmp_path / "ui_v015.sqlite"
    conn = repo.connect(db)
    t1, t2, m1 = _seed_match_with_players(conn)
    p1 = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Arda Güler', 'MF')", (t2,)
    ).lastrowid
    p2 = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Lamine Yamal', 'FW')", (t1,)
    ).lastrowid
    # Arda 360 dk (varsayilan 270 ustunde), xG ve rating NULL
    for i in range(4):
        mid = m1 if i == 0 else conn.execute(
            "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
            " home_goals, away_goals, status) VALUES (140, 2026, ?, ?, ?, 1, 1, 'FT')",
            (f"2026-10-1{i+1}T18:00:00+00:00", t1, t2),
        ).lastrowid
        conn.execute(
            "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, shots, source)"
            " VALUES (?, ?, ?, 90, 1, 3, 'espn')",
            (mid, p1, t2),
        )
    # Yamal 65 dk (varsayilan 270 altinda)
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, shots, source)"
        " VALUES (?, ?, ?, 65, 0, 2, 'espn')",
        (m1, p2, t1),
    )
    conn.commit()
    conn.close()

    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "app"))
    monkeypatch.setattr(config, "DB_PATH", db)
    import ui as ui_mod

    ui_mod.conn.clear()

    at = AppTest.from_file(root / "app/views/kesfet.py", default_timeout=20).run()
    assert not at.exception
    # Oyuncular tablosunda xG ve Puan sutunlarinda None yerine '—' olmali
    player_dfs = [d.value for d in at.dataframe if "Oyuncu" in d.value.columns and "xG" in d.value.columns]
    assert player_dfs
    pdf = player_dfs[0]
    assert (pdf["xG"] == "—").all()
    assert (pdf["Puan"] == "—").all()
    assert "None" not in pdf.to_string()

    # Yamal aramasi varsayilan 270 dk filtresinde aciklayici ipucu gostermeli
    name_inputs = [ti for ti in at.text_input if ti.label == "Oyuncu adı"]
    assert name_inputs
    name_inputs[0].set_value("yamal").run()
    assert any("En az dakika" in info.value and "0" in info.value for info in at.info)

    ui_mod.conn.clear()
