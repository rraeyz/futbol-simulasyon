"""SQLite baglantisi, sema kurulumu ve kota sayaci."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from matchsim import config

SCHEMA = Path(__file__).with_name("schema.sql")


_READY: set[str] = set()  # bu surecte semasi kurulmus veritabanlari


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # arka plandaki toplayici yazarken sayfa acilisi kilide takilmasin: bekleme 30 sn, okuma WAL ile
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)  # zamanlayici tek iscide kullanir
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) not in _READY:  # sema ve gocler yazma ister: surec basina bir kez
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:  # baska baglanti mesgulse sonraki acilista
            pass
        conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        migrate(conn)
        _READY.add(str(path))
    return conn


# Eski veritabanlarina sonradan eklenen sutunlar (tablo cikarilmaz, sutun eklenir).
COLUMNS = {
    "lineups": {"grid": "TEXT", "number": "INTEGER", "formation": "TEXT"},
    "teams": {"national": "INTEGER NOT NULL DEFAULT 0"},
    "player_match_stats": {"rating": "REAL", "position": "TEXT", "team_id": "INTEGER", "source": "TEXT"}
    | {
        c: "INTEGER"
        for c in (
            "key_passes",
            "tackles",
            "interceptions",
            "blocks",
            "duels_won",
            "dribbles_success",
            "goals_conceded",
            "substitute",
        )
    },
    "predictions": {"rho": "REAL"},
    "odds": {"source": "TEXT"},
    "matches": {"home_xg": "REAL", "away_xg": "REAL", "source": "TEXT"}
    | {f"{side}_{k}": "INTEGER" for side in ("home", "away") for k in ("ht", "sot", "red")},
}


def migrate(conn: sqlite3.Connection) -> None:
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'team_aliases'").fetchone()[0]
    if "CHECK" in sql:  # eski sema kaynak listesini sabitliyordu; yeni kaynaklar icin kisit kaldirilir
        conn.executescript(
            "ALTER TABLE team_aliases RENAME TO team_aliases_old;"
            "CREATE TABLE team_aliases (team_id INTEGER NOT NULL REFERENCES teams(id),"
            " source TEXT NOT NULL, source_key TEXT NOT NULL, UNIQUE (source, source_key));"
            "INSERT INTO team_aliases SELECT * FROM team_aliases_old; DROP TABLE team_aliases_old;"
        )
    for table, cols in COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in cols.items():
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    from matchsim.db import aliases

    aliases.drop_loose_aliases(conn)
    # eski surum canli maclarin anlik skorunu sonuc gibi kaydediyordu (API-Football 'goals' alani)
    conn.execute(
        "UPDATE matches SET home_goals = NULL, away_goals = NULL WHERE source = 'api_football'"
        " AND status NOT IN ('FT', 'AET', 'PEN') AND home_goals IS NOT NULL"
    )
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
