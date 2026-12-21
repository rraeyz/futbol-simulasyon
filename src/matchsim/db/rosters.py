"""Sağlayıcı kimlikleri, sezon kayıtları ve kadroların kaynaklar arası tutarlılığı."""

import json
from datetime import UTC, datetime
from itertools import groupby


def external_key(source, p):
    if source.startswith("sportmonks"):
        return "sportmonks", p.get("sportmonks_id")
    return source, p.get("external_id")


def resolve(conn, source, p):
    provider, value = external_key(source, p)
    if value is None:
        return None
    ids = {
        row[0]
        for row in conn.execute(
            "SELECT player_id FROM external_players WHERE provider=? AND external_id=?",
            (provider, str(value)),
        )
    }
    if provider == "sportmonks":
        ids.update(row[0] for row in conn.execute("SELECT id FROM players WHERE sportmonks_id=?", (value,)))
    return next(iter(ids)) if len(ids) == 1 else -1 if ids else None


def compatible(conn, source, p, pid):
    provider, value = external_key(source, p)
    if value is None:
        return True
    if provider == "sportmonks":
        current = conn.execute("SELECT sportmonks_id FROM players WHERE id=?", (pid,)).fetchone()
        if current and current[0] is not None and str(current[0]) != str(value):
            return False
    return not conn.execute(
        "SELECT 1 FROM external_players WHERE provider=? AND player_id=? AND external_id<>?",
        (provider, pid, str(value)),
    ).fetchone()


def bind(conn, source, p, pid):
    provider, value = external_key(source, p)
    if value is not None:
        conn.execute("INSERT OR IGNORE INTO external_players VALUES(?,?,?)", (provider, str(value), pid))


def observe(conn, mid, tid, source, starters):
    ids = sorted(set(starters))
    if len(ids) != 11:
        return
    conn.execute(
        "INSERT OR REPLACE INTO lineup_reports VALUES(?,?,?,?,?)",
        (mid, tid, source, datetime.now(UTC).isoformat(timespec="seconds"), json.dumps(ids)),
    )


def agreement(conn, limit=100):
    reports = conn.execute("""SELECT r.match_id,r.team_id,t.name,r.source,r.starters,m.kickoff_utc
       FROM lineup_reports r JOIN teams t ON t.id=r.team_id JOIN matches m ON m.id=r.match_id
       WHERE EXISTS(SELECT 1 FROM lineup_reports o WHERE o.match_id=r.match_id AND o.team_id=r.team_id
                    AND o.source<>r.source) ORDER BY m.kickoff_utc DESC,r.match_id,r.team_id,r.source""")
    out = []
    for _, group in groupby(reports, lambda row: row[:2]):
        rows = list(group)
        for row in rows:
            others = [set(json.loads(other[4])) for other in rows if other[3] != row[3]]
            if not others:
                continue
            own = set(json.loads(row[4]))
            common = sum(len(own & ids) for ids in others) / len(others)
            out.append(
                {
                    "Tarih": row[5][:10],
                    "Takım": row[2],
                    "Kaynak": row[3],
                    "Ortak oyuncu": round(common, 1),
                    "Uyum (%)": round(common * 100 / 11, 1),
                }
            )
        if len(out) >= limit:
            break
    return out


def spells(conn, pid):
    """Kulüp değişimlerini maç kanıtından çıkar. Milli maçları ayrı tut."""
    records = conn.execute(
        """WITH played AS (
        SELECT team_id,match_id FROM lineups WHERE player_id=?
        UNION SELECT team_id,match_id FROM player_match_stats WHERE player_id=? AND minutes>0)
        SELECT t.id,t.name,m.kickoff_utc FROM played p JOIN matches m ON m.id=p.match_id
        JOIN teams t ON t.id=p.team_id WHERE t.national=0 AND m.home_goals IS NOT NULL
        AND p.team_id IN (m.home_team_id,m.away_team_id) ORDER BY m.kickoff_utc,m.id""",
        (pid, pid),
    )
    out = []
    for _, group in groupby(records, lambda row: row[0]):
        games = list(group)
        out.append(
            {
                "Kulüp": games[0][1],
                "İlk kayıt": games[0][2][:10],
                "Son kayıt": games[-1][2][:10],
                "Maç kadrosu": len(games),
            }
        )
    return out[::-1]


def season(conn, tid, year):
    return [
        dict(row)
        for row in conn.execute(
            """WITH games AS (
        SELECT match_id,player_id FROM lineups WHERE team_id=?
        UNION SELECT match_id,player_id FROM player_match_stats WHERE team_id=? AND minutes>0)
        SELECT p.name AS Oyuncu,p.position AS Mevki,count(*) AS Kadro,
        sum(coalesce(s.minutes,0)) AS Dakika,max(substr(m.kickoff_utc,1,10)) AS Son
        FROM games g JOIN matches m ON m.id=g.match_id JOIN players p ON p.id=g.player_id
        LEFT JOIN player_match_stats s ON s.match_id=g.match_id AND s.player_id=g.player_id AND s.team_id=?
        WHERE m.season=? AND m.home_goals IS NOT NULL AND ? IN (m.home_team_id,m.away_team_id)
        GROUP BY p.id ORDER BY Dakika DESC,Kadro DESC,p.name""",
            (tid, tid, tid, year, tid),
        )
    ]
