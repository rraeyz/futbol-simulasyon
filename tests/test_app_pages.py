"""Bos veritabaniyla (yeni kurulum) sayfalar cokmemeli, kullaniciya ne yapacagini soylemeli."""

import pytest
from streamlit.testing.v1 import AppTest

from matchsim import config


@pytest.mark.parametrize("page", ["sezon", "performans", "turnuva", "veri_durumu"])
def test_pages_on_empty_database(tmp_path, monkeypatch, page):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bos.sqlite")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))  # sayfalarin ortak modulu (ui)
    at = AppTest.from_file(f"../app/views/{page}.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.info, "bos veride bilgi notu gosterilmeli"


def _coupon_page():
    import maclar

    from matchsim.sim import analytic

    m = analytic.score_matrix(2.07, 1.63, -0.05)
    res = {
        "id": 1,
        "matrix": m.tolist(),
        "markets": analytic.markets(m),
        "home": {"name": "Ev"},
        "away": {"name": "Deplasman"},
    }
    maclar.coupon_box(res)


def test_coupon_box_options_match_markets_and_combine(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bos.sqlite")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    monkeypatch.syspath_prepend(str(config.ROOT / "app" / "views"))
    at = AppTest.from_function(_coupon_page, default_timeout=60).run()
    assert not at.exception, at.exception
    ms = at.button_group(key="cp_1_Maç sonucu")
    at = ms.set_value(["MS 1"]).run()
    assert not at.exception, at.exception
    at = at.button_group(key="cp_1_Alt / Üst").set_value(["2.5 Üst"]).run()
    total = at.session_state["coupon"][1]["p"]

    import numpy as np

    from matchsim.sim import analytic

    m = analytic.score_matrix(2.07, 1.63, -0.05)
    x, y = np.indices(m.shape)
    assert total == pytest.approx(m[(x > y) & (x + y > 2)].sum())
    assert 0 < total < analytic.markets(m)["1x2"]["1"]
    # celisen secenekler sifir olasilik ve uyari verir
    at = at.button_group(key="cp_1_Maç sonucu").set_value(["MS 1", "MS 2"]).run()
    assert at.session_state["coupon"][1]["p"] == 0
    assert at.warning


def test_tournament_with_too_few_teams_warns_instead_of_crashing(tmp_path, monkeypatch):
    from matchsim import service
    from matchsim.db import repo

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.sqlite")
    conn = repo.connect()
    for t in (1, 2, 3, 4):
        conn.execute("INSERT INTO teams (id, name) VALUES (?, ?)", (t, f"T{t}"))
    conn.execute(
        "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (3, 2026, 'League Stage - 7', '2027-01-22T20:00:00+00:00', 1, 2, 'NS'),"
        " (3, 2026, 'League Stage - 7', '2027-01-22T20:00:00+00:00', 3, 4, 'NS')"
    )
    conn.commit()
    r = service.tournament_outlook(conn, 3, "2026-12-12T00:00:00+00:00")
    assert r == {"too_few_teams": 4, "needed": 36}


def test_performance_page_with_locked_predictions(tmp_path, monkeypatch):
    from matchsim.db import repo

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "p.sqlite")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    conn.execute(
        "INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey'), (3, 'AL', 'World')"
    )
    for t in (1, 2, 3):
        conn.execute("INSERT INTO teams (id, name) VALUES (?, ?)", (t, f"T{t}"))
    rows = [(203, 2, 1, 2, 1, "B"), (203, 1, 3, 0, 0, "B"), (3, 3, 2, 1, 3, "C")]
    for i, (comp, h, a, hg, ag, tier) in enumerate(rows, start=1):
        conn.execute(
            "INSERT INTO matches (id, competition, round, kickoff_utc, home_team_id, away_team_id,"
            " home_goals, away_goals) VALUES (?, ?, 'League Stage - 1', ?, ?, ?, ?, ?)",
            (i, comp, f"2026-12-0{i}T18:00:00+00:00", h, a, hg, ag),
        )
        conn.execute(
            "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, p_home, p_draw, p_away,"
            " p_over25, data_tier, locked) VALUES (?, 'x', '2026-12-01', 1, 0.5, 0.3, 0.2, 0.5, ?, 1)",
            (i, tier),
        )
    conn.commit()
    at = AppTest.from_file("../app/views/performans.py", default_timeout=60).run()
    assert not at.exception, at.exception
    texts = " ".join(m.value for m in at.markdown)
    assert "Kümülatif RPS" in texts and "Veri kademesine göre" in texts and "Maç tipine göre" in texts
