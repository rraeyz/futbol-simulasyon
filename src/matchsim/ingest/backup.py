"""Yedek kadro kaynaklari (ESPN, FBref, WhoScored): ortak yazma, oncelik ve bosluk doldurma kurali.

Oncelik: API-Football (ve diger ana kaynaklar) > WhoScored > FBref > ESPN. Bir takimin o mactaki kadrosu
daha oncelikli bir kaynaktan varsa dokunulmaz; daha az oncelikli bir yedekten varsa o satirlar silinip
yenisi yazilir. Ana kaynagin bos biraktigi alanlar (oyuncu xG'si, puan) doldurulur, dolu alan ezilmez.
Satirlar kaynak adiyla yazilir (source).
"""

import sqlite3
from datetime import UTC, datetime

from matchsim.db import rosters
from matchsim.features import lineup_editor

PRIORITY = {"sportmonks_pre": 0, "espn": 1, "fbref": 2, "whoscored": 3, "sportmonks": 4}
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
    "rating_ws",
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


# kaynagin baska kaynaklarda bos kalinca doldurabildigi alanlar (ornegin API-Football'da oyuncu xG'si yok)
FILLS = {
    "whoscored": ("rating_ws", "shots", "shots_on_target"),
    "fbref": ("xg", "assists", "shots", "shots_on_target"),
    "sportmonks": ("xg", "rating", "assists", "shots", "shots_on_target", "saves", "goals_conceded"),
}


def _gaps(conn: sqlite3.Connection, match_id: int, team_id: int, source: str) -> bool:
    cols = FILLS.get(source, ())
    if not cols:
        return False
    return (
        conn.execute(
            "SELECT 1 FROM player_match_stats WHERE match_id = ? AND team_id = ? AND minutes > 0 AND ("
            + " OR ".join(f"{c} IS NULL" for c in cols)
            + ") LIMIT 1",
            (match_id, team_id),
        ).fetchone()
        is not None
    )


def wanted(conn: sqlite3.Connection, match_id: int, team_ids, source: str) -> bool:
    """Mac sayfasi gerekli mi: bir takimin kadrosu yazilabilir ya da doldurulacak bos alan var."""
    return any(needed(conn, match_id, t, source) or _gaps(conn, match_id, t, source) for t in team_ids)


def _match(conn: sqlite3.Connection, team_id: int, players: list[dict]) -> dict[str, tuple[str, dict | None]]:
    """ad -> (durum, oyuncu): 'ok' eslesti, 'yok' kadroda yok, 'belirsiz' birden fazla aday."""
    squad = lineup_editor.squad(conn, team_id, include_former=True)
    names = [p["name"] for p in players if p.get("name")]
    if not squad:
        return {n.strip(" .-\t"): ("yok", None) for n in names}
    return {r["input"]: (r["status"], r["player"]) for r in lineup_editor.match_text("\n".join(names), squad)}


def _sync_player_meta(conn: sqlite3.Connection, player_id: int, p: dict) -> None:
    sm_id = p.get("sportmonks_id")
    photo = p.get("photo_url")
    pos = p.get("position")
    if sm_id is not None or photo or pos:
        conn.execute(
            "UPDATE players SET sportmonks_id = coalesce(sportmonks_id, ?),"
            " photo_url = coalesce(photo_url, ?),"
            " position = coalesce(position, ?) WHERE id = ?",
            (sm_id, photo, pos, player_id),
        )


def fill_gaps(
    conn: sqlite3.Connection, match_id: int, team_id: int, source: str, players: list[dict], found=None
) -> int:
    """Baska kaynagin yazdigi oyuncu satirlarinda yalnizca bos (NULL) alanlari doldurur."""
    cols = FILLS.get(source, ())
    if not cols:
        return 0
    found, n = found or _match(conn, team_id, players), 0
    for p in players:
        status, hit = found.get(p["name"].strip(" .-\t"), ("yok", None))
        vals = {c: p.get(c) for c in cols if p.get(c) is not None}
        if status != "ok" or not vals:
            continue
        cur = conn.execute(
            "UPDATE player_match_stats SET "
            + ", ".join(f"{c} = coalesce({c}, ?)" for c in vals)
            + " WHERE match_id = ? AND player_id = ? AND ("
            + " OR ".join(f"{c} IS NULL" for c in vals)
            + ")",
            (*vals.values(), match_id, hit["player_id"]),
        )
        n += cur.rowcount
    return n


def store_team(
    conn: sqlite3.Connection,
    match_id: int,
    team_id: int,
    source: str,
    players: list[dict],
    formation: str | None,
    out: dict,
) -> bool:
    """players: {'name', 'starter', 'position' (GK/DF/MF/FW/None), 'number', STAT_COLS...}. Yazildi mi?

    Kadro daha oncelikli kaynaktan varsa yalnizca bos alanlar doldurulur. Kadroda olmayan oyuncu acilir
    (api_id bos; API-Football ayni oyuncuyu getirince bu kayda baglanir). Benzer adli birden fazla aday
    varsa ('belirsiz') oyuncu yazilmaz; 11'den biri boyleyse takimin kadrosu hic yazilmaz.
    """
    found = _match(conn, team_id, players)
    key = lambda p: p["name"].strip(" .-\t")  # noqa: E731
    starters = [p for p in players if p.get("starter")]
    keys = [key(p) for p in players]
    external = [v for p in players if (v := rosters.external_key(source, p)[1]) is not None]
    if len(set(keys)) != len(keys) or len(set(map(str, external))) != len(external):
        out["atlanan_kadro"] += 1
        return False
    if source == "sportmonks":
        # Aynı maçın doğrulanmış kadrosunda birebir ve tekil isim, benzer isimlerden önce gelir.
        known = conn.execute(
            "SELECT p.name,min(p.id) FROM lineups l JOIN players p ON p.id=l.player_id"
            " WHERE l.match_id=? AND l.team_id=? AND l.source='sportmonks_pre'"
            " GROUP BY p.name HAVING count(*)=1",
            (match_id, team_id),
        )
        for name, pid in known:
            found[name.strip(" .-\t")] = ("ok", {"player_id": pid})
    for player in players:
        pid = rosters.resolve(conn, source, player)
        state, hit = found.get(key(player), ("yok", None))
        if pid == -1:
            found[key(player)] = ("belirsiz", None)
        elif pid is not None:
            found[key(player)] = ("ok", {"player_id": pid})
        elif state == "ok" and not rosters.compatible(conn, source, player, hit["player_id"]):
            found[key(player)] = ("yok", None)
    if not needed(conn, match_id, team_id, source):
        known = [found.get(key(p), ("yok", None)) for p in starters]
        if len(known) == 11 and all(state == "ok" for state, _ in known):
            rosters.observe(conn, match_id, team_id, source, [x["player_id"] for _, x in known])
        n = fill_gaps(conn, match_id, team_id, source, players, found)
        out["bosluk"] = out.get("bosluk", 0) + n
        return False
    unsure = [p["name"] for p in starters if found.get(key(p), ("yok", None))[0] == "belirsiz"]
    if len(starters) != 11 or unsure:
        out["eslesmeyen_oyuncu"] += unsure
        out["atlanan_kadro"] += 1
        return False
    ids: dict[str, int] = {}
    for p in players:
        sm_id = p.get("sportmonks_id")
        status, hit = found.get(key(p), ("yok", None))
        if status == "ok":
            ids[key(p)] = hit["player_id"]
            _sync_player_meta(conn, hit["player_id"], p)
        elif status == "yok" and p.get("name"):
            ids[key(p)] = conn.execute(
                "INSERT INTO players (team_id, name, position, photo_url, sportmonks_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (team_id, p["name"], p.get("position"), p.get("photo_url"), sm_id),
            ).lastrowid
            out["yeni_oyuncu"] = out.get("yeni_oyuncu", 0) + 1
    if len({ids.get(key(p)) for p in starters} - {None}) != 11:  # iki ad ayni oyuncuya baglandi
        out["atlanan_kadro"] += 1
        return False
    starter_ids = [ids[key(p)] for p in starters]
    if conn.execute(
        "SELECT 1 FROM lineups WHERE match_id=? AND team_id<>? AND player_id IN (" + ",".join("?" * 11) + ")",
        (match_id, team_id, *starter_ids),
    ).fetchone():
        out["atlanan_kadro"] += 1
        return False
    for p in players:
        if key(p) in ids:
            rosters.bind(conn, source, p, ids[key(p)])
    rosters.observe(conn, match_id, team_id, source, starter_ids)
    for table in ("lineups", "player_match_stats"):  # daha az oncelikli yedegin satirlari
        conn.execute(
            f"DELETE FROM {table} WHERE match_id = ? AND team_id = ? AND source IN {SQL}", (match_id, team_id)
        )
    write_stats = not _sources(conn, "player_match_stats", match_id, team_id)
    fetched = datetime.now(UTC).isoformat(timespec="seconds")
    used = set()
    for p in players:
        pid = ids.get(key(p))
        if pid is None or pid in used:
            continue
        used.add(pid)
        conn.execute(
            "INSERT OR IGNORE INTO lineups (match_id, team_id, player_id, is_starter, position, source,"
            " fetched_at_utc, number, formation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                match_id,
                team_id,
                pid,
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
                    pid,
                    *(p.get(c) for c in STAT_COLS),
                    p.get("position"),
                    int(not p.get("starter")),
                    team_id,
                    source,
                ),
            )
            out["istatistik"] += 1
    out["kadro"] += 1
    return True
