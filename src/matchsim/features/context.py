"""Katman 3 — Baglam faktorleri (dinlenme gunu, Avrupa maci sonrasi, seyahat/iklim, motivasyon).

Plan v2 Bolum 3 ve 7 kurali:
- Yalnizca mac baslama saatinden onceki veri kullanilir (sizinti yok).
- Tum baglam katsayilari basta 0'dir (aciklayici bilgi olarak gosterilir).
- Bir faktor ancak kayan pencere ablasyonunda gorulmemis maclarda RPS'i iyilestirirse modele girer.
"""

import sqlite3
from datetime import datetime, timedelta

import numpy as np

from matchsim.eval import metrics
from matchsim.ingest import weather
from matchsim.sim import analytic

EURO_CUPS = (2, 3, 848)


def rest_days(conn: sqlite3.Connection, team_id: int, before_utc: str) -> int | None:
    """Takimin mac oncesindeki son bitmis macindan bu yana gecen gun sayisi."""
    row = conn.execute(
        "SELECT max(kickoff_utc) FROM matches WHERE ? IN (home_team_id, away_team_id)"
        " AND home_goals IS NOT NULL AND kickoff_utc < ?",
        (team_id, before_utc),
    ).fetchone()
    if not row or not row[0]:
        return None
    try:
        dt0 = datetime.fromisoformat(row[0].replace("Z", "+00:00"))
        dt1 = datetime.fromisoformat(before_utc.replace("Z", "+00:00"))
        return max(0, (dt1 - dt0).days)
    except ValueError:
        return None


def post_europe(conn: sqlite3.Connection, team_id: int, before_utc: str, days: int = 4) -> bool:
    """Son `days` gun icinde UEFA Avrupa kupasi (SL/AL/KL) maci oynamis mi?"""
    try:
        dt = datetime.fromisoformat(before_utc.replace("Z", "+00:00"))
        since = (dt - timedelta(days=days)).isoformat()
    except ValueError:
        return False
    row = conn.execute(
        "SELECT 1 FROM matches WHERE ? IN (home_team_id, away_team_id)"
        " AND competition IN (2, 3, 848) AND home_goals IS NOT NULL"
        " AND kickoff_utc < ? AND kickoff_utc >= ? LIMIT 1",
        (team_id, before_utc, since),
    ).fetchone()
    return row is not None


def travel_info(home_name: str, away_name: str) -> dict:
    """Deplasman takiminin stadyumundan ev stadyumuna kus ucusu mesafe (km) ve ev rakimi (m)."""
    sh = weather.stadium_for(home_name)
    sa = weather.stadium_for(away_name)
    km = (
        weather.haversine_km(sa["lat"], sa["lon"], sh["lat"], sh["lon"])
        if sh and sa
        else None
    )
    return {
        "city": sh.get("city") if sh else None,
        "altitude_m": int(sh.get("alt", 0)) if sh else None,
        "travel_km": km,
    }


def match_context(
    conn: sqlite3.Connection,
    home_id: int,
    away_id: int,
    kickoff_utc: str,
    fetch_weather: bool = False,
) -> dict:
    """Bir macin sizintisiz baglam ozeti (dinlenme, Avrupa sonrasi, seyahat, rakim, hava durumu)."""
    names = {
        r[0]: r[1]
        for r in conn.execute("SELECT id, name FROM teams WHERE id IN (?, ?)", (home_id, away_id)).fetchall()
    }
    h_name = names.get(home_id, "")
    a_name = names.get(away_id, "")
    rh = rest_days(conn, home_id, kickoff_utc)
    ra = rest_days(conn, away_id, kickoff_utc)
    eu_h = post_europe(conn, home_id, kickoff_utc)
    eu_a = post_europe(conn, away_id, kickoff_utc)
    tr = travel_info(h_name, a_name)
    wx = weather.match_weather(h_name, kickoff_utc, fetch=fetch_weather) if h_name else None
    return {
        "rest_home": rh,
        "rest_away": ra,
        "rest_diff": (rh - ra) if (rh is not None and ra is not None) else None,
        "post_europe_home": eu_h,
        "post_europe_away": eu_a,
        "travel_km": tr["travel_km"],
        "altitude_m": tr["altitude_m"],
        "city": tr["city"],
        "weather": wx,
        "applied_to_model": False,
    }


def ablation(conn: sqlite3.Connection, min_matches: int = 80) -> dict:
    """Kilitli tahminlerde dinlenme farki + Avrupa sonrasi bayraginin RPS ablasyonu (sizintisiz).

    Ilk 2/3'te en iyi kucuk log-lambda katsayisi secilir; son 1/3 gorulmemis maclarda RPS'i
    iyilestirip iyilestirmedigi dürüstce raporlanir.
    """
    rows = conn.execute(
        "SELECT p.match_id, m.home_team_id, m.away_team_id, m.kickoff_utc,"
        " p.lambda_home, p.lambda_away, p.rho, m.home_goals, m.away_goals"
        " FROM predictions p JOIN matches m ON m.id = p.match_id"
        " WHERE p.locked = 1 AND m.home_goals IS NOT NULL AND p.lambda_home IS NOT NULL"
        " ORDER BY m.kickoff_utc"
    ).fetchall()
    data = []
    for _mid, hid, aid, ko, lh, la, rho, hg, ag in rows:
        rh = rest_days(conn, hid, ko)
        ra = rest_days(conn, aid, ko)
        if rh is None or ra is None:
            continue
        diff = float(np.clip(rh - ra, -7, 7))
        eu = float(post_europe(conn, aid, ko)) - float(post_europe(conn, hid, ko))
        out = 0 if hg > ag else 1 if hg == ag else 2
        data.append((float(lh), float(la), float(rho or 0.0), diff, eu, out))

    if len(data) < min_matches:
        return {
            "n": len(data),
            "min_matches": min_matches,
            "ready": False,
            "improved": False,
            "reason": f"Bağlam ablasyonu için en az {min_matches} kilitli sonuçlanmış maç gerekli.",
        }

    cut = len(data) * 2 // 3
    train, test = data[:cut], data[cut:]

    def eval_rps(subset, b_rest: float, b_eu: float) -> float:
        vals = []
        for lh, la, rho, diff, eu, o in subset:
            shift = b_rest * diff + b_eu * eu
            lh2 = max(0.15, lh * float(np.exp(shift)))
            la2 = max(0.15, la * float(np.exp(-shift)))
            k = analytic.markets(analytic.score_matrix(lh2, la2, rho))["1x2"]
            vals.append(metrics.rps([k["1"], k["X"], k["2"]], o))
        return float(np.mean(vals))

    grid_rest = (-0.015, -0.01, -0.005, 0.0, 0.005, 0.01, 0.015, 0.02)
    grid_eu = (0.0, 0.02, 0.04, 0.06)
    best_r, best_e = min(
        ((br, be) for br in grid_rest for be in grid_eu),
        key=lambda pair: eval_rps(train, pair[0], pair[1]),
    )
    rps_raw = eval_rps(test, 0.0, 0.0)
    rps_ctx = eval_rps(test, best_r, best_e)
    improved = (rps_ctx < rps_raw - 1e-4) and (best_r != 0.0 or best_e != 0.0)
    return {
        "n": len(data),
        "min_matches": min_matches,
        "ready": True,
        "improved": improved,
        "beta_rest": best_r if improved else 0.0,
        "beta_europe": best_e if improved else 0.0,
        "rps_test_raw": rps_raw,
        "rps_test_ctx": rps_ctx,
        "reason": "" if improved else "Görülmemiş maçlarda RPS iyileşmedi; faktörler açıklayıcı kaldı.",
    }
