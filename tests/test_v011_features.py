"""v0.11.0 ozellikleri icin birim testleri: eslesmeyen takim cozucu, VPN anahtarlari,
otomatik guncelleme, surecler arasi kilit, fotograf max_wait ve sizintisiz oz-ogrenme.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import yaml

from matchsim import config, media
from matchsim.db import aliases, repo
from matchsim.eval import self_learn
from matchsim.ingest import free_sources, router, scheduler
from matchsim.model import dixon_coles


def _db(tmp_path: Path) -> sqlite3.Connection:
    return repo.connect(tmp_path / "test.sqlite")


def _add_team(conn: sqlite3.Connection, name: str, country: str = "") -> int:
    cur = conn.execute("INSERT INTO teams(name, country, national) VALUES (?, ?, 0)", (name, country))
    return int(cur.lastrowid)


def test_iberia_and_borac_aliases_auto_resolve(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    t1 = _add_team(conn, "Iberia Tbilisi", "Georgia")
    t2 = _add_team(conn, "Borac", "Bosnia")
    conn.commit()

    assert aliases.find_or_create(conn, "odds_api", "FC Iberia 1999", "FC Iberia 1999", None) == t1
    assert aliases.find_or_create(conn, "odds_api", "FK Borac Banja Luka", "FK Borac Banja Luka", None) == t2


def test_unmatched_suggest_bind_and_create_persist_locally(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    gal = _add_team(conn, "Galatasaray", "Turkey")
    _add_team(conn, "Fenerbahce", "Turkey")
    conn.commit()

    sugg = aliases.suggest_matches(conn, "Galatasaray SK Istanbul", limit=5)
    assert sugg and sugg[0]["id"] == gal

    aliases.bind_unmatched(conn, "odds_api", "Galatasaray SK Istanbul", gal)
    assert aliases.local_aliases_path().exists()
    assert (
        aliases.find_or_create(conn, "odds_api", "Galatasaray SK Istanbul", "Galatasaray SK Istanbul", None)
        == gal
    )

    new_tid = aliases.create_unmatched(conn, "odds_api", "FC Yeni Deneme", country="Turkey")
    assert aliases.find_or_create(conn, "odds_api", "FC Yeni Deneme", "FC Yeni Deneme", None) == new_tid


def test_vpn_source_toggles_disable_fdu_and_api_football(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    monkeypatch.setattr(free_sources, "football_data_uk_enabled", lambda: False)
    assert free_sources.load_football_data_uk(conn) == {}
    assert free_sources.load_fixtures(conn) == 0

    monkeypatch.setattr(router, "api_football_enabled", lambda: False)
    ok, why = router.status(conn, "api_football")
    assert ok is False and "kapalı" in why


def test_dismiss_unmatched_and_maybe_auto_update(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(scheduler, "LAST_FREE_JOB", tmp_path / "son_guncelleme.json")
    scheduler.LAST_FREE_JOB.write_text(
        json.dumps(
            {
                "utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "report": {"oranlar": {"eslesmeyen": ["FC Iberia 1999", "FK Borac Banja Luka"]}},
                "eslesmeyen_takimlar": [
                    {"kaynak": "oranlar", "takim_adi": "FC Iberia 1999"},
                    {"kaynak": "oranlar", "takim_adi": "FK Borac Banja Luka"},
                ],
            }
        ),
        encoding="utf-8",
    )
    scheduler.dismiss_unmatched("oranlar", "FC Iberia 1999")
    after = json.loads(scheduler.LAST_FREE_JOB.read_text(encoding="utf-8"))
    assert [r["takim_adi"] for r in after["eslesmeyen_takimlar"]] == ["FK Borac Banja Luka"]

    called = []
    monkeypatch.setattr(scheduler, "start_free_job", lambda: (called.append(1) or True))
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {"collector": {"auto_update_enabled": True, "auto_update_hours": 6}},
    )
    assert scheduler.maybe_auto_update() is False
    assert not called

    old = (datetime.now(UTC) - timedelta(hours=8)).isoformat(timespec="seconds")
    after["utc"] = old
    scheduler.LAST_FREE_JOB.write_text(json.dumps(after), encoding="utf-8")
    assert scheduler.maybe_auto_update() is True
    assert len(called) == 1


def test_media_prefetch_respects_max_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    done_ids = []

    def fake_uri(kind: str, api_id: int, allow_network: bool = False, **_kw) -> str:
        if allow_network:
            done_ids.append(api_id)
        return ""

    monkeypatch.setattr(media, "data_uri", fake_uri)
    media.prefetch("players", [101, 102, 103], background=True, max_wait=1.0)
    assert set(done_ids) == {101, 102, 103}


def test_self_learn_error_analysis_and_learned_params(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    self_learn._PARAM_CACHE.update(path=None, mtime=None, data=None)
    dixon_coles._LEARNED_CACHE.update(path=None, mtime=None, data={})

    conn = _db(tmp_path)
    t1 = _add_team(conn, "Ev Takim", "Turkey")
    t2 = _add_team(conn, "Dep Takim", "Turkey")
    cur = conn.execute(
        """INSERT INTO matches(
            competition, season, kickoff_utc, home_team_id, away_team_id,
            status, home_goals, away_goals, source
           ) VALUES (203, 2025, '2026-01-10T17:00:00+00:00', ?, ?, 'FT', 0, 2, 'football_data_uk')""",
        (t1, t2),
    )
    mid = int(cur.lastrowid)
    conn.execute(
        """INSERT INTO predictions(
            match_id, created_at_utc, model_version, seed, data_tier,
            p_home, p_draw, p_away, lambda_home, lambda_away, locked
           ) VALUES (?, ?, ?, 42, ?, ?, ?, ?, ?, ?, 1)""",
        (mid, "2026-01-10T15:00:00+00:00", "v0.11", "B", 0.72, 0.18, 0.10, 1.9, 0.8),
    )
    conn.commit()

    err = self_learn.error_analysis(conn)
    assert err["n"] == 1
    assert err["avg_rps"] is not None and err["avg_rps"] > 0.3
    assert len(err["worst"]) == 1 and err["worst"][0]["skor"] == "0-2"

    (tmp_path / "ogrenilen_parametreler.yaml").write_text(
        yaml.safe_dump({"enabled": True, "goal_w": 0.35, "sup_scale": 1.05}),
        encoding="utf-8",
    )
    assert abs(self_learn.active_goal_w() - 0.35) < 1e-9
    assert abs(self_learn.active_sup_scale() - 1.05) < 1e-9
    th, _ = dixon_coles.targets([2.0], [1.0], [1.0], [1.0], [4.0], [3.0])
    assert np.isclose(th[0], 1.35)
    bh, ba = dixon_coles.blend_with_elo(2.0, 1.0, 1.0)
    assert np.isclose(bh, 2.025) and np.isclose(ba, 0.975)
