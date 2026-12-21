"""Öğrenme geçmişini maç veritabanından bağımsız tutar."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from matchsim import __version__, config


def atomic_json(path: Path, data: dict):
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        tmp.write(payload)
    Path(tmp.name).replace(path)


def _path():
    return config.DATA_DIR / "ogrenme_gecmisi.sqlite"


@contextmanager
def writer():
    """Bir işlem çalışıyorsa beklemeden dön. Süreç kapanırsa SQLite kilidi bırakır."""
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=0)
    try:
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, created TEXT, version TEXT,"
                " mode TEXT, result TEXT, previous TEXT)"
            )
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            yield None
            return
        yield db
        db.execute("PRAGMA busy_timeout=5000")
        db.commit()
    finally:
        db.close()


def record(db, mode, result, previous):
    db.execute(
        "INSERT INTO runs(created,version,mode,result,previous) VALUES(?,?,?,?,?)",
        (
            datetime.now(UTC).isoformat(timespec="seconds"),
            __version__,
            mode,
            json.dumps(result, ensure_ascii=False),
            json.dumps(previous, ensure_ascii=False),
        ),
    )


def history():
    if not _path().exists():
        return []
    db = sqlite3.connect(_path())
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
            return []
        rows = db.execute("SELECT id,created,version,mode,result FROM runs ORDER BY id DESC LIMIT 50")
        return [
            dict(id=i, created=date, version=v, mode=mode, result=json.loads(data))
            for i, date, v, mode, data in rows
        ]
    finally:
        db.close()
