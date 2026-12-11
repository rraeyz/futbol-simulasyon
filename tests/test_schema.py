import sqlite3

import pytest

from matchsim.ingest import fixtures as store
from tests.conftest import make_fixture


def test_locked_prediction_is_frozen(conn):
    mid = store.upsert_fixture(conn, make_fixture())
    conn.execute(
        "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, p_home, locked)"
        " VALUES (?, 'v0', '2026-12-11T10:00:00+00:00', 42, 0.5, 1)",
        (mid,),
    )
    with pytest.raises(sqlite3.IntegrityError, match="locked"):
        conn.execute("UPDATE predictions SET p_home = 0.9")
    with pytest.raises(sqlite3.IntegrityError, match="locked"):
        conn.execute("DELETE FROM predictions")


def test_unlocked_prediction_can_change(conn):
    mid = store.upsert_fixture(conn, make_fixture())
    conn.execute(
        "INSERT INTO predictions (match_id, model_version, created_at_utc, seed, p_home)"
        " VALUES (?, 'v0', '2026-12-11T10:00:00+00:00', 42, 0.5)",
        (mid,),
    )
    conn.execute("UPDATE predictions SET p_home = 0.6, locked = 1")
    assert conn.execute("SELECT p_home FROM predictions").fetchone()[0] == 0.6
