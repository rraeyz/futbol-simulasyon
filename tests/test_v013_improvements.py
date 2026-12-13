"""v0.13.0 iyilestirmeleri icin birim testleri: dossier xG/Avrupa ayrimi, durust sakatlik durumu,
celiskisiz risk profilleri, 2 ondalik yuvarlama, yerel lig Elo'su ve self_learn elo.run duzeltmesi.
"""

from __future__ import annotations

from pathlib import Path

from matchsim import config, dossier, preview
from matchsim.db import repo
from matchsim.eval import self_learn
from matchsim.model import dixon_coles, lambdas
from matchsim.sim import analytic


def _db(tmp_path: Path):
    return repo.connect(tmp_path / "v013.sqlite")


def _team(conn, name: str, country: str = "Turkey") -> int:
    return int(
        conn.execute("INSERT INTO teams(name, country, national) VALUES (?, ?, 0)", (name, country)).lastrowid
    )


def test_dossier_separates_league_xg_from_european_goals_and_marks_unknown_injuries(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    conn.execute("INSERT INTO leagues(id, name, country, season) VALUES (203, 'Süper Lig', 'Turkey', 2026)")
    conn.execute(
        "INSERT INTO leagues(id, name, country, season) VALUES (3, 'UEFA Europa League', 'World', 2026)"
    )
    bjk = _team(conn, "Beşiktaş")
    opp = _team(conn, "Rakip TR")
    lev = _team(conn, "Leverkusen", "Germany")
    # 4 Super Lig maci: az gol yedi (0.5/mac) ve xG var
    for k in range(4):
        conn.execute(
            "INSERT INTO matches(competition, season, kickoff_utc, home_team_id, away_team_id,"
            " status, home_goals, away_goals, home_xg, away_xg, xg_source, source)"
            " VALUES (203, 2026, ?, ?, ?, 'FT', 2, 0, 2.1, 0.7, 'fbref', 'football_data_uk')",
            (f"2026-11-0{k + 1}T17:00:00+00:00", bjk, opp),
        )
    # 2 Avrupa maci: xG yok, 0-4 maglubiyetler
    for k in range(2):
        conn.execute(
            "INSERT INTO matches(competition, season, kickoff_utc, home_team_id, away_team_id,"
            " status, home_goals, away_goals, source)"
            " VALUES (3, 2026, ?, ?, ?, 'FT', 4, 0, 'beyondelo')",
            (f"2026-12-0{k + 1}T20:00:00+00:00", lev, bjk),
        )
    conn.commit()

    fm = dossier.form(conn, bjk, "2026-12-14T17:00:00+00:00")
    # 6 macin genel yenilen ortalamasi (8/6 = 1.33) Avrupa yuzunden yuksek ama xG'li 4 lig macinda 0.0!
    assert fm["son_6_mac"]["yedigi_gol_ort"] > 1.0
    assert fm["xg"]["mac"] == 4
    assert fm["xg"]["ayni_maclarda_yedigi_gol_ort"] == 0.0
    assert fm["xg"]["ayni_maclarda_attigi_gol_ort"] == 2.0
    assert "turnuva_dagilimi" in fm and "Süper Lig" in fm["turnuva_dagilimi"]

    res_min = {
        "home": {"id": bjk, "name": "Beşiktaş"},
        "away": {"id": opp, "name": "Rakip TR"},
        "kickoff_utc": "2026-12-14T17:00:00+00:00",
        "tiers": {"home": ["B", ""], "away": ["B", ""]},
        "lineup": {"xi": {}, "sources": {}},
    }
    td = dossier.team(conn, res_min, "home")
    assert td["eksik_durumu"] == "sakatlik_verisi_cekilmedi_bilinmiyor"


def test_risk_profiles_have_no_contradictions_and_round_two_decimals():
    mat = analytic.score_matrix(1.0, 1.85, -0.05)
    mk = analytic.markets(mat)
    res_mock = {
        "home": {"name": "Gaziantep FK"},
        "away": {"name": "Beşiktaş"},
        "markets": mk,
        "matrix": mat.tolist(),
    }
    profs = preview._risk_profiles(res_mock)
    assert profs["temkinli"] and profs["dengeli"] and profs["riskli"]
    dengeli_names = {p["pazar"] for p in profs["dengeli"]}
    riskli_names = {p["pazar"] for p in profs["riskli"]}
    assert any("fark" in n or "2,5 Üst" in n or "gol yemeden" in n for n in riskli_names)
    # Dengeli'de 2,5 Ust varsa Riskli'de 2,5 Alt cikmamali; KG Var varsa KG Yok cikmamali
    if "2,5 Üst" in dengeli_names:
        assert "2,5 Alt" not in riskli_names
    if "KG Var" in dengeli_names:
        assert "KG Yok" not in riskli_names
    assert preview._round({"x": 1.848, "y": [2.848]}) == {"x": 1.85, "y": [2.85]}


def test_xi_is_0002_and_domestic_elo_ignores_european_losses(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert dixon_coles.XI == 0.002
    conn = _db(tmp_path)
    teams = [_team(conn, f"Takim {i}") for i in range(6)]
    lev = _team(conn, "Leverkusen", "Germany")
    # 105 yerel lig maci (Takim 0 guclu)
    idx = 0
    for _round_i in range(7):
        for i in range(6):
            for j in range(6):
                if i == j:
                    continue
                if idx >= 105:
                    break
                hg, ag = (2, 0) if i == 0 else ((0, 2) if j == 0 else (1, 1))
                day = f"2025-{(idx // 25) + 1:02d}-{(idx % 25) + 1:02d}T15:00:00+00:00"
                conn.execute(
                    "INSERT INTO matches(competition, season, kickoff_utc, home_team_id, away_team_id,"
                    " status, home_goals, away_goals, source)"
                    " VALUES (203, 2025, ?, ?, ?, 'FT', ?, ?, 'football_data_uk')",
                    (day, teams[i], teams[j], hg, ag),
                )
                idx += 1
    conn.commit()
    r_before, _ = lambdas._league_elo_state(conn, 203, "2026-01-01")
    elo0_before = r_before[teams[0]]

    # Avrupa'da 0-4 maglubiyet ekle: yerel lig Elo'su degismemeli!
    conn.execute(
        "INSERT INTO matches(competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals, source)"
        " VALUES (3, 2025, '2025-12-20T20:00:00+00:00', ?, ?, 'FT', 4, 0, 'beyondelo')",
        (lev, teams[0]),
    )
    conn.commit()
    r_after, _ = lambdas._league_elo_state(conn, 203, "2026-01-01")
    assert r_after[teams[0]] == elo0_before


def test_self_learn_fit_model_params_uses_elo_run_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    # Yetersiz macla bile hata vermeden temiz dict donmeli
    res = self_learn.fit_model_params(conn, min_matches=150)
    assert res["enabled"] is False and "date_utc" in res


def test_espn_42_competitions_and_no_hard_cap_and_understat_no_rus():
    from matchsim.ingest import espn, soccerdata_adapter

    assert len(espn.LEAGUES) >= 42
    for code in ("aut.1", "sui.1", "den.1", "ksa.1", "eng.fa", "uefa.nations", "fifa.world"):
        assert code in espn.LEAGUES and code in espn.LEAGUE_LABELS
    assert "RUS-Premier League" not in soccerdata_adapter.UNDERSTAT_LEAGUES
    assert len(soccerdata_adapter.UNDERSTAT_LEAGUES) == 5
