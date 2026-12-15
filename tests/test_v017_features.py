"""v0.17.0 ozellik testleri: walkforward, kadro siniri, beraberlik, iki hizli guc, lig parametreleri."""

from __future__ import annotations

import numpy as np

from matchsim.eval import walkforward


def _sample(mid: int, hg: int, ag: int, p1: float, px: float, p2: float, low_data: bool = False) -> dict:
    o = 0 if hg > ag else 1 if hg == ag else 2
    entry = {
        "p1x2": [p1, px, p2],
        "double_chance": {"1X": p1 + px, "X2": px + p2, "12": p1 + p2},
        "ou15_over": 0.78,
        "ou25_over": 0.55,
        "ou35_over": 0.30,
        "btts_yes": 0.52,
        "exp_goals": 2.7,
        "p_exact": 0.11,
        "p_total": 0.24,
        "lh": 1.6,
        "la": 1.1,
    }
    return {
        "match_id": mid,
        "kickoff_utc": f"2026-10-{1 + (mid % 25):02d}T18:00:00+00:00",
        "comp": 203,
        "home_goals": hg,
        "away_goals": ag,
        "total_goals": hg + ag,
        "outcome": o,
        "tier": "C" if low_data else "B",
        "low_data": low_data,
        "model": dict(entry),
        "market": {
            "p1x2": [p1, px, p2],
            "double_chance": {"1X": p1 + px, "X2": px + p2, "12": p1 + p2},
            "ou25_over": 0.54,
        },
        "hybrid": dict(entry),
    }


def test_walkforward_evaluate_keys_and_ranges():
    samples = [
        _sample(1, 2, 1, 0.55, 0.25, 0.20, False),
        _sample(2, 1, 1, 0.40, 0.30, 0.30, False),
        _sample(3, 0, 2, 0.20, 0.25, 0.55, True),
        _sample(4, 3, 0, 0.65, 0.20, 0.15, False),
        _sample(5, 1, 0, 0.50, 0.28, 0.22, True),
    ]
    rep = walkforward.evaluate(samples, split=0.6)
    assert rep["n_total"] == 5
    assert rep["val"]["n"] == 3
    assert rep["test"]["n"] == 2
    for src in ("model", "market", "hybrid"):
        d = rep["test"][src]
        assert 0.0 <= d["rps"] <= 1.0
        assert d["log_loss"] >= 0.0
        assert 0.0 <= d["fav_acc"] <= 1.0
        assert "conf_70" in d and "conf_80" in d
        assert "goals" in d and "draw" in d
    assert rep["by_tier_test"]["ab"]["n"] == 1
    assert rep["by_tier_test"]["cm"]["n"] == 1


def test_walkforward_collect_smoke(conn):
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    conn.execute("INSERT INTO teams (id, name, country, national) VALUES (1, 'A', 'Turkey', 0)")
    conn.execute("INSERT INTO teams (id, name, country, national) VALUES (2, 'B', 'Turkey', 0)")
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " neutral, status, home_goals, away_goals, source)"
        " VALUES (9, 203, 2026, '2026-09-20T17:00:00+00:00', 2, 1, 0, 'FT', 1, 1, 'test')"
    )
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " neutral, status, home_goals, away_goals, source)"
        " VALUES (10, 203, 2026, '2026-10-10T17:00:00+00:00', 1, 2, 0, 'FT', 2, 1, 'test')"
    )
    for outc, pr in (("Home", 1.9), ("Draw", 3.4), ("Away", 4.1)):
        conn.execute(
            "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
            " minutes_before_kickoff, missing)"
            " VALUES (10, 'Pinnacle', '1x2', ?, ?, '2026-10-10T15:00:00+00:00', 120, 0)",
            (outc, pr),
        )
    conn.commit()
    samples = walkforward.collect(conn, limit=50)
    assert len(samples) == 1
    s = samples[0]
    assert np.isclose(sum(s["model"]["p1x2"]), 1.0)
    assert np.isclose(sum(s["hybrid"]["p1x2"]), 1.0)
    assert s["outcome"] == 0


def test_lineup_adjust_max_log_clip():
    from matchsim.model import lineup_adjust

    beta = {"r_att": 1.0, "a_att": 1.0, "r_def": 1.0, "gk": 1.0}
    huge = np.array([10.0, 10.0, 10.0])
    neg = np.array([-10.0, -10.0, -10.0])
    lh, la, _ = lineup_adjust.adjust(1.5, 1.2, huge, neg, beta=beta)
    assert np.isclose(np.log(lh / 1.5), lineup_adjust.MAX_LOG)
    assert np.isclose(np.log(la / 1.2), -lineup_adjust.MAX_LOG)


def test_lineup_est_xi_scale_halves_log_effect():
    from matchsim.model import lineup_adjust

    beta = {"r_att": 0.1, "a_att": 0.2, "r_def": 0.05, "gk": 0.0}
    d_h = np.array([0.4, 0.2, 0.0])
    d_a = np.array([-0.2, 0.1, 0.0])
    lh_full, la_full, _ = lineup_adjust.adjust(1.5, 1.2, d_h, d_a, beta=beta)
    lh_est, la_est, _ = lineup_adjust.adjust(
        1.5, 1.2, d_h * lineup_adjust.EST_XI_SCALE, d_a * lineup_adjust.EST_XI_SCALE, beta=beta
    )
    assert np.isclose(np.log(lh_est / 1.5), 0.5 * np.log(lh_full / 1.5))
    assert np.isclose(np.log(la_est / 1.2), 0.5 * np.log(la_full / 1.2))


def test_draw_k_diagonal_correction():
    from matchsim.sim import analytic

    m0 = analytic.score_matrix_uncertain(1.4, 1.3, -0.05, 0.08, 0.08, draw_k=0.0)
    mk = analytic.score_matrix_uncertain(1.4, 1.3, -0.05, 0.08, 0.08, draw_k=0.10)
    assert np.isclose(m0.sum(), 1.0)
    assert np.isclose(mk.sum(), 1.0)
    assert np.trace(mk) > np.trace(m0)
    m_plain = analytic.score_matrix(1.4, 1.3, -0.05)
    m_zero = analytic.score_matrix_uncertain(1.4, 1.3, -0.05, 0.0, 0.0, draw_k=0.0)
    assert np.allclose(m_plain, m_zero)


def test_dixon_coles_combine_and_zero_weight():
    from matchsim.model import dixon_coles

    long_m = dixon_coles.DixonColes(
        teams=[1, 2],
        att=np.array([0.4, -0.4]),
        defence=np.array([0.2, -0.2]),
        mu=0.3,
        home=0.25,
        rho=-0.06,
        n_matches={1: 20, 2: 20},
    )
    fast_m = dixon_coles.DixonColes(
        teams=[1, 2],
        att=np.array([0.8, -0.8]),
        defence=np.array([-0.2, 0.2]),
        mu=0.1,
        home=0.1,
        rho=-0.02,
        n_matches={1: 20, 2: 20},
    )
    c0 = dixon_coles.combine(long_m, fast_m, 0.0)
    assert np.allclose(c0.att, long_m.att)
    assert np.allclose(c0.defence, long_m.defence)
    c25 = dixon_coles.combine(long_m, fast_m, 0.25)
    assert np.allclose(c25.att, 0.75 * long_m.att + 0.25 * fast_m.att)
    assert np.allclose(c25.defence, 0.75 * long_m.defence + 0.25 * fast_m.defence)
    assert c25.mu == long_m.mu and c25.home == long_m.home and c25.rho == long_m.rho


def test_league_params_fallback_clipping_and_signature(tmp_path, monkeypatch):
    import time

    import yaml

    from matchsim import config
    from matchsim.model import league_params, market_blend

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert league_params.get(203, "xi", 0.002) == 0.002
    assert league_params.global_get("draw_k", 0.0) == 0.0
    sig1 = league_params.signature()

    p = tmp_path / "lig_parametreleri.yaml"
    p.write_text(
        yaml.safe_dump(
            {
                "enabled": True,
                "global": {"draw_k": 0.99, "fast_w": 0.25},
                "leagues": {203: {"xi": 0.05, "market_w_ab": 0.55, "market_w_cm": 0.72}},
            }
        ),
        encoding="utf-8",
    )
    assert league_params.global_get("draw_k", 0.0) == 0.25  # clipped to hi
    assert league_params.get(203, "xi", 0.002) == 0.006  # clipped to hi
    w_ab, w_cm = market_blend.weights(league_id=203)
    assert np.isclose(w_ab, 0.55) and np.isclose(w_cm, 0.72)
    sig2 = league_params.signature()
    assert sig2 != sig1

    time.sleep(0.02)
    p.write_text(yaml.safe_dump({"enabled": False}), encoding="utf-8")
    assert league_params.get(203, "xi", 0.002) == 0.002
    assert league_params.signature() != sig2


def test_performans_page_renders_empty_walkforward(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from matchsim import config
    from matchsim.db import repo

    db = tmp_path / "perf.sqlite"
    c = repo.connect(db)
    c.close()

    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "app"))
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    import ui as ui_mod

    ui_mod.conn.clear()

    at = AppTest.from_file(root / "app/views/performans.py", default_timeout=20).run()
    assert not at.exception
    assert any("Saf model" in s.value for s in at.subheader)


def test_league_tuning_writes_yaml_and_respects_gate(tmp_path, monkeypatch):
    from matchsim import config
    from matchsim.eval import league_tuning
    from matchsim.model import league_params

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    # 350 ornek: piyasa gercege cok yakin, saf model gurultulu -> yuksek w secilmeli
    samples = []
    for i in range(350):
        hg, ag = (2, 0) if i % 3 == 0 else (1, 1) if i % 3 == 1 else (0, 2)
        s = _sample(i + 1, hg, ag, 0.34, 0.33, 0.33, False)
        s["model"]["rho"] = -0.06
        s["model"]["sd_h"] = 0.08
        s["model"]["sd_a"] = 0.08
        s["market"]["p1x2"] = (
            [0.75, 0.15, 0.10]
            if i % 3 == 0
            else [0.15, 0.70, 0.15]
            if i % 3 == 1
            else [0.10, 0.15, 0.75]
        )
        samples.append(s)

    rep = league_tuning.run(conn=None, save=True, samples=samples)
    assert league_params.params_path().exists()
    assert rep["olcum"]["n_total"] == 350
    assert 203 in rep["olcum"]["leagues"]


def test_ayarlar_hides_disabled_boxes_and_opens_sportmonks_key(tmp_path, monkeypatch):
    from pathlib import Path

    import yaml
    from streamlit.testing.v1 import AppTest

    from matchsim import config
    from matchsim.db import repo

    db = tmp_path / "ayar.sqlite"
    c = repo.connect(db)
    c.close()
    local_cfg = tmp_path / "settings.local.yaml"
    local_cfg.write_text(
        yaml.safe_dump(
            {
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
    mds = [m.value for m in at.markdown]
    assert not any("ESPN kapsamı" in v for v in mds)
    assert not any("Tarayıcı (WhoScored ve FBref)" in v for v in mds)

    at.selectbox(key="api_key_source_pick").set_value("sportmonks").run()
    assert not at.exception
    assert any(t.key == "new_key_sportmonks" for t in at.text_input)


def test_connect_skips_migrate_when_schema_current(tmp_path, monkeypatch):
    from matchsim.db import repo

    db = tmp_path / "ready.sqlite"
    c1 = repo.connect(db)
    assert c1.execute("PRAGMA user_version").fetchone()[0] == repo.SCHEMA_VERSION
    c1.close()

    repo._READY.clear()

    def _boom(_conn):
        raise AssertionError("migrate guncel semada tekrar calismamali")

    monkeypatch.setattr(repo, "migrate", _boom)
    c2 = repo.connect(db)
    assert c2.execute("SELECT 1").fetchone()[0] == 1
    c2.close()






