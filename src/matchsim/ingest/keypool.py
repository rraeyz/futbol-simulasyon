"""Saglayici basina birden fazla anahtar: sirayla denenir, hata veren anahtar atlanir.

Anahtar 401/403/429 ya da kaynak govdesinde gecersiz/askida/kota hatasi donerse o gun icin kapali
isaretlenir ve istek siradaki anahtarla tekrarlanir. Baglanti hatasinda anahtar isaretlenmez, yalnizca
siradakine gecilir. Her anahtarin kendi gunluk sayaci vardir (api_usage: '<kaynak>#<anahtar kimligi>').
"""

import logging
import sqlite3

from matchsim import keystore
from matchsim.db import repo

log = logging.getLogger("matchsim.keypool")

HTTP_FAIL = {
    401: "geçersiz anahtar (HTTP 401)",
    403: "erişim reddedildi (HTTP 403)",
    429: "kota doldu (HTTP 429)",
}


def counter(source: str, key: str) -> str:
    return f"{source}#{keystore.key_id(key)}"


def _status(conn: sqlite3.Connection, source: str, key: str):
    return conn.execute(
        "SELECT date_utc, status, blocked FROM api_key_status WHERE source = ? AND key_id = ?",
        (source, keystore.key_id(key)),
    ).fetchone()


def blocked(conn: sqlite3.Connection, source: str, key: str) -> bool:
    row = _status(conn, source, key)
    return bool(row and row["blocked"] and row["date_utc"] == repo.today_utc())


def mark(conn: sqlite3.Connection, source: str, key: str, status: str, block: bool = True) -> None:
    conn.execute(
        "INSERT INTO api_key_status (source, key_id, date_utc, status, blocked) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (source, key_id) DO UPDATE SET date_utc = excluded.date_utc,"
        " status = excluded.status, blocked = excluded.blocked",
        (source, keystore.key_id(key), repo.today_utc(), status, int(block)),
    )
    conn.commit()
    log.warning("%s anahtari %s: %s", source, keystore.mask(key), status)


def usable(
    conn: sqlite3.Connection, source: str, key_env: str, limit: int | None = None, stop: int | None = None
) -> list[str]:
    """Bugun kullanilabilir anahtarlar, havuz sirasiyla (kapali ya da siniri dolmus olanlar haric)."""
    out = []
    for key in keystore.pool(key_env):
        used = repo.usage_today(conn, counter(source, key))
        if blocked(conn, source, key) or any(x is not None and used >= x for x in (limit, stop)):
            continue
        out.append(key)
    return out


def rows(conn: sqlite3.Connection, source: str, key_env: str, limit: int | None = None) -> list[dict]:
    """Ayarlar tablosu: anahtar basina sira, maskeli anahtar, bugunku kullanim ve durum."""
    out = []
    for i, key in enumerate(keystore.pool(key_env), 1):
        used = repo.usage_today(conn, counter(source, key))
        row = _status(conn, source, key)
        if blocked(conn, source, key):
            state = "⛔ " + row["status"]
        elif limit is not None and used >= limit:
            state = "⛔ bugünkü sınır doldu"
        else:
            state = "✅ kullanılabilir" + (f" · son hata: {row['status']}" if row and row["status"] else "")
        out.append(
            {
                "Sıra": i,
                "Anahtar": keystore.mask(key),
                "Bugün": f"{used}/{limit}" if limit is not None else str(used),
                "Durum": state,
            }
        )
    return out
