"""Sezon doldurma. Ucretli planda lig+sezon tek istek; ucretsiz planda mac kimligi taramasi.

Ucretsiz plan guncel sezonu lig+sezon sorgusuyla vermiyor (Faz 0 olcumu). Ayni lig-sezonun mac
kimlikleri tur sirasiyla ardisik bir blokta duruyor; bilinen bir kimlikten iki yone taranir,
ard arda MAX_GAP yabanci kimlik gorulunce o yon biter. Istekler 'toplu' sayilir (80'de durur)
ve yanitlar onbellege alinir, yani kesilen tarama ertesi gun kaldigi yerden devam eder.
"""

import logging
import sqlite3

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
                store.upsert_fixture(conn, fx)
                found, gap = found + 1, 0
            else:
                gap += 1
            fid += step
    return {"method": "scan", "matches": found, "complete": True}
