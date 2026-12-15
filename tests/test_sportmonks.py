"""Sportmonks v3 adaptoru, baglanti testi ve Ayarlar toggle/kapsam testleri."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import yaml
from streamlit.testing.v1 import AppTest

from matchsim import config
from matchsim.db import repo
from matchsim.ingest import backup, connection, sportmonks


def _sample_sm_fixture(sm_league_id: int = 600, home_name: str = "Galatasaray", away_name: str = "Rizespor"):
    def _xi(team_id: int, prefix: str) -> list[dict]:
        pos_ids = [24, 25, 25, 25, 25, 26, 26, 26, 27, 27, 27]
        out = []
        for idx, pid in enumerate(pos_ids, 1):
            out.append(
                {
                    "type_id": 11,
                    "team_id": team_id,
                    "position_id": pid,
                    "player_name": f"{prefix} Player {idx}",
                    "jersey_number": idx,
                    "details": [
                        {"type_id": 119, "data": {"value": 90}},
                        {"type_id": 52, "data": {"value": 1 if idx == 9 else 0}},
                        {"type_id": 79, "data": {"value": 1 if idx == 10 else 0}},
                        {"type_id": 42, "data": {"value": 3 if idx == 9 else 1}},
                        {"type_id": 86, "data": {"value": 2 if idx == 9 else 0}},
                        {"type_id": 5304, "data": {"value": 0.65 if idx == 9 else 0.05}},
                        {"type_id": 118, "data": {"value": 7.6 if idx == 9 else 6.8}},
                        {"type_id": 57, "data": {"value": 4 if idx == 1 else 0}},
                        {"type_id": 1535, "data": {"value": 1 if idx == 1 else 0}},
                    ],
                }
            )
        out.append(
            {
                "type_id": 12,
                "team_id": team_id,
                "position_id": 26,
                "player_name": f"{prefix} Sub 12",
                "jersey_number": 12,
                "details": [{"type_id": 119, "data": {"value": 15}}],
            }
        )
        return out

    return {
        "id": 19746531,
        "league_id": sm_league_id,
        "starting_at": "2026-12-04 17:00:00",
        "state": {"developer_name": "FT"},
        "round": {"name": "14"},
        "participants": [
            {"id": 34, "name": home_name, "meta": {"location": "home"}},
            {"id": 1041, "name": away_name, "meta": {"location": "away"}},
        ],
        "scores": [
            {"description": "CURRENT", "score": {"goals": 3, "participant": "home"}},
            {"description": "CURRENT", "score": {"goals": 2, "participant": "away"}},
            {"description": "1ST_HALF", "score": {"goals": 2, "participant": "home"}},
            {"description": "1ST_HALF", "score": {"goals": 0, "participant": "away"}},
        ],
        "xgfixture": [
            {"type_id": 5304, "location": "home", "data": {"value": 2.2}},
            {"type_id": 5304, "location": "away", "data": {"value": 1.79}},
            {"type_id": 5305, "location": "home", "data": {"value": 1.92}},
        ],
        "statistics": [
            {"type_id": 86, "location": "home", "data": {"value": 7}},
            {"type_id": 86, "location": "away", "data": {"value": 4}},
            {"type_id": 83, "location": "away", "data": {"value": 1}},
        ],
        "formations": [
            {"location": "home", "formation": "4-2-3-1"},
            {"location": "away", "formation": "4-1-4-1"},
        ],
        "lineups": _xi(34, "Home") + _xi(1041, "Away"),
    }


def test_parse_and_store_sportmonks_fixture(conn):
    parsed = sportmonks.parse_fixture(_sample_sm_fixture())
    assert parsed is not None
    assert parsed["comp_id"] == 203
    assert parsed["home_goals"] == 3 and parsed["away_goals"] == 2
    assert parsed["home_ht"] == 2 and parsed["away_ht"] == 0
    assert np.isclose(parsed["home_xg"], 2.2) and np.isclose(parsed["away_xg"], 1.79)
    assert parsed["home_sot"] == 7 and parsed["away_sot"] == 4
    assert parsed["away_red"] == 1
    assert len(parsed["players"]["home"]) == 12

    out = backup.new_report()
    out.update(yeni_mac=0, guncellenen_skor=0, xg=0)
    sportmonks._store_fixture(conn, parsed, out, {}, set())
    conn.commit()

    assert out["yeni_mac"] == 1
    assert out["xg"] == 1
    assert out["kadro"] == 2
    m = conn.execute("SELECT home_xg, away_xg, xg_source, home_sot FROM matches").fetchone()
    assert np.isclose(m["home_xg"], 2.2) and m["xg_source"] == "sportmonks" and m["home_sot"] == 7
    xg_rows = conn.execute("SELECT count(*) FROM player_match_stats WHERE xg IS NOT NULL").fetchone()[0]
    rat_rows = conn.execute("SELECT count(*) FROM player_match_stats WHERE rating IS NOT NULL").fetchone()[0]
    assert xg_rows == 22 and rat_rows == 22

    # Understat xG'si (oncelik 1) varsa ezilmez
    conn.execute("UPDATE matches SET home_xg = 1.5, away_xg = 1.1, xg_source = 'understat'")
    conn.commit()
    assert not repo.set_xg(conn, 1, 2.2, 1.79, source="sportmonks")


def test_sportmonks_connection_check(conn, monkeypatch):
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"data": [{"id": 600}], "rate_limit": {"remaining": 52998}}
    monkeypatch.setattr(connection.requests, "get", lambda *a, **kw: resp)
    status, msg = connection.check(conn, "SPORTMONKS_KEY", "dummy_token")
    assert status == "bagli"
    assert "52998" in msg


def test_ayarlar_sportmonks_toggle_hides_box_and_uses_on_change(tmp_path, monkeypatch):
    db = tmp_path / "sm_ayar.sqlite"
    c = repo.connect(db)
    c.close()
    local_cfg = tmp_path / "settings.local.yaml"
    local_cfg.write_text(
        yaml.safe_dump(
            {
                "sportmonks": {"enabled": False},
                "espn": {"enabled": False},
                "soccerdata": {"enabled": False, "whoscored": False, "fbref": False, "sofascore": False},
            }
        ),
        encoding="utf-8",
    )

    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "app"))
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", local_cfg)
    import ui as ui_mod

    ui_mod.conn.clear()

    at = AppTest.from_file(root / "app/views/ayarlar.py", default_timeout=20).run()
    assert not at.exception
    assert not any("Sportmonks kapsamı" in m.value for m in at.markdown)

    at.toggle(key="cfg_sportmonks_enabled").set_value(True).run()
    assert not at.exception
    assert any("Sportmonks kapsamı" in m.value for m in at.markdown)


def test_sportmonks_domestic_cup_reuses_club_and_national_sets_flag(conn):
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    t1 = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES ('Galatasaray', 'Turkey', 0)"
    ).lastrowid
    t2 = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES ('Rizespor', 'Turkey', 0)"
    ).lastrowid
    conn.commit()

    # 1. Turkiye Kupasi (606 -> comp_id 206): mevcut kulup takimlari ciftlenmeden eslesmeli
    cup_fx = _sample_sm_fixture(sm_league_id=606, home_name="Galatasaray", away_name="Rizespor")
    cup_fx["lineups"] = []
    parsed_cup = sportmonks.parse_fixture(cup_fx)
    assert parsed_cup is not None and not parsed_cup["is_national"] and parsed_cup["comp_id"] == 206
    out = backup.new_report()
    out.update(yeni_mac=0, guncellenen_skor=0, xg=0)
    sportmonks._store_fixture(conn, parsed_cup, out, {}, set())
    conn.commit()
    m_cup = conn.execute("SELECT home_team_id, away_team_id FROM matches WHERE competition = 206").fetchone()
    assert m_cup["home_team_id"] == t1 and m_cup["away_team_id"] == t2
    assert conn.execute("SELECT count(*) FROM teams WHERE national = 0").fetchone()[0] == 2

    # 2. UEFA Uluslar Ligi (1538 -> comp_id 5): milli takimlar national=1 ile acilmali
    nat_fx = _sample_sm_fixture(sm_league_id=1538, home_name="Turkey", away_name="Germany")
    nat_fx["lineups"] = []
    parsed_nat = sportmonks.parse_fixture(nat_fx)
    assert parsed_nat is not None and parsed_nat["is_national"] and parsed_nat["comp_id"] == 5
    sportmonks._store_fixture(conn, parsed_nat, out, {}, set())
    conn.commit()
    nat_rows = conn.execute("SELECT name, national FROM teams WHERE national = 1 ORDER BY name").fetchall()
    assert [(r["name"], r["national"]) for r in nat_rows] == [("Germany", 1), ("Turkey", 1)]

