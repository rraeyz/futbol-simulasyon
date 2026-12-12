"""Oran tazeligi: kaydedilen oran kaynakta ne kadar once guncellenmisti, ne siklikla degisiyor?

Faz 0 sorusu: API-Football oranlari seyrek guncelleniyorsa kaydedilen deger "son mevcut oran" sayilir,
gercek kapanis degil. Olcum toplayicinin zaten sakladigi source_updated_utc alanindan yapilir (istek yok).
"""

import sqlite3
from datetime import datetime

import numpy as np


def _minutes(a: str, b: str) -> float:
    return (datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds() / 60


def measure(conn: sqlite3.Connection, source: str = "api_football") -> dict:
    """{'n', 'age_median', 'age_p90', 'interval_median', 'n_interval'} (dakika).

    age: kayit aninda oranin yasi. interval: ayni mac + bahisci icin art arda kayitlarda kaynak
    zamaninin degistigi araliklar (tek kayitli maclarda yok).
    """
    rows = conn.execute(
        "SELECT DISTINCT match_id, bookmaker, captured_at_utc, source_updated_utc FROM odds"
        " WHERE source = ? AND missing = 0 AND source_updated_utc IS NOT NULL"
        " ORDER BY match_id, bookmaker, captured_at_utc",
        (source,),
    ).fetchall()
    ages = [_minutes(r[2], r[3]) for r in rows]
    intervals, prev = [], None
    for r in rows:
        if prev and prev[:2] == tuple(r[:2]) and r[3] != prev[2]:
            intervals.append(_minutes(r[3], prev[2]))
        prev = (r[0], r[1], r[3])
    out = {"n": len(ages), "n_interval": len(intervals)}
    if ages:
        out |= {"age_median": float(np.median(ages)), "age_p90": float(np.percentile(ages, 90))}
    if intervals:
        out["interval_median"] = float(np.median(intervals))
    return out
