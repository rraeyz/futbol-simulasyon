"""Veri kademesi (CLAUDE.md 1).

A = kadro+oyuncu ist.+xG, B = kadro+temel ist., C = sonuclar/Elo, M = kullanici girisi.

Dusus sirasi: oyuncu istatistigi -> ClubElo -> kendi liginin sonuclari (Dixon-Coles, Faz 1) -> kullanici.
"""

import sqlite3

MIN_LEAGUE_MATCHES = 10  # Dixon-Coles icin asgari bitmis mac (Faz 1'de backtest ile gozden gecirilir)
MIN_STAT_MATCHES = 5


def team_tier(conn: sqlite3.Connection, team_id: int, before_utc: str) -> tuple[str, str]:
    """(kademe, gerekce). Sadece before_utc'den onceki veri kullanilir (sizinti yok)."""
    stats = conn.execute(
        "SELECT count(DISTINCT s.match_id) n, count(s.xg) nxg FROM player_match_stats s"
        " JOIN players p ON p.id = s.player_id JOIN matches m ON m.id = s.match_id"
        " WHERE (s.team_id=? OR (s.team_id IS NULL AND p.team_id=?)) AND m.kickoff_utc < ?",
        (team_id, team_id, before_utc),
    ).fetchone()
    if stats["n"] >= MIN_STAT_MATCHES:
        return ("A" if stats["nxg"] else "B"), f"{stats['n']} maçta oyuncu istatistiği"
    if conn.execute("SELECT 1 FROM elo WHERE team_id = ? AND date < ?", (team_id, before_utc)).fetchone():
        return "C", "Elo modu (kulüp puanı)"
    n = conn.execute(
        "SELECT count(*) FROM matches WHERE (home_team_id = ? OR away_team_id = ?)"
        " AND home_goals IS NOT NULL AND kickoff_utc < ?",
        (team_id, team_id, before_utc),
    ).fetchone()[0]
    if n >= MIN_LEAGUE_MATCHES:
        return "C", f"{n} maç sonucu (Elo + gol modeli)"
    return "M", "yeterli veri yok; kullanıcı girişi önerilir"
