import sqlite3

import numpy as np
import pytest

from matchsim import service
from matchsim.db import repo
from matchsim.features.typical_xi import lineup_for
from matchsim.ingest import fixtures as store
from tests.conftest import make_fixture


def _league(conn, n_rounds=3):
    teams = [(10 + i, f"Takım {i}") for i in range(6)]
    fid, day = 1, 1
    for _ in range(n_rounds):
        for h in teams:
            for a in teams:
                if h != a:
                    g = (fid % 3, (fid * 7) % 3)
                    store.upsert_fixture(
                        conn,
                        make_fixture(
                            fid,
                            date=f"2024-{1 + day // 28:02d}-{1 + day % 28:02d}T18:00:00+00:00",
                            status="FT",
                            home=h,
                            away=a,
                            goals=g,
                        ),
                    )
                    fid += 1
                    day += 1
    return [
        conn.execute("SELECT team_id FROM team_aliases WHERE source_key = ?", (str(t[0]),)).fetchone()[0]
        for t in teams
    ]


def test_run_saves_history_and_delete(conn):
    ids = _league(conn)
    res = service.run(conn, ids[0], ids[1], "league", "2025-01-01T18:00:00+00:00")
    assert abs(sum(res["markets"]["1x2"].values()) - 1) < 1e-9 and len(res["matrix"]) == 11
    assert service.load(conn, res["id"])["home"]["name"] == "Takım 0"
    cup = service.run(conn, ids[2], ids[3], "cup", "2025-01-01T18:00:00+00:00")
    assert 0 < cup["knockout"]["advance_home"] < 1
    assert [h["id"] for h in service.history(conn)] == [cup["id"], res["id"]]
    service.monte_carlo(conn, res)
    assert service.load(conn, res["id"])["mc"]["n"] == 50_000
    service.delete(conn, res["id"])
    assert service.load(conn, res["id"]) is None and len(service.history(conn)) == 1


def test_lineup_official_then_estimated(conn):
    m1 = store.upsert_fixture(
        conn, make_fixture(1, date="2026-12-01T17:00:00+00:00", status="FT", goals=(1, 0))
    )
    m2 = store.upsert_fixture(conn, make_fixture(2, date="2026-12-08T17:00:00+00:00"))
    xi = [
        {
            "player": {
                "id": 100 + i,
                "name": f"O{i}",
                "pos": "G" if i == 0 else "D",
                "grid": f"{1 + (i > 0)}:{i}",
                "number": i + 1,
            }
        }
        for i in range(11)
    ]
    store.store_lineups(
        conn, m1, [{"team": {"id": 10}, "formation": "4-4-2", "startXI": xi, "substitutes": []}]
    )
    team = conn.execute("SELECT team_id FROM team_aliases WHERE source_key = '10'").fetchone()[0]
    est = lineup_for(conn, team, "2026-12-08T17:00:00+00:00", m2)
    assert est["source"] == "Tahmini 11" and len(est["starters"]) == 11 and est["formation"] == "4-4-2"
    store.store_lineups(
        conn, m2, [{"team": {"id": 10}, "formation": "4-3-3", "startXI": xi, "substitutes": []}]
    )
    assert lineup_for(conn, team, "2026-12-08T17:00:00+00:00", m2)["source"] == "Resmi 11"
    assert lineup_for(conn, 999, "2026-12-08T17:00:00+00:00")["source"] is None


def test_migration_adds_columns(tmp_path):
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE lineups (match_id INTEGER, team_id INTEGER, player_id INTEGER, is_starter INTEGER,"
        " position TEXT, source TEXT, fetched_at_utc TEXT)"
    )
    old.commit()
    old.close()
    c = repo.connect(path)
    assert {"grid", "number", "formation"} <= {r[1] for r in c.execute("PRAGMA table_info(lineups)")}


def test_suggest_coupon_one_pick_per_match(conn, monkeypatch):
    from matchsim import service
    from matchsim.model.lambdas import Prediction

    for i in range(4):
        h = conn.execute("INSERT INTO teams (name) VALUES (?)", (f"h{i}",)).lastrowid
        a = conn.execute("INSERT INTO teams (name) VALUES (?)", (f"a{i}",)).lastrowid
        conn.execute(
            "INSERT INTO matches (competition, kickoff_utc, home_team_id, away_team_id, status)"
            " VALUES (203, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', ?), ?, ?, 'NS')",
            (f"+{i + 1} hours", h, a),
        )
    monkeypatch.setattr(service, "predict", lambda *a, **k: Prediction(2.2, 0.6, 0.0, "t", {}))
    c = service.suggest_coupon(conn, days=2, picks=3, min_prob=0.6)
    assert len(c["picks"]) == 3 and len({p["match_id"] for p in c["picks"]}) == 3
    assert abs(c["p"] - np.prod([p["p"] for p in c["picks"]])) < 1e-12
    assert all(0.6 <= p["p"] <= 0.95 for p in c["picks"])


def test_season_outlook_remaining_pairs(conn, monkeypatch):
    from matchsim.model.lambdas import Prediction

    t = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'X')", (f"t{i}",)).lastrowid
        for i in range(4)
    ]
    conn.execute("INSERT INTO leagues (id, name, country, season) VALUES (500, 'L', 'X', 2026)")
    for h, a, hg, ag in ((t[0], t[1], 3, 0), (t[2], t[3], 1, 1)):  # takimlar sezon maclarindan bulunur
        conn.execute(
            "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status,"
            " home_goals, away_goals) VALUES (500, 2026, '2026-09-01T15:00:00+00:00', ?, ?, 'FT', ?, ?)",
            (h, a, hg, ag),
        )
    monkeypatch.setattr(service, "predict", lambda *a, **k: Prediction(1.4, 1.1, 0.0, "t", {}))
    r = service.season_outlook(conn, 500, n=2000)
    assert (r["played"], r["remaining"]) == (2, 10)  # 4 takim x 3 rakip - 2
    probs = [row["champion"] for row in r["table"]]
    assert abs(sum(probs) - 1) < 1e-9 and r["table"][0]["team"] == "t0"


def test_refresh_predictions_locks_started(conn, monkeypatch):
    from matchsim.model.lambdas import Prediction

    h = conn.execute("INSERT INTO teams (name) VALUES ('h')").lastrowid
    a = conn.execute("INSERT INTO teams (name) VALUES ('a')").lastrowid
    mid = conn.execute(
        "INSERT INTO matches (competition, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (203, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '+2 hours'), ?, ?, 'NS')",
        (h, a),
    ).lastrowid
    monkeypatch.setattr(
        service,
        "predict",
        lambda *a, **k: Prediction(1.5, 1.0, 0.0, "t", {"home": ("C", ""), "away": ("B", "")}),
    )
    assert service.refresh_predictions(conn) == {"updated": 1, "locked": 0}
    assert service.refresh_predictions(conn)["updated"] == 1  # ayni satir guncellenir, yenisi eklenmez
    assert conn.execute("SELECT count(*), max(data_tier) FROM predictions").fetchone()[:] == (1, "C")
    conn.execute("UPDATE matches SET kickoff_utc = '2020-01-01T00:00:00+00:00' WHERE id = ?", (mid,))
    assert service.refresh_predictions(conn)["locked"] == 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE predictions SET p_home = 0.9")


def test_season_outlook_pinned_changes_odds(conn, monkeypatch):
    from matchsim.model.lambdas import Prediction

    t = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'X')", (f"t{i}",)).lastrowid
        for i in range(4)
    ]
    conn.execute("INSERT INTO leagues (id, name, country, season) VALUES (500, 'L', 'X', 2026)")
    for h, a in ((t[0], t[1]), (t[2], t[3])):
        conn.execute(
            "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status,"
            " home_goals, away_goals) VALUES (500, 2026, '2026-09-01T15:00:00+00:00', ?, ?, 'FT', 1, 1)",
            (h, a),
        )
    monkeypatch.setattr(service, "predict", lambda *a, **k: Prediction(1.4, 1.1, 0.0, "t", {}))
    base = {r["team"]: r["champion"] for r in service.season_outlook(conn, 500, n=2000)["table"]}
    pins = {(t[3], o): (5, 0) for o in t[:3]} | {(o, t[3]): (0, 5) for o in t[:3] if o != t[2]}
    r = service.season_outlook(conn, 500, n=2000, pinned=pins)
    assert r["pinned"] == len(pins) and {x["team"]: x["champion"] for x in r["table"]}["t3"] > base["t3"]


def test_scenario_shifts_probabilities():
    from matchsim.model.lambdas import Prediction

    p = Prediction(1.5, 1.1, -0.05, "t", {"home": ("C", ""), "away": ("C", "")})
    base = {
        "lambda_home": 1.5,
        "lambda_away": 1.1,
        "rho": -0.05,
        "method": "t",
        "tiers": p.tiers,
        "match_type": "league",
    } | service.analyse(p, "league")
    same = service.scenario(base, 0, 0, 0, 0)
    assert abs(same["markets"]["1x2"]["1"] - base["markets"]["1x2"]["1"]) < 1e-12
    weaker = service.scenario(base, -0.3, 0, 0, 0)  # ev sahibinin golcusu yok
    assert weaker["markets"]["1x2"]["1"] < base["markets"]["1x2"]["1"] and weaker["scenario"]
    assert abs(weaker["lambda_home"] - 1.05) < 1e-12


def test_save_standings_links_and_reports_new_teams(conn):
    from matchsim.db import aliases

    juv = aliases.find_or_create(conn, "football_data_uk", "Juventus", "Juventus", "Italy")
    text = "1 Juventus 6 5 1 0 20:6 16\n2 Yepyeni FK 6 0 0 6 1:20 0\n"
    rep = service.save_standings(conn, 3, 2026, text, "2026-12-11T12:00:00+00:00")
    assert rep == {"saved": 2, "bad": [], "new_teams": ["Yepyeni FK"]}
    rows = conn.execute("SELECT team_id, points FROM standings_base ORDER BY points DESC").fetchall()
    assert rows[0][0] == juv and rows[0][1] == 16
    assert service.save_standings(conn, 3, 2026, text, "2026-12-12T12:00:00+00:00")["new_teams"] == []
    assert (
        service.save_standings(conn, 3, 2026, "1 X 6 5 1 0 20:6 99", "t")["saved"] == 0
    )  # tutarsiz: kaydedilmez


def test_table_backtest_uses_only_past_results(conn, monkeypatch):
    from matchsim.eval import table_backtest
    from matchsim.model.lambdas import Prediction

    t = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'X')", (f"t{i}",)).lastrowid
        for i in range(4)
    ]
    k = 0
    for h in t:
        for a in t:
            if h != a:
                k += 1
                hg = 3 if h == t[0] else 1  # t0 her ic saha macini kazanir
                conn.execute(
                    "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
                    " status, home_goals, away_goals) VALUES (500, 2024, ?, ?, ?, 'FT', ?, 0)",
                    (f"2024-09-{k:02d}T15:00:00+00:00", h, a, hg),
                )
    monkeypatch.setattr(service, "predict", lambda *a, **kw: Prediction(1.4, 1.1, 0.0, "t", {}))
    (r,) = table_backtest.season(conn, 500, 2024, fractions=(0.5,), n=2000)
    assert r["as_of"] == "2024-09-07" and 0 <= r["sampiyona_verilen"] <= 1
    assert r["puan_hatasi_model"] >= 0 and -1 <= r["sira_korelasyonu"] <= 1


def test_standings_table_from_results_and_manual_base():
    played = [(1, 2, 2, 0), (2, 3, 1, 1), (3, 1, 0, 1)]
    st = service.standings([1, 2, 3], played)
    assert st[1] == {"played": 2, "w": 2, "d": 0, "l": 0, "gf": 3, "ga": 0, "rank": 1, "gd": 3}
    assert (st[2]["rank"], st[3]["rank"]) == (3, 2) and st[2]["d"] == 1  # esit puan, averaj
    base = {4: (10, 8, 3, 3)}  # elle girilen: 10 puan, 3 galibiyet -> 1 beraberlik
    st = service.standings([1, 4], [(1, 4, 0, 0)], base, {4: 5})
    assert st[4] == {"played": 6, "w": 3, "d": 2, "l": 1, "gf": 8, "ga": 3, "rank": 1, "gd": 5}


def test_precompute_roundtrip_and_invalidation(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(service.config, "DATA_DIR", tmp_path)
    t = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'X')", (f"t{i}",)).lastrowid
        for i in range(2)
    ]
    for gh, day in ((1, "2026-12-01"), (None, "2026-12-20")):
        conn.execute(
            "INSERT INTO matches (competition, kickoff_utc, home_team_id, away_team_id, home_goals,"
            " away_goals) VALUES (500, ?, ?, ?, ?, ?)",
            (f"{day}T15:00:00+00:00", t[0], t[1], gh, gh),
        )
    monkeypatch.setattr(service, "PRECOMPUTE_LEAGUES", [500, 501])  # 501'in yaklasan maci yok
    monkeypatch.setattr(service, "PRECOMPUTE_CUPS", [])
    monkeypatch.setattr(
        service, "season_outlook", lambda c, comp: {"teams": {t[0]: "t0"}, "x": np.float64(1)}
    )
    assert service.precompute(conn, today="2026-12-12") == {"season_500": "tamam"}
    r = service.precomputed(conn, "season", 500)
    assert r == {"teams": {t[0]: "t0"}, "x": 1.0}  # takim anahtarlari yeniden int
    assert service.precomputed(conn, "season", 501) is None
    conn.execute("UPDATE matches SET home_goals = 2, away_goals = 0 WHERE home_goals IS NULL")
    assert service.precomputed(conn, "season", 500) is None  # yeni sonuc geldi, eski hesap kullanilmaz


def test_market_probs_latest_prematch_pinnacle(conn):
    t = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'X')", (f"t{i}",)).lastrowid
        for i in range(2)
    ]
    mid = conn.execute(
        "INSERT INTO matches (competition, kickoff_utc, home_team_id, away_team_id) VALUES (1, ?, ?, ?)",
        ("2026-12-13T16:00:00+00:00", *t),
    ).lastrowid
    rows = [  # (dakika once, ev, beraberlik, deplasman); en yakin mac oncesi kayit kullanilir, mac ici degil
        (600, 3.0, 3.4, 2.5),
        (45, 1.80, 3.80, 4.60),
        (-10, 1.20, 6.0, 12.0),
    ]
    for mins, *prices in rows:
        for outcome, price in zip(("Home", "Draw", "Away"), prices, strict=True):
            conn.execute(
                "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
                " minutes_before_kickoff) VALUES (?, 'Pinnacle', '1x2', ?, ?, ?, ?)",
                (mid, outcome, price, f"2026-12-13T{15 - mins // 60 % 24:02d}:00:00+00:00", mins),
            )
    mk = service.market_probs(conn, mid)
    assert mk["bookmaker"] == "Pinnacle" and "ou" not in mk
    assert abs(sum(mk["1x2"]) - 1) < 1e-9 and mk["1x2"][0] > 0.5 > mk["1x2"][2]  # 45 dk onceki fiyat
    assert service.market_probs(conn, None) is None


def test_prediction_log_health_and_odds_freshness(conn):
    from datetime import UTC, datetime, timedelta

    from matchsim import service
    from matchsim.eval import odds_freshness
    from matchsim.ingest import fixtures as store
    from tests.conftest import make_fixture

    now = datetime.now(UTC)
    for fid, d in ((1, 2), (2, 1)):
        when = (now - timedelta(days=d)).isoformat(timespec="seconds")
        store.upsert_fixture(conn, make_fixture(fid, date=when, status="FT", goals=(1, 0)))
    m1 = conn.execute("SELECT id FROM matches WHERE api_id = 1").fetchone()[0]
    conn.execute(
        "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, lambda_home, lambda_away,"
        " p_home, p_draw, p_away, p_over25, p_btts, scores_json, data_tier, lineup_json, locked)"
        " VALUES (?, 'v', ?, 1, 1, 1, .4, .3, .3, .5, .5, '[]', 'C', '{}', 1)",
        (m1, now.isoformat()),
    )
    h = service.prediction_log_health(conn)
    assert h["coverage"] == 0.5 and len(h["gap_days"]) == 1 and not h["passed"]

    assert odds_freshness.measure(conn)["n"] == 0
    rows = [
        (m1, "Pinnacle", "2026-12-12T17:15:00+00:00", "2026-12-12T17:05:00+00:00"),
        (m1, "Pinnacle", "2026-12-12T17:45:00+00:00", "2026-12-12T17:35:00+00:00"),
        (m1, "Bet365", "2026-12-12T17:15:00+00:00", "2026-12-12T16:15:00+00:00"),
    ]
    for mid, bm, cap, upd in rows:
        conn.execute(
            "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
            " minutes_before_kickoff, source_updated_utc, missing, source)"
            " VALUES (?, ?, '1x2', '1', 2.0, ?, 45, ?, 0, 'api_football')",
            (mid, bm, cap, upd),
        )
    f = odds_freshness.measure(conn)
    assert f["n"] == 3 and f["age_median"] == 10 and f["interval_median"] == 30


def test_failed_image_download_is_not_retried_every_render(tmp_path, monkeypatch):
    import requests

    from matchsim import media

    monkeypatch.setattr(media.config, "DATA_DIR", tmp_path)
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise requests.ConnectionError("engelli")

    monkeypatch.setattr(media.requests, "get", boom)
    # UI render (varsayilan allow_network=False) hic ag istegi atmadan yer tutucu doner
    assert media.data_uri("players", 5) == media.SILHOUETTE
    assert calls == []
    # Arka plan/acik ag istegi basarisiz olunca .yok dosyasi olusur ve bir gun boyunca tekrar denenmez
    assert media.data_uri("players", 5, allow_network=True) == media.SILHOUETTE
    assert media.data_uri("players", 5, allow_network=True) == media.SILHOUETTE
    assert calls == [1]


def test_pick_coupon_random_changes_with_seed_and_stays_in_band():
    from matchsim import service

    cands = [
        {
            "match_id": i,
            "kickoff_utc": f"2026-12-1{i}T18:00:00+00:00",
            "league": "L",
            "home": "A",
            "away": "B",
            "options": [("1.5 Üst", 0.80 + i / 100), ("Çifte şans 1X", 0.78)],
        }
        for i in range(8)
    ]
    best = service.pick_coupon(cands, 3)
    assert [c["match_id"] for c in best["picks"]] == [5, 6, 7]
    draws = {
        tuple((c["match_id"], c["pick"]) for c in service.pick_coupon(cands, 3, s)["picks"])
        for s in range(1, 9)
    }
    assert len(draws) > 3  # her seed baska kupon
    r = service.pick_coupon(cands, 3, 4)
    assert len({c["match_id"] for c in r["picks"]}) == 3 and all(0.78 <= c["p"] <= 0.87 for c in r["picks"])
    assert abs(r["p"] - np.prod([c["p"] for c in r["picks"]])) < 1e-12


def test_started_match_stays_and_is_reviewed(conn):
    """Baslayan mac listeden kaybolmaz; bitince simulasyon gercek sonucla karsilastirilir."""
    from datetime import UTC, datetime, timedelta

    ids = _league(conn)
    ko = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
    mid = conn.execute(
        "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status)"
        " VALUES (39, 2026, ?, ?, ?, 'NS')",
        (ko, ids[0], ids[1]),
    ).lastrowid
    res = service.run(conn, ids[0], ids[1], "league", ko, mid)
    g = next(x for x in service.recent(conn) if x["id"] == mid)
    assert g["state"] == "Oynanıyor" and g["pred"]["source"] == "Senin simülasyonun" and g["review"] is None
    assert service.match_review(conn, res) is None
    conn.execute("UPDATE matches SET home_goals = 2, away_goals = 1, status = 'FT' WHERE id = ?", (mid,))
    g = next(x for x in service.recent(conn) if x["id"] == mid)
    rv = service.match_review(conn, res)
    assert g["state"] == "Bitti" and g["review"]["outcome"] == "1" and rv["score"] == (2, 1)
    assert rv["p_outcome"] == pytest.approx(res["markets"]["1x2"]["1"])
    assert rv["exact"]["p"] == pytest.approx(res["matrix"][2][1]) and rv["exact"]["rank"] >= 1
    assert rv["over25"]["actual"] and rv["lines"]


def test_preview_analysis_uses_dossier_and_passes_number_check(conn):
    """Mac onu yazisi analiz dosyasina dayanir (form, sira, eksikler); her sayisi dosyayla dogrulanir."""
    from matchsim import dossier, preview

    ids = _league(conn)
    res = service.run(conn, ids[0], ids[1], "league", "2025-01-01T18:00:00+00:00")
    d = dossier.build(conn, res)
    h = d["ev_sahibi"]
    assert h["takim"] == "Takım 0" and len(h["form"]["son_maclar"]) == 6
    assert h["lig_sirasi"]["takim_sayisi"] == 6 and h["form"]["son_10_mac"]["galibiyet"] >= 0
    res["dossier"] = d
    text = preview.template(res)
    assert "**Durum**" in text and preview.check(text, res) == [], preview.check(text, res)
    assert "dossier" not in service.write_preview(conn, res)  # yazi kaydinda dosya tutulmaz
    tarih = h["form"]["son_maclar"][0]["tarih"]
    assert preview.check(f"{tarih} tarihli maç. {preview.DISCLAIMER}", res | {"dossier": d}) == []
    assert preview.check(f"11.11.2011 tarihli maç. {preview.DISCLAIMER}", res | {"dossier": d})


def test_fixtures_filter_and_simulate_from_fixture(conn, monkeypatch):
    """Fikstur lige/takima/ulkeye gore suzulur; maci tek tikla kendi saatiyle simule edilir; kupon yalniz
    filtredeki maclardan."""
    from datetime import UTC, datetime, timedelta

    from matchsim import explore

    ids = _league(conn)
    conn.execute("UPDATE teams SET country = 'Turkey'")
    now = datetime.now(UTC)
    future = []
    for k, (h, a) in enumerate([(ids[0], ids[1]), (ids[2], ids[3])]):
        ko = (now + timedelta(days=1 + k)).isoformat(timespec="seconds")
        future.append(
            conn.execute(
                "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id, status)"
                " VALUES (39, 2026, ?, ?, ?, 'NS')",
                (ko, h, a),
            ).lastrowid
        )
    up = explore.fixtures(conn, explore.Filter(leagues=[39]), "upcoming")
    assert [m["id"] for m in up] == future
    assert [m["id"] for m in explore.fixtures(conn, explore.Filter(teams=[ids[3]]), "upcoming")] == [
        future[1]
    ]
    assert explore.fixtures(conn, explore.Filter(countries=["Italy"]), "upcoming") == []
    played = explore.fixtures(conn, explore.Filter(teams=[ids[0]]), "played", limit=3)
    assert len(played) == 3 and all(m["home_goals"] is not None for m in played)
    assert played[0]["kickoff_utc"] >= played[1]["kickoff_utc"]  # oynanmis: en yenisi once
    res = service.run_fixture(conn, up[0])
    assert res["match_id"] == future[0] and res["kickoff_utc"] == up[0]["kickoff_utc"]
    old = service.run_fixture(conn, played[0])  # gecmis mac: yalniz o andan onceki veriyle
    assert old["match_id"] == played[0]["id"] and service.match_review(conn, old) is not None
    cands = service.coupon_candidates(conn, 5, 0.0, 1.0, match_ids={future[1]})
    assert [c["match_id"] for c in cands] == [future[1]]
    assert (
        service.match_kind(2, "Round of 16") == "cup"
        and service.match_kind(2, "League Stage - 3") == "league"
    )
