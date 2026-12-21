"""Kesfet sayfasinin sorgulari: oyuncu, takim ve lig tablolari tek ortak filtreyle.

Filtre (hepsi istege bagli): ulkeler, kulup/milli, ligler, takimlar, tarih araligi; oyuncuda ayrica
mevki, en az dakika ve ad. Puan API-Football olceginde (WhoScored puani cevrilir).
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from matchsim.features import player_value


@dataclass
class Filter:
    countries: list[str] = field(default_factory=list)
    kind: str = "all"  # all / club / national
    leagues: list[int] = field(default_factory=list)
    teams: list[int] = field(default_factory=list)
    since: str | None = None  # ISO tarih (dahil)
    until: str | None = None  # ISO tarih (haric)


def _ids(xs) -> str:
    return ",".join(str(int(x)) for x in xs)


def _match_where(f: Filter, team_col: str) -> tuple[str, list]:
    """Mac ve takim kosullari (team_col: takim kimligi sutunu)."""
    w, a = ["m.home_goals IS NOT NULL"], []
    if f.since:
        w.append("m.kickoff_utc >= ?")
        a.append(f.since)
    if f.until:
        w.append("m.kickoff_utc < ?")
        a.append(f.until)
    if f.leagues:
        w.append(f"m.competition IN ({_ids(f.leagues)})")
    if f.teams:
        w.append(f"{team_col} IN ({_ids(f.teams)})")
    if f.countries:
        w.append(f"t.country IN ({','.join('?' * len(f.countries))})")
        a += list(f.countries)
    if f.kind != "all":
        w.append(f"t.national = {1 if f.kind == 'national' else 0}")
    return " AND ".join(w), a


def options(conn: sqlite3.Connection) -> dict:
    """Filtre secenekleri: ulkeler, ligler (ulkesiyle), takimlar (ulke, milli, ligleri)."""
    leagues = [
        dict(r)
        for r in conn.execute(
            "SELECT l.id, l.name, l.country, count(m.id) AS n FROM leagues l JOIN matches m"
            " ON m.competition = l.id WHERE m.home_goals IS NOT NULL GROUP BY l.id ORDER BY n DESC"
        )
    ]
    teams = [
        dict(r)
        for r in conn.execute(
            "SELECT t.id, t.name, t.country, t.national, group_concat(DISTINCT c.competition) AS comps"
            " FROM teams t JOIN ("
            "  SELECT home_team_id AS tid, competition FROM matches WHERE home_goals IS NOT NULL"
            "  UNION SELECT away_team_id AS tid, competition FROM matches WHERE home_goals IS NOT NULL"
            " ) c ON c.tid = t.id GROUP BY t.id ORDER BY t.name"
        )
    ]
    for t in teams:
        t["comps"] = {int(c) for c in (t["comps"] or "").split(",") if c}
    countries = sorted({t["country"] for t in teams if t["country"]})
    return {"countries": countries, "leagues": leagues, "teams": teams}


def players(
    conn: sqlite3.Connection,
    f: Filter,
    positions: list[str] | None = None,
    min_minutes: int = 0,
    name: str = "",
    limit: int = 2000,
) -> list[dict]:
    where, args = _match_where(f, "coalesce(s.team_id, p.team_id)")
    if positions:
        where += f" AND coalesce(s.position, p.position) IN ({','.join('?' * len(positions))})"
        args += positions
    if name:
        where += " AND p.name LIKE ?"
        args.append(f"%{name}%")
    a, b = player_value.ws_to_api(conn)
    rows = conn.execute(
        "SELECT p.id, p.name, coalesce(max(s.position), p.position) AS pos,"
        " (SELECT name FROM teams WHERE id = p.team_id) AS team, count(*) AS games,"
        " sum(coalesce(s.substitute, 0) = 0) AS starts, sum(s.minutes) AS minutes,"
        " sum(coalesce(s.goals, 0)) AS goals, sum(coalesce(s.assists, 0)) AS assists,"
        " sum(s.shots) AS shots, sum(s.shots_on_target) AS sot, sum(s.xg) AS xg,"
        " avg(coalesce(s.rating, ? + ? * s.rating_ws)) AS rating, sum(coalesce(s.cards, 0)) AS cards"
        " FROM player_match_stats s JOIN matches m ON m.id = s.match_id JOIN players p ON p.id = s.player_id"
        " JOIN teams t ON t.id = coalesce(s.team_id, p.team_id)"
        f" WHERE s.minutes > 0 AND {where} GROUP BY p.id HAVING sum(s.minutes) >= ?"
        " ORDER BY goals + assists DESC, minutes DESC LIMIT ?",
        (a, b, *args, min_minutes, limit),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        per90 = 90 / d["minutes"] if d["minutes"] else 0
        d["ga90"] = round((d["goals"] + d["assists"]) * per90, 2)
        # Gercek xG yoksa (ornegin Super Lig ESPN/WhoScored) isabetli/isabetsiz suttan sozde-xG vekili
        if d["xg"] is None and (d["shots"] is not None or d["sot"] is not None):
            sot = float(d["sot"] or 0)
            sh = float(d["shots"] or sot)
            off = max(0.0, sh - sot)
            est = 0.31 * sot + 0.05 * off
            d["xg_est"] = round(est, 2)
            d["xg_source_kind"] = "şut vekili"
        else:
            d["xg_est"] = round(d["xg"], 2) if d["xg"] is not None else None
            d["xg_source_kind"] = "gerçek xG" if d["xg"] is not None else None
        d["xg90"] = round(d["xg_est"] * per90, 2) if d["xg_est"] is not None else None
        d["rating"] = round(d["rating"], 2) if d["rating"] is not None else None
        d["xg"] = round(d["xg"], 2) if d["xg"] is not None else None
        out.append(d)
    return out


def player_matches(conn: sqlite3.Connection, player_id: int, f: Filter) -> list[dict]:
    where, args = _match_where(f, "coalesce(s.team_id, p.team_id)")
    a, b = player_value.ws_to_api(conn)
    rows = conn.execute(
        "SELECT m.kickoff_utc, l.name AS league, th.name AS home, ta.name AS away, m.home_goals,"
        " m.away_goals,"
        " t.name AS team, s.minutes, s.goals, s.assists, s.shots, s.shots_on_target, s.xg,"
        " round(coalesce(s.rating, ? + ? * s.rating_ws), 2) AS rating, s.source"
        " FROM player_match_stats s JOIN matches m ON m.id = s.match_id JOIN players p ON p.id = s.player_id"
        " JOIN teams t ON t.id = coalesce(s.team_id, p.team_id) LEFT JOIN leagues l ON l.id = m.competition"
        " JOIN teams th ON th.id = m.home_team_id JOIN teams ta ON ta.id = m.away_team_id"
        f" WHERE s.player_id = ? AND {where} ORDER BY m.kickoff_utc DESC",
        (a, b, player_id, *args),
    ).fetchall()
    return [dict(r) for r in rows]


def teams(conn: sqlite3.Connection, f: Filter) -> list[dict]:
    """Takim basina: mac, G/B/M, atilan/yenilen gol ve xG, mac basina puan, kadro verisi kapsami."""
    rows = []
    for side, other in (("home", "away"), ("away", "home")):
        where, args = _match_where(f, f"m.{side}_team_id")
        rows += conn.execute(
            "WITH lu AS (SELECT match_id, team_id FROM lineups GROUP BY match_id, team_id)"
            f" SELECT t.id, t.name, t.country, m.{side}_goals, m.{other}_goals, m.{side}_xg, m.{other}_xg,"
            " CASE WHEN lu.match_id IS NOT NULL THEN 1 ELSE 0 END"
            f" FROM matches m JOIN teams t ON t.id = m.{side}_team_id"
            f" LEFT JOIN lu ON lu.match_id = m.id AND lu.team_id = t.id WHERE {where}",
            args,
        ).fetchall()
    agg: dict[int, dict] = {}
    for tid, name, country, gf, ga, xf, xa, lu in rows:
        d = agg.setdefault(
            tid,
            {
                "id": tid,
                "name": name,
                "country": country,
                "games": 0,
                "w": 0,
                "d": 0,
                "l": 0,
                "gf": 0,
                "ga": 0,
                "xgf": 0.0,
                "xga": 0.0,
                "xg_games": 0,
                "lineups": 0,
            },
        )
        d["games"] += 1
        d["gf"] += gf
        d["ga"] += ga
        d["w" if gf > ga else "d" if gf == ga else "l"] += 1
        if xf is not None and xa is not None:
            d["xgf"] += xf
            d["xga"] += xa
            d["xg_games"] += 1
        d["lineups"] += lu
    out = []
    for d in agg.values():
        n, k = d["games"], d.pop("xg_games")
        d["ppg"] = round((3 * d["w"] + d["d"]) / n, 2)
        d["gf90"], d["ga90"] = round(d["gf"] / n, 2), round(d["ga"] / n, 2)
        d["xgf"] = round(d["xgf"] / k, 2) if k else None
        d["xga"] = round(d["xga"] / k, 2) if k else None
        d["lineup_pct"] = round(100 * d.pop("lineups") / n)
        out.append(d)
    return sorted(out, key=lambda d: (-d["ppg"], -d["games"]))


def leagues(conn: sqlite3.Connection, f: Filter) -> list[dict]:
    """Lig basina: mac, takim, gol ortalamasi, ev/beraberlik/deplasman yuzdesi, xG ve kadro kapsami."""
    where, args = _match_where(f, "m.home_team_id")
    rows = conn.execute(
        "WITH lu AS (SELECT DISTINCT match_id FROM lineups)"
        " SELECT m.competition, l.name, l.country, count(*) AS games,"
        " count(DISTINCT m.home_team_id) AS teams, avg(m.home_goals + m.away_goals) AS goals,"
        " avg(m.home_goals > m.away_goals) AS home_w, avg(m.home_goals = m.away_goals) AS draw,"
        " avg(m.home_xg IS NOT NULL) AS xg_cov,"
        " avg(lu.match_id IS NOT NULL) AS lineup_cov,"
        " max(m.kickoff_utc) AS last"
        " FROM matches m JOIN teams t ON t.id = m.home_team_id LEFT JOIN leagues l ON l.id = m.competition"
        f" LEFT JOIN lu ON lu.match_id = m.id WHERE {where} GROUP BY m.competition ORDER BY games DESC",
        args,
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["goals"] = round(d["goals"], 2)
        for k in ("home_w", "draw", "xg_cov", "lineup_cov"):
            d[k] = round(100 * d[k])
        d["away_w"] = 100 - d["home_w"] - d["draw"]
        d["last"] = d["last"][:10]
        out.append(d)
    return out


def fixtures(conn: sqlite3.Connection, f: Filter, when: str = "upcoming", limit: int = 500) -> list[dict]:
    """Fikstur: yaklasan ('upcoming'), oynanmis ('played') ya da hepsi ('all'); takim ve ulke filtresi iki
    taraftan birine uyar. Maca kilitli tahmin varsa olasiliklariyla."""
    w, a = [], []
    w.append("m.home_team_id<>m.away_team_id")
    if when == "upcoming":  # sonucu olmayan ve en fazla 3 saat once baslamis (oynanan mac da gorunur)
        w.append(
            "m.home_goals IS NULL "
            "AND coalesce(m.status,'NS') NOT IN ('CANC','PST','ABD','AWD','WO','SUSP','FT','AET','PEN') "
            "AND m.kickoff_utc >= ?"
        )
        a.append((datetime.now(UTC) - timedelta(hours=3)).isoformat(timespec="seconds"))
    elif when == "played":
        w.append("m.home_goals IS NOT NULL")
    if f.since:
        w.append("m.kickoff_utc >= ?")
        a.append(f.since)
    if f.until:
        w.append("m.kickoff_utc < ?")
        a.append(f.until)
    if f.leagues:
        w.append(f"m.competition IN ({_ids(f.leagues)})")
    if f.teams:
        w.append(f"(m.home_team_id IN ({_ids(f.teams)}) OR m.away_team_id IN ({_ids(f.teams)}))")
    if f.countries:
        q = ",".join("?" * len(f.countries))
        w.append(f"(th.country IN ({q}) OR ta.country IN ({q}))")
        a += list(f.countries) * 2
    if f.kind != "all":
        w.append(f"th.national = {1 if f.kind == 'national' else 0}")
    rows = conn.execute(
        "SELECT m.id, m.kickoff_utc, m.competition, l.name AS league, m.round, m.status, m.home_team_id,"
        " m.away_team_id, th.name AS home, ta.name AS away, m.home_goals, m.away_goals, p.p_home, p.p_draw,"
        " p.p_away, (SELECT count(*) FROM prematch_xi x WHERE x.match_id=m.id"
        " AND x.team_id IN (m.home_team_id,m.away_team_id) AND x.observed<m.kickoff_utc) confirmed"
        " FROM matches m JOIN teams th ON th.id = m.home_team_id JOIN teams ta ON ta.id ="
        " m.away_team_id LEFT JOIN leagues l ON l.id = m.competition LEFT JOIN predictions p ON"
        " p.id = (SELECT max(p2.id) FROM predictions p2 WHERE p2.match_id=m.id)"
        f" WHERE {' AND '.join(w) or '1'} ORDER BY m.kickoff_utc"
        f" {'DESC' if when == 'played' else ''} LIMIT ?",
        (*a, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def fixture_options(conn: sqlite3.Connection, since: str, until: str) -> dict:
    """Bir tarih araligindaki (yaklasan dahil) maclarin ligleri ve takimlari: filtre secenekleri."""
    leagues = [
        dict(r)
        for r in conn.execute(
            "SELECT m.competition AS id, coalesce(l.name, 'Lig ' || m.competition) AS name, l.country,"
            " count(*) AS n"
            " FROM matches m LEFT JOIN leagues l ON l.id = m.competition"
            " WHERE m.kickoff_utc >= ? AND m.kickoff_utc < ? GROUP BY m.competition ORDER BY n DESC",
            (since, until),
        )
    ]
    teams = [
        dict(r)
        for r in conn.execute(
            "SELECT t.id, t.name, t.country, t.national, group_concat(DISTINCT c.competition) AS comps"
            " FROM teams t JOIN ("
            "  SELECT home_team_id AS tid, competition FROM matches"
            "  WHERE kickoff_utc >= ? AND kickoff_utc < ?"
            "  UNION SELECT away_team_id AS tid, competition FROM matches"
            "  WHERE kickoff_utc >= ? AND kickoff_utc < ?"
            " ) c ON c.tid = t.id GROUP BY t.id ORDER BY t.name",
            (since, until, since, until),
        )
    ]
    for t in teams:
        t["comps"] = {int(c) for c in (t["comps"] or "").split(",") if c}
    return {
        "countries": sorted({t["country"] for t in teams if t["country"]}),
        "leagues": leagues,
        "teams": teams,
    }
