"""API-Football fikstur, kadro, oyuncu istatistigi ve oran kayitlari."""

import sqlite3
from datetime import UTC, datetime

from matchsim import config
from matchsim.db import aliases
from matchsim.ingest import backup

POS = {"G": "GK", "D": "DF", "M": "MF", "F": "FW"}


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def to_utc(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(UTC).isoformat(timespec="seconds")


UEFA_CUPS = (2, 3, 848)  # finalleri tarafsiz sahada oynanir
FINISHED = {"FT", "AET", "PEN"}


def find_duplicate(conn: sqlite3.Connection, home: int, away: int, kickoff_utc: str) -> int | None:
    """Ayni eslesmenin +-1 gun icindeki kaydi (kaynaklar arasi tekrar onlenir)."""
    row = conn.execute(
        "SELECT id FROM matches WHERE home_team_id = ? AND away_team_id = ?"
        " AND abs(julianday(kickoff_utc) - julianday(?)) <= 1.1"
        " ORDER BY abs(julianday(kickoff_utc) - julianday(?)) LIMIT 1",
        (home, away, kickoff_utc, kickoff_utc),
    ).fetchone()
    return row[0] if row else None


def upsert_fixture(conn: sqlite3.Connection, fx: dict) -> int:
    lg, f, t, g = fx["league"], fx["fixture"], fx["teams"], fx["goals"]
    conn.execute(
        "INSERT INTO leagues (id, name, country, season) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET season = max(season, excluded.season)",
        (lg["id"], lg["name"], lg.get("country"), lg["season"]),
    )
    country = lg.get("country") if lg.get("country") != "World" else None
    national = lg["id"] in config.settings()["national_competitions"]
    home = aliases.ensure_api_football_team(conn, t["home"]["id"], t["home"]["name"], country, national)
    away = aliases.ensure_api_football_team(conn, t["away"]["id"], t["away"]["name"], country, national)
    row = (
        lg["id"],
        lg["season"],
        lg.get("round"),
        to_utc(f["date"]),
        home,
        away,
        f["status"]["short"],
        # canli macta 'goals' anlik skordur: yalnizca bitmis mac sonuc sayilir (yoksa egitime ve
        # tahmin gunlugune yarim mac skoru girer)
        *((g["home"], g["away"]) if f["status"]["short"] in FINISHED else (None, None)),
    )
    dup = find_duplicate(conn, home, away, row[3])
    if dup is not None:  # ayni mac baska kaynaktan (football-data.co.uk / milli mac arsivi) zaten var
        conn.execute("UPDATE matches SET api_id = ? WHERE id = ? AND api_id IS NULL", (f["id"], dup))
    conn.execute(
        "INSERT INTO matches (api_id, competition, season, round, kickoff_utc, home_team_id, away_team_id,"
        " status, home_goals, away_goals, neutral, source)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'api_football') "
        "ON CONFLICT (api_id) DO UPDATE SET kickoff_utc = excluded.kickoff_utc, status = excluded.status,"
        " home_goals = excluded.home_goals, away_goals = excluded.away_goals, round = excluded.round",
        (f["id"], *row, int(lg.get("round") == "Final" and lg["id"] in UEFA_CUPS)),
    )
    mid = conn.execute("SELECT id FROM matches WHERE api_id = ?", (f["id"],)).fetchone()["id"]
    full = (fx.get("score") or {}).get("fulltime") or {}
    if f["status"]["short"] in ("AET", "PEN") and all(full.get(k) is not None for k in ("home", "away")):
        conn.execute(
            "INSERT OR REPLACE INTO regulation_scores VALUES(?,?,?)", (mid, full["home"], full["away"])
        )
    conn.commit()
    return mid


def store_full(conn: sqlite3.Connection, fx: dict) -> int:
    """fixtures?id yaniti: mac, varsa ilk 11 ve (bitmis macta) oyuncu istatistigi; tek istekten hepsi."""
    match_id = upsert_fixture(conn, fx)
    has = lambda t: conn.execute(  # noqa: E731  ESPN yedek verisi API-Football verisini engellemez
        f"SELECT 1 FROM {t} WHERE match_id = ? AND coalesce(source, '') NOT IN {backup.SQL}", (match_id,)
    ).fetchone()
    if fx.get("lineups") and not has("lineups"):
        store_lineups(conn, match_id, fx["lineups"])
    if fx.get("players") and fx["fixture"]["status"]["short"] in FINISHED and not has("player_match_stats"):
        store_player_stats(conn, match_id, fx["players"])
    conn.commit()
    return match_id


def _player(conn: sqlite3.Connection, p: dict, team_id: int, pos: str | None) -> int:
    if not conn.execute("SELECT 1 FROM players WHERE api_id = ?", (p["id"],)).fetchone():
        _adopt(conn, p, team_id)
    conn.execute(
        "INSERT INTO players (api_id, team_id, name, position) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (api_id) DO UPDATE SET team_id = excluded.team_id,"
        " position = coalesce(excluded.position, position)",
        (p["id"], team_id, p["name"], POS.get(pos or "")),
    )
    return conn.execute("SELECT id FROM players WHERE api_id = ?", (p["id"],)).fetchone()["id"]


def _adopt(conn: sqlite3.Connection, p: dict, team_id: int) -> None:
    """Yedek kaynagin (ESPN, WhoScored, FBref) actigi kimliksiz oyuncu ayni takimda ve adi tutuyorsa
    API-Football kimligi ona verilir: ayni oyuncu iki kayit olmaz, gecmis maclari birlesir."""
    from matchsim.features import lineup_editor

    loose = [
        dict(r)
        for r in conn.execute(
            "SELECT id AS player_id, name, position FROM players WHERE team_id = ? AND api_id IS NULL",
            (team_id,),
        )
    ]
    if not loose or not p.get("name"):
        return
    hit = lineup_editor.match_text(p["name"], loose)
    if hit and hit[0]["status"] == "ok":
        conn.execute("UPDATE players SET api_id = ? WHERE id = ?", (p["id"], hit[0]["player"]["player_id"]))


def store_lineups(conn: sqlite3.Connection, match_id: int, lineups: list) -> int:
    """Resmi 11 + yedekler. Donen: kaydedilen oyuncu sayisi. Ayni macin ESPN yedek kadrosunun yerini alir."""
    from matchsim.db import prematch, rosters

    n, fetched = 0, now_utc()
    for side in lineups:
        team_id = aliases.lookup(conn, "api_football", side["team"]["id"])
        starters = {i["player"].get("id") for i in side.get("startXI") or []} - {None}
        if team_id is None or not starters or len(starters) > 11 or len(starters) != len(side["startXI"]):
            continue
        if not conn.execute(
            "SELECT 1 FROM matches WHERE id=? AND ? IN (home_team_id,away_team_id)", (match_id, team_id)
        ).fetchone():
            continue
        if conn.execute(
            "SELECT 1 FROM lineups l JOIN players p ON p.id=l.player_id "
            "WHERE l.match_id=? AND l.team_id<>? AND p.api_id IN ("
            + ",".join("?" * len(starters))
            + ")",
            (match_id, team_id, *starters),
        ).fetchone():
            continue
        existing = conn.execute(
            "SELECT count(*) FROM lineups WHERE match_id=? AND team_id=? AND is_starter=1",
            (match_id, team_id),
        ).fetchone()[0]
        if len(starters) == 11 or existing <= len(starters):
            conn.execute("DELETE FROM lineups WHERE match_id=? AND team_id=?", (match_id, team_id))
        else:
            continue
        for starter, key in ((1, "startXI"), (0, "substitutes")):
            for item in side.get(key) or []:
                p = item["player"]
                if p.get("id") is None or (not starter and p["id"] in starters):
                    continue
                pid = _player(conn, p, team_id, p.get("pos"))
                conn.execute(
                    "INSERT OR IGNORE INTO lineups (match_id, team_id, player_id, is_starter, position,"
                    " source, fetched_at_utc, grid, number, formation)"
                    " VALUES (?, ?, ?, ?, ?, 'api_football', ?, ?, ?, ?)",
                    (
                        match_id,
                        team_id,
                        pid,
                        starter,
                        POS.get(p.get("pos") or ""),
                        fetched,
                        p.get("grid"),
                        p.get("number"),
                        side.get("formation"),
                    ),
                )
                n += 1
        ids = [
            r[0]
            for r in conn.execute(
                "SELECT player_id FROM lineups WHERE match_id=? AND team_id=? "
                "AND is_starter=1 AND source='api_football'",
                (match_id, team_id),
            )
        ]
        rosters.observe(conn, match_id, team_id, "api_football", ids)
        prematch.capture(conn, match_id, team_id, "api_football")
    conn.commit()
    return n


def store_player_stats(conn: sqlite3.Connection, match_id: int, teams: list) -> int:
    """/fixtures/players yaniti: oyuncu basina dakika, gol, sut, pas, savunma, kaleci ve mac puani."""
    # yedek kaynaklarin API-Football'da olmayan alanlari (WhoScored puani, FBref xG'si) korunur;
    # WhoScored puani ayrica iki olcek arasindaki donusumu olcmeye yarar (player_value.ws_to_api)
    keep = conn.execute(
        "SELECT player_id, rating_ws, xg FROM player_match_stats WHERE match_id = ?"
        " AND (rating_ws IS NOT NULL OR xg IS NOT NULL)",
        (match_id,),
    ).fetchall()
    n, touched = 0, []
    for side in teams:
        team_id = aliases.lookup(conn, "api_football", side["team"]["id"])
        usable = [
            item
            for item in side["players"]
            if item.get("statistics") and item["player"].get("id") is not None
        ]
        if not usable or team_id is None:
            continue
        existing = conn.execute(
            f"SELECT count(*) FROM player_match_stats WHERE match_id=? AND team_id=? "
            f"AND source IN {backup.SQL}",
            (match_id, team_id),
        ).fetchone()[0]
        if len({item["player"]["id"] for item in usable}) >= min(11, existing):
            conn.execute(
                f"DELETE FROM player_match_stats WHERE match_id=? AND team_id=? AND source IN {backup.SQL}",
                (match_id, team_id),
            )
        for item in usable:
            s = item["statistics"][0]
            if item["player"].get("id") is None:
                continue
            g = s.get("games") or {}
            pid = _player(conn, item["player"], team_id, g.get("position"))
            sec = lambda k, s=s: s.get(k) or {}  # noqa: E731
            cards = (sec("cards").get("yellow") or 0) + (sec("cards").get("red") or 0)
            rating = g.get("rating")
            conn.execute(
                "INSERT OR REPLACE INTO player_match_stats (match_id, player_id, minutes, goals, assists,"
                " shots, shots_on_target, xg, saves, cards, rating, key_passes, tackles, interceptions,"
                " blocks, duels_won, dribbles_success, goals_conceded, position, substitute, team_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    match_id,
                    pid,
                    g.get("minutes"),
                    sec("goals").get("total"),
                    sec("goals").get("assists"),
                    sec("shots").get("total"),
                    sec("shots").get("on"),
                    sec("goals").get("saves"),
                    cards,
                    float(rating) if rating not in (None, "") else None,
                    sec("passes").get("key"),
                    sec("tackles").get("total"),
                    sec("tackles").get("interceptions"),
                    sec("tackles").get("blocks"),
                    sec("duels").get("won"),
                    sec("dribbles").get("success"),
                    sec("goals").get("conceded"),
                    POS.get(g.get("position") or ""),
                    int(bool(g.get("substitute"))),
                    team_id,
                ),
            )
            touched.append(pid)
            n += 1
    conn.executemany(
        "UPDATE player_match_stats SET rating_ws = coalesce(rating_ws, ?), xg = coalesce(xg, ?)"
        " WHERE match_id = ? AND player_id = ?",
        [(ws, xg, match_id, pid) for pid, ws, xg in keep],
    )
    # oyuncunun takimi = en son macindaki takim (eski sezon verisi sonradan cekilse de guncel takim kalir)
    conn.executemany(
        "UPDATE players SET team_id = coalesce((SELECT s.team_id FROM player_match_stats s"
        " JOIN matches m ON m.id = s.match_id WHERE s.player_id = players.id AND s.team_id IS NOT NULL"
        " ORDER BY m.kickoff_utc DESC LIMIT 1), team_id) WHERE id = ?",
        [(p,) for p in touched],
    )
    conn.commit()
    return n


def store_unavailable(conn: sqlite3.Connection, match_id: int, injuries: list) -> int:
    """/injuries?fixture= yaniti. 'Missing Fixture' = oynamayacak, 'Questionable' = suphe."""
    conn.execute("DELETE FROM unavailable WHERE match_id = ?", (match_id,))  # liste her cekimde yenilenir
    n, fetched = 0, now_utc()
    for item in injuries:
        p, team = item["player"], item["team"]
        team_id = aliases.lookup(conn, "api_football", team["id"])
        if p.get("id") is None or team_id is None:
            continue
        pid = _player(conn, p, team_id, None)
        kind = "missing" if p.get("type") == "Missing Fixture" else "doubtful"
        conn.execute(
            "INSERT OR REPLACE INTO unavailable (match_id, team_id, player_id, kind, reason, fetched_at_utc)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (match_id, team_id, pid, kind, p.get("reason"), fetched),
        )
        n += 1
    conn.commit()
    return n


MARKETS = {"Match Winner": "1x2", "Goals Over/Under": "ou", "Both Teams Score": "btts"}


def store_odds(conn: sqlite3.Connection, match_id: int, kickoff_utc: str, odds: list) -> int:
    """Oran anlik goruntusu. Oran yoksa 'missing' satiri yazilir (Bolum 10: kacan mac isaretlenir)."""
    captured = now_utc()
    mins = round((datetime.fromisoformat(kickoff_utc) - datetime.now(UTC)).total_seconds() / 60)
    rows = []
    for entry in odds:
        for bm in entry["bookmakers"]:
            for bet in bm["bets"]:
                market = MARKETS.get(bet["name"])
                for v in bet["values"] if market else []:
                    rows.append(
                        (
                            match_id,
                            bm["name"],
                            market,
                            str(v["value"]),
                            float(v["odd"]),
                            captured,
                            mins,
                            to_utc(entry["update"]),
                        )
                    )
    if not rows:
        rows.append((match_id, "-", "-", "-", None, captured, mins, None))
    conn.executemany(
        "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
        " minutes_before_kickoff, source_updated_utc, missing, source)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'api_football')",
        [(*r, int(r[4] is None)) for r in rows],
    )
    conn.commit()
    return len(rows) if rows[0][4] is not None else 0
