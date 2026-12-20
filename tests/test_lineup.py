import numpy as np
import pytest

from matchsim.eval import lineup_calibration as lc
from matchsim.features import player_value
from matchsim.model import lineup_adjust

POS = ["GK"] + ["DF"] * 4 + ["MF"] * 4 + ["FW"] * 2


def test_poisson_ridge_recovers_coefficients():
    rng = np.random.default_rng(3)
    X = rng.normal(0, 0.3, (20_000, 4))
    beta = np.array([0.4, 0.2, 0.3, 0.25])
    off = np.log(rng.uniform(0.8, 2.0, len(X)))
    y = rng.poisson(np.exp(off + X @ beta))
    assert np.allclose(lc.fit(X, off, y, l2=0.1), beta, atol=0.05)


def test_lineup_effect_improves_rps_when_real():
    """Gercek bir kadro etkisi varsa ogrenilen katsayilar temel modelden daha iyi RPS verir."""
    rng = np.random.default_rng(5)
    beta = dict(zip(lineup_adjust.FEATURES, (0.8, 0.3, 0.5, 0.4), strict=True))
    b = np.array(list(beta.values()))

    def recs(n):
        out = []
        for _ in range(n):
            dh, da = rng.normal(0, 0.3, 3), rng.normal(0, 0.3, 3)
            lh, la = rng.uniform(1.0, 1.9), rng.uniform(0.7, 1.4)
            th = lh * np.exp(lineup_adjust.features(dh, da) @ b)
            ta = la * np.exp(lineup_adjust.features(da, dh) @ b)
            out.append(
                {
                    "lh": lh,
                    "la": la,
                    "rho": 0.0,
                    "hg": rng.poisson(th),
                    "ag": rng.poisson(ta),
                    "dh": dh,
                    "da": da,
                }
            )
        return out

    train, test = recs(6000), recs(3000)
    fitted = dict(zip(lineup_adjust.FEATURES, lc.fit(*lc.design(train)), strict=True))
    assert lc.score(test, fitted) < lc.score(test, None)


def _db(conn):
    conn.executemany("INSERT INTO teams (id, name) VALUES (?, ?)", [(1, "A"), (2, "B")])
    for t in (1, 2):
        for k, pos in enumerate(POS + ["FW"]):  # 12. oyuncu: yedek forvet
            pid = t * 100 + k
            conn.execute(
                "INSERT INTO players (id, api_id, team_id, name, position) VALUES (?, ?, ?, ?, ?)",
                (pid, pid, t, f"p{pid}", pos),
            )
    for i in range(20):
        ko = f"2026-0{1 + i // 10}-{1 + i % 10:02d}T18:00:00+00:00"
        mid = conn.execute(
            "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status,"
            " home_goals, away_goals) VALUES (203, 2026, ?, 1, 2, 'FT', 1, 1)",
            (ko,),
        ).lastrowid
        for t in (1, 2):
            for k, pos in enumerate(POS):
                pid = t * 100 + k
                rating = 8.5 if pid == 110 else 6.5  # A takiminin 2. forveti yildiz
                conn.execute(
                    "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes, goals, assists,"
                    " shots_on_target, rating, position, substitute) VALUES (?, ?, ?, 90, ?, 0, 1, ?, ?, 0)",
                    (mid, pid, t, int(pid == 110), rating, pos),
                )
    conn.commit()


def test_values_reference_and_delta(conn):
    _db(conn)
    t = "2026-03-01T00:00:00+00:00"
    v = player_value.player_values(conn, t)
    assert v.r(110) > v.r(109) > 6.4  # yildiz yuksek ama mevki ortalamasina cekilmis (< 8,5)
    assert v.r(110) < 8.5
    assert v.r(111, "FW") == pytest.approx(v.pos_rating["FW"])  # verisi olmayan yedek = mevki ortalamasi
    xi = player_value.match_xi(conn, 1, 1)
    assert len(xi) == 11
    usual = [(p, pos) for p, pos in xi]
    assert np.allclose(lineup_adjust.delta(conn, v, 1, usual, t), 0, atol=1e-9)
    without_star = [(p, pos) if p != 110 else (111, "FW") for p, pos in usual]
    d = lineup_adjust.delta(conn, v, 1, without_star, t)
    assert d[0] < 0 and d[1] < 0  # yildiz forvet yok: puan ve hucum katkisi duser
    beta = dict(zip(lineup_adjust.FEATURES, (0.5, 0.2, 0.3, 0.3), strict=True))
    lh, la, contrib = lineup_adjust.adjust(1.5, 1.2, d, np.zeros(3), beta)
    assert lh < 1.5 and la > 1.2 and contrib[0][1] < 0  # zayif ev 11i: rakip de daha cok atar
    assert lineup_adjust.adjust(1.5, 1.2, None, d, beta)[:2] == (1.5, 1.2)  # kadro verisi yok: etki yok


def test_predict_full_applies_lineup_when_enabled(conn, monkeypatch):
    from matchsim import service

    _db(conn)
    t = "2026-03-01T00:00:00+00:00"
    usual = player_value.match_xi(conn, 1, 1)
    away = player_value.match_xi(conn, 1, 2)
    without_star = [(p, pos) if p != 110 else (111, "FW") for p, pos in usual]
    monkeypatch.setattr(lineup_adjust, "coefficients", lambda: dict.fromkeys(lineup_adjust.FEATURES, 0.0))
    p0, info0 = service.predict_full(conn, 1, 2, t, xis={"home": usual, "away": away})
    assert not info0["applied"]  # katman kapali: takim modeliyle ayni
    beta = dict(zip(lineup_adjust.FEATURES, (0.5, 0.2, 0.3, 0.3), strict=True))
    monkeypatch.setattr(lineup_adjust, "coefficients", lambda: beta)
    p1, info1 = service.predict_full(conn, 1, 2, t, xis={"home": usual, "away": away})
    p2, _ = service.predict_full(conn, 1, 2, t, xis={"home": without_star, "away": away})
    assert info1["applied"] and info1["sources"]["home"] == "Seçilen 11"
    assert p1.lambda_home == pytest.approx(p0.lambda_home)  # her zamanki 11: fark yok
    assert p2.lambda_home < p1.lambda_home and p2.lambda_away > p1.lambda_away
    assert "kadro" in p2.method and p2.contributions["home"][-1][0] == "Kadro (ev)"


def test_estimated_xi_replaces_injured_player(conn):
    from matchsim.features.typical_xi import lineup_for

    _db(conn)
    for k, pos in enumerate(POS):
        conn.execute(
            "INSERT INTO lineups (match_id, team_id, player_id, is_starter, position, source, fetched_at_utc)"
            " VALUES (20, 1, ?, 1, ?, 'test', '2026-02-10')",
            (100 + k, pos),
        )
    nxt = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (203, 2026, '2026-03-05T18:00:00+00:00', 1, 2, 'NS')"
    ).lastrowid
    conn.execute(
        "INSERT INTO unavailable (match_id, team_id, player_id, kind, reason, fetched_at_utc)"
        " VALUES (?, 1, 110, 'missing', 'Sakatlık', '2026-03-05')",
        (nxt,),
    )
    lu = lineup_for(conn, 1, "2026-03-05T18:00:00+00:00", nxt)
    ids = [r["player_id"] for r in lu["starters"]]
    assert lu["source"] == "Tahmini 11" and len(ids) == 11
    assert 110 not in ids and 111 in ids and "p110 → p111" in lu["note"]
    # serbest eslesme (mac yok): takimin en son guncel eksik listesi kullanilir
    free = lineup_for(conn, 1, "2026-03-06T12:00:00+00:00")
    assert 110 not in [r["player_id"] for r in free["starters"]]
    # gecmis bir an icin sonradan cekilen liste kullanilmaz (sizinti yok); cok eski liste de kullanilmaz
    assert 110 in [r["player_id"] for r in lineup_for(conn, 1, "2026-03-01T12:00:00+00:00")["starters"]]
    assert 110 in [r["player_id"] for r in lineup_for(conn, 1, "2026-04-01T12:00:00+00:00")["starters"]]


def test_substitutions_shift_late_goals_to_deeper_bench(conn):
    from matchsim.sim import montecarlo

    _db(conn)
    v = player_value.player_values(conn, "2026-03-01T00:00:00+00:00")
    xi = {s: player_value.match_xi(conn, 1, t) for s, t in (("home", 1), ("away", 2))}
    home_xi = [(p, pos) if p != 110 else (111, "FW") for p, pos in xi["home"]]  # yildiz yedekte
    late = lineup_adjust.late_xi(v, home_xi, [(110, "FW")])
    assert (110, "FW") in late and (109, "FW") not in late  # zayif olan forvet cikar
    beta = dict(zip(lineup_adjust.FEATURES, (0.5, 0.2, 0.3, 0.3), strict=True))
    mh, ma = lineup_adjust.sub_multipliers(
        v, {"home": home_xi, "away": xi["away"]}, {"home": [(110, "FW")], "away": [(211, "FW")]}, beta
    )
    assert mh > 1 > ma and mh * ma == pytest.approx(1.0)
    eff = montecarlo.Effects(game_state=False, red_cards=False, subs=(mh, ma))
    hg, ag = montecarlo.simulate(1.4, 1.2, 50_000, 1, eff)
    h0, a0 = montecarlo.simulate(1.4, 1.2, 50_000, 1, montecarlo.OFF)
    assert hg.mean() > h0.mean() and ag.mean() < a0.mean()


def test_rapm_finds_the_player_who_changes_results():
    import numpy as np

    from matchsim.features import rapm

    rng = np.random.default_rng(3)
    rows = []
    for _ in range(400):  # 0 numarali oyuncu oynayinca takim ortalama +0,8 gol atiyor
        own = [(int(p), 1.0) for p in rng.choice(np.arange(0, 30), 11, replace=False)]
        opp = [(int(p), 1.0) for p in rng.choice(np.arange(30, 60), 11, replace=False)]
        star = any(p == 0 for p, _ in own)
        rows.append((1.0, rng.poisson(1.3 + 0.8 * star) - 1.3, own, opp))
    off, dfn = rapm.fit(rows, l2=10.0)
    assert max(off, key=off.get) == 0 and off[0] > 0.3
    assert abs(np.median([off[p] for p in range(1, 30)])) < 0.15  # digerleri ortalamaya yakin


def test_lineup_auto_ablation_needs_enough_matches(conn, tmp_path, monkeypatch):
    from matchsim.eval import lineup_calibration

    monkeypatch.setattr(lineup_calibration.lineup_adjust.config, "DATA_DIR", tmp_path)
    assert lineup_calibration.auto(conn) == {"not": "kadro verisi yok"}
    assert not (tmp_path / "kadro_katmani.yaml").exists()


def test_whoscored_rating_converted_to_api_scale(conn):
    """WhoScored puani API-Football olcegine cevrilir; iki olcek ayni havuza ham girmez."""
    _db(conn)
    t = "2026-03-01T00:00:00+00:00"
    rng = np.random.default_rng(1)
    # ortak satirlar: WhoScored puani = (API puani - 1) / 1,2 ise donusum a=1, b=1,2 cikmali
    rows = conn.execute("SELECT rowid, rating FROM player_match_stats").fetchall()
    for rowid, r in rows:
        conn.execute(
            "UPDATE player_match_stats SET rating_ws = ? WHERE rowid = ?",
            ((r + rng.normal(0, 0.01) - 1.0) / 1.2, rowid),
        )
    a, b = player_value.ws_to_api(conn, t)
    assert a == pytest.approx(1.0, abs=0.1) and b == pytest.approx(1.2, abs=0.02)
    # yalniz WhoScored puani olan oyuncu API olceginde degerlendirilir
    conn.execute("UPDATE player_match_stats SET rating = NULL WHERE player_id = 110")
    v = player_value.player_values(conn, t)
    assert player_value.ws_to_api(conn, t)[1] == 1.0  # kalan ortak API puanları sabit
    assert v.r(110) > v.r(109) + 0.5 and v.r(110) < 8.5
    # ortak satir yoksa iki dagilim eslenir; hic WhoScored yoksa birim donusum
    assert player_value.ws_to_api(conn, "2025-01-01T00:00:00+00:00") == (0.0, 1.0)


def test_xg_sources_brought_to_same_scale():
    from matchsim.model import dixon_coles

    n = 60
    hg, ag = [1] * n, [1] * n  # mac basina 2 gol
    hxg = [1.0] * 30 + [1.5] * 30  # ikinci kaynak sistematik %50 fazla
    src = ["understat"] * 30 + ["fbref"] * 30
    h, a = dixon_coles.same_scale_xg(hg, ag, hxg, list(hxg), src)
    assert np.allclose(h, 1.0) and np.allclose(a, 1.0)
    h, _ = dixon_coles.same_scale_xg(hg, ag, hxg, list(hxg), ["fbref"] * n)  # tek kaynak: dokunulmaz
    assert np.allclose(h, hxg)
