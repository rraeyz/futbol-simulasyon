"""Canli mac takibi: ESPN canli skor tablosu, dakika bazli kalan sure simulasyonu ve olasilik grafigi.

Canli macin anlik skoru asla final sonucu (matches.home_goals) olarak yazilmaz; anlik durumlar
yalnizca live_snapshots tablosunda tutulur.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from collections import Counter
from datetime import UTC, date, datetime

import numpy as np
import requests

from matchsim import config, service
from matchsim.eval import calibration
from matchsim.ingest import espn
from matchsim.ingest.fixtures import find_duplicate
from matchsim.ingest.free_sources import _resolve_team
from matchsim.model import lineup_adjust
from matchsim.model.dixon_coles import tau
from matchsim.sim import analytic, montecarlo

log = logging.getLogger("matchsim.live")
_LAST_ESPN_LIVE_REQ = 0.0
ESPN_LIVE_MIN_INTERVAL = 0.35


def parse_clock_detail(status: dict) -> dict:
    """ESPN status nesnesinden dakika, uzatma dakikası, gösterim etiketi ve kalan süreyi çıkarır."""
    st_type = status.get("type") or {}
    state = str(st_type.get("state") or ("post" if st_type.get("completed") else "pre"))
    detail = str(st_type.get("shortDetail") or status.get("displayClock") or "").strip()
    upper = detail.upper()
    if state == "pre":
        return {
            "minute": 0,
            "added": 0,
            "label": "Başlamadı",
            "state": "pre",
            "remaining_minutes": 90.0,
        }
    if state == "post" or st_type.get("completed") or upper in {"FT", "AET", "PEN"}:
        return {
            "minute": 90,
            "added": 0,
            "label": "Bitti",
            "state": "post",
            "remaining_minutes": 0.0,
        }
    if upper in {"HT", "DEVRE"}:
        return {
            "minute": 45,
            "added": 0,
            "label": "Devre arası",
            "state": "in",
            "remaining_minutes": 45.0,
        }
    added_match = re.search(r"(\d{1,3})\s*'?\s*\+\s*(\d{1,2})", detail)
    if added_match:
        base = max(0, min(90, int(added_match.group(1))))
        added = max(0, int(added_match.group(2)))
        if base == 45:
            rem = 45.0 + max(1.0, 3.0 - added)
        elif base >= 90:
            rem = max(5.0 - added, 3.0)
        else:
            rem = max(90.0 - base, 3.0)
        return {
            "minute": base,
            "added": added,
            "label": f"{base}+{added}'",
            "state": "in",
            "remaining_minutes": float(rem),
        }
    nums = [int(x) for x in re.findall(r"\d{1,3}", detail)]
    if nums:
        base = max(0, min(90, nums[0]))
        rem = max(90.0 - base, 3.0)
        label = "90+'" if base >= 90 else f"{base}'"
        return {
            "minute": base,
            "added": 0,
            "label": label,
            "state": "in",
            "remaining_minutes": float(rem),
        }
    clock = status.get("clock")
    try:
        val = float(clock)
        base = max(0, min(90, int(val // 60) if val > 130 else int(val)))
    except (TypeError, ValueError):
        base = 0
    rem = max(90.0 - base, 3.0)
    return {
        "minute": base,
        "added": 0,
        "label": "90+'" if base >= 90 else f"{base}'",
        "state": "in",
        "remaining_minutes": float(rem),
    }


def parse_clock(status: dict) -> int:
    """ESPN status nesnesinden mac dakikasini (0..90) cikarir."""
    return int(parse_clock_detail(status)["minute"])


def _red_cards(competition: dict, home_tid: str, away_tid: str) -> tuple[int, int]:
    hr, ar = 0, 0
    for d in competition.get("details") or []:
        if not d.get("redCard"):
            txt = str((d.get("type") or {}).get("text") or "").lower()
            if "red card" not in txt:
                continue
        tid = str((d.get("team") or {}).get("id") or "")
        if tid == home_tid:
            hr += 1
        elif tid == away_tid:
            ar += 1
    return hr, ar


def parse_espn_events(board: dict, league_code: str) -> list[dict]:
    """ESPN scoreboard JSON yanitindan canli ve yakin mac durumlarini cikarir."""
    out: list[dict] = []
    for ev in board.get("events") or []:
        comps = ev.get("competitions") or []
        if not comps:
            continue
        comp = comps[0]
        by_side = {c.get("homeAway"): c for c in comp.get("competitors") or [] if c.get("homeAway")}
        if "home" not in by_side or "away" not in by_side:
            continue
        status = comp.get("status") or ev.get("status") or {}
        st_type = status.get("type") or {}
        state = st_type.get("state") or ("post" if st_type.get("completed") else "pre")
        try:
            hg = int(by_side["home"].get("score") or 0)
            ag = int(by_side["away"].get("score") or 0)
        except (TypeError, ValueError):
            hg, ag = 0, 0
        hr, ar = _red_cards(
            comp,
            str((by_side["home"].get("team") or {}).get("id") or ""),
            str((by_side["away"].get("team") or {}).get("id") or ""),
        )
        raw_date = str(ev.get("date") or "")
        if raw_date.endswith("Z"):
            raw_date = raw_date[:-1] + "+00:00"
        clk = parse_clock_detail(status)
        out.append(
            {
                "event_id": str(ev.get("id") or ""),
                "league_code": league_code,
                "league_id": espn.LEAGUES.get(league_code),
                "league_label": espn.LEAGUE_LABELS.get(league_code, league_code),
                "home_name": (by_side["home"].get("team") or {}).get("displayName") or "",
                "away_name": (by_side["away"].get("team") or {}).get("displayName") or "",
                "kickoff_utc": raw_date,
                "state": state,
                "status_text": (
                    clk["label"] if clk["added"] > 0 else (st_type.get("shortDetail") or clk["label"])
                ),
                "clock_label": clk["label"],
                "minute": clk["minute"],
                "added_minute": clk["added"],
                "remaining_minutes": clk["remaining_minutes"],
                "home_goals": hg,
                "away_goals": ag,
                "home_red": hr,
                "away_red": ar,
            }
        )
    return out


def fetch_espn_live(
    conn: sqlite3.Connection,
    leagues: list[str] | None = None,
    today: date | None = None,
) -> tuple[list[dict], list[str]]:
    """ESPN canli skor tablosundan bugunun canli/yakin maclarini ceker ve DB'deki maclarla esler."""
    global _LAST_ESPN_LIVE_REQ
    today = today or datetime.now(UTC).date()
    cfg = config.settings().get("espn") or {}
    codes = leagues or list(cfg.get("leagues") or espn.LEAGUES)
    items: list[dict] = []
    errors: list[str] = []
    for code in codes:
        if code not in espn.LEAGUES:
            continue
        url = f"{espn.BASE}/{code}/scoreboard?dates={today:%Y%m%d}"
        if _LAST_ESPN_LIVE_REQ > 0:
            delay = ESPN_LIVE_MIN_INTERVAL - (time.monotonic() - _LAST_ESPN_LIVE_REQ)
            if delay > 0:
                time.sleep(delay)
        try:
            resp = requests.get(url, headers=espn.HEADERS, timeout=(6, 12))
            _LAST_ESPN_LIVE_REQ = time.monotonic()
            if not resp.ok:
                if resp.status_code in (403, 429):
                    errors.append(
                        f"ESPN geçici erişim/hız sınırı (HTTP {resp.status_code}) döndürdü; "
                        "kalan ligler atlandı. Birkaç dakika sonra tekrar deneyin."
                    )
                    break
                errors.append(f"ESPN {code}: HTTP {resp.status_code}")
                continue
            board = resp.json()
        except Exception as e:
            _LAST_ESPN_LIVE_REQ = time.monotonic()
            errors.append(f"ESPN {code}: {type(e).__name__}")
            continue
        for ev in parse_espn_events(board, code):
            hid = _resolve_team(conn, ev["home_name"], source="espn")
            aid = _resolve_team(conn, ev["away_name"], source="espn")
            mid = (
                find_duplicate(conn, hid, aid, ev["kickoff_utc"])
                if hid is not None and aid is not None and ev["kickoff_utc"]
                else None
            )
            ev["home_team_id"] = hid
            ev["away_team_id"] = aid
            ev["match_id"] = mid
            # Canli taramadan gelen biten mac skorlarini veritabanina da isle (veri bosa gitmesin)
            if mid is not None and ev["state"] == "post":
                conn.execute(
                    "UPDATE matches SET home_goals = ?, away_goals = ?, status = 'FT'"
                    " WHERE id = ? AND home_goals IS NULL",
                    (int(ev["home_goals"]), int(ev["away_goals"]), mid),
                )
            items.append(ev)
    conn.commit()
    items.sort(key=lambda x: (x["state"] != "in", x["kickoff_utc"]))
    return items, errors


def simulate_live_match(
    conn: sqlite3.Connection,
    home_id: int,
    away_id: int,
    kickoff_utc: str,
    minute: int,
    home_goals: int,
    away_goals: int,
    home_red: int = 0,
    away_red: int = 0,
    match_id: int | None = None,
    match_type: str = "league",
    n: int | None = None,
    save_snapshot: bool = True,
    state: str = "in",
    added_minute: int = 0,
    remaining_minutes: float | None = None,
) -> dict:
    """Mac oncesi beklentilerden baslayarak mevcut canli durum icin kalan sureyi simule eder."""
    cfg = config.settings()["simulation"]
    n_sim = int(n or min(20_000, cfg["n_match"]))
    p, lu = service.predict_full(conn, home_id, away_id, kickoff_utc, match_type == "neutral", match_id)
    worst = max(p.tiers["home"][0], p.tiers["away"][0])
    eff = montecarlo.Effects(lambda_sd=cfg["lambda_sd"][worst])
    if lu.get("applied"):
        values = lineup_adjust.values(conn, kickoff_utc, [home_id, away_id])
        eff.subs = lineup_adjust.sub_multipliers(values, lu["xi"], lu.get("bench", {}))

    eff_rem = remaining_minutes
    if eff_rem is None and state == "in":
        if minute >= 90:
            eff_rem = max(5.0 - max(0, int(added_minute)), 3.0)
        elif minute == 45 and added_minute > 0:
            eff_rem = 45.0 + max(1.0, 3.0 - int(added_minute))

    hg_arr, ag_arr = montecarlo.simulate_live(
        p.lambda_home,
        p.lambda_away,
        minute,
        home_goals,
        away_goals,
        home_red,
        away_red,
        n=n_sim,
        seed=cfg["seed"],
        effects=eff,
        remaining_minutes=eff_rem,
    )
    if (
        minute == 0
        and home_goals == 0
        and away_goals == 0
        and home_red == 0
        and away_red == 0
        and (eff_rem is None or eff_rem >= 90.0)
    ):
        # Mac onu (0. dk, 0-0): service.monte_carlo ile birebir ayni Dixon-Coles tau + kalibrasyon
        m = montecarlo.to_matrix(hg_arr, ag_arr)
        x, y = np.indices(m.shape)
        m *= tau(x, y, np.full(m.shape, p.lambda_home), np.full(m.shape, p.lambda_away), p.rho)
        m = calibration.apply(m / m.sum())
        mk = analytic.markets(m)
        p_home, p_draw, p_away = mk["1x2"]["1"], mk["1x2"]["X"], mk["1x2"]["2"]
        over_under = mk["over_under"]
        p_btts = mk["btts"]["var"]
        top_scores = mk["top_scores"][:10]
        exp_goals = (
            float((m * x).sum()),
            float((m * y).sum()),
        )
    else:
        p_home = float((hg_arr > ag_arr).mean())
        p_draw = float((hg_arr == ag_arr).mean())
        p_away = float((hg_arr < ag_arr).mean())
        tot = hg_arr + ag_arr
        over_under = {
            f"{k}.5": {"alt": float((tot <= k).mean()), "ust": float((tot > k).mean())} for k in range(5)
        }
        p_btts = float(((hg_arr > 0) & (ag_arr > 0)).mean())
        pairs = Counter(zip(hg_arr.tolist(), ag_arr.tolist(), strict=True))
        top_scores = [(i, j, c / n_sim) for (i, j), c in pairs.most_common(10)]
        exp_goals = (float(np.mean(hg_arr)), float(np.mean(ag_arr)))

    clock_label = (
        f"{int(minute)}+{int(added_minute)}'"
        if added_minute > 0
        else ("90+'" if minute >= 90 and state == "in" else f"{int(minute)}'")
    )
    out = {
        "home": service.team_info(conn, home_id),
        "away": service.team_info(conn, away_id),
        "match_id": match_id,
        "minute": int(minute),
        "added_minute": int(added_minute),
        "clock_label": clock_label,
        "remaining_minutes": float(eff_rem) if eff_rem is not None else max(0.0, 90.0 - int(minute)),
        "home_goals": int(home_goals),
        "away_goals": int(away_goals),
        "home_red": int(home_red),
        "away_red": int(away_red),
        "lambda_home": p.lambda_home,
        "lambda_away": p.lambda_away,
        "tiers": p.tiers,
        "1x2": {"1": p_home, "X": p_draw, "2": p_away},
        "double_chance": {
            "1X": p_home + p_draw,
            "12": p_home + p_away,
            "X2": p_draw + p_away,
        },
        "over_under": over_under,
        "btts": {"var": p_btts, "yok": 1.0 - p_btts},
        "exp_goals": exp_goals,
        "top_scores": top_scores,
        "n": n_sim,
    }
    if save_snapshot and match_id is not None:
        now_utc = datetime.now(UTC).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO live_snapshots (match_id, captured_at_utc, minute, home_goals, away_goals,"
            " home_red, away_red, p_home, p_draw, p_away, p_over25, p_btts)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                match_id,
                now_utc,
                int(minute),
                int(home_goals),
                int(away_goals),
                int(home_red),
                int(away_red),
                p_home,
                p_draw,
                p_away,
                over_under["2.5"]["ust"],
                p_btts,
            ),
        )
        conn.commit()
    return out


def snapshots(conn: sqlite3.Connection, match_id: int) -> list[dict]:
    """Bir mac icin kaydedilmis canli olasilik zaman serisi (dakikaya gore sirali)."""
    rows = conn.execute(
        "SELECT captured_at_utc, minute, home_goals, away_goals, home_red, away_red,"
        " p_home, p_draw, p_away, p_over25, p_btts"
        " FROM live_snapshots WHERE match_id = ? ORDER BY minute, id",
        (match_id,),
    ).fetchall()
    return [dict(r) for r in rows]
