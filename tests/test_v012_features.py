"""v0.12.0 ozellikleri icin birim testleri: Routed.raw_dir/match, artimli guncelleme + canli loglar,
ESPN 1/2/3 yil araligi, canli biten skor kaydi, oyuncu xG katkisi, RPS skalasi ve AI risk profilleri.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from matchsim import config, live, preview
from matchsim.db import aliases, repo
from matchsim.eval import review
from matchsim.features import player_value
from matchsim.ingest import espn, router, scheduler


def _db(tmp_path: Path):
    return repo.connect(tmp_path / "v012.sqlite")


def _team(conn, name: str, country: str = "Turkey") -> int:
    return int(
        conn.execute("INSERT INTO teams(name, country, national) VALUES (?, ?, 0)", (name, country)).lastrowid
    )


def _player(conn, name: str, team_id: int, pos: str = "FW") -> int:
    return int(
        conn.execute(
            "INSERT INTO players(name, team_id, position) VALUES (?, ?, ?)", (name, team_id, pos)
        ).lastrowid
    )


def test_routed_exposes_raw_dir_match_and_injuries(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    conn = _db(tmp_path)
    api = router.Routed(conn)
    assert api.raw_dir == tmp_path / "raw" / "api_football"
    assert hasattr(api, "match") and callable(api.match)
    assert hasattr(api, "injuries") and callable(api.injuries)


def test_espn_date_range_supports_1_2_3_years():
    today = date(2026, 12, 13)
    s1, e1 = espn._date_range(today, 203, {"window": "Son 1 yıl"})
    s2, e2 = espn._date_range(today, 203, {"window": "Son 2 yıl"})
    s3, e3 = espn._date_range(today, 203, {"window": "Son 3 yıl"})
    assert (e1 - s1).days == 365
    assert (e2 - s2).days == 730
    assert (e3 - s3).days == 1095


def test_espn_new_aliases_resolve_common_clubs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    w = _team(conn, "Wolves", "England")
    q = _team(conn, "QPR", "England")
    conn.commit()
    assert (
        aliases.find_or_create(conn, "espn", "Wolverhampton Wanderers", "Wolverhampton Wanderers", None) == w
    )
    assert aliases.find_or_create(conn, "espn", "Queens Park Rangers", "Queens Park Rangers", None) == q


def test_scheduler_incremental_skip_and_shared_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    now_iso = datetime.now(UTC).isoformat(timespec="seconds")
    sig = scheduler._source_signature("milli")
    cp = {"milli": {"utc": now_iso, "sig": sig}}
    assert scheduler._should_skip_recent("milli", cp, force_full=False) is True
    assert scheduler._should_skip_recent("milli", cp, force_full=True) is False
    cp_diff = {"milli": {"utc": now_iso, "sig": "baska-imza"}}
    assert scheduler._should_skip_recent("milli", cp_diff, force_full=False) is False
    old_iso = (datetime.now(UTC) - timedelta(hours=8)).isoformat(timespec="seconds")
    cp_old = {"milli": {"utc": old_iso, "sig": sig}}
    assert scheduler._should_skip_recent("milli", cp_old, force_full=False) is False

    (tmp_path / "guncelleme.lock").write_text("123:1", encoding="utf-8")
    scheduler._write_shared_status(
        running=True, step="ESPN kadroları", step_index=13, step_total=14, logs=["[21:00:00] test log"]
    )
    st = scheduler.free_job_status()
    assert st["running"] is True and st["step"] == "ESPN kadroları"
    assert "[21:00:00] test log" in st["logs"]
    (tmp_path / "guncelleme.lock").unlink(missing_ok=True)
    scheduler._write_shared_status(running=False)


def test_player_value_uses_player_xg_when_present(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    t1 = _team(conn, "Ev")
    t2 = _team(conn, "Dep")
    p1 = _player(conn, "Golcu A", t1)
    p2 = _player(conn, "Golcu B", t1)
    mid = int(
        conn.execute(
            "INSERT INTO matches(competition, season, kickoff_utc, home_team_id, away_team_id,"
            " status, home_goals, away_goals, source)"
            " VALUES (203, 2025, '2026-01-10T17:00:00+00:00', ?, ?, 'FT', 1, 0, 'football_data_uk')",
            (t1, t2),
        ).lastrowid
    )
    conn.execute(
        "INSERT INTO player_match_stats(match_id, player_id, team_id, position, minutes, goals, assists,"
        " shots_on_target, xg, source) VALUES (?, ?, ?, 'FW', 90, 0, 0, 1, 1.8, 'fbref')",
        (mid, p1, t1),
    )
    conn.execute(
        "INSERT INTO player_match_stats(match_id, player_id, team_id, position, minutes, goals, assists,"
        " shots_on_target, xg, source) VALUES (?, ?, ?, 'FW', 90, 0, 0, 1, 0.0, 'fbref')",
        (mid, p2, t1),
    )
    conn.commit()
    vals = player_value.player_values(conn, "2026-01-15T17:00:00+00:00", [t1])
    assert vals.a(p1, "FW") > vals.a(p2, "FW")


def test_review_rps_grade_no_longer_calls_0122_bad():
    rv = review.review({"1": 0.32, "X": 0.30, "2": 0.38}, 2, 2, p_over25=0.42)
    joined = " ".join(rv["lines"])
    assert "kötü" not in joined
    assert "iyi" in joined


def test_live_fetch_saves_finished_match_score_and_preview_risk_profiles(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn = _db(tmp_path)
    t1 = _team(conn, "Fenerbahce")
    t2 = _team(conn, "Trabzonspor")
    mid = int(
        conn.execute(
            "INSERT INTO matches(competition, season, kickoff_utc, home_team_id, away_team_id,"
            " status, home_goals, away_goals, source)"
            " VALUES (203, 2025, '2026-12-13T16:00:00+00:00', ?, ?, 'NS', NULL, NULL, 'api_football')",
            (t1, t2),
        ).lastrowid
    )
    conn.commit()

    class _FakeResp:
        ok = True
        status_code = 200

        def json(self):
            comps = [
                {"homeAway": "home", "score": "3", "team": {"displayName": "Fenerbahce"}},
                {"homeAway": "away", "score": "1", "team": {"displayName": "Trabzonspor"}},
            ]
            return {
                "events": [
                    {
                        "id": "999",
                        "date": "2026-12-13T16:00Z",
                        "competitions": [
                            {
                                "status": {
                                    "clock": 5400,
                                    "displayClock": "90'",
                                    "type": {"state": "post", "description": "Final"},
                                },
                                "competitors": comps,
                                "details": [],
                            }
                        ],
                    }
                ]
            }

    monkeypatch.setattr(live.requests, "get", lambda *a, **k: _FakeResp())
    live._LAST_ESPN_LIVE_REQ = 0.0
    items, errs = live.fetch_espn_live(conn, leagues=["tur.1"], today=date(2026, 12, 13))
    assert not errs and len(items) == 1
    row = conn.execute("SELECT status, home_goals, away_goals FROM matches WHERE id = ?", (mid,)).fetchone()
    assert (row["status"], row["home_goals"], row["away_goals"]) == ("FT", 3, 1)

    res_mock = {
        "home": {"name": "Fenerbahçe"},
        "away": {"name": "Trabzonspor"},
        "markets": {
            "1x2": {"1": 0.57, "X": 0.21, "2": 0.22},
            "double_chance": {"1X": 0.78, "12": 0.79, "X2": 0.43},
            "over_under": {
                "1.5": {"ust": 0.87, "alt": 0.13},
                "2.5": {"ust": 0.69, "alt": 0.31},
                "3.5": {"ust": 0.48, "alt": 0.52},
            },
            "btts": {"var": 0.60, "yok": 0.40},
            "exp_goals": [2.2, 1.1],
            "top_scores": [[2, 1, 0.09]],
        },
    }
    profs = preview._risk_profiles(res_mock)
    assert profs["temkinli"] and profs["dengeli"] and profs["riskli"]


def test_maybe_auto_learn_skips_when_fresh(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "oz_ogrenme_raporu.json").write_text(
        json.dumps({"date_utc": datetime.now(UTC).isoformat(timespec="seconds")}),
        encoding="utf-8",
    )
    assert scheduler.maybe_auto_learn(interval_hours=24) is False
