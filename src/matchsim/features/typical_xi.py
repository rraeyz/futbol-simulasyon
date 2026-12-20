"""Mac icin kullanilacak 11: resmi 11 -> tahmini 11 -> yok (nedeniyle).

Tahmini 11: takimin son macinin ilk 11'i; maca ozel eksik listesindeki (sakat/cezali) oyuncular
cikarilir, yerine ayni mevkide son bir yilda en cok ilk 11'de baslayan musait oyuncu gelir.
"""

import sqlite3

from matchsim.db import prematch
from matchsim.features import lineup_editor
from matchsim.ingest import fixtures as store
from matchsim.ingest.providers.base import MissingKeyError, ProviderError, QuotaExceededError


def _xi(conn, match_id: int, team_id: int) -> list[dict]:
    p_cols = {c[1] for c in conn.execute("PRAGMA table_info(players)")}
    photo_sel = ", p.photo_url" if "photo_url" in p_cols else ""
    rows = conn.execute(
        f"SELECT p.id AS player_id, p.api_id, p.name{photo_sel}, l.number, l.position, l.grid,"
        " l.is_starter, l.formation, l.fetched_at_utc,l.source"
        " FROM lineups l JOIN players p ON p.id = l.player_id"
        " WHERE l.match_id = ? AND l.team_id = ? ORDER BY l.is_starter DESC, l.grid",
        (match_id, team_id),
    ).fetchall()
    groups = {}
    for r in rows:
        groups.setdefault(r["source"], []).append(dict(r))
    for provider in sorted(groups, key=lambda name: {"api_football": 0, "sportmonks": 1}.get(name, 2)):
        side = groups[provider]
        if sum(r["is_starter"] for r in side) == 11:
            return side
    return []


def lineup_for(
    conn: sqlite3.Connection,
    team_id: int,
    before_utc: str,
    match_id: int | None = None,
    *,
    as_of: bool = False,
) -> dict:
    """{'source', 'formation', 'starters', 'subs', 'note'}"""
    if match_id is not None:
        rows = _xi(conn, match_id, team_id)
        if as_of:
            rows = prematch.squad(conn, match_id, team_id, before_utc) or [
                r for r in rows if r["fetched_at_utc"] < before_utc
            ]
        if sum(r["is_starter"] for r in rows) == 11:
            return _pack("Resmi 11", rows, "Maç öncesi açıklanan resmi kadro.")
    last = conn.execute(
        "SELECT l.match_id, m.kickoff_utc FROM lineups l JOIN matches m ON m.id = l.match_id"
        " WHERE l.team_id = ? AND m.kickoff_utc < ? AND l.is_starter = 1"
        " AND m.home_team_id<>m.away_team_id AND m.kickoff_utc>=date(?, '-120 days')"
        " GROUP BY l.match_id,l.source HAVING count(*) = 11 ORDER BY m.kickoff_utc DESC LIMIT 1",
        (team_id, before_utc, before_utc),
    ).fetchone()
    if last:
        rows = _xi(conn, last["match_id"], team_id)
        note = f"Resmi 11 henüz yok; takımın son maçındaki ({last['kickoff_utc'][:10]}) ilk 11"
        out = _unavailable(conn, match_id, team_id, before_utc)
        active = lineup_editor.squad(conn, team_id, before_utc=before_utc)
        allowed = {p["player_id"] for p in active}
        if as_of:
            for player in rows:
                if player["player_id"] not in allowed:
                    out[player["player_id"]] = "güncel kadro dışında"
        swapped = _replace_missing(conn, rows, out, team_id, before_utc, allowed if as_of else None)
        rows = [r for r in rows if r["player_id"] not in out]
        if sum(r["is_starter"] for r in rows) != 11:
            return _pack(None, [], "Güncel ve uygun 11 oyuncu doğrulanamadı.")
        if swapped:
            note += "; eksikler çıkarıldı: " + ", ".join(f"{a} → {b}" for a, b in swapped)
        return _pack("Tahmini 11", rows, note + ".")
    linked = conn.execute(
        "SELECT 1 FROM matches WHERE ? IN (home_team_id, away_team_id) AND api_id IS NOT NULL LIMIT 1",
        (team_id,),
    ).fetchone()
    note = (
        "Bu takım için kadro verisi yok: son maçının kadrosu API-Football'dan çekilemedi"
        " (günlük kota dolmuş ya da anahtar yok) ve yedek kaynaklarda (ESPN, WhoScored, FBref) da bulunmadı."
        if linked
        else "Bu takım için kadro verisi yok: ligi kadro kaynaklarının (API-Football, ESPN, WhoScored, FBref)"
        " kapsamında değil ya da bu kaynaklar Ayarlar'da kapalı."
    )
    return {"source": None, "formation": None, "starters": [], "subs": [], "note": note}


FRESH_DAYS = 10  # serbest eslesmede takimin en son eksik listesi bu kadar gunden eskiyse kullanilmaz


def _unavailable(conn, match_id: int | None, team_id: int, before_utc: str | None = None) -> dict[int, str]:
    """Sakat/cezali oyuncular: macin kendi listesi; yoksa (serbest eslesme ya da liste henuz cekilmedi)
    takimin en son cekilen guncel listesi."""
    sql = "SELECT player_id, reason FROM unavailable WHERE match_id = ? AND team_id = ? AND kind = 'missing'"
    if match_id is not None:
        rows = conn.execute(
            sql + " AND fetched_at_utc <= coalesce(?, '9999')", (match_id, team_id, before_utc)
        ).fetchall()
        if rows:
            return {r[0]: r[1] for r in rows}
    last = conn.execute(
        "SELECT u.match_id FROM unavailable u JOIN matches m ON m.id = u.match_id WHERE u.team_id = ?"
        " AND u.fetched_at_utc >= datetime(coalesce(?, 'now'), ?) AND u.fetched_at_utc <= coalesce(?, '9999')"
        " ORDER BY u.fetched_at_utc DESC LIMIT 1",  # ust sinir: gecmis mac sonradan cekilen listeyi gormez
        (team_id, before_utc, f"-{FRESH_DAYS} days", before_utc),
    ).fetchone()
    if last is None:
        return {}
    return {
        r[0]: r[1]
        for r in conn.execute(
            sql + " AND fetched_at_utc <= coalesce(?, '9999')", (last[0], team_id, before_utc)
        )
    }


def _replace_missing(
    conn, rows: list[dict], out: dict[int, str], team_id: int, before_utc: str, allowed=None
) -> list:
    """Eksik ilk 11 oyuncusunu ayni mevkide en cok baslayan musait oyuncuyla degistirir (yerinde)."""
    swapped = []
    used = {r["player_id"] for r in rows if r["is_starter"]}
    for r in rows:
        if not r["is_starter"] or r["player_id"] not in out:
            continue
        cand = conn.execute(
            "SELECT p.id, p.api_id, p.name, p.photo_url,count(l.match_id) AS n FROM players p"
            " LEFT JOIN lineups l ON l.player_id = p.id AND l.is_starter = 1 AND l.team_id = p.team_id"
            " AND l.match_id IN (SELECT id FROM matches"
            " WHERE kickoff_utc < ? AND kickoff_utc >= date(?, '-365 day'))"
            " WHERE p.team_id = ? AND p.position = ? GROUP BY p.id ORDER BY n DESC, p.id",
            (before_utc, before_utc, team_id, r["position"]),
        ).fetchall()
        for c in cand:
            if c["id"] not in used and c["id"] not in out and (allowed is None or c["id"] in allowed):
                swapped.append((r["name"], c["name"]))
                used.add(c["id"])
                r.update(
                    player_id=c["id"],
                    api_id=c["api_id"],
                    name=c["name"],
                    photo_url=c["photo_url"],
                    number=None,
                )
                break
    return swapped


def _pack(source, rows, note):
    starters = [r for r in rows if r["is_starter"]]
    ids = {r["player_id"] for r in starters}
    return {
        "source": source,
        "formation": starters[0]["formation"] if starters else None,
        "starters": starters,
        "subs": [r for r in rows if not r["is_starter"] and r["player_id"] not in ids],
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
    try:  # tek istek: ilk 11 + oyuncu istatistigi (onbellekli)
        fx = api.match(m["api_id"], patient=False)  # ekran bekliyor: hiz sinirinda 61 sn uyuma
        if not fx:
            return False
        store.store_full(conn, fx)
        return conn.execute("SELECT 1 FROM lineups WHERE match_id = ?", (m["id"],)).fetchone() is not None
    except (ProviderError, QuotaExceededError, MissingKeyError):
        return False
