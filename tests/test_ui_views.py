"""10 sayfalik Streamlit gorunum, yerellestirme ve PyArrow hatasizlik testleri."""

import json
from datetime import UTC, datetime, timedelta

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from matchsim import config, service
from matchsim.db import repo
from matchsim.ingest import free_sources as fs
from matchsim.ingest import scheduler


def _seed_rich_db(conn):
    conn.execute("INSERT INTO leagues (id, name, country, season) VALUES (203, 'Süper Lig', 'Turkey', 2026)")
    conn.execute(
        "INSERT INTO leagues (id, name, country, season) VALUES (39, 'Premier League', 'England', 2026)"
    )
    t1 = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES ('Fenerbahçe', 'Turkey', 0)"
    ).lastrowid
    t2 = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES ('Galatasaray', 'Turkey', 0)"
    ).lastrowid
    t3 = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES ('Arsenal FC', 'England', 0)"
    ).lastrowid
    t4 = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES ('Chelsea', 'England', 0)"
    ).lastrowid

    now = datetime.now(UTC)
    past = (now - timedelta(days=2)).isoformat(timespec="seconds")
    fut = (now + timedelta(days=2)).isoformat(timespec="seconds")
    m1, _ = fs.store_match(conn, 203, 2026, past, t1, t2, 2, 1, "football_data_uk", xg=(1.9, 0.8))
    m2, _ = fs.store_match(conn, 39, 2026, past, t3, t4, 1, 0, "football_data_uk", xg=(1.5, 0.7))
    conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status, source)"
        " VALUES (203, 2026, ?, ?, ?, 'NS', 'football_data_uk')",
        (fut, t2, t1),
    )

    # Oyuncular: biri puanli, biri puansiz (None -> PyArrow ConversionError olmamali)
    p1 = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (101, ?, 'Edin Džeko', 'FW')", (t1,)
    ).lastrowid
    p2 = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (102, ?, 'Livaković', 'GK')", (t1,)
    ).lastrowid
    p3 = conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (103, ?, 'Bukayo Saka', 'FW')", (t3,)
    ).lastrowid

    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists,"
        " rating, xg, position, substitute, source) VALUES (?, ?, ?, 90, 2, 0, 8.2, 1.1, 'FW', 0, 'espn')",
        (m1, p1, t1),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists,"
        " rating, xg, position, substitute, source) VALUES (?, ?, ?, 90, 0, 0, NULL, NULL, 'GK', 0, 'espn')",
        (m1, p2, t1),
    )
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists,"
        " rating, xg, position, substitute, source) VALUES (?, ?, ?, 90, 1, 0, 7.9, 0.7, 'FW', 0, 'espn')",
        (m2, p3, t3),
    )
    conn.execute(
        "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, lambda_home, lambda_away,"
        " p_home, p_draw, p_away, p_over25, p_btts, data_tier, locked)"
        " VALUES (?, '0.1.0', ?, 1, 1.7, 1.1, 0.52, 0.26, 0.22, 0.55, 0.50, 'B', 1)",
        (m1, past),
    )
    conn.execute(
        "INSERT INTO elo (team_id, date, elo, source) VALUES (?, '2026-12-01', 1680, 'beyondelo')", (t1,)
    )
    conn.commit()
    return t1, t2, m1


ALL_VIEWS = [
    "maclar",
    "canli",
    "kesfet",
    "takim",
    "oyuncu",
    "sezon",
    "turnuva",
    "performans",
    "veri_durumu",
    "ayarlar",
]


@pytest.mark.parametrize("view", ALL_VIEWS)
def test_all_10_views_render_without_exception_or_pyarrow_error(tmp_path, monkeypatch, view):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / f"ui_{view}.sqlite")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))

    conn = repo.connect()
    _seed_rich_db(conn)
    monkeypatch.setattr(scheduler, "LAST_FREE_JOB", tmp_path / "son_ucretsiz.json")
    (tmp_path / "son_ucretsiz.json").write_text(
        json.dumps(
            {
                "utc": "2026-12-13T10:00:00+00:00",
                "report": {
                    "espn_kadro": {"eslesmeyen_takim": [f"Eksik Kulüp {i}" for i in range(7)]},
                    "sofascore": {"hatalar": ["Sofascore durduruldu: HTTPError: 403 Forbidden"]},
                },
                "eslesmeyen_takimlar": [
                    {"kaynak": "espn_kadro", "takim_adi": f"Eksik Kulüp {i}"} for i in range(7)
                ],
            }
        ),
        encoding="utf-8",
    )
    st.cache_resource.clear()
    st.cache_data.clear()

    at = AppTest.from_file(f"../app/views/{view}.py", default_timeout=60).run()
    assert not at.exception, f"{view} hatasi: {at.exception}"

    # Yasakli bahis ifadeleri (garanti/banko) hicbir gorunumde olmamali
    all_text = " ".join(
        [m.value for m in at.markdown]
        + [c.value for c in at.caption]
        + [w.value for w in at.warning]
        + [i.value for i in at.info]
    ).lower()
    for forbidden in ("banko", "garanti"):
        assert forbidden not in all_text, f"{view} yasakli kelime iceriyor: {forbidden}"


def test_settings_turkish_labels_and_scanned_empty_toggle(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "set.sqlite")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "settings.local.yaml")
    config.save_local("soccerdata.whoscored", True)
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    st.cache_resource.clear()

    at = AppTest.from_file("../app/views/ayarlar.py", default_timeout=60).run()
    assert not at.exception, at.exception
    num_labels = [n.label for n in at.number_input]
    assert "ESPN tek seferlik maç sınırı" in num_labels
    assert "Tarayıcı tek seferlik maç sınırı" in num_labels
    assert "ESPN Batch Limit" not in num_labels
    assert "Tarayıcı Batch Limit" not in num_labels
    toggle_labels = [t.label for t in at.toggle]
    assert "Boş dönen maçları önbelleğe al ve sonraki taramalarda atla" in toggle_labels


def test_veri_durumu_shows_all_unmatched_teams_and_sofascore_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "vd.sqlite")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    _seed_rich_db(conn)
    monkeypatch.setattr(scheduler, "LAST_FREE_JOB", tmp_path / "son.json")
    (tmp_path / "son.json").write_text(
        json.dumps(
            {
                "utc": "2026-12-13T10:00:00+00:00",
                "report": {
                    "espn_kadro": {"eslesmeyen_takim": [f"Kulüp {i}" for i in range(8)]},
                    "sofascore": {"hatalar": ["Sofascore: HTTPError 403 Forbidden"]},
                },
            }
        ),
        encoding="utf-8",
    )
    st.cache_resource.clear()
    at = AppTest.from_file("../app/views/veri_durumu.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("Çözüm ipucu" in e.value for e in at.error)
    assert any("Eşleşmeyen takım adlarının tamamını gör (8)" in ex.label for ex in at.expander)


def test_match_detail_renders_stat_cards_and_deduplicated_coupon(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "md.sqlite")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    conn = repo.connect()
    t1, t2, m1 = _seed_rich_db(conn)
    res = service.run(conn, t1, t2, "league", "2026-12-20T18:00:00+00:00", m1)
    st.cache_resource.clear()

    at = AppTest.from_file("../app/views/maclar.py", default_timeout=60)
    at.query_params["sim"] = str(res["id"])
    at = at.run()
    assert not at.exception, at.exception
    html_all = " ".join(str(h.proto.body) for h in at.get("html"))
    assert "ms-stat-card" in html_all
    assert at.button(key="replay_match").label == "Yeniden simüle et"
