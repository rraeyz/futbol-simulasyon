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
    }[a.cmd](conn, a)
