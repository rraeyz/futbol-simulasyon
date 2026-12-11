"""Mac icin kullanilacak 11: resmi 11 -> son macin ilk 11'i (tahmini) -> yok (nedeniyle)."""

import sqlite3

from matchsim.ingest import fixtures as store
from matchsim.ingest.providers.base import MissingKeyError, ProviderError, QuotaExceededError


def _xi(conn, match_id: int, team_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT p.api_id, p.name, l.number, l.position, l.grid, l.is_starter, l.formation"
        " FROM lineups l JOIN players p ON p.id = l.player_id"
        " WHERE l.match_id = ? AND l.team_id = ? ORDER BY l.is_starter DESC, l.grid",
        (match_id, team_id),
    ).fetchall()
    return [dict(r) for r in rows]


def lineup_for(conn: sqlite3.Connection, team_id: int, before_utc: str, match_id: int | None = None) -> dict:
    """{'source', 'formation', 'starters', 'subs', 'note'}"""
    if match_id is not None:
        rows = _xi(conn, match_id, team_id)
        if sum(r["is_starter"] for r in rows) == 11:
            return _pack("Resmi 11", rows, "Maç öncesi açıklanan resmi kadro.")
    last = conn.execute(
        "SELECT l.match_id, m.kickoff_utc FROM lineups l JOIN matches m ON m.id = l.match_id"
        " WHERE l.team_id = ? AND m.kickoff_utc < ? AND l.is_starter = 1"
        " GROUP BY l.match_id HAVING count(*) = 11 ORDER BY m.kickoff_utc DESC LIMIT 1",
        (team_id, before_utc),
    ).fetchone()
    if last:
        rows = _xi(conn, last["match_id"], team_id)
        return _pack(
            "Tahmini 11",
            rows,
            f"Resmi 11 henüz yok; takımın son maçındaki ({last['kickoff_utc'][:10]}) ilk 11.",
        )
    return {
        "source": None,
        "formation": None,
        "starters": [],
        "subs": [],
        "note": "Bu takım için kadro verisi yok (son maçlarının kadrosu henüz çekilmedi).",
    }


def _pack(source, rows, note):
    starters = [r for r in rows if r["is_starter"]]
    return {
        "source": source,
        "formation": starters[0]["formation"] if starters else None,
        "starters": starters,
        "subs": [r for r in rows if not r["is_starter"]],
        "note": note,
    }


def fetch_recent_lineup(conn: sqlite3.Connection, api, team_id: int, before_utc: str) -> bool:
    """Takimin son bitmis macinin kadrosunu ceker (1 istek, onbellekli). Basarili mi?"""
    m = conn.execute(
        "SELECT id, api_id FROM matches WHERE ? IN (home_team_id, away_team_id) AND home_goals IS NOT NULL"
        " AND kickoff_utc < ? AND api_id IS NOT NULL ORDER BY kickoff_utc DESC LIMIT 1",
        (team_id, before_utc),
    ).fetchone()
    if not m:
        return False
    try:
        return store.store_lineups(conn, m["id"], api.lineups(m["api_id"])) > 0
    except (ProviderError, QuotaExceededError, MissingKeyError):
        return False
