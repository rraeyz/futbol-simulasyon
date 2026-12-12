"""Sezon doldurma. Ucretli planda lig+sezon tek istek; ucretsiz planda mac kimligi taramasi.

Ucretsiz plan guncel sezonu lig+sezon sorgusuyla vermiyor (Faz 0 olcumu). Ayni lig-sezonun mac
kimlikleri tur sirasiyla ardisik bir blokta duruyor; bilinen bir kimlikten iki yone taranir,
ard arda MAX_GAP yabanci kimlik gorulunce o yon biter. Istekler 'toplu' sayilir (80'de durur)
ve yanitlar onbellege alinir, yani kesilen tarama ertesi gun kaldigi yerden devam eder.
"""

import json
import logging
import sqlite3

from matchsim.ingest import backup
from matchsim.ingest import fixtures as store
from matchsim.ingest.providers.api_football import ApiFootball
from matchsim.ingest.providers.base import ProviderError, QuotaExceededError

log = logging.getLogger("matchsim.backfill")
MAX_GAP = 6


def load_season(conn: sqlite3.Connection, api: ApiFootball, league: int, season: int) -> dict:
    """Once tek istek denenir; plan izin vermezse taramaya gecilir."""
    try:
        n = sum(1 for fx in api.fixtures(league, season) if store.upsert_fixture(conn, fx))
        return {"method": "league", "matches": n, "complete": True}
    except ProviderError as e:
        if "plan" not in str(e).lower():
            raise
    seed = conn.execute(
        "SELECT min(api_id), max(api_id) FROM matches WHERE competition = ? AND season = ?", (league, season)
    ).fetchone()
    if seed[0] is None:
        return {"method": "scan", "matches": 0, "complete": False, "reason": "tohum mac yok"}
    found = 0
    # en buyuk kimlikten asagi (aradaki bosluklar dahil), sonra yukari; taranan kimlikler onbellekte
    for start, step in ((seed[1], -1), (seed[1] + 1, 1)):
        fid, gap = start, 0
        while gap < MAX_GAP:
            try:
                res = api.call("fixtures", {"id": fid}, cache=True, bulk=True)
            except QuotaExceededError as e:
                log.info("tarama kotada durdu: %s", e)
                return {"method": "scan", "matches": found, "complete": False, "reason": str(e)}
            fx = res[0] if res else None
            if fx and fx["league"]["id"] == league and fx["league"]["season"] == season:
                store.store_full(conn, fx)  # yanitta ilk 11 ve oyuncu istatistigi de var
                found, gap = found + 1, 0
            else:
                gap += 1
            fid += step
    return {"method": "scan", "matches": found, "complete": True}


def load_player_stats(conn: sqlite3.Connection, api: ApiFootball, league: int, season: int) -> dict:
    """Bitmis maclarin oyuncu istatistigi (mac basi 1 toplu istek, onbellekli); kota dolunca durur,
    ertesi gun kaldigi yerden devam eder. Kadro katmaninin kalibrasyonu bu veriyle yapilir."""
    has_ids = conn.execute(
        "SELECT 1 FROM matches WHERE competition = ? AND season = ? AND api_id IS NOT NULL", (league, season)
    ).fetchone()
    if not has_ids:
        load_season(conn, api, league, season)
    todo = conn.execute(
        "SELECT id, api_id FROM matches WHERE competition = ? AND season = ? AND api_id IS NOT NULL"
        # ESPN yedegi API-Football verisine yer acar
        " AND home_goals IS NOT NULL AND id NOT IN"
        f" (SELECT match_id FROM player_match_stats WHERE coalesce(source, '') NOT IN {backup.SQL})"
        " ORDER BY kickoff_utc",
        (league, season),
    ).fetchall()
    done = 0
    for m in todo:
        try:  # taramanin onbellegindeki ayni yanit: tekrar istek yok
            fx = api.match(m["api_id"], bulk=True)
            if fx:
                store.store_full(conn, fx)
        except QuotaExceededError as e:
            log.info("oyuncu istatistigi kotada durdu: %s", e)
            return {"matches": done, "left": len(todo) - done, "complete": False}
        done += 1
    return {"matches": done, "left": 0, "complete": True}


def from_cache(conn: sqlite3.Connection, api: ApiFootball, leagues: set[int]) -> int:
    """Onbellekteki fixtures?id yanitlarindan eksik ilk 11 ve oyuncu istatistigini kaydeder (istek yok).

    Eski surumler taramada bu yanitlari alip yalnizca maci kaydediyordu.
    """
    have = {
        r[0]
        for r in conn.execute(
            "SELECT m.api_id FROM matches m WHERE m.api_id IS NOT NULL AND EXISTS"
            " (SELECT 1 FROM lineups l WHERE l.match_id = m.id"
            f" AND coalesce(l.source, '') NOT IN {backup.SQL})"
        )
    }
    n = 0
    for path in sorted(api.raw_dir.glob("*.json")) if api.raw_dir.exists() else []:
        try:
            data = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("get") != "fixtures":
            continue
        if "id" not in (data.get("parameters") or {}):
            continue
        for fx in data.get("response") or []:
            if fx["league"]["id"] in leagues and fx["fixture"]["id"] not in have and fx.get("lineups"):
                store.store_full(conn, fx)
                n += 1
    if n:
        log.info("onbellekten %s macin kadrosu/oyuncu verisi kaydedildi", n)
    return n
