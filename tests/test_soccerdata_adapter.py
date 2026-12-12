"""Istege bagli soccerdata adaptoru: ag yok, sahte soccerdata modulu."""

import sys
import types

import pandas as pd
import pytest

from matchsim import config
from matchsim.db import repo
from matchsim.ingest import free_sources as fs
from matchsim.ingest import soccerdata_adapter as sda


def _fake_soccerdata(monkeypatch, schedule=None, error=None):
    class Understat:
        def __init__(self, **kw):
            self.kw = kw

        def read_schedule(self):
            if error:
                raise error
            return schedule

    fake = types.SimpleNamespace(Understat=Understat, _config=types.SimpleNamespace(LEAGUE_DICT={}))
    monkeypatch.setitem(sys.modules, "soccerdata", fake)
    monkeypatch.setattr(sda, "installed", lambda: True)
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"enabled": True}})


def _seed(conn):
    ids = [
        conn.execute("INSERT INTO teams (name, country) VALUES (?, 'England')", (n,)).lastrowid
        for n in ("Manchester United", "Everton", "Arsenal", "Chelsea")
    ]
    s = fs.season_start()
    a = fs.store_match(conn, 39, s, f"{s}-09-01T15:00:00+00:00", ids[0], ids[1], 1, 0, "football_data_uk")
    b = fs.store_match(
        conn, 39, s, f"{s}-09-02T15:00:00+00:00", ids[2], ids[3], 2, 2, "football_data_uk", xg=(1.5, 1.4)
    )
    conn.commit()
    return a[0], b[0]


def test_understat_xg_replaces_weaker_source_only(conn, monkeypatch):
    a, b = _seed(conn)
    s = fs.season_start()
    df = pd.DataFrame(
        {
            "league": ["ENG-Premier League"] * 3,
            "home_team": ["Manchester United", "Arsenal", "Unknown FC"],
            "away_team": ["Everton", "Chelsea", "Everton"],
            "date": pd.to_datetime([f"{s}-09-01 16:00:00", f"{s}-09-02 16:00:00", f"{s}-09-03 16:00:00"]),
            "home_xg": [2.1, 0.3, 1.0],
            "away_xg": [0.4, 0.2, 1.0],
            "is_result": [True, True, True],
        }
    ).convert_dtypes()
    _fake_soccerdata(monkeypatch, df)
    rep = sda.load_understat_xg(conn)
    assert rep["xg"] == 2 and rep["eslesmeyen"] == ["Unknown FC"]
    xg = {r[0]: tuple(r[1:]) for r in conn.execute("SELECT id, home_xg, away_xg, xg_source FROM matches")}
    assert xg[a] == (2.1, 0.4, "understat")
    assert xg[b] == (0.3, 0.2, "understat")  # ligde tek xG modeli: zayif kaynagin xG'si yerini birakir
    # daha zayif kaynak (FBref) Understat'in ustune yazamaz
    assert not repo.set_xg(conn, b, 9.0, 9.0, "fbref")
    assert conn.execute("SELECT home_xg FROM matches WHERE id = ?", (b,)).fetchone()[0] == 0.3


def test_failure_falls_back_without_crash(conn, monkeypatch):
    _seed(conn)
    _fake_soccerdata(monkeypatch, error=TimeoutError("zaman asimi"))
    assert "durum" in sda.load_understat_xg(conn)


def test_disabled_or_missing_library_does_nothing(conn, monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"enabled": False}})
    assert sda.load_understat_xg(conn) == {} and sda.read("ESPN", "read_schedule") is None
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"enabled": True}})
    monkeypatch.setattr(sda, "installed", lambda: False)
    assert sda.load_understat_xg(conn) == {}


def test_unknown_reader_refused_and_each_source_has_own_switch(monkeypatch):
    with pytest.raises(ValueError):
        sda.read("Bilinmeyen", "read_schedule")
    monkeypatch.setattr(sda, "installed", lambda: True)
    monkeypatch.setattr(config, "settings", lambda: {"soccerdata": {"enabled": True, "whoscored": False}})
    assert sda.read("WhoScored", "read_schedule") is None  # kendi anahtari kapali
    assert sda.load_whoscored(None) == {} and sda.load_fbref(None) == {} and sda.load_sofascore(None) == {}
