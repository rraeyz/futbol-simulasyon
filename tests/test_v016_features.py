"""v0.16.0 testleri: piyasa destekli hibrit kalibrasyon, sozde-xG agirligi, sizinti kilidi ve tek arama UX."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from streamlit.testing.v1 import AppTest

from matchsim import config, service
from matchsim.db import repo
from matchsim.model import dixon_coles, market_blend
from matchsim.model.lambdas import Prediction
from matchsim.sim import analytic


def test_market_blend_inverts_lambdas_and_respects_tiers():
    # Kademe B lig ici mac: %65 piyasa agirligi
    p_ab = Prediction(
        1.03,
        1.91,
        -0.074,
        "Dixon-Coles + Elo (lig içi)",
        {"home": ("B", ""), "away": ("B", "")},
        contributions={"home": [], "away": []},
    )
    mkt = {
        "bookmaker": "Pinnacle",
        "captured_utc": "2026-12-13T17:00:00+00:00",
        "1x2": [0.157, 0.193, 0.650],
        "ou": [0.58, 0.42],
    }
    info_ab = market_blend.apply(p_ab, mkt, enabled=True)
    assert info_ab is not None and info_ab["applied"] is True
    assert info_ab["weight"] == market_blend.DEFAULT_WEIGHT_AB
    assert info_ab["low_data"] is False
    # Hibrit deplasman olasiligi saf model (%57) ile Pinnacle (%65) arasinda olmali
    sd_h, sd_a = analytic.tier_lambda_sd(p_ab.tiers, p_ab.method)
    mat_after = analytic.score_matrix_uncertain(p_ab.lambda_home, p_ab.lambda_away, p_ab.rho, sd_h, sd_a)
    mk_after = analytic.markets(mat_after)
    assert 0.59 < mk_after["1x2"]["2"] < 0.64
    assert abs(sum(mk_after["1x2"].values()) - 1.0) < 1e-6
    assert abs(mk_after["over_under"]["2.5"]["ust"] + mk_after["over_under"]["2.5"]["alt"] - 1.0) < 1e-6

    # Kademe C / Avrupa kupasi: %78 piyasa agirligi
    p_cm = Prediction(
        1.80,
        1.54,
        -0.08,
        "Elo köprüsü (beyondELO)",
        {"home": ("C", ""), "away": ("B", "")},
        contributions={"home": [], "away": []},
    )
    info_cm = market_blend.apply(p_cm, mkt, enabled=True)
    assert info_cm is not None and info_cm["applied"] is True
    assert info_cm["weight"] == market_blend.DEFAULT_WEIGHT_CM
    assert info_cm["low_data"] is True

    # Kapaliyken lambdalara dokunmaz
    p_off = Prediction(
        1.20, 1.40, -0.05, "Dixon-Coles + Elo (lig içi)", {"home": ("B", ""), "away": ("B", "")}
    )
    info_off = market_blend.apply(p_off, mkt, enabled=False)
    assert info_off is not None and info_off["applied"] is False
    assert p_off.lambda_home == 1.20 and p_off.lambda_away == 1.40


def test_market_probs_blocks_post_kickoff_odds_leakage(tmp_path):
    conn = repo.connect(tmp_path / "m.sqlite")
    t1 = conn.execute("INSERT INTO teams (name, country) VALUES ('Ev', 'Turkey')").lastrowid
    t2 = conn.execute("INSERT INTO teams (name, country) VALUES ('Dep', 'Turkey')").lastrowid
    ko = "2026-12-14T17:00:00+00:00"
    mid = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (203, 2026, ?, ?, ?, 'NS')",
        (ko, t1, t2),
    ).lastrowid
    # Mac basladiktan SONRA yakalanmis oran (sizinti testi)
    for outc, price in (("Home", 2.0), ("Draw", 3.4), ("Away", 3.8)):
        conn.execute(
            "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
            " minutes_before_kickoff) VALUES (?, 'Pinnacle', '1x2', ?, ?, '2026-12-14T18:00:00+00:00', 0)",
            (mid, outc, price),
        )
    conn.commit()
    assert service.market_probs(conn, mid, before_utc=ko) is None

    # Mac baslamadan ONCE yakalanmis oran -> okunmali
    for outc, price in (("Home", 2.1), ("Draw", 3.3), ("Away", 3.6)):
        conn.execute(
            "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
            " minutes_before_kickoff) VALUES (?, 'Pinnacle', '1x2', ?, ?, '2026-12-14T16:00:00+00:00', 60)",
            (mid, outc, price),
        )
    conn.commit()
    mp = service.market_probs(conn, mid, before_utc=ko)
    assert mp is not None and mp["bookmaker"] == "Pinnacle"


def test_dixon_coles_targets_uses_higher_goal_weight_for_sot_proxy(monkeypatch):
    monkeypatch.setattr(dixon_coles, "_learned_param", lambda k, default, lo, hi: default)
    # 1. macta gercek xG var (0.55 agirlik), 2. macta sadece isabetli sut vekili var (0.75 agirlik)
    hg = [0.0, 0.0, 2.0, 2.0]
    ag = [1.0, 1.0, 1.0, 1.0]
    hxg = [2.0, None, 2.0, None]
    axg = [1.0, None, 1.0, None]
    hsot = [4.0, 4.0, 4.0, 4.0]
    asot = [2.0, 2.0, 2.0, 2.0]
    th, _ta = dixon_coles.targets(hg, ag, hxg, axg, hsot, asot)
    # Gercek xG'li mac: 0.55 * 0 + 0.45 * 2.0 = 0.90
    assert np.isclose(th[0], 0.90, atol=1e-6)
    # Yalniz isabetli sutlu mac: rate = 4/16 = 0.25 -> proxy = 1.0 -> 0.75 * 0 + 0.25 * 1.0 = 0.25
    assert np.isclose(th[1], 0.25, atol=1e-6)


def test_oyuncu_single_search_and_ayarlar_hybrid_toggle(tmp_path, monkeypatch):
    db = tmp_path / "ui_v016.sqlite"
    conn = repo.connect(db)
    t1 = conn.execute("INSERT INTO teams (name, country) VALUES ('Al-Nassr', 'Saudi Arabia')").lastrowid
    t2 = conn.execute("INSERT INTO teams (name, country) VALUES ('Bahia', 'Brazil')").lastrowid
    m1 = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
        " home_goals, away_goals, status) VALUES (307, 2026, '2026-11-10T18:00:00+00:00', ?, ?, 2, 1, 'FT')",
        (t1, t2),
    ).lastrowid
    p1 = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Cristiano Ronaldo', 'FW')", (t1,)
    ).lastrowid
    p2 = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Ronaldo', 'GK')", (t2,)
    ).lastrowid
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists, shots)"
        " VALUES (?, ?, ?, 90, 1, 1, 4)",
        (m1, p1, t1),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists, shots)"
        " VALUES (?, ?, ?, 90, 0, 0, 0)",
        (m1, p2, t2),
    )
    conn.commit()
    conn.close()

    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "app"))
    monkeypatch.setattr(config, "DB_PATH", db)
    import streamlit as st
    import ui as ui_mod

    ui_mod.conn.clear()
    st.cache_data.clear()

    # 1. Bos acilista tek arama kutusu var, kafa karistiran sag selectbox yok
    at = AppTest.from_file(root / "app/views/oyuncu.py", default_timeout=20).run()
    assert not at.exception
    assert len(at.text_input) == 1
    assert len(at.selectbox) == 0

    # 2. 'Cristiano Ronaldo' tek eslesme -> selectbox olmadan dogrudan profil acilir
    at.text_input[0].set_value("Cristiano Ronaldo").run()
    assert not at.exception
    assert len(at.selectbox) == 0
    assert any("Cristiano Ronaldo" in sh.value for sh in at.subheader)

    # 3. 'ronaldo' 2 eslesme -> tek 'Eşleşen oyuncular (2)' secicisi cikar
    at.text_input[0].set_value("ronaldo").run()
    assert not at.exception
    assert len(at.selectbox) == 1
    assert "2" in at.selectbox[0].label

    # 4. Ayarlar -> Simulasyon sekmesinde piyasa hibrit anahtari mevcut
    at_cfg = AppTest.from_file(root / "app/views/ayarlar.py", default_timeout=20).run()
    at_cfg.session_state["ayarlar_active_section"] = "Simülasyon"
    at_cfg.run()
    assert not at_cfg.exception
    assert any("Piyasa destekli hibrit" in tg.label for tg in at_cfg.toggle)

    ui_mod.conn.clear()
