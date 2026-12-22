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


def audit(conn, limit=100):
    """Her tam 11'i maç öncesi tahmin ve maç sonrası kadroyla karşılaştır."""
    records = conn.execute(
        """
        SELECT x.match_id,x.team_id,x.squad,x.provider,x.first_seen,m.kickoff_utc,t.name,
          CASE WHEN x.team_id=m.home_team_id THEN 'home' ELSE 'away' END side,
          (SELECT p.lineup_json FROM predictions p WHERE p.match_id=m.id AND p.locked=1
           AND p.created_at_utc>=x.first_seen AND p.created_at_utc<m.kickoff_utc
           ORDER BY p.created_at_utc DESC,p.id DESC LIMIT 1) forecast
        FROM prematch_xi x JOIN matches m ON m.id=x.match_id JOIN teams t ON t.id=x.team_id
        WHERE x.observed<m.kickoff_utc AND x.team_id IN (m.home_team_id,m.away_team_id)
        ORDER BY m.kickoff_utc DESC,x.team_id LIMIT ?""",
        (limit,),
    )
    out = []
    for r in records:
        original = {p["player_id"] for p in json.loads(r["squad"]) if p["is_starter"]}
        final = {
            s[0]
            for s in conn.execute(
                "SELECT player_id FROM lineups WHERE match_id=? AND team_id=? AND is_starter=1 "
                "AND fetched_at_utc>=? AND source=?",
                (
                    r["match_id"],
                    r["team_id"],
                    r["kickoff_utc"],
                    "sportmonks" if r["provider"] == "sportmonks_pre" else r["provider"],
                ),
            )
        }
        forecast = json.loads(r["forecast"] or "{}") or {}
        official = (forecast.get("sources") or {}).get(r["side"]) == "Resmi 11"
        out.append(
            {
                "Maç": r["match_id"],
                "Takım": r["name"],
                "Kaynak": r["provider"],
                "İlk kayıt (UTC)": r["first_seen"],
                "Kilitli tahmin": "Resmî 11" if official else "Başka kaynak" if forecast else "Kayıt yok",
                "Maç sonrası ortak oyuncu": f"{len(original & final)}/11"
                if len(final) == 11
                else "Bekleniyor",
            }
        )
    return out
