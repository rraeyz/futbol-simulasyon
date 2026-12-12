"""Yedek kadro kaynaklari (ESPN, FBref, WhoScored): ortak yazma ve oncelik kurali.

Oncelik: API-Football (ve diger ana kaynaklar) > WhoScored > FBref > ESPN. Bir takimin o mactaki kadrosu
daha oncelikli bir kaynaktan varsa dokunulmaz; daha az oncelikli bir yedekten varsa o satirlar silinip
yenisi yazilir. Oyuncu yalnizca takimin bilinen kadrosuyla eslenir (yeni oyuncu acilmaz); 11'in tamami
eslenmezse o takim yazilmaz (yarim 11 yok). Satirlar kaynak adiyla yazilir (source).
"""

import sqlite3
from datetime import UTC, datetime

from matchsim.features import lineup_editor

PRIORITY = {"espn": 1, "fbref": 2, "whoscored": 3}
SQL = "(" + ", ".join(f"'{s}'" for s in PRIORITY) + ")"  # SQL'de: source IN / NOT IN

STAT_COLS = (
    "minutes",
    "goals",
    "assists",
    "shots",
    "shots_on_target",
    "xg",
    "saves",
    "cards",
    "goals_conceded",
    "rating",
)


def new_report() -> dict:
    return {"kadro": 0, "istatistik": 0, "atlanan_kadro": 0, "eslesmeyen_takim": [], "eslesmeyen_oyuncu": []}


def finish(out: dict) -> dict:
    out["eslesmeyen_takim"] = sorted(set(out["eslesmeyen_takim"]))
    out["eslesmeyen_oyuncu"] = sorted(set(out["eslesmeyen_oyuncu"]))
    return out


def _sources(conn: sqlite3.Connection, table: str, match_id: int, team_id: int) -> set[str]:
    return {
        r[0] or ""
        for r in conn.execute(
            f"SELECT DISTINCT source FROM {table} WHERE match_id = ? AND team_id = ?", (match_id, team_id)
        )
    }


def needed(conn: sqlite3.Connection, match_id: int, team_id: int, source: str) -> bool:
    """Bu kaynak bu takimin kadrosunu yazabilir mi (yok ya da daha az oncelikli yedekten)?"""
    return all(PRIORITY.get(s, 99) < PRIORITY[source] for s in _sources(conn, "lineups", match_id, team_id))


def store_team(
    conn: sqlite3.Connection,
    match_id: int,
    team_id: int,
    source: str,
    players: list[dict],
    formation: str | None,
    out: dict,
) -> bool:
    """players: {'name', 'starter', 'position' (GK/DF/MF/FW/None), 'number', STAT_COLS...}. Yazildi mi?"""
    if not needed(conn, match_id, team_id, source):
        return False
    squad = lineup_editor.squad(conn, team_id)
    names = [p["name"] for p in players]
    found = lineup_editor.match_text("\n".join(names), squad) if squad and names else []
    by_name = {r["input"]: r["player"] for r in found if r["status"] == "ok"}
    hit = lambda p: by_name.get(p["name"].strip(" .-\t"))  # noqa: E731
    starters = [p for p in players if p.get("starter")]
    pids = [(hit(p) or {}).get("player_id") for p in starters]
    if len(starters) != 11 or None in pids or len(set(pids)) != 11:
        out["eslesmeyen_oyuncu"] += [p["name"] for p, i in zip(starters, pids, strict=True) if i is None]
        out["atlanan_kadro"] += 1
        return False
    for table in ("lineups", "player_match_stats"):  # daha az oncelikli yedegin satirlari
        conn.execute(
            f"DELETE FROM {table} WHERE match_id = ? AND team_id = ? AND source IN {SQL}", (match_id, team_id)
        )
    write_stats = not _sources(conn, "player_match_stats", match_id, team_id)
    fetched = datetime.now(UTC).isoformat(timespec="seconds")
    used = set()
    for p in players:
        h = hit(p)
        if not h or h["player_id"] in used:
            continue
        used.add(h["player_id"])
        conn.execute(
            "INSERT OR IGNORE INTO lineups (match_id, team_id, player_id, is_starter, position, source,"
            " fetched_at_utc, number, formation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                match_id,
                team_id,
                h["player_id"],
                int(bool(p.get("starter"))),
                p.get("position"),
                source,
                fetched,
                p.get("number"),
                formation,
            ),
        )
        if write_stats and (p.get("minutes") or 0) > 0:
            conn.execute(
                f"INSERT OR IGNORE INTO player_match_stats (match_id, player_id, {', '.join(STAT_COLS)},"
                " position, substitute, team_id, source) VALUES (?, ?, "
                + ", ".join("?" * len(STAT_COLS))
                + ", ?, ?, ?, ?)",
                (
                    match_id,
                    h["player_id"],
                    *(p.get(c) for c in STAT_COLS),
                    p.get("position") or h.get("position"),
                    int(not p.get("starter")),
                    team_id,
                    source,
                ),
            )
            out["istatistik"] += 1
    out["kadro"] += 1
    return True
