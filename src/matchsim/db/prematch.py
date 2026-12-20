"""Maç sonu istatistikleri yüklenirken açıklanan kadroyu kaybetme."""

import json


def capture(conn, match_id, team_id, provider):
    rows = conn.execute(
        "SELECT l.player_id,l.position,l.number,l.grid,l.formation,l.is_starter,l.fetched_at_utc,"
        " p.name,p.api_id,p.photo_url FROM lineups l JOIN players p ON p.id=l.player_id"
        " JOIN matches m ON m.id=l.match_id WHERE l.match_id=? AND l.team_id=?"
        " AND l.source=? AND l.fetched_at_utc < m.kickoff_utc ORDER BY l.is_starter DESC,l.grid",
        (match_id, team_id, provider),
    ).fetchall()
    if sum(r["is_starter"] for r in rows) != 11:
        return
    seen = max(r["fetched_at_utc"] for r in rows)
    conn.execute(
        "INSERT INTO prematch_xi VALUES(?,?,?,?,?,?) ON CONFLICT(match_id,team_id)"
        " DO UPDATE SET observed=excluded.observed, provider=excluded.provider,squad=excluded.squad",
        (match_id, team_id, seen, seen, provider, json.dumps([dict(r) for r in rows])),
    )


def squad(conn, match_id, team_id, before):
    row = conn.execute(
        "SELECT squad FROM prematch_xi WHERE match_id=? AND team_id=? AND observed<?",
        (match_id, team_id, before),
    ).fetchone()
    return json.loads(row[0]) if row else []
