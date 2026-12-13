"""Adim 4: Kalibrasyon toplam gol koruma, ui.layers siniri, canli 90+ uzatma, kupon tekillestirme, sezon."""

import numpy as np
import pytest

from app import ui
from matchsim import config, live, service
from matchsim.eval import calibration, lineup_calibration
from matchsim.ingest import free_sources as fs
from matchsim.sim import analytic, montecarlo, season


def test_calibration_power_preserves_total_goals_and_over_under():
    m_raw = analytic.score_matrix(1.80, 1.10, -0.05)
    mk_raw = analytic.markets(m_raw)
    x, y = np.indices(m_raw.shape)
    exp_tot_raw = float(((x + y) * m_raw).sum())

    for a in (0.70, 0.75, 0.90, 1.15, 1.30):
        m_cal = calibration.power(m_raw, a)
        mk_cal = analytic.markets(m_cal)
        exp_tot_cal = float(((x + y) * m_cal).sum())
        assert abs(m_cal.sum() - 1.0) < 1e-12
        # Beklenen toplam gol ve 2.5 Ust olasiligi a'dan bagimsiz olarak korunur
        assert exp_tot_cal == pytest.approx(exp_tot_raw, abs=1e-9)
        assert mk_cal["over_under"]["2.5"]["ust"] == pytest.approx(
            mk_raw["over_under"]["2.5"]["ust"], abs=1e-9
        )


def test_prob_ranges_matches_calibrated_analyse(monkeypatch, tmp_path):
    monkeypatch.setattr(calibration.config, "DATA_DIR", tmp_path)
    (tmp_path / "kalibrasyon.json").write_text('{"a": 1.25, "active": true}', encoding="utf-8")
    p = service.Prediction(1.8, 0.9, -0.04, "test", {"home": ("A", ""), "away": ("A", "")})
    an = service.analyse(p, "league")
    res = {
        "lambda_home": p.lambda_home,
        "lambda_away": p.lambda_away,
        "rho": p.rho,
        "seed": 42,
        "tiers": p.tiers,
    }
    rngs = service.prob_ranges(res, n=400)
    center_p1 = an["markets"]["1x2"]["1"]
    assert rngs["1"][0] <= center_p1 <= rngs["1"][1]


def test_ui_layers_handles_balanced_below_half(monkeypatch):
    monkeypatch.setattr(
        config,
        "settings",
        lambda: {"probability_tiers": {"high": 0.70, "balanced": 0.45}},
    )
    mk = analytic.markets(analytic.score_matrix(1.3, 1.3, 0.0))
    groups = ui.layers(mk)
    names = list(groups.keys())
    assert "Yazı tura (%45–55)" in names[2]
    assert "Dengeli (%55–70)" in names[1]
    # %46-%54 araligindaki sonuclar Yazi tura katmanina duser, Dengeli'ye kacmaz
    for _name, p in groups[names[1]]:
        assert p >= 0.55
    for _name, p in groups[names[2]]:
        assert 0.45 <= p < 0.55


def test_live_stoppage_time_90_plus_and_45_plus_not_locked_to_100(conn):
    clk90 = live.parse_clock_detail({"type": {"state": "in", "shortDetail": "90'+2'"}})
    assert clk90["minute"] == 90 and clk90["added"] == 2
    assert clk90["label"] == "90+2'" and clk90["remaining_minutes"] >= 3.0

    clk45 = live.parse_clock_detail({"type": {"state": "in", "shortDetail": "45'+2'"}})
    assert clk45["minute"] == 45 and clk45["added"] == 2
    assert clk45["label"] == "45+2'" and clk45["remaining_minutes"] == pytest.approx(46.0)

    # Canli 90+2'de 1-0 onde olan takim %100 kesinlik almaz (gol olma ihtimali > 0)
    hg, ag = montecarlo.simulate_live(
        1.6, 1.4, 90, 1, 0, 0, 0, n=30_000, seed=7, remaining_minutes=clk90["remaining_minutes"]
    )
    p_home = float((hg > ag).mean())
    assert 0.80 < p_home < 0.995


def test_live_minute_zero_matches_prematch_dixon_coles(conn):
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Takım 1', 'Turkey')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Takım 2', 'Turkey')").lastrowid
    for i in range(10):
        th, ta = (h, a) if i % 2 == 0 else (a, h)
        fs.store_match(conn, 203, 2026, f"2026-09-{1 + i:02d}T15:00:00+00:00", th, ta, 1, 1, "x")
    conn.commit()
    ko = "2026-12-20T18:00:00+00:00"
    pre = service.run(conn, h, a, "league", ko, save=False)
    pre = service.monte_carlo(conn, pre)
    lv = live.simulate_live_match(conn, h, a, ko, 0, 0, 0, 0, 0, n=50_000, save_snapshot=False)
    for k in ("1", "X", "2"):
        assert abs(lv["1x2"][k] - pre["mc"]["markets"]["1x2"][k]) < 0.015


def test_coupon_deduplicates_same_match_across_different_simulations():
    coupon = {}
    res1 = {"id": 10, "match_id": 500, "home": {"id": 1, "name": "A"}, "away": {"id": 2, "name": "B"}}
    res2 = {"id": 11, "match_id": 500, "home": {"id": 1, "name": "A"}, "away": {"id": 2, "name": "B"}}
    res3 = {"id": 12, "match_id": 501, "home": {"id": 3, "name": "C"}, "away": {"id": 4, "name": "D"}}

    k1, rep1 = service.upsert_coupon_pick(coupon, res1, "MS 1", 0.60)
    k2, rep2 = service.upsert_coupon_pick(coupon, res2, "2.5 Üst", 0.70)
    assert k1 == k2 and not rep1 and rep2
    assert len(coupon) == 1
    assert coupon[k1]["pick"] == "2.5 Üst" and coupon[k1]["p"] == 0.70

    service.upsert_coupon_pick(coupon, res3, "MS 2", 0.50)
    s = service.coupon_summary(coupon)
    assert s["count"] == 2
    assert s["p"] == pytest.approx(0.35)
    assert s["fair_odds"] == pytest.approx(1 / 0.35)


def test_season_lognormal_mean_correction():
    teams = [0, 1]
    rem = [(0, 1, 1.5, 1.2)]
    # strength_sd=0.25 ile düzeltme olmasaydi exp(0.25^2) ~= 1.0645 gol sismesi olurdu;
    # düzeltmeyle puan/gol ortalamasi strength_sd=0.0 ile tutarli kalir.
    r0 = season.simulate(teams, [], rem, n=40_000, seed=11, strength_sd=0.0)
    r1 = season.simulate(teams, [], rem, n=40_000, seed=11, strength_sd=0.20)
    assert abs(float(r0.expected_points.sum()) - float(r1.expected_points.sum())) < 0.05


def test_tournament_outlook_trims_to_36_teams_when_extra_corrupt_team_exists(conn):
    teams = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'Europe')", (f"Kulüp {i}",)).lastrowid
        for i in range(37)
    ]
    # Ilk 36 takima 4'er mac, 37. takima yalniz 1 sahte mac
    for i in range(36):
        opp = teams[(i + 1) % 36]
        fs.store_match(
            conn, 848, 2026, f"2026-10-{1 + (i % 20):02d}T18:00:00+00:00", teams[i], opp, 1, 0, "x"
        )
        conn.execute(
            "UPDATE matches SET round = 'League Stage - 1' WHERE home_team_id = ? AND away_team_id = ?",
            (teams[i], opp),
        )
    fs.store_match(conn, 848, 2026, "2026-10-25T18:00:00+00:00", teams[36], teams[0], 0, 1, "x")
    conn.execute(
        "UPDATE matches SET round = 'League Stage - 1' WHERE home_team_id = ? AND away_team_id = ?",
        (teams[36], teams[0]),
    )
    conn.commit()
    out = service.tournament_outlook(conn, 848, as_of="2026-11-01T00:00:00+00:00", n=200)
    assert out is not None and "too_few_teams" not in out
    assert len(out["table"]) == 36
    assert out["trimmed_teams"] == 1 and out["complete_teams"] is True


def test_lineup_calibration_status_counts_leagues(conn):
    conn.execute("INSERT INTO leagues (id, name, country) VALUES (203, 'Süper Lig', 'Turkey')")
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('H', 'Turkey')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('A', 'Turkey')").lastrowid
    p1 = conn.execute("INSERT INTO players (team_id, name, position) VALUES (?, 'P1', 'GK')", (h,)).lastrowid
    p2 = conn.execute("INSERT INTO players (team_id, name, position) VALUES (?, 'P2', 'GK')", (a,)).lastrowid
    mid, _ = fs.store_match(conn, 203, 2026, "2026-09-01T18:00:00+00:00", h, a, 2, 1, "x")
    for t, p in ((h, p1), (a, p2)):
        conn.execute(
            "INSERT INTO lineups (match_id, team_id, player_id, is_starter, source, fetched_at_utc)"
            " VALUES (?, ?, ?, 1, 'espn', 'x')",
            (mid, t, p),
        )
    conn.commit()
    st = lineup_calibration.status(conn)
    assert st["leagues"] == [{"competition": 203, "name": "Süper Lig", "matches": 1, "ready": False}]
    assert st["ready_leagues"] == []
