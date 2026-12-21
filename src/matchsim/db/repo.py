"""SQLite baglantisi, sema kurulumu ve kota sayaci."""

import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

from matchsim import config

SCHEMA = Path(__file__).with_name("schema.sql")


_READY: set[str] = set()  # bu surecte semasi kurulmus veritabanlari


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # arka plandaki toplayici yazarken sayfa acilisi kilide takilmasin: bekleme 60 sn, okuma WAL ile
    conn = sqlite3.connect(path, timeout=60, check_same_thread=False)  # zamanlayici tek iscide kullanir
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 60000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -64000")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA mmap_size = 268435456")
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) not in _READY:  # sema ve gocler yazma ister: surec basina bir kez
        wal_ok = False
        for attempt in range(3):
            try:
                mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()
                wal_ok = bool(mode and str(mode[0]).lower() == "wal")
                break
            except sqlite3.OperationalError:  # baska baglanti mesgulse kisa bekleyip tekrar dene
                time.sleep(0.2 * (attempt + 1))
        cur_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if cur_ver < SCHEMA_VERSION:
            try:
                conn.executescript(SCHEMA.read_text(encoding="utf-8"))
                if cur_ver in (3, 4, 5):
                    # Ek tablolar ve önbellek sayacı. Eski onarımları tekrarlama.
                    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                else:
                    migrate(conn)
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_pms_ws ON player_match_stats(rating_ws)"
                    " WHERE rating_ws IS NOT NULL"
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_players_sm ON players(sportmonks_id)")
                conn.commit()
            except sqlite3.OperationalError as exc:
                msg = str(exc).lower()
                if "locked" not in msg and "busy" not in msg:
                    raise
                # Arka plan toplayicisi yazarken acilis cokmesin; sonraki acilista tamamlanir
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                return conn
        if wal_ok:
            _READY.add(str(path))
    return conn


def write_retry(conn: sqlite3.Connection, fn, retries: int = 6):
    """Kisa SQLite yazma kilitlerinde (WAL snapshot / mesgul) rollback + artan beklemeyle yeniden dener."""
    delays = (0.15, 0.3, 0.6, 1.0, 1.5, 2.5)
    for i in range(max(1, retries)):
        try:
            out = fn()
            conn.commit()
            return out
        except sqlite3.OperationalError as e:
            msg = str(e).lower()
            if ("locked" not in msg and "busy" not in msg) or i >= retries - 1:
                raise
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            time.sleep(delays[min(i, len(delays) - 1)])


# Eski veritabanlarina sonradan eklenen sutunlar (tablo cikarilmaz, sutun eklenir).
COLUMNS = {
    "lineups": {"grid": "TEXT", "number": "INTEGER", "formation": "TEXT"},
    "teams": {"national": "INTEGER NOT NULL DEFAULT 0", "logo_url": "TEXT"},
    "players": {"photo_url": "TEXT", "sportmonks_id": "INTEGER"},
    "player_match_stats": {
        "rating": "REAL",
        "rating_ws": "REAL",
        "position": "TEXT",
        "team_id": "INTEGER",
        "source": "TEXT",
    }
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
    "simulations": {"retrospective": "INTEGER NOT NULL DEFAULT 0", "fingerprint": "TEXT"},
    "odds": {"source": "TEXT"},
    "unavailable": {"source": "TEXT"},
    "matches": {"home_xg": "REAL", "away_xg": "REAL", "xg_source": "TEXT", "source": "TEXT"}
    | {f"{side}_{k}": "INTEGER" for side in ("home", "away") for k in ("ht", "sot", "red")},
}


SCHEMA_VERSION = 6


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
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pms_source ON player_match_stats (source)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_simulations_retro ON simulations (match_id, retrospective, id DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_odds_closing"
        " ON odds (match_id, bookmaker, market, minutes_before_kickoff)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_players_team_pos ON players (team_id, position)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_players_sm_id ON players (sportmonks_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lineups_team_match ON lineups (team_id, match_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lineups_player ON lineups (player_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pms_team_match ON player_match_stats (team_id, match_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_team_aliases_team_src ON team_aliases (team_id, source)")
    from matchsim.db import aliases

    conn.execute("UPDATE teams SET country = 'Czech Republic' WHERE country = 'Czech-Republic'")
    conn.execute("UPDATE teams SET country = 'Saudi Arabia' WHERE country = 'Saudi-Arabia'")
    conn.execute("UPDATE leagues SET country = 'Czech Republic' WHERE country = 'Czech-Republic'")
    conn.execute("UPDATE leagues SET country = 'Saudi Arabia' WHERE country = 'Saudi-Arabia'")
    aliases.drop_loose_aliases(conn)
    aliases.repair_corrupted_merges(conn)
    aliases.merge_duplicates(conn)
    aliases.repair_corrupted_opponent_lineups(conn)
    aliases.repair_duplicate_players(conn)
    aliases.repair_transferred_players(conn)
    # eski surum canli maclarin anlik skorunu sonuc gibi kaydediyordu (API-Football 'goals' alani)
    conn.execute(
        "UPDATE matches SET home_goals = NULL, away_goals = NULL WHERE source = 'api_football'"
        " AND status NOT IN ('FT', 'AET', 'PEN') AND home_goals IS NOT NULL"
    )
    # WhoScored puani ayri olcekte: eski surum 'rating' sutununa yaziyordu
    conn.execute(
        "UPDATE player_match_stats SET rating_ws = rating, rating = NULL"
        " WHERE source = 'whoscored' AND rating IS NOT NULL AND rating_ws IS NULL"
    )
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


# Mac xG'si kaynak onceligi: her ligde tek xG modeli kalsin diye iyi kaynak zayifin ustune yazar.
XG_PRIORITY = {"understat": 1, "sportmonks": 1, "fbref": 2}


def _xg_rank(source: str | None) -> int:
    return XG_PRIORITY.get(source, 3) if source else 4  # bos = eski kayit, kaynagi bilinmiyor


def set_xg(conn: sqlite3.Connection, match_id: int, hxg, axg, source: str) -> bool:
    """Mac xG'sini yazar: bos ise ya da mevcut xG daha zayif kaynaktansa. Yazildiysa True."""
    if hxg is None or axg is None:
        return False
    row = conn.execute("SELECT home_xg, xg_source FROM matches WHERE id = ?", (match_id,)).fetchone()
    if row is None or (row[0] is not None and _xg_rank(row[1]) <= _xg_rank(source)):
        return False
    conn.execute(
        "UPDATE matches SET home_xg = ?, away_xg = ?, xg_source = ? WHERE id = ?",
        (float(hxg), float(axg), source, match_id),
    )
    return True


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
