"""Elo koprusu sonumlemesi, belirsizlik entegrasyonu, kupon cesitliligi, baglam ve disa aktarim testleri."""

import sys

import pytest

from matchsim import config, explore, export, service
from matchsim.eval import calibration
from matchsim.features import context
from matchsim.ingest import free_sources as fs
from matchsim.ingest import weather
from matchsim.model import lambdas
from matchsim.sim import analytic


def test_uncertain_score_matrix_preserves_mean_and_softens_overconfidence():
    m_point = analytic.score_matrix(2.3, 0.7, -0.08)
    m_unc = analytic.score_matrix_uncertain(2.3, 0.7, -0.08, sd_h=0.18, sd_a=0.18)
    mk_pt = analytic.markets(m_point)
    mk_un = analytic.markets(m_unc)
    assert m_unc.sum() == pytest.approx(1.0, abs=1e-6)
    # Beklenen gol ortalamasi korunur (kuyruk kesilmesi sebebiyle kucuk fark toleransi)
    assert mk_un["exp_goals"][0] == pytest.approx(mk_pt["exp_goals"][0], abs=0.05)
    assert mk_un["exp_goals"][1] == pytest.approx(mk_pt["exp_goals"][1], abs=0.03)
    # Parametre belirsizligi asiri emin favoriyi yumusatir
    assert mk_un["1x2"]["1"] < mk_pt["1x2"]["1"]
    assert mk_un["double_chance"]["12"] <= mk_pt["double_chance"]["12"]


def test_tier_lambda_sd_adds_extra_for_elo_bridge():
    a_h, a_a = analytic.tier_lambda_sd({"home": ("A", ""), "away": ("A", "")}, "Dixon-Coles + Elo")
    c_h, c_a = analytic.tier_lambda_sd({"home": ("C", ""), "away": ("C", "")}, "Elo köprüsü (beyondELO)")
    assert a_h < c_h and a_a < c_a
    assert c_h >= 0.16


def test_cross_league_elo_bridge_clamps_total_and_uses_realistic_rho(conn):
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Real Betis', 'Spain')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Racing Santander', 'Spain')").lastrowid
    conn.execute("INSERT INTO leagues (id, name, country, season) VALUES (140, 'La Liga', 'Spain', 2026)")
    conn.execute("INSERT INTO leagues (id, name, country, season) VALUES (141, 'Segunda', 'Spain', 2026)")
    fs.store_match(conn, 140, 2026, "2026-11-01T18:00:00+00:00", h, h, 3, 1, "t")
    fs.store_match(conn, 141, 2026, "2026-11-01T18:00:00+00:00", a, a, 4, 2, "t")
    conn.commit()
    p = lambdas.predict(conn, h, a, "2026-12-12T20:00:00+00:00")
    assert p.rho == pytest.approx(-0.08)
    assert 1.45 <= (p.lambda_home + p.lambda_away) <= 4.10
    assert any("Farklı lig" in n for n in p.notes)


def test_pick_coupon_enforces_market_diversity_cap():
    cands = [
        {
            "match_id": i,
            "kickoff_utc": f"2026-12-14T1{i}:00:00+00:00",
            "league": "Süper Lig",
            "home": f"Ev{i}",
            "away": f"Dep{i}",
            "options": [("Çifte şans 12", 0.84 - i * 0.01), ("1.5 Üst", 0.78 - i * 0.01)],
        }
        for i in range(5)
    ]
    res = service.pick_coupon(cands, picks=4, seed=None, max_same_market=2)
    assert len(res["picks"]) == 4
    dc12_count = sum(1 for p in res["picks"] if p["pick"] == "Çifte şans 12")
    assert dc12_count == 2
    assert res["market_counts"]["Çifte şans 12"] == 2
    assert res["market_counts"]["1.5 Üst"] == 2


def test_market_diagnostics_flags_overconfidence():
    # 15 macta model %85+ emin gorunup gercekte cok dusuk tutarsa asiri_emin=True
    rows = [(2.6, 0.4, -0.05, 0, 0) for _ in range(12)] + [(2.6, 0.4, -0.05, 2, 0) for _ in range(3)]
    diag = calibration.market_diagnostics(rows)
    assert diag["n"] == 15
    assert 0 <= diag["brier_ou25"] <= 1
    assert 0 <= diag["brier_dc12"] <= 1
    assert any(b["asiri_emin"] for b in diag["buckets"])


def test_context_rest_days_post_europe_leak_free_and_travel(conn):
    gs = conn.execute("INSERT INTO teams (name, country) VALUES ('Galatasaray', 'Turkey')").lastrowid
    ts = conn.execute("INSERT INTO teams (name, country) VALUES ('Trabzonspor', 'Turkey')").lastrowid
    # Mac oncesi 3 gun once Avrupa maci
    fs.store_match(conn, 2, 2026, "2026-12-09T20:00:00+00:00", gs, ts, 2, 1, "t")
    # Mac sonrasi (sizinti olmamali!)
    fs.store_match(conn, 203, 2026, "2026-12-15T18:00:00+00:00", gs, ts, 1, 0, "t")
    conn.commit()
    ctx = context.match_context(conn, gs, ts, "2026-12-12T18:00:00+00:00", fetch_weather=False)
    assert ctx["rest_home"] == 2
    assert ctx["post_europe_home"] is True
    assert ctx["travel_km"] is not None and 800 <= ctx["travel_km"] <= 1050
    assert ctx["altitude_m"] == 90
    assert ctx["applied_to_model"] is False
    ab = context.ablation(conn, min_matches=10)
    assert ab["ready"] is False and ab["improved"] is False
    # Offline hava durumu cakilmaz
    wx = weather.match_weather("Galatasaray", "2026-12-12T18:00:00+00:00", fetch=False)
    assert wx is not None and wx["city"] == "İstanbul"


def test_explore_players_computes_shot_proxy_xg_when_xg_missing(conn):
    gs = conn.execute("INSERT INTO teams (name, country) VALUES ('Galatasaray', 'Turkey')").lastrowid
    fb = conn.execute("INSERT INTO teams (name, country) VALUES ('Fenerbahçe', 'Turkey')").lastrowid
    mid, _ = fs.store_match(conn, 203, 2026, "2026-12-06T17:00:00+00:00", gs, fb, 2, 1, "t")
    pid = conn.execute(
        "INSERT INTO players (team_id, name, position) VALUES (?, 'Barış Alper', 'FW')", (gs,)
    ).lastrowid
    conn.execute(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, position, minutes, goals, assists,"
        " shots, shots_on_target, xg, source) VALUES (?, ?, ?, 'FW', 90, 1, 0, 6, 3, NULL, 'espn')",
        (mid, pid, gs),
    )
    conn.commit()
    rows = explore.players(conn, explore.Filter(leagues=[203]), min_minutes=0)
    assert len(rows) == 1
    assert rows[0]["xg"] is None
    assert rows[0]["xg_est"] == pytest.approx(1.08, abs=0.01)
    assert rows[0]["xg_source_kind"] == "şut vekili"


def test_export_svg_and_markdown_reports():
    m = analytic.score_matrix(1.8, 1.1, -0.08)
    res = {
        "id": 7,
        "home": {"name": "Galatasaray"},
        "away": {"name": "Fenerbahçe"},
        "kickoff_utc": "2026-12-14T17:00:00+00:00",
        "method": "Dixon-Coles + Elo",
        "tiers": {"home": ("B", "kadro"), "away": ("B", "kadro")},
        "lambda_home": 1.8,
        "lambda_away": 1.1,
        "markets": analytic.markets(m),
    }
    svg = export.match_card_svg(res, {"1": (0.45, 0.60), "X": (0.20, 0.30), "2": (0.15, 0.28)})
    md = export.match_markdown(res, {"1": (0.45, 0.60)}, {"rest_home": 4, "rest_away": 3, "travel_km": 15.0})
    assert "<svg" in svg and "Galatasaray" in svg and "bahis tavsiyesi değildir" in svg
    assert "# Galatasaray – Fenerbahçe" in md and "Dinlenme günü" in md
    perf_md = export.performance_markdown(
        [], {"n": 0, "buckets": []}, None, None, {"n": 0, "improved": False}
    )
    assert "Açık Performans Karnesi" in perf_md


def test_quick_lineup_swap_keeps_unique_11():
    app_dir = str(config.ROOT / "app")
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    from components import lineup_ui

    squad = [
        {"player_id": i, "name": f"P{i}", "position": pos}
        for i, pos in enumerate(
            ["GK", "DF", "DF", "DF", "DF", "MF", "MF", "MF", "FW", "FW", "FW", "GK", "DF", "MF", "FW"],
            start=1,
        )
    ]
    slots = [{"position": p} for p in ["GK", "DF", "DF", "DF", "DF", "MF", "MF", "MF", "FW", "FW", "FW"]]
    cur = list(range(1, 12))
    swapped_fw = lineup_ui._swap_positions(cur, slots, squad, ("FW",), 1)
    assert len(set(swapped_fw)) == 11 and 15 in swapped_fw
    swapped_gk = lineup_ui._swap_positions(cur, slots, squad, ("GK",), 1)
    assert swapped_gk[0] == 12 and len(set(swapped_gk)) == 11


def test_context_coefficients_adjust_and_espn_403_fail_fast(conn, monkeypatch):
    from datetime import date

    from matchsim.ingest import espn

    # Varsayilan config/context_coefficients.yaml kapali (gercek 3.279 maclik olcum)
    assert context.coefficients() == {"rest": 0.0, "europe": 0.0}
    h = conn.execute("INSERT INTO teams (name, country) VALUES ('Ev', 'Turkey')").lastrowid
    a = conn.execute("INSERT INTO teams (name, country) VALUES ('Dep', 'Turkey')").lastrowid
    o = conn.execute("INSERT INTO teams (name, country) VALUES ('Rakip', 'Spain')").lastrowid
    fs.store_match(conn, 203, 2026, "2026-12-05T18:00:00+00:00", h, o, 1, 0, "t")
    fs.store_match(conn, 2, 2026, "2026-12-10T20:00:00+00:00", a, o, 0, 1, "t")
    conn.commit()
    lh, la, contrib = context.adjust(
        conn, h, a, "2026-12-12T18:00:00+00:00", 1.5, 1.1, beta={"rest": 0.01, "europe": 0.04}
    )
    assert len(contrib) == 2 and lh != 1.5

    # ESPN 403 fail-fast testi
    calls = {"n": 0}

    def fake_dl(*args, **kwargs):
        calls["n"] += 1
        raise RuntimeError("HTTP 403 Access Denied")

    monkeypatch.setattr(
        config, "settings", lambda: {"espn": {"enabled": True, "leagues": ["tur.1", "eng.1"]}}
    )
    monkeypatch.setattr(espn, "_download", fake_dl)
    rep = espn.load_lineups(conn, date(2026, 12, 12))
    assert calls["n"] == 1
    assert any("403/429" in err for err in rep["hatalar"])


def test_live_espn_403_fail_fast_and_batch_matrix_matches_scalar(conn, monkeypatch):
    import numpy as np

    from matchsim import live
    from matchsim.ingest import control

    # live.fetch_espn_live 403'te ilk istekte durur (8 ayri uyari basmaz)
    hits = {"n": 0}

    class Resp403:
        ok = False
        status_code = 403

    def fake_get(*args, **kwargs):
        hits["n"] += 1
        return Resp403()

    monkeypatch.setattr(live.requests, "get", fake_get)
    monkeypatch.setattr(live, "ESPN_LIVE_MIN_INTERVAL", 0.0)
    items, errs = live.fetch_espn_live(conn, leagues=["tur.1", "eng.1", "esp.1", "ita.1"])
    assert items == []
    assert hits["n"] == 1
    assert len(errs) == 1 and "403" in errs[0]

    # score_matrices_batch ile scalar score_matrix birebir ayni
    lh = np.array([1.7, 0.9, 2.4])
    la = np.array([1.1, 1.3, 0.6])
    batch = analytic.score_matrices_batch(lh, la, -0.08)
    for i in range(3):
        expected = analytic.score_matrix(float(lh[i]), float(la[i]), -0.08)
        np.testing.assert_allclose(batch[i], expected, atol=1e-9)

    # control.wait_stop durdurma sinyaliyle aninda True doner
    control.reset_stop()
    control.request_stop()
    assert control.wait_stop(5.0) is True
    control.reset_stop()
