"""Bos veritabaniyla (yeni kurulum) sayfalar cokmemeli, kullaniciya ne yapacagini soylemeli."""

import pytest
from streamlit.testing.v1 import AppTest

from matchsim import config


@pytest.mark.parametrize(
    "page", ["sezon", "performans", "turnuva", "veri_durumu", "kesfet", "canli", "takim", "oyuncu"]
)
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


def test_probability_layers_coin_flip_group(monkeypatch):
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    import ui

    k = {
        "1x2": {"1": 0.503, "X": 0.25, "2": 0.247},
        "double_chance": {"1X": 0.753, "12": 0.75, "X2": 0.497},
        "over_under": {f"{t}.5": {"ust": u, "alt": 1 - u} for t, u in enumerate([0.95, 0.8, 0.6, 0.3, 0.12])},
        "btts": {"var": 0.52, "yok": 0.48},
    }
    groups = {n.split(" (")[0]: dict(v) for n, v in ui.layers(k).items()}
    assert "Maç sonucu 1" in groups["Yazı tura"] and "Maç sonucu X" in groups["Düşük olasılık"]
    assert "2.5 Üst" in groups["Dengeli"] and "Çifte şans 1X" in groups["Yüksek olasılık"]
    assert sum(map(len, groups.values())) == 18  # her secenek tek grupta


def test_settings_key_pool_list(tmp_path, monkeypatch):
    from matchsim import keystore

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "a.sqlite")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    for n in ("API_FOOTBALL_KEY", "API_FOOTBALL_KEY_2"):
        monkeypatch.setenv(n, "")  # keystore.save ortami degistirir; test sonunda geri alinir
    keystore.save_pool("API_FOOTBALL_KEY", ["birinci-1111", "ikinci-2222"])
    at = AppTest.from_file("../app/views/ayarlar.py", default_timeout=60).run()
    assert not at.exception, at.exception
    at.button(key="down_api_football_0").click().run()  # ilk anahtari asagi tasi
    assert not at.exception, at.exception
    assert keystore.pool("API_FOOTBALL_KEY") == ["ikinci-2222", "birinci-1111"]
    at.button(key="del_api_football_1").click().run()
    assert keystore.pool("API_FOOTBALL_KEY") == ["ikinci-2222"]


def test_settings_browser_box_and_sidebar_errors(tmp_path, monkeypatch):
    from matchsim.ingest import scheduler

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "b.sqlite")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    config.save_local("soccerdata.whoscored", True)
    at = AppTest.from_file("../app/views/ayarlar.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("Tarayıcı" in m.value for m in at.markdown)
    monkeypatch.setattr(scheduler, "LAST_FREE_JOB", tmp_path / "son.json")
    (tmp_path / "son.json").write_text(
        '{"utc": "2026-12-12T00:00:00+00:00", "report": {"fbref": {"hatalar": ["x"]}}}'
    )
    page = AppTest.from_file("../app/views/veri_durumu.py", default_timeout=60).run()
    assert not page.exception, page.exception
    assert any("fbref: x" in e.value for e in page.error)


def test_settings_exposes_espn_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "espn-settings.sqlite")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    config.save_local("soccerdata.whoscored", True)
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    at = AppTest.from_file("../app/views/ayarlar.py", default_timeout=60).run()
    assert not at.exception, at.exception
    labels = [x.label for x in at.get("multiselect")]
    assert "ESPN ligleri ve Avrupa kupaları" in labels
    assert "Tarayıcıyla taranacak ligler" in labels
    assert "Verileri şimdi güncelle" in [x.label for x in at.button]
    assert "Güncellemeyi durdur" in [x.label for x in at.button]
    assert "ESPN ayrıntısı" in [x.label for x in at.selectbox]


def test_home_screen_shows_started_and_finished_matches(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from matchsim.db import repo

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "h.sqlite")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    for t in (1, 2, 3, 4):
        conn.execute("INSERT INTO teams (id, name) VALUES (?, ?)", (t, f"T{t}"))
    now = datetime.now(UTC)
    for i, (h, a, hours, goals) in enumerate([(1, 2, 1, None), (3, 4, 5, (0, 2))], start=1):
        ko = (now - timedelta(hours=hours)).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO matches (id, competition, kickoff_utc, home_team_id, away_team_id, home_goals,"
            " away_goals) VALUES (?, 203, ?, ?, ?, ?, ?)",
            (i, ko, h, a, *(goals or (None, None))),
        )
        conn.execute(
            "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, p_home, p_draw, p_away,"
            " p_over25, p_btts, lambda_home, lambda_away, scores_json, data_tier, locked)"
            " VALUES (?, 'x', ?, 1, 0.5, 0.3, 0.2, 0.5, 0.4, 1.5, 1.0, '[[0, 2, 0.05]]', 'C', 1)",
            (i, ko),
        )
    conn.commit()
    import streamlit as st

    st.cache_resource.clear()  # onceki testin veritabani baglantisi onbellekte kalmasin
    at = AppTest.from_file("../app/views/maclar.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert "Başlayan ve biten maçlar" in [h.value for h in at.subheader]
    html_ = " ".join(str(h.proto.body) for h in at.get("html"))
    assert "Oynanıyor" in html_ and "Bitti" in html_ and "Sonuç 0-2" in html_


def test_explore_page_filters_players_teams_leagues(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from matchsim import explore
    from matchsim.db import repo

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "k.sqlite")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    conn.execute(
        "INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey'), (1, 'DK', 'World')"
    )
    conn.executemany(
        "INSERT INTO teams (id, name, country, national) VALUES (?, ?, ?, ?)",
        [
            (1, "Fenerbahçe", "Turkey", 0),
            (2, "Galatasaray", "Turkey", 0),
            (3, "Türkiye", "Turkey", 1),
            (4, "İtalya", "Italy", 1),
        ],
    )
    conn.executemany(
        "INSERT INTO players (id, team_id, name, position) VALUES (?, ?, ?, ?)",
        [(10, 1, "Forvet A", "FW"), (20, 2, "Kaleci B", "GK"), (30, 3, "Milli C", "MF")],
    )
    ko = (datetime.now(UTC) - timedelta(days=3)).isoformat(timespec="seconds")
    for mid, comp, h, a, hg, ag, xg in [(1, 203, 1, 2, 2, 1, (1.8, 0.7)), (2, 1, 3, 4, 0, 0, (None, None))]:
        conn.execute(
            "INSERT INTO matches (id, competition, kickoff_utc, home_team_id, away_team_id, home_goals,"
            " away_goals, home_xg, away_xg) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (mid, comp, ko, h, a, hg, ag, *xg),
        )
    conn.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists, rating, xg,"
        " position, substitute) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
        [
            (1, 10, 1, 90, 2, 0, 8.1, 1.2, "FW"),
            (1, 20, 2, 90, 0, 0, 6.4, None, "GK"),
            (2, 30, 3, 90, 0, 1, 7.0, None, "MF"),
        ],
    )
    conn.commit()
    everyone = explore.players(conn, explore.Filter())
    assert {p["name"] for p in everyone} == {"Forvet A", "Kaleci B", "Milli C"}
    assert everyone[0]["name"] == "Forvet A" and everyone[0]["ga90"] == 2.0
    nat = explore.players(conn, explore.Filter(kind="national"))
    assert [p["name"] for p in nat] == ["Milli C"]
    assert [p["name"] for p in explore.players(conn, explore.Filter(), positions=["GK"])] == ["Kaleci B"]
    assert explore.players(conn, explore.Filter(countries=["Italy"])) == []
    t = {r["name"]: r for r in explore.teams(conn, explore.Filter(leagues=[203]))}
    assert (
        set(t) == {"Fenerbahçe", "Galatasaray"}
        and t["Fenerbahçe"]["ppg"] == 3
        and t["Fenerbahçe"]["xgf"] == 1.8
    )
    lg = {r["name"]: r for r in explore.leagues(conn, explore.Filter())}
    assert lg["Süper Lig"]["home_w"] == 100 and lg["Süper Lig"]["xg_cov"] == 100 and lg["DK"]["draw"] == 100
    assert len(explore.player_matches(conn, 10, explore.Filter())) == 1
    import streamlit as st

    st.cache_resource.clear()
    at = AppTest.from_file("../app/views/kesfet.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert len(at.dataframe) >= 1


def test_team_player_and_live_pages_with_data(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    import streamlit as st

    from matchsim.db import repo

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "tpo.sqlite")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    conn.execute("INSERT INTO teams (id, name, country, national) VALUES (1, 'Fenerbahçe', 'Turkey', 0)")
    conn.execute("INSERT INTO teams (id, name, country, national) VALUES (2, 'Galatasaray', 'Turkey', 0)")
    conn.execute("INSERT INTO players (id, team_id, name, position) VALUES (10, 1, 'Forvet A', 'FW')")
    ko = (datetime.now(UTC) - timedelta(days=2)).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " home_goals, away_goals) VALUES (1, 203, 2026, ?, 1, 2, 2, 1)",
        (ko,),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists,"
        " rating, position, substitute) VALUES (1, 10, 1, 90, 2, 0, 8.4, 'FW', 0)"
    )
    conn.execute(
        "INSERT INTO elo (team_id, date, elo, source) VALUES (1, '2026-12-01', 1650, 'clubelo')"
    )
    conn.commit()
    st.cache_resource.clear()

    for view in ("takim", "oyuncu", "canli"):
        at = AppTest.from_file(f"../app/views/{view}.py", default_timeout=60).run()
        assert not at.exception, f"{view}: {at.exception}"

    # Canli manuel simulasyon dugmesi hatasiz calismali
    at_live = AppTest.from_file("../app/views/canli.py", default_timeout=60).run()
    at_live = at_live.button(key="lv_manual_btn").click().run()
    assert not at_live.exception, at_live.exception
    assert any("Dakika" in c.value for c in at_live.caption)


def test_settings_started_and_favorites_controls(tmp_path, monkeypatch):
    import streamlit as st

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "st.sqlite")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    st.cache_resource.clear()
    at = AppTest.from_file("../app/views/ayarlar.py", default_timeout=60).run()
    at.session_state["ayarlar_active_section"] = "Görünüm"
    at = at.run()
    assert not at.exception, at.exception
    toggle_labels = [t.label for t in at.toggle]
    assert "Maçlar ekranında 'Başlayan ve biten maçlar' bölümünü göster" in toggle_labels
    assert "'Yalnızca tahmini olanlar' varsayılan olarak açık olsun" in toggle_labels
    ms_labels = [m.label for m in at.multiselect]
    assert "Favori ligler (Maçlar ekranında en üstte gösterilir)" in ms_labels
    assert "Favori takımlar (Maçlar ekranında en üstte gösterilir)" in ms_labels


def test_batch_simulation_ui_and_retrospective_performance_separation(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    import streamlit as st

    from matchsim.db import repo

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "batch_ui.sqlite")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    conn.execute("INSERT INTO teams (id, name, country, national) VALUES (1, 'Fenerbahçe', 'Turkey', 0)")
    conn.execute("INSERT INTO teams (id, name, country, national) VALUES (2, 'Beşiktaş', 'Turkey', 0)")
    now = datetime.now(UTC)
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " home_goals, away_goals) VALUES (1, 203, 2026, ?, 1, 2, 2, 1)",
        ((now - timedelta(days=1)).isoformat(timespec="seconds"),),
    )
    conn.execute(
        "INSERT INTO matches (id, competition, season, kickoff_utc, home_team_id, away_team_id,"
        " status) VALUES (2, 203, 2026, ?, 2, 1, 'NS')",
        ((now + timedelta(days=2)).isoformat(timespec="seconds"),),
    )
    conn.commit()
    st.cache_resource.clear()

    at = AppTest.from_file("../app/views/maclar.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert "Kalan 1 maçı" in at.button(key="run_batch_btn").label
    assert not any("kombine" in e.label for e in at.expander)
    at = at.button_group(key="batch_when").set_value("all").run()
    at = at.button(key="run_batch_btn").click().run()
    assert not at.exception, at.exception
    assert any("2 maç işlendi" in s.value for s in at.success)

    assert at.button(key="run_batch_btn").disabled
    at = at.toggle(key="batch_refresh").set_value(True).run()
    assert "Tüm 2 maçı" in at.button(key="run_batch_btn").label
    assert not at.button(key="run_batch_btn").disabled
    at = at.button(key="up_open_2").click().run()
    assert not at.exception, at.exception
    sid = at.session_state["sim"]
    at = at.slider(key=f"att_home_{sid}").set_value(10).run()
    at = at.button(key="replay_match").click().run()
    assert not at.exception, at.exception
    assert at.session_state["sim"] == sid
    assert at.slider(key=f"att_home_{sid}").value == 0
    assert conn.execute("SELECT count(*) FROM simulations WHERE match_id=2").fetchone()[0] == 1

    # Performans sayfasinda geriye donuk simulasyonlar ayri bolumde gorunmeli
    at_perf = AppTest.from_file("../app/views/performans.py", default_timeout=60).run()
    assert not at_perf.exception, at_perf.exception
    assert any("Geriye dönük simülasyonlar" in h.value for h in at_perf.subheader)

    # Baslayan ve biten maclar ayardan kapatilinca gizlenmeli
    config.save_local("app.show_started_matches", False)
    at_hidden = AppTest.from_file("../app/views/maclar.py", default_timeout=60).run()
    assert "Başlayan ve biten maçlar" not in [h.value for h in at_hidden.subheader]


def test_batch_plan_skips_saved_across_pages_and_ignores_duplicates(monkeypatch):
    import sqlite3

    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    from components.batch import plan

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE simulations(match_id INTEGER)")
    conn.executemany("INSERT INTO simulations VALUES(?)", [(i,) for i in range(505)] + [(0,), (None,)])
    rows = [dict(id=i, status="NS") for i in range(520)]
    all_rows, remaining = plan(conn, rows + rows + [dict(id=520, status="PST")])
    assert all_rows == rows
    assert remaining == rows[505:]
    assert plan(conn, []) == ([], [])
    conn.close()
