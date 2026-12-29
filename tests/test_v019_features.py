"""v0.19.0 ozellik ve duzeltme testleri: veri butunlugu, kupon takibi/oz-ogrenme, AI yedek zinciri, CDN."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
import requests

from matchsim import coupons, media, preview
from matchsim.db import aliases, repo
from matchsim.features import lineup_editor
from matchsim.ingest import sportmonks
from matchsim.model import lambdas


@pytest.fixture
def conn(tmp_path):
    c = repo.connect(tmp_path / "test_v019.sqlite")
    yield c
    c.close()


def test_domestic_league_excludes_domestic_cups(conn):
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (140, 'La Liga', 'Spain')")
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (143, 'Copa del Rey', 'Spain')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (1, 'Atletico', 'Spain')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (2, 'Celta', 'Spain')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (3, 'Avila', 'Spain')")
    conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (140, 2026, '2026-12-10T19:00:00+00:00', 1, 2, 'FT', 2, 0)"
    )
    # Daha yeni Copa del Rey maci: domestic_league yine 140 (La Liga) donmeli
    conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (143, 2026, '2026-12-16T19:00:00+00:00', 3, 1, 'FT', 0, 3)"
    )
    conn.commit()
    assert lambdas.domestic_league(conn, 1, "2026-12-20T18:00:00+00:00") == 140


def test_repair_corrupted_opponent_lineups_and_parse_guard(conn):
    conn.execute("INSERT INTO teams (id, name, country) VALUES (1, 'Lugano', 'Switzerland')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (2, 'Fenerbahce', 'Turkey')")
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (10, 2, 2024, '2024-07-23T18:30:00+00:00', 1, 2, 'FT', 2, 0)"
    )
    now = "2024-07-24T00:00:00+00:00"
    for i in range(11):
        nm = f"Lugano Player {i}"
        pos = "GK" if i == 0 else "DF"
        p_good = conn.execute(
            "INSERT INTO players (team_id, name, position) VALUES (1, ?, ?)", (nm, pos)
        ).lastrowid
        p_bad = conn.execute(
            "INSERT INTO players (team_id, name, position) VALUES (2, ?, NULL)", (nm,)
        ).lastrowid
        conn.execute(
            "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source, fetched_at_utc)"
            " VALUES (10, 1, ?, 1, ?, 'sportmonks', ?)",
            (p_good, pos, now),
        )
        conn.execute(
            "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source, fetched_at_utc)"
            " VALUES (10, 2, ?, 1, NULL, 'sportmonks', ?)",
            (p_bad, now),
        )
        conn.execute(
            "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, source)"
            " VALUES (10, ?, 2, 90, 'sportmonks')",
            (p_bad,),
        )
    conn.commit()
    rep = aliases.repair_corrupted_opponent_lineups(conn)
    assert rep["cleaned_matches"] == 1
    assert rep["deleted_lineups"] == 11
    assert rep["deleted_orphans"] == 11
    assert conn.execute("SELECT count(*) FROM players WHERE team_id = 2").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM lineups WHERE team_id = 1").fetchone()[0] == 11

    # parse_fixture ayni bozulmayi bastan engellemeli + logo/photo alanlarini cikarmali
    fx = {
        "id": 999,
        "league_id": 2,
        "starting_at": "2024-07-23 18:30:00",
        "state": {"developer_name": "FT"},
        "participants": [
            {
                "id": 100,
                "name": "Lugano",
                "image_path": "https://cdn.example/lug.png",
                "meta": {"location": "home"},
            },
            {
                "id": 200,
                "name": "Fenerbahce",
                "image_path": "https://cdn.example/fb.png",
                "meta": {"location": "away"},
            },
        ],
        "scores": [
            {"description": "CURRENT", "score": {"participant": "home", "goals": 2}},
            {"description": "CURRENT", "score": {"participant": "away", "goals": 0}},
        ],
        "lineups": [
            {
                "type_id": 11,
                "team_id": 100,
                "player_id": 500 + i,
                "player_name": f"Lugano Player {i}",
                "position_id": 24 if i == 0 else 25,
                "player": {"id": 500 + i, "image_path": f"https://cdn.example/p{i}.png"},
                "details": [],
            }
            for i in range(11)
        ]
        + [
            {
                "type_id": 11,
                "team_id": 200,
                "player_id": 500 + i,
                "player_name": f"Lugano Player {i}",
                "position_id": None,
                "details": [],
            }
            for i in range(11)
        ],
    }
    parsed = sportmonks.parse_fixture(fx)
    assert parsed is not None
    assert parsed["home_logo"] == "https://cdn.example/lug.png"
    assert parsed["away_logo"] == "https://cdn.example/fb.png"
    assert len(parsed["players"]["home"]) == 11
    assert parsed["players"]["home"][0]["sportmonks_id"] == 500
    assert parsed["players"]["home"][0]["photo_url"] == "https://cdn.example/p0.png"
    assert len(parsed["players"]["away"]) == 0


def test_repair_transferred_players_merges_greenwood_safely(conn):
    conn.execute("INSERT INTO teams (id, name, country) VALUES (1, 'Marseille', 'France')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (2, 'Fenerbahce', 'Turkey')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (3, 'Bristol', 'England')")
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (1, 61, 2025, '2026-05-10T18:00:00+00:00', 1, 3, 'FT', 2, 1)"
    )
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (2, 203, 2026, '2026-09-10T18:00:00+00:00', 2, 3, 'FT', 3, 0)"
    )
    p1 = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (1, 'Mason Greenwood', 'MF')"
    ).lastrowid
    p2 = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (2, 'M. Greenwood', 'FW')"
    ).lastrowid
    p_other = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (3, 'Sam Greenwood', 'FW')"
    ).lastrowid
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, xg)"
        " VALUES (1, ?, 1, 90, 0.8)",
        (p1,),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, xg)"
        " VALUES (2, ?, 2, 90, 1.1)",
        (p2,),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, xg)"
        " VALUES (2, ?, 3, 90, 0.2)",
        (p_other,),
    )
    conn.commit()

    rep = aliases.repair_transferred_players(conn)
    assert rep["merged_transferred"] == 1
    rows = conn.execute("SELECT id, name, team_id FROM players ORDER BY name").fetchall()
    assert [(r["name"], r["team_id"]) for r in rows] == [("Mason Greenwood", 2), ("Sam Greenwood", 3)]
    mg_id = rows[0]["id"]
    tot_xg = conn.execute(
        "SELECT sum(xg) FROM player_match_stats WHERE player_id = ?", (mg_id,)
    ).fetchone()[0]
    assert pytest.approx(tot_xg, rel=1e-3) == 1.9


def test_lineup_editor_active_squad_filters_former_players(conn):
    conn.execute("INSERT INTO teams (id, name, country) VALUES (1, 'Fenerbahce', 'Turkey')")
    conn.execute("INSERT INTO teams (id, name, country) VALUES (2, 'Rakip', 'Turkey')")
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    recent_ko = (now - timedelta(days=10)).isoformat()
    old_ko = (now - timedelta(days=250)).isoformat()
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals) VALUES (1, 203, 2026, ?, 1, 2, 'FT', 2, 0)",
        (recent_ko,),
    )
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals) VALUES (2, 203, 2025, ?, 1, 2, 'FT', 1, 0)",
        (old_ko,),
    )
    for i in range(12):
        pid = conn.execute(
            "INSERT INTO players (team_id, name, position) VALUES (1, ?, ?)",
            (f"Aktif {i}", "GK" if i == 0 else "MF"),
        ).lastrowid
        conn.execute(
            "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source, fetched_at_utc)"
            " VALUES (1, 1, ?, 1, ?, 'sportmonks', ?)",
            (pid, "GK" if i == 0 else "MF", recent_ko),
        )
    old_pid = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (1, 'Eski Oyuncu', 'FW')"
    ).lastrowid
    conn.execute(
        "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source, fetched_at_utc)"
        " VALUES (2, 1, ?, 1, 'FW', 'sportmonks', ?)",
        (old_pid, old_ko),
    )
    conn.commit()

    active = lineup_editor.squad(conn, 1, active_days=120, include_former=False, before_utc=now.isoformat())
    full = lineup_editor.squad(conn, 1, active_days=120, include_former=True, before_utc=now.isoformat())
    assert len(active) == 12
    assert "Eski Oyuncu" not in {p["name"] for p in active}
    assert "Eski Oyuncu" in {p["name"] for p in full}


def test_coupons_save_settle_and_reliability(conn):
    conn.execute("INSERT INTO teams (id, name) VALUES (1, 'HomeFC')")
    conn.execute("INSERT INTO teams (id, name) VALUES (2, 'AwayFC')")
    conn.execute("INSERT INTO teams (id, name) VALUES (3, 'ThirdFC')")
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (100, 39, 2026, '2026-12-19T18:00:00+00:00', 1, 2, 'FT', 2, 1)"
    )
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals)"
        " VALUES (101, 39, 2026, '2026-12-19T20:00:00+00:00', 2, 3, 'FT', 0, 0)"
    )
    conn.commit()

    assert coupons.evaluate_pick("MS 1", 2, 1) is True
    assert coupons.evaluate_pick("2.5 Üst", 2, 1) is True
    assert coupons.evaluate_pick("KG Var", 2, 1) is True
    assert coupons.evaluate_pick("1X", 0, 0) is True
    assert coupons.evaluate_pick("KG Var", 0, 0) is False

    cid_won = coupons.save_coupon(
        conn,
        [
            {"match_id": 100, "home": "HomeFC", "away": "AwayFC", "pick": "MS 1", "p": 0.65, "tier": "A"},
            {"match_id": 101, "home": "AwayFC", "away": "ThirdFC", "pick": "1X", "p": 0.78, "tier": "A"},
        ],
        name="Tutan kupon",
        risk_level="Orta risk",
    )
    cid_lost = coupons.save_coupon(
        conn,
        [{"match_id": 101, "home": "AwayFC", "away": "ThirdFC", "pick": "KG Var", "p": 0.60, "tier": "C"}],
        name="Yatan kupon",
    )
    # Maç öncesinde oluşturulmuş örnek kuponlar.
    conn.execute("UPDATE coupons SET created_at_utc='2026-12-18'")
    rep = coupons.settle_coupons(conn)
    assert rep["settled_legs"] == 3
    assert rep["settled_coupons"] == 2
    by_id = {c["id"]: c for c in coupons.list_coupons(conn)}
    assert by_id[cid_won]["status"] == "won"
    assert by_id[cid_lost]["status"] == "lost"

    rel = coupons.market_reliability(conn)
    assert rel["coupons"]["won"] == 1
    assert rel["coupons"]["lost"] == 1
    assert "Maç sonucu" in rel["markets"]
    assert "Karşılıklı gol" in rel["markets"]


def test_preview_template_risk_profiles_and_gemini_fallback(conn):
    res = {
        "home": {"id": 1, "name": "HomeFC"},
        "away": {"id": 2, "name": "AwayFC"},
        "kickoff_utc": "2026-12-20T18:00:00+00:00",
        "match_type": "league",
        "method": "Dixon-Coles",
        "lambda_home": 1.7,
        "lambda_away": 1.1,
        "tiers": {"home": ["A", "tam"], "away": ["A", "tam"]},
        "notes": [],
        "contributions": {"home": [], "away": []},
        "markets": {
            "1x2": {"1": 0.55, "X": 0.24, "2": 0.21},
            "double_chance": {"1X": 0.79, "12": 0.76, "X2": 0.45},
            "over_under": {
                "1.5": {"ust": 0.78, "alt": 0.22},
                "2.5": {"ust": 0.54, "alt": 0.46},
                "3.5": {"ust": 0.31, "alt": 0.69},
            },
            "btts": {"var": 0.53, "yok": 0.47},
            "exp_goals": [1.7, 1.1],
            "top_scores": [[2, 1, 0.11], [1, 0, 0.10], [1, 1, 0.09]],
        },
    }
    txt = preview.template(res)
    assert "Öne Çıkan Pazarlar ve Risk Profilleri" in txt
    assert preview.check(txt, res) == []

    # Fallback testi: ilk model HTTP 404 verirse yedek modele dusmeli
    err_resp = MagicMock(status_code=404)
    err_resp.json.return_value = {"error": {"message": "models/bad-model is not found"}}
    http_404 = requests.HTTPError("404", response=err_resp)
    calls = []

    def fake_caller(_fn, model_name, _key):
        calls.append(model_name)
        if model_name == "bad-model":
            raise http_404
        return "Basarili analiz. " + preview.DISCLAIMER, 100, 50

    with patch.object(preview, "models", return_value=[]):
        out_txt, tin, tout, used_m, err = preview._call_with_fallback("gemini", "bad-model", "k", fake_caller)
    assert err is None
    assert used_m == preview.GEMINI_FREE_FALLBACKS[0]
    assert calls == ["bad-model", preview.GEMINI_FREE_FALLBACKS[0]]
    assert tin == 100 and tout == 50

    # Kupon sablon degerlendirmesi sorumluluk notunu icermeli, yasakli kelime icermemeli
    rev = preview.review_coupon(
        conn,
        [{"home": "HomeFC", "away": "AwayFC", "pick": "MS 1", "p": 0.65, "tier": "A"}],
        0.65,
    )
    assert preview.DISCLAIMER in rev["text"]
    assert not preview.BANNED.search(rev["text"])


def test_media_url_cache_and_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("matchsim.config.DATA_DIR", tmp_path)
    uri = media.url_data_uri(
        "teams_url", 99, "https://cdn.example/99.png", allow_network=False, label="Test FC"
    )
    assert uri.startswith("data:image/svg+xml;base64,")
    assert not media.has_cached("teams_url", 99)


def test_config_mtime_cache_refreshes_on_write(tmp_path, monkeypatch):
    from matchsim import config

    local_yaml = tmp_path / "settings.local.yaml"
    env_file = tmp_path / ".env"
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", local_yaml)
    monkeypatch.setattr(config, "ENV_PATH", env_file)
    config.clear_cache()

    s1 = config.settings()
    s1["espn"]["enabled"] = not s1["espn"]["enabled"]  # dis mutasyon onbellegi bozmamali
    assert config.settings()["espn"]["enabled"] != s1["espn"]["enabled"]

    config.save_local("espn.enabled", False)
    assert config.settings()["espn"]["enabled"] is False
    config.save_local("espn.enabled", True)
    assert config.settings()["espn"]["enabled"] is True

    env_file.write_text("TEST_CACHE_KEY=abc123\n", encoding="utf-8")
    assert config.env("TEST_CACHE_KEY") == "abc123"
    env_file.write_text("TEST_CACHE_KEY=xyz7890\n", encoding="utf-8")
    assert config.env("TEST_CACHE_KEY") == "xyz7890"
    config.clear_cache()


def test_walkforward_coupon_prior_blends_with_live_reliability(conn, tmp_path, monkeypatch):
    from matchsim import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    coupons._PRIOR_CACHE.update(path=None, sig=None, data=None)

    fake_samples = [
        {
            "match_id": 1000 + i,
            "kickoff_utc": f"2026-10-{(i % 20) + 1:02d}T18:00:00+00:00",
            "comp": 39,
            "home_goals": 2 if i % 2 == 0 else 1,
            "away_goals": 0 if i % 2 == 0 else 1,
            "total_goals": 2,
            "outcome": 0 if i % 2 == 0 else 1,
            "tier": "A",
            "hybrid": {
                "p1x2": [0.60, 0.25, 0.15],
                "double_chance": {"1X": 0.85, "X2": 0.40, "12": 0.75},
                "ou25_over": 0.40,
                "btts_yes": 0.65,
            },
        }
        for i in range(40)
    ]
    prior = coupons.fit_walkforward_prior(conn, samples=fake_samples, save=True)
    assert prior["n_matches"] == 40
    assert coupons.prior_path().exists()
    assert prior["markets"]["Alt / Üst"]["hit_rate"] == 1.0  # tum maclar 2 gol -> 2.5 Alt hep tuttu
    assert prior["markets"]["Karşılıklı gol"]["hit_rate"] == 0.5  # 0.65 tahmine karsi %50 -> asiri iyimser

    rel = coupons.market_reliability(conn)
    assert rel["wf_prior"]["active"] is True
    assert rel["wf_prior"]["n_matches"] == 40
    assert rel["markets"]["Alt / Üst"]["weight"] > 1.0
    assert rel["markets"]["Karşılıklı gol"]["weight"] < 1.0
    assert "A" in rel["tiers"]
    coupons._PRIOR_CACHE.update(path=None, sig=None, data=None)


def test_generate_and_save_coupons_batch(conn):
    from datetime import UTC, datetime, timedelta

    ko = (datetime.now(UTC) + timedelta(days=2)).isoformat(timespec="seconds")
    for i in range(1, 13):
        conn.execute("INSERT INTO teams (id, name) VALUES (?, ?)", (i, f"Team {i}"))
    cands = []
    for m in range(6):
        mid = 200 + m
        h, a = m * 2 + 1, m * 2 + 2
        conn.execute(
            "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id, status)"
            " VALUES (?, 39, 2026, ?, ?, ?, 'NS')",
            (mid, ko, h, a),
        )
        cands.append(
            {
                "match_id": mid,
                "competition": 39,
                "league": "Premier League",
                "kickoff_utc": ko,
                "home": f"Team {h}",
                "away": f"Team {a}",
                "tier": "A",
                "options": [
                    ("MS 1", 0.58 + m * 0.01, 0.58 + m * 0.01),
                    ("2.5 Üst", 0.56, 0.56),
                    ("KG Var", 0.55, 0.55),
                ],
            }
        )
    conn.commit()

    # 1) Normal benzersiz toplu uretim
    batch = coupons.generate_batch(cands, 4, picks=2, mode="Rastgele", seed_start=10, max_same_market=1)
    assert len(batch) == 4
    sigs = {tuple(sorted((lg["match_id"], lg["pick"]) for lg in t["picks"])) for t in batch}
    assert len(sigs) == 4  # hepsi benzersiz

    # 2) Ayrik maclarla (disjoint=True) 6 mactan 3 tane 2'li kupon cikar, ortak mac olmaz
    disj = coupons.generate_batch(cands, 5, picks=2, mode="En güvenilir", disjoint=True, max_same_market=1)
    assert len(disj) == 3
    all_mids = [lg["match_id"] for t in disj for lg in t["picks"]]
    assert len(all_mids) == len(set(all_mids))

    # 3) Toplu kaydetme
    rep = coupons.save_coupons_batch(conn, disj, base_name="Hafta sonu", risk_level="Orta risk")
    assert len(rep["saved_ids"]) == 3
    assert not rep["skipped"]
    saved = coupons.list_coupons(conn, limit=10)
    assert len(saved) == 3
    assert {c["name"] for c in saved} == {"Hafta sonu #1", "Hafta sonu #2", "Hafta sonu #3"}
