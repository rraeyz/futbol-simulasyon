"""Oyuncu degeri ve kadro gucu endeksi (Bolum 5, Katman 2).

Her oyuncu icin, mactan ONCEKI maclarindan (takim modeliyle ayni zaman sonumuyle agirlikli):
  R  = dakika agirlikli mac puani (API-Football 'rating'), mevki ortalamasina cekilir (shrinkage).
       API-Football puani yoksa WhoScored puani API-Football olcegine cevrilir (ws_to_api).
  A  = 90 dakika basina hucum katkisi: gol + asist + 0,3 x isabetli sut, mevki ortalamasina cekilir
Kaleci ayri: kalecinin R'si daha guclu cekilir (kurtaris istatistigi cok gurultulu).

Bir 11'in endeksi: saha oyuncularinin R ortalamasi, A toplami ve kalecinin R'si.
Referans 11: takimin ayni penceredeki maclarinda sahaya cikan 11'lerin ayni agirlikla ortalamasi
(sabit sezon ortalamasi degil: uzun sure eksik oyuncu iki kez cezalanmasin).
Verisi olmayan oyuncu mevki ortalamasidir (bilinmiyor = ortalama).
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from matchsim import config
from matchsim.model import dixon_coles

OUTFIELD = ("DF", "MF", "FW")


def _cfg() -> dict:
    return config.settings().get("lineup", {})


@dataclass
class Values:
    rating: dict[int, float]
    attack: dict[int, float]
    position: dict[int, str]
    pos_rating: dict[str, float]
    pos_attack: dict[str, float]

    def r(self, pid: int, pos: str | None = None) -> float:
        return self.rating.get(pid, self.pos_rating.get(pos or self.position.get(pid, "MF"), 6.7))

    def a(self, pid: int, pos: str | None = None) -> float:
        return self.attack.get(pid, self.pos_attack.get(pos or self.position.get(pid, "MF"), 0.2))


MIN_PAIRS = 100  # iki puanin birlikte oldugu oyuncu-mac sayisi; altinda dagilim eslenir
_WS_CACHE: dict[tuple, tuple[float, float]] = {}


def ws_to_api(conn: sqlite3.Connection, before_utc: str | None = None) -> tuple[float, float]:
    """WhoScored puanini API-Football olcegine ceviren (a, b): api = a + b * ws.

    Iki puanin birlikte oldugu satir yeterliyse dogrusal regresyon; degilse iki dagilimin ortalama ve
    standart sapmasi eslenir; o da yoksa birim donusum. Yalnizca mactan onceki satirlar (sizinti yok).
    """
    ver = (conn.execute("PRAGMA data_version").fetchone()[0], conn.total_changes)
    ckey = (id(conn), ver, before_utc)
    hit = _WS_CACHE.get(ckey)
    if hit is not None:
        return hit

    # Hizli kisa devre: veritabaninda hic WhoScored puani yoksa 1M+ satiri bosuna tarama
    has_ws = conn.execute("SELECT 1 FROM player_match_stats WHERE rating_ws IS NOT NULL LIMIT 1").fetchone()
    if has_ws is None:
        res = (0.0, 1.0)
        if len(_WS_CACHE) > 64:
            _WS_CACHE.clear()
        _WS_CACHE[ckey] = res
        return res

    cut = " AND m.kickoff_utc < ?" if before_utc else ""
    args = (before_utc,) if before_utc else ()
    join_m = " JOIN matches m ON m.id = s.match_id" if before_utc else ""
    base = f" FROM player_match_stats s{join_m} WHERE s.minutes >= 30" + cut
    pairs = np.array(
        conn.execute(
            f"SELECT s.rating_ws, s.rating{base} AND s.rating IS NOT NULL AND s.rating_ws IS NOT NULL", args
        ).fetchall(),
        float,
    ).reshape(-1, 2)
    if len(pairs) >= MIN_PAIRS and np.ptp(pairs[:, 1]) == 0:
        # Sabit hedefte ölçek öğrenilemez. Yalnızca ortalamayı hizala.
        res = (float(pairs[:, 1].mean() - pairs[:, 0].mean()), 1.0)
    elif len(pairs) >= MIN_PAIRS and np.ptp(pairs[:, 0]) > 0:
        b, a = np.polyfit(pairs[:, 0], pairs[:, 1], 1)
        res = (float(a), float(b))
    else:
        ws_row = conn.execute(
            f"SELECT count(*), avg(s.rating_ws), avg(s.rating_ws * s.rating_ws){base}"
            " AND s.rating_ws IS NOT NULL",
            args,
        ).fetchone()
        api_row = conn.execute(
            f"SELECT count(*), avg(s.rating), avg(s.rating * s.rating){base} AND s.rating IS NOT NULL",
            args,
        ).fetchone()
        ws_n, ws_m, ws_sq = int(ws_row[0] or 0), float(ws_row[1] or 0.0), float(ws_row[2] or 0.0)
        api_n, api_m, api_sq = int(api_row[0] or 0), float(api_row[1] or 0.0), float(api_row[2] or 0.0)
        ws_std = max(0.0, ws_sq - ws_m * ws_m) ** 0.5
        api_std = max(0.0, api_sq - api_m * api_m) ** 0.5
        if ws_n >= MIN_PAIRS and api_n >= MIN_PAIRS and ws_std > 0 and api_std > 0:
            b = api_std / ws_std
            res = (float(api_m - b * ws_m), float(b))
        else:
            res = (0.0, 1.0)
    if len(_WS_CACHE) > 64:
        _WS_CACHE.clear()
    _WS_CACHE[ckey] = res
    return res


def player_values(
    conn: sqlite3.Connection, before_utc: str, team_ids=None, xi: float = dixon_coles.XI
) -> Values:
    cfg = _cfg()
    prior_out, prior_gk = cfg.get("prior_minutes", 900), cfg.get("prior_minutes_gk", 2700)
    t0 = datetime.fromisoformat(before_utc)
    since = (t0 - timedelta(days=365 * cfg.get("years_back", 3))).isoformat()
    where, args = "", ()
    if team_ids:
        ids = ",".join(str(int(t)) for t in team_ids)
        # COALESCE kolon indeksini devre dışı bırakır. Eski NULL takım kayıtlarını da koru.
        where = f" AND (s.team_id IN ({ids}) OR (s.team_id IS NULL AND p.team_id IN ({ids})))"
    a0, b0 = ws_to_api(conn, before_utc)
    rows = conn.execute(
        "SELECT s.player_id, coalesce(s.position, p.position), m.kickoff_utc, s.minutes,"
        " coalesce(s.rating, ? + ? * s.rating_ws),"
        " coalesce(s.goals, 0), coalesce(s.assists, 0), coalesce(s.shots_on_target, 0), s.xg"
        " FROM player_match_stats s JOIN matches m ON m.id = s.match_id JOIN players p ON p.id = s.player_id"
        f" WHERE m.kickoff_utc < ? AND m.kickoff_utc >= ? AND s.minutes > 0{where}",
        (a0, b0, before_utc, since, *args),
    ).fetchall()
    agg = defaultdict(lambda: np.zeros(4))  # agirlikli dakika, puan*dakika, puanli dakika, hucum
    pos_of: dict[int, str] = {}
    latest_position = {}
    for pid, pos, ko, mins, rating, g, a, sot, pxg in rows:
        w = np.exp(-xi * (t0 - datetime.fromisoformat(ko)).days)
        v = agg[pid]
        v[0] += w * mins
        if rating is not None:
            v[1] += w * rating * mins
            v[2] += w * mins
        att_contrib = (0.5 * g + 0.5 * float(pxg) + a + 0.2 * sot) if pxg is not None else (g + a + 0.3 * sot)
        v[3] += w * att_contrib
        # SQL yürütme sırasından bağımsız olarak en son bilinen mevkiyi kullan.
        if pos and (ko, pos) > latest_position.get(pid, ("", "")):
            latest_position[pid] = (ko, pos)
            pos_of[pid] = pos
    # mevki ortalamalari (shrinkage hedefi)
    pr, pa = defaultdict(lambda: [0.0, 0.0]), defaultdict(lambda: [0.0, 0.0])
    for pid, v in agg.items():
        pos = pos_of.get(pid, "MF")
        pr[pos][0] += v[1]
        pr[pos][1] += v[2]
        pa[pos][0] += v[3]
        pa[pos][1] += v[0]
    pos_rating = {p: s / m for p, (s, m) in pr.items() if m > 0}
    pos_attack = {p: s / m * 90 for p, (s, m) in pa.items() if m > 0}
    rating, attack = {}, {}
    for pid, v in agg.items():
        pos = pos_of.get(pid, "MF")
        k = prior_gk if pos == "GK" else prior_out
        mr, ma = pos_rating.get(pos, 6.7), pos_attack.get(pos, 0.2)
        rating[pid] = (v[1] + mr * k) / (v[2] + k)
        attack[pid] = (v[3] * 90 + ma * k) / (v[0] + k)
    return Values(rating, attack, pos_of, pos_rating, pos_attack)


def index(values: Values, xi_players: list[tuple[int, str | None]]) -> np.ndarray:
    """[saha R ortalamasi, saha A toplami, kaleci R]. xi_players: [(player_id, mevki)] ilk 11."""
    out = [(p, pos or values.position.get(p)) for p, pos in xi_players]
    gk = [p for p, pos in out if pos == "GK"]
    field = [(p, pos) for p, pos in out if pos != "GK"]
    r = np.mean([values.r(p, pos) for p, pos in field]) if field else values.pos_rating.get("MF", 6.7)
    a = sum(values.a(p, pos) for p, pos in field)
    g = values.r(gk[0], "GK") if gk else values.pos_rating.get("GK", 6.7)
    return np.array([r, a, g])


def _xis(conn, team_id: int, where: str, args: tuple):
    """Ilk 11 listeleri [(saat, [(oyuncu, mevki)])]: kadro tablosundan ya da istatistikten (yedek degil)."""
    rows = conn.execute(
        "SELECT l.match_id, m.kickoff_utc, l.player_id, coalesce(l.position, p.position)"
        " FROM lineups l JOIN matches m ON m.id = l.match_id JOIN players p ON p.id = l.player_id"
        f" WHERE l.team_id = ? AND l.is_starter = 1 AND {where}"
        " UNION SELECT s.match_id, m.kickoff_utc, s.player_id, coalesce(s.position, p.position)"
        " FROM player_match_stats s JOIN matches m ON m.id = s.match_id JOIN players p ON p.id = s.player_id"
        " WHERE (s.team_id = ? OR (s.team_id IS NULL AND p.team_id = ?))"
        f" AND s.substitute = 0 AND s.minutes > 0 AND {where}",
        (team_id, *args, team_id, team_id, *args),
    ).fetchall()
    xis = defaultdict(dict)
    when = {}
    for mid, ko, pid, pos in rows:
        xis[mid].setdefault(pid, pos)
        when[mid] = ko
    return [(when[m], list(x.items())) for m, x in xis.items() if len(x) == 11]


def match_xi(conn: sqlite3.Connection, match_id: int, team_id: int) -> list[tuple[int, str | None]] | None:
    """Bir macta sahaya cikan ilk 11; bilinmiyorsa None."""
    xis = _xis(conn, team_id, "m.id = ?", (match_id,))
    return xis[0][1] if xis else None


def reference_index(
    conn: sqlite3.Connection, values: Values, team_id: int, before_utc: str, xi: float = dixon_coles.XI
) -> np.ndarray | None:
    """Takimin penceredeki ilk 11'lerinin agirlikli ortalama endeksi; kadro verisi yoksa None."""
    t0 = datetime.fromisoformat(before_utc)
    since = (t0 - timedelta(days=365 * _cfg().get("years_back", 3))).isoformat()
    xis = _xis(conn, team_id, "m.kickoff_utc < ? AND m.kickoff_utc >= ?", (before_utc, since))
    if not xis:
        return None
    w = np.array([np.exp(-xi * (t0 - datetime.fromisoformat(ko)).days) for ko, _ in xis])
    idx = np.array([index(values, x) for _, x in xis])
    return (w[:, None] * idx).sum(0) / w.sum()
