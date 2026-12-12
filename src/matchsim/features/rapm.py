"""RAPM: duzenlenmis artı-eksi oyuncu degeri (Bolum 5, Faz 5).

Mac duzeyinde, dakika agirlikli: her takim-mac bir satir, hedef o takimin attigi gol (lig/ev ortalamasindan
sapma). Kendi oyunculari hucum sutununda, rakip oyunculari savunma sutununda 90 dakika basina pay
(dakika/90) ile yer alir; ridge (L2) cok oynamayan oyuncuyu sifira (ortalamaya) ceker. Zaman sonumu
takim modeliyle ayni.

shortcut: degisiklik/gol dakikasi kullanilmiyor (oyuncunun sahada oldugu dilimlerin skoru yok); olay verisi
saklanirsa dilim bazli RAPM'e gecilir.

Cikti player_value.Values ile ayni arayuzde: rating = net (hucum - savunma), attack = hucum; bilinmeyen
oyuncu 0 (ortalama). Boylece kadro katmaninin katsayi ve ablasyon hatti degismeden kullanilir.
"""

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import lsqr

from matchsim import config
from matchsim.features.player_value import Values
from matchsim.model import dixon_coles


def _cfg() -> dict:
    return config.settings().get("lineup", {})


def fit(rows: list[tuple], l2: float) -> tuple[dict[int, float], dict[int, float]]:
    """rows: (agirlik, hedef_sapma, [(oyuncu, dakika/90)] kendi, [(oyuncu, dakika/90)] rakip).

    Donen: (hucum, savunma) katsayilari; savunma > 0 = daha cok gol yediriyor.
    """
    players = sorted({p for _, _, own, opp in rows for p, _ in own + opp})
    col = {p: i for i, p in enumerate(players)}
    n = len(players)
    data, ri, ci, y = [], [], [], []
    for r, (w, target, own, opp) in enumerate(rows):
        sw = np.sqrt(w)
        for p, x in own:
            data.append(sw * x)
            ri.append(r)
            ci.append(col[p])
        for p, x in opp:
            data.append(sw * x)
            ri.append(r)
            ci.append(n + col[p])
        y.append(sw * target)
    if not rows:
        return {}, {}
    A = csr_matrix((data, (ri, ci)), shape=(len(rows), 2 * n))
    b = lsqr(A, np.array(y), damp=np.sqrt(l2))[0]
    return dict(zip(players, b[:n], strict=True)), dict(zip(players, b[n:], strict=True))


def _rows(conn: sqlite3.Connection, before_utc: str, xi: float) -> tuple[list[tuple], dict[int, str]]:
    t0 = datetime.fromisoformat(before_utc)
    since = (t0 - timedelta(days=365 * _cfg().get("years_back", 3))).isoformat()
    data = conn.execute(
        "SELECT m.id, m.kickoff_utc, m.home_team_id, m.away_team_id, m.home_goals, m.away_goals,"
        " coalesce(s.team_id, p.team_id), s.player_id, s.minutes, coalesce(s.position, p.position)"
        " FROM player_match_stats s JOIN matches m ON m.id = s.match_id JOIN players p ON p.id = s.player_id"
        " WHERE m.kickoff_utc < ? AND m.kickoff_utc >= ? AND m.home_goals IS NOT NULL AND s.minutes > 0",
        (before_utc, since),
    ).fetchall()
    matches: dict[int, dict] = {}
    pos: dict[int, str] = {}
    for mid, ko, h, a, hg, ag, team, pid, mins, p in data:
        m = matches.setdefault(mid, {"ko": ko, "h": h, "a": a, "hg": hg, "ag": ag, "on": defaultdict(list)})
        m["on"][team].append((pid, min(mins, 120) / 90))
        if p:
            pos[pid] = p
    full = [m for m in matches.values() if m["on"].get(m["h"]) and m["on"].get(m["a"])]
    if not full:
        return [], pos
    mean_h = float(np.mean([m["hg"] for m in full]))
    mean_a = float(np.mean([m["ag"] for m in full]))
    rows = []
    for m in full:
        w = float(np.exp(-xi * (t0 - datetime.fromisoformat(m["ko"])).days))
        rows.append((w, m["hg"] - mean_h, m["on"][m["h"]], m["on"][m["a"]]))
        rows.append((w, m["ag"] - mean_a, m["on"][m["a"]], m["on"][m["h"]]))
    return rows, pos


def _values(conn: sqlite3.Connection, cutoff: str, l2: float, xi: float) -> Values:
    rows, pos = _rows(conn, cutoff, xi)
    off, dfn = fit(rows, l2)
    zero = dict.fromkeys(("GK", "DF", "MF", "FW"), 0.0)
    return Values({p: off[p] - dfn[p] for p in off}, off, pos, zero, dict(zero))


_CACHE: dict[tuple, Values] = {}


def values(conn: sqlite3.Connection, before_utc: str, team_ids=None, xi: float = dixon_coles.XI) -> Values:
    """Gunun basina kadarki veriyle RAPM (gun icinde onbellekli; oyuncu verisi degisince yeniden)."""
    cutoff = f"{before_utc[:10]}T00:00:00+00:00"
    l2 = float(_cfg().get("rapm_l2", 10.0))
    db = conn.execute("PRAGMA database_list").fetchone()[2]
    n = conn.execute("SELECT count(*) FROM player_match_stats").fetchone()[0]
    key = (db, cutoff, n, l2, xi)
    if not db or key not in _CACHE:  # bellek ici veritabani: onbellek yok
        v = _values(conn, cutoff, l2, xi)
        if not db:
            return v
        if len(_CACHE) > 16:
            _CACHE.clear()
        _CACHE[key] = v
    return _CACHE[key]
