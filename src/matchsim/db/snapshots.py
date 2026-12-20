"""WAL dahil tutarlı, doğrulanmış yerel SQLite yedekleri."""

import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def save(path: Path, *, automatic=False):
    folder = path.parent / "yedekler"
    folder.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    dest = folder / (("haftalik-" + stamp[:8]) if automatic else "manuel-" + stamp)
    dest = dest.with_suffix(".sqlite")
    if automatic:
        previous = sorted(folder.glob("haftalik-????????.sqlite"))
        if previous and datetime.now(UTC).timestamp() - previous[-1].stat().st_mtime < 7 * 86400:
            return previous[-1]
    if shutil.disk_usage(folder).free < path.stat().st_size + 512 * 1024**2:
        raise OSError("Yedekleme için yeterli boş disk alanı yok.")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(tmp)) as out:
                src.backup(out, pages=2048)
                out.execute("PRAGMA journal_mode=DELETE")
                if out.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError("Yedek bütünlüğü doğrulanamadı.")
        os.replace(tmp, dest)
        if automatic:
            for old in previous[:-1]:
                old.unlink(missing_ok=True)
        return dest
    finally:
        tmp.unlink(missing_ok=True)
