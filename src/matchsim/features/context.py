"""Katman 3 — Baglam faktorleri (dinlenme gunu, Avrupa maci sonrasi, seyahat/iklim, motivasyon).

Plan v2 Bolum 3 ve 7 kurali:
- Yalnizca mac baslama saatinden onceki veri kullanilir (sizinti yok).
- Tum baglam katsayilari basta 0'dir (aciklayici bilgi olarak gosterilir).
- Bir faktor ancak kayan pencere ablasyonunda gorulmemis maclarda RPS'i iyilestirirse modele girer.
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import yaml

from matchsim import config
from matchsim.eval import backtest, metrics
from matchsim.ingest import weather
from matchsim.sim import analytic

EURO_CUPS = (2, 3, 848)
COEF_PATH = Path(config.ROOT / "config" / "context_coefficients.yaml")


def auto_path() -> Path:
    """Kullanici verisiyle yapilan son baglam ablasyonu sonucu (programla gelen dosyadan once okunur)."""
    return config.DATA_DIR / "baglam_katmani.yaml"


def saved_status() -> dict:
    for p in (auto_path(), COEF_PATH):
        if p.exists():
            try:
                return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            except Exception:
                continue
    return {}


def coefficients() -> dict[str, float]:
    data = saved_status()
    if data.get("enabled"):
        b = data.get("beta") or {}
        return {"rest": float(b.get("rest", 0.0)), "europe": float(b.get("europe", 0.0))}
    return {"rest": 0.0, "europe": 0.0}


def adjust(
    conn: sqlite3.Connection,
    home_id: int,
    away_id: int,
    kickoff_utc: str,
    lh: float,
    la: float,
    beta: dict[str, float] | None = None,
) -> tuple[float, float, list[tuple[str, float]]]:
    """Baglam katsayilari aciksa (enabled: true) lambda'lara kucuk log-lineer duzeltme uygular."""
    beta = beta if beta is not None else coefficients()
    br, be = float(beta.get("rest", 0.0)), float(beta.get("europe", 0.0))
    if br == 0.0 and be == 0.0:
        return lh, la, []
    rh = rest_days(conn, home_id, kickoff_utc)
    ra = rest_days(conn, away_id, kickoff_utc)
    diff = float(np.clip(rh - ra, -7, 7)) if (rh is not None and ra is not None) else 0.0
    eu = float(post_europe(conn, away_id, kickoff_utc)) - float(post_europe(conn, home_id, kickoff_utc))
    shift = br * diff + be * eu
    if abs(shift) < 1e-9:
        return lh, la, []
    lh2 = max(0.15, lh * float(np.exp(shift)))
    la2 = max(0.15, la * float(np.exp(-shift)))
    return lh2, la2, [("Bağlam (ev)", lh2 - lh), ("Bağlam (deplasman)", la2 - la)]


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
        "applied_to_model": any(v != 0.0 for v in coefficients().values()),
    }


def _run_grid_ablation(data: list[tuple], min_matches: int) -> dict:
    if len(data) < min_matches:
        return {
            "n": len(data),
            "min_matches": min_matches,
            "ready": False,
            "improved": False,
            "beta_rest": 0.0,
            "beta_europe": 0.0,
            "reason": f"Bağlam ablasyonu için en az {min_matches} maç gerekli.",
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

    # Fiziksel kisit: daha cok dinlenmek takimi zayiflatamaz (negatif katsayi guclu takim secim yanliligidir)
    grid_rest = (0.0, 0.005, 0.01, 0.015, 0.02)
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
        "n_ayar": len(train),
        "n_test": len(test),
        "min_matches": min_matches,
        "ready": True,
        "improved": improved,
        "beta_rest": best_r if improved else 0.0,
        "beta_europe": best_e if improved else 0.0,
        "rps_test_raw": rps_raw,
        "rps_test_ctx": rps_ctx,
        "reason": "" if improved else "Görülmemiş maçlarda RPS iyileşmedi; faktörler açıklayıcı kaldı.",
    }


def walk_forward_ablation(
    conn: sqlite3.Connection,
    leagues: list[int] | None = None,
    start: str = "2025-01-01",
    end: str = "2027-01-01",
    min_matches: int = 80,
    save: bool = True,
) -> dict:
    """Gecmis maclarda sizintisiz kayan pencere baglam ablasyonu (kilitli tahmin beklemeden olcer)."""
    if leagues is None:
        leagues = [
            r[0]
            for r in conn.execute(
                "SELECT m.competition FROM matches m JOIN leagues l ON l.id = m.competition"
                " WHERE m.home_goals IS NOT NULL AND coalesce(l.country, 'World') != 'World'"
                " GROUP BY m.competition HAVING count(*) >= 100 ORDER BY count(*) DESC LIMIT 6"
            )
        ]
    per_all = []
    for lid in leagues:
        per: list = []
        backtest.run(conn, lid, start, end, per_match=per)
        per_all.extend(per)
    per_all.sort(key=lambda item: item[3])
    data = []
    for _mid, hid, aid, ko, lh, la, rho, hg, ag in per_all:
        rh = rest_days(conn, hid, ko)
        ra = rest_days(conn, aid, ko)
        if rh is None or ra is None:
            continue
        diff = float(np.clip(rh - ra, -7, 7))
        eu = float(post_europe(conn, aid, ko)) - float(post_europe(conn, hid, ko))
        o = 0 if hg > ag else 1 if hg == ag else 2
        data.append((float(lh), float(la), float(rho or 0.0), diff, eu, o))
    res = _run_grid_ablation(data, min_matches)
    if save and res["ready"]:
        body = {
            "enabled": bool(res["improved"]),
            "beta": {"rest": round(res["beta_rest"], 5), "europe": round(res["beta_europe"], 5)},
            "olcum": {
                "ligler": list(leagues),
                "n_ayar": res["n_ayar"],
                "n_test": res["n_test"],
                "rps_temel": round(res["rps_test_raw"], 5),
                "rps_baglam": round(res["rps_test_ctx"], 5),
                "not": res["reason"],
            },
        }
        p = auto_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(body, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return res


def ablation(conn: sqlite3.Connection, min_matches: int = 80) -> dict:
    """Kilitli tahminlerde dinlenme farki + Avrupa sonrasi bayraginin RPS ablasyonu (sizintisiz)."""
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
    return _run_grid_ablation(data, min_matches)
