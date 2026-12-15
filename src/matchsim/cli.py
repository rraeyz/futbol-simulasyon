"""Komut satiri: python -m matchsim <komut>."""

import argparse
import logging
from datetime import UTC, date, datetime

from matchsim import config
from matchsim.db import aliases, repo
from matchsim.ingest import fixtures as store
from matchsim.ingest import scheduler
from matchsim.ingest.providers import clubelo
from matchsim.ingest.providers.api_football import ApiFootball


def cmd_status(conn, _):
    for src in ("api_football", "clubelo", "football_data_org"):
        print(f"{src:20} bugun {repo.usage_today(conn, src)} istek")
    for t in ("matches", "teams", "players", "lineups", "player_match_stats", "odds", "elo"):
        print(f"{t:20} {conn.execute(f'SELECT count(*) FROM {t}').fetchone()[0]} satir")


def cmd_load_league(conn, a):
    n = sum(1 for fx in ApiFootball(conn).fixtures(a.league, a.season) if store.upsert_fixture(conn, fx))
    print(f"lig {a.league} sezon {a.season}: {n} mac kaydedildi")


def cmd_elo(conn, a):
    """ClubElo listesini ceker, Super Lig kuluplerini esler (eslesmeyen = hata) ve kapsam raporu verir."""
    on = date.fromisoformat(a.date) if a.date else date.today()
    rows = clubelo.ClubElo(conn).elo(on)
    aliases.load_manual(conn, config.ROOT / "config" / "team_aliases.yaml")
    super_lig = [r["club"] for r in rows if r["country"] == "TUR" and r["level"] == 1]
    ids = aliases.resolve(conn, "clubelo", super_lig, country="Turkey")
    print(f"{on}: {len(rows)} kulup; Super Lig {clubelo.store_elo(conn, rows, on, ids)} kulup eslendi")
    tff1 = sum(r["country"] == "TUR" and r["level"] == 2 for r in rows)
    print(f"TUR 2. seviye (TFF 1. Lig) ClubElo'da: {tff1} kulup")
    season = conn.execute("SELECT max(season) FROM matches WHERE competition IN (2, 3)").fetchone()[0]
    teams = conn.execute(
        "SELECT DISTINCT t.id, t.name FROM teams t JOIN matches m ON t.id IN (m.home_team_id, m.away_team_id)"
        " WHERE m.competition IN (2, 3) AND m.season = ?",
        (season,),
    ).fetchall()
    known = {aliases.normalize(r["club"]) for r in rows}
    missing = [
        t["name"]
        for t in teams
        if aliases.normalize(t["name"]) not in known
        and not conn.execute(
            "SELECT 1 FROM team_aliases WHERE team_id = ? AND source = 'clubelo'", (t["id"],)
        ).fetchone()
    ]
    print(f"SL/AL {season} takimlari (veritabaninda {len(teams)}): ClubElo'da bulunamayan {len(missing)}")
    for name in missing:
        print("  -", name)


def cmd_tier(conn, a):
    from matchsim.features.data_tier import team_tier

    rows = conn.execute("SELECT id, name FROM teams WHERE name LIKE ?", (f"%{a.team}%",)).fetchall()
    if not rows:
        raise SystemExit(f"'{a.team}' veritabaninda yok")
    for r in rows:
        tier, why = team_tier(conn, r["id"], datetime.now(UTC).isoformat())
        print(f"{r['name']}: Kademe {tier} ({why})")


def find_team(conn, text: str) -> int:
    from matchsim.db.aliases import normalize

    rows = conn.execute("SELECT id, name FROM teams").fetchall()
    exact = [r for r in rows if normalize(r["name"]) == normalize(text)]
    hits = exact or [r for r in rows if normalize(text) in normalize(r["name"])]
    if len(hits) != 1:
        names = ", ".join(r["name"] for r in hits[:8]) or "yok"
        raise SystemExit(f"'{text}' için {len(hits)} takım bulundu: {names}")
    return hits[0]["id"]


def cmd_predict(conn, a):
    from matchsim.model.lambdas import predict
    from matchsim.sim import analytic

    h, aw = find_team(conn, a.home), find_team(conn, a.away)
    ko = a.date or datetime.now(UTC).isoformat(timespec="seconds")
    p = predict(conn, h, aw, ko, neutral=a.neutral)
    m = analytic.markets(analytic.score_matrix(p.lambda_home, p.lambda_away, p.rho))
    x = m["1x2"]
    print(f"{p.method} | beklenen gol {p.lambda_home:.2f} - {p.lambda_away:.2f}")
    print(
        f"1: %{100 * x['1']:.1f}  X: %{100 * x['X']:.1f}  2: %{100 * x['2']:.1f}  "
        f"2.5 Üst: %{100 * m['over_under']['2.5']['ust']:.1f}  KG Var: %{100 * m['btts']['var']:.1f}"
    )
    print("En olası skorlar:", ", ".join(f"{i}-{j} %{100 * q:.1f}" for i, j, q in m["top_scores"][:5]))
    for n in p.notes:
        print("Not:", n)
    print("Bu bir bahis tavsiyesi değildir.")


def cmd_backtest(conn, a):
    from matchsim.eval import backtest

    r = backtest.run(conn, a.league, a.start, a.end)
    for k in ("home_avg", "elo", "dixon_coles", "hybrid"):
        v = r[k]
        print(
            f"{k:12} RPS {v['rps']:.4f}  log-loss {v['log_loss']:.4f}  "
            f"Brier(2.5) {v.get('brier_ou25', float('nan')):.4f}  n={v['n']}"
        )


def cmd_calibrate_lineup(conn, a):
    """Kadro katmani katsayilari: ayar sezonunda ogrenir, test sezonunda olcer, config'e yazar."""
    from matchsim.eval import lineup_calibration

    r = lineup_calibration.calibrate(conn, a.league, tuple(a.tune.split(":")), tuple(a.test.split(":")))
    for k, v in r.items():
        print(f"{k}: {v}")


def cmd_table_backtest(conn, a):
    """Gecmis sezon tablo testleri: lig sezonu (ceyrek/yari/ucte iki) ve UEFA lig asamasi (hafta hafta)."""
    from matchsim.eval import table_backtest

    for comp in a.leagues:
        for year in a.seasons:
            rows = (
                table_backtest.tournament(conn, comp, year, a.n)
                if comp in (2, 3, 848)
                else table_backtest.season(conn, comp, year, n=a.n)
            )
            for r in rows:
                print(comp, {k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()})


def cmd_offsets(conn, a):
    """Avrupa kupasi maclarindan olculen lig gucu farklarini config/league_offsets.yaml'a yazar."""
    import yaml

    from matchsim.model import lambdas

    day = date.today().isoformat()
    offsets = lambdas._elo_state(conn, day)[4]
    n = conn.execute("SELECT count(*) FROM matches WHERE competition IN (2, 3, 848)").fetchone()[0]
    path = config.ROOT / "config" / "league_offsets.yaml"
    header = f"# {day}: {n} Avrupa kupasi macindan olculdu (matchsim offsets). Elo puani cinsinden.\n"
    body = yaml.safe_dump(
        {"offsets": {k: round(v, 1) for k, v in sorted(offsets.items())}}, allow_unicode=True
    )
    path.write_text(header + body, encoding="utf-8")
    print(body)


def cmd_load_free(conn, a):
    """Kotasiz kaynaklar: Avrupa + ek ligler (football-data.co.uk) ve milli maclar."""
    print(scheduler.free_job(conn))


def cmd_eval_models(conn, a):
    """Saf model, piyasa ve hibrit karsilastirmasi (sizintisiz walk-forward)."""
    from matchsim.eval import walkforward

    rep = walkforward.run(conn, limit=a.limit, since=a.since, save=not a.no_save)
    test = rep.get("test", {})
    print(f"Toplam: {rep['n_total']} mac (test n={test.get('n', 0)}) | tarih: {rep.get('date_range')}")
    for k, label in (("model", "Saf model"), ("market", "Piyasa"), ("hybrid", "Hibrit")):
        v = test.get(k) or {}
        if not v.get("n"):
            continue
        g = v.get("goals") or {}
        c70 = v.get("conf_70") or {}
        dr = v.get("draw") or {}
        mae_s = f"{g['mae']:.3f}" if g.get("mae") is not None else "—"
        ou_s = f"{g['ou25_brier']:.4f}" if g.get("ou25_brier") is not None else "—"
        h70 = f"%{100 * c70['hit_rate']:.1f} (n={c70['n']})" if c70.get("hit_rate") is not None else "—"
        print(
            f"{label:10} RPS={v['rps']:.5f}  LL={v['log_loss']:.5f}  Fav=%{100 * v['fav_acc']:.1f}  "
            f"70+={h70}  MAE={mae_s}  O2.5Brier={ou_s}  Berab={dr.get('diff_pp', 0):+.2f}p"
        )


def cmd_load_sportmonks(conn, a):
    """Sportmonks v3'ten secili liglerin gecmis ve guncel mac/xG/kadro verilerini ceker."""
    from datetime import timedelta

    from matchsim.ingest import sportmonks

    end_d = date.today() + timedelta(days=14)
    start_d = date.today() - timedelta(days=int(a.years * 365))
    rep = sportmonks.load(conn, start_date=start_d, end_date=end_d, force=a.force)
    print(rep)


def cmd_collect(conn, a):
    if a.once:
        scheduler.daily_job(conn, ApiFootball(conn))
    else:
        scheduler.run(conn)


def main(argv=None):
    p = argparse.ArgumentParser(prog="matchsim")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="kota ve tablo sayilari")
    s = sub.add_parser("load-league", help="bir lig-sezonun sonuclari (1 istek)")
    s.add_argument("--league", type=int, required=True)
    s.add_argument("--season", type=int, required=True)
    s = sub.add_parser("elo", help="ClubElo gunluk listesi")
    s.add_argument("--date")
    s = sub.add_parser("tier", help="takimin veri kademesi")
    s.add_argument("team")
    s = sub.add_parser("predict", help="iki takimin mac tahmini")
    s.add_argument("--home", required=True)
    s.add_argument("--away", required=True)
    s.add_argument("--date", help="ISO tarih (varsayilan: simdi)")
    s.add_argument("--neutral", action="store_true")
    s = sub.add_parser("backtest", help="kayan pencere backtest")
    s.add_argument("--league", type=int, default=203)
    s.add_argument("--start", default="2024-08-01")
    s.add_argument("--end", default="2025-07-01")
    s = sub.add_parser("calibrate-lineup", help="kadro katmani katsayilarini olc ve config'e yaz")
    s.add_argument("--league", type=int, default=203)
    s.add_argument("--tune", default="2023-08-01:2024-07-01", help="ayar donemi bas:son")
    s.add_argument("--test", default="2024-08-01:2025-07-01", help="test donemi bas:son")
    s = sub.add_parser("table-backtest", help="gecmis sezon tablo testleri (lig ve UEFA)")
    s.add_argument("--leagues", type=int, nargs="+", default=[203])
    s.add_argument("--seasons", type=int, nargs="+", default=[2024])
    s.add_argument("--n", type=int, default=4000)
    sub.add_parser("offsets", help="lig gucu farklarini olc ve config'e yaz")
    sub.add_parser("load-free", help="ucretsiz kaynaklardan tum lig ve milli mac sonuclari (kota yok)")
    s = sub.add_parser("eval-models", help="saf model, piyasa ve hibrit walk-forward karsilastirmasi")
    s.add_argument("--limit", type=int, default=4000)
    s.add_argument("--since", default=None)
    s.add_argument("--no-save", action="store_true")
    s = sub.add_parser("load-sportmonks", help="Sportmonks v3 mac, xG ve kadro verisi cek")
    s.add_argument("--years", type=float, default=3.0)
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("collect", help="oran + kadro toplayici")
    s.add_argument("--once", action="store_true", help="gunluk isi bir kez calistir")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    conn = repo.connect()
    {
        "status": cmd_status,
        "load-league": cmd_load_league,
        "elo": cmd_elo,
        "tier": cmd_tier,
        "collect": cmd_collect,
        "load-free": cmd_load_free,
        "offsets": cmd_offsets,
        "predict": cmd_predict,
        "backtest": cmd_backtest,
        "calibrate-lineup": cmd_calibrate_lineup,
        "table-backtest": cmd_table_backtest,
        "eval-models": cmd_eval_models,
        "load-sportmonks": cmd_load_sportmonks,
    }[a.cmd](conn, a)
