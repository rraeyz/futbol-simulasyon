"""SQLite baglantisi, sema kurulumu ve kota sayaci."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from matchsim import config

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)  # zamanlayici tek iscide kullanir
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    migrate(conn)
    return conn


# Eski veritabanlarina sonradan eklenen sutunlar (tablo cikarilmaz, sutun eklenir).
COLUMNS = {"lineups": {"grid": "TEXT", "number": "INTEGER", "formation": "TEXT"}}


def migrate(conn: sqlite3.Connection) -> None:
    for table, cols in COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in cols.items():
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    conn.commit()


def today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


def usage_today(conn: sqlite3.Connection, source: str) -> int:
    row = conn.execute(
        "SELECT requests FROM api_usage WHERE date_utc = ? AND source = ?", (today_utc(), source)
    ).fetchone()
    return row["requests"] if row else 0


def add_usage(conn: sqlite3.Connection, source: str, n: int = 1) -> None:
    conn.execute(
        "INSERT INTO api_usage (date_utc, source, requests) VALUES (?, ?, ?) "
        "ON CONFLICT (date_utc, source) DO UPDATE SET requests = requests + excluded.requests",
        (today_utc(), source, n),
    )
    conn.commit()
