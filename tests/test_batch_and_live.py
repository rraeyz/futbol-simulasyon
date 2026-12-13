"""Toplu simulasyon, tekillestirme, geriye donuk sizintisizlik ve canli mac takibi testleri."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from matchsim import config, live, service
from matchsim.ingest import free_sources as fs
from matchsim.sim import montecarlo


def _seed_matches(conn):
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    ids = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'Turkey')", (n,)).lastrowid
        for n in ("Takım A", "Takım B", "Takım C", "Takım D")
    ]
    now = datetime.now(UTC)
    past_ids = []
    # Kalibrasyon/tahmin icin 12 gecmis mac
    for i in range(12):
        ko = (now - timedelta(days=30 - i)).isoformat(timespec="seconds")
        mid, _ = fs.store_match(conn, 203, 2026, ko, ids[i % 2], ids[(i + 1) % 2], 2, 1, "football_data_uk")
        past_ids.append((mid, ko))
    # Biri gecmis, biri gelecek hedef mac
    ko_past = (now - timedelta(days=2)).isoformat(timespec="seconds")
    m_past, _ = fs.store_match(conn, 203, 2026, ko_past, ids[0], ids[1], 1, 0, "football_data_uk")
    ko_fut = (now + timedelta(days=2)).isoformat(timespec="seconds")
    m_fut = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status, source)"
        " VALUES (203, 2026, ?, ?, ?, 'NS', 'football_data_uk')",
        (ko_fut, ids[2], ids[3]),
    ).lastrowid
    conn.commit()
    return ids, m_past, ko_past, m_fut, ko_fut


def test_batch_simulation_dedup_and_retrospective_separation(conn):
    ids, m_past, ko_past, m_fut, ko_fut = _seed_matches(conn)
    rows = conn.execute(
        "SELECT id, competition, round, kickoff_utc, home_team_id, away_team_id FROM matches"
        " WHERE id IN (?, ?) ORDER BY kickoff_utc",
        (m_past, m_fut),
    ).fetchall()
    rep1 = service.run_batch(conn, [dict(r) for r in rows])
    assert rep1["total"] == 2 and rep1["created"] == 2 and rep1["updated"] == 0
    assert rep1["retrospective"] == 1

    # Ayni maclar ve ayni veriyle ikinci calisma: satir cogalmaz, mevcut kayit guncellenir
    rep2 = service.run_batch(conn, [dict(r) for r in rows])
    assert rep2["total"] == 2 and rep2["created"] == 0 and rep2["updated"] == 2
    assert conn.execute("SELECT count(*) FROM simulations").fetchone()[0] == 2

    # Geriye donuk simulasyonlar dondurulmus tahmin gunlugune karismaz
    assert service.prediction_log(conn) == []
    retro = service.retrospective_log(conn)
    assert len(retro) == 1 and retro[0]["match_id"] == m_past

    # Sizintisizlik: m_past basladiktan SONRA eklenen sonuc m_past'in geriye donuk tahminini degistirmez
    future_ko = (datetime.fromisoformat(ko_past) + timedelta(hours=5)).isoformat(timespec="seconds")
    fs.store_match(conn, 203, 2026, future_ko, ids[0], ids[1], 9, 0, "football_data_uk")
    conn.commit()
    res_after = service.run(conn, ids[0], ids[1], "league", ko_past, m_past, save=False)
    assert res_after["lambda_home"] == pytest.approx(
        service.load(conn, rep1["ids"][0])["lambda_home"], rel=1e-9
    )


def test_live_montecarlo_consistency_and_effects():
    h0, a0 = montecarlo.simulate(1.5, 1.1, 10_000, seed=42, effects=montecarlo.OFF)
    hl, al = montecarlo.simulate_live(1.5, 1.1, 0, 0, 0, 0, 0, 10_000, seed=42, effects=montecarlo.OFF)
    assert np.array_equal(h0, hl) and np.array_equal(a0, al)

    # 90. dakikada mevcut skor degismez
    h90, a90 = montecarlo.simulate_live(1.5, 1.1, 90, 2, 1, 0, 0, 500, seed=1)
    assert np.all(h90 == 2) and np.all(a90 == 1)

    # Onde olan ve rakibi kirmizi kart goren takimin kazanma olasiligi belirgin yukselir
    h_eq, a_eq = montecarlo.simulate_live(1.4, 1.4, 60, 0, 0, 0, 0, 10_000, seed=7)
    h_lead, a_lead = montecarlo.simulate_live(1.4, 1.4, 60, 2, 0, 0, 1, 10_000, seed=7)
    assert float((h_lead > a_lead).mean()) > float((h_eq > a_eq).mean()) + 0.35


def test_parse_espn_live_and_snapshots(conn, monkeypatch):
    ids, m_past, ko_past, m_fut, ko_fut = _seed_matches(conn)
    board = {
        "events": [
            {
                "id": "9991",
                "date": ko_fut,
                "status": {"type": {"state": "in", "shortDetail": "67'"}},
                "competitions": [
                    {
                        "competitors": [
                            {
                                "homeAway": "home",
                                "score": "1",
                                "team": {"id": "10", "displayName": "Takım C"},
                            },
                            {
                                "homeAway": "away",
                                "score": "0",
                                "team": {"id": "20", "displayName": "Takım D"},
                            },
                        ],
                        "details": [{"redCard": True, "team": {"id": "20"}}],
                    }
                ],
            }
        ]
    }
    parsed = live.parse_espn_events(board, "tur.1")
    assert len(parsed) == 1
    ev = parsed[0]
    assert ev["state"] == "in" and ev["minute"] == 67
    assert (ev["home_goals"], ev["away_goals"]) == (1, 0)
    assert (ev["home_red"], ev["away_red"]) == (0, 1)

    class FakeResp:
        ok = True
        status_code = 200

        def json(self):
            return board

    monkeypatch.setattr(live.requests, "get", lambda *a, **kw: FakeResp())
    items, errs = live.fetch_espn_live(conn, leagues=["tur.1", "eng.1"])
    assert not errs and items[0]["match_id"] == m_fut
    # Canli mac final skoru olarak matches tablosuna yazilmaz
    row = conn.execute("SELECT home_goals, away_goals FROM matches WHERE id = ?", (m_fut,)).fetchone()
    assert tuple(row) == (None, None)

    live.simulate_live_match(conn, ids[2], ids[3], ko_fut, 25, 0, 0, 0, 0, match_id=m_fut, n=2000)
    live.simulate_live_match(conn, ids[2], ids[3], ko_fut, 67, 1, 0, 0, 1, match_id=m_fut, n=2000)
    snaps = live.snapshots(conn, m_fut)
    assert [s["minute"] for s in snaps] == [25, 67]
    assert snaps[1]["p_home"] > snaps[0]["p_home"]


def test_lineup_explanation_returns_players(conn):
    ids, m_past, ko_past, m_fut, ko_fut = _seed_matches(conn)
    for t in (ids[0], ids[1]):
        for i in range(11):
            pid = conn.execute(
                "INSERT INTO players (team_id, name, position) VALUES (?, ?, ?)",
                (t, f"Oyuncu {t}-{i}", "GK" if i == 0 else "MF"),
            ).lastrowid
            conn.execute(
                "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source,"
                " fetched_at_utc) VALUES (?, ?, ?, 1, ?, 'api_football', ?)",
                (m_past, t, pid, "GK" if i == 0 else "MF", ko_past),
            )
            conn.execute(
                "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, rating,"
                " position, substitute) VALUES (?, ?, ?, 90, ?, ?, 0)",
                (m_past, pid, t, 7.0 + i * 0.1, "GK" if i == 0 else "MF"),
            )
    conn.commit()
    res = service.run(conn, ids[0], ids[1], "league", ko_fut, m_fut, save=False)
    exp = service.lineup_explanation(conn, res)
    assert len(exp["home"]["players"]) == 11 and len(exp["away"]["players"]) == 11


def test_espn_live_network_error_isolated(conn, monkeypatch):
    def boom(*a, **kw):
        raise TimeoutError("zaman aşımı")

    monkeypatch.setattr(live.requests, "get", boom)
    items, errs = live.fetch_espn_live(conn, leagues=["tur.1"])
    assert items == [] and len(errs) == 1 and "TimeoutError" in errs[0]
    assert config.settings()["app"]["started_hours"] == 48
