"""ESPN (site.api.espn.com, anahtarsiz, kotasiz): Super Lig ilk 11'i, yedekler ve oyuncu istatistikleri.

Yalnizca bosluklari doldurur, var olan veriyle cakismaz:
- Mac eklenmez; ESPN maci var olan maca (iki takim + 1 gun) baglanir, bulunamazsa atlanir.
- Takim `team_aliases` ile eslenir; emin olunamayan ad baglanmaz, 'eslesmeyen_takim' listesine yazilir.
- Bir takimin o mactaki 11'i baska kaynaktan (API-Football) varsa ESPN o takima dokunmaz.
- Oyuncu yalnizca o takimin kadrosuna karsi eslenir (Turkce karakter + benzerlik); yeni oyuncu acilmaz.
  11 oyuncunun hepsi tek tek eslenmezse o takimin kadrosu ve istatistigi yazilmaz (yarim 11 yok).
- Satirlar source='espn' ile yazilir: gerekirse tek seferde silinir.
soccerdata'nin ESPN.read_lineup'i Super Lig'de calismiyor (yanitta boxscore.form yok, 2026-12-12 olculdu);
ayni adreslere dogrudan istek atilir.
"""

import json
import logging
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta

from matchsim import config
from matchsim.features import lineup_editor
from matchsim.ingest.fixtures import find_duplicate
from matchsim.ingest.free_sources import _download, _resolve_team, season_start

log = logging.getLogger("matchsim.espn")

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
LEAGUES = {"tur.1": 203}  # ESPN lig kodu -> API-Football lig kimligi (Super Lig)


def enabled() -> bool:
    return bool((config.settings().get("espn") or {}).get("enabled", False))


def position(abbr: str | None) -> str | None:
    """ESPN mevki kisaltmasi (G, CD-L, LB, DM, AM-R, F ...) -> GK/DF/MF/FW; yedek (SUB) -> None."""
    a = (abbr or "").upper()
    if not a or a == "SUB":
        return None
    if a == "G":
        return "GK"
    if a.startswith(("CD", "CB", "SW")) or a in {"D", "LB", "RB", "LWB", "RWB"}:
        return "DF"
    if a.startswith(("F", "CF", "ST", "LF", "RF")) or a in {"LW", "RW"}:
        return "FW"
    return "MF"


def _minute(play: dict) -> int:
    """'45'' -> 45, '90'+3'' -> 93."""
    return sum(int(x) for x in re.findall(r"\d{1,3}", play.get("clock", {}).get("displayValue", "")))


def minutes(p: dict) -> int:
    if not p.get("starter") and not p.get("subbedIn"):
        return 0
    subs = [e for e in p.get("plays") or [] if e.get("substitution")]
    start = _minute(subs[0]) if p.get("subbedIn") and subs else 0
    end = _minute(subs[-1]) if p.get("subbedOut") and subs else 90
    return max(end - start, 1)


def _stats(p: dict) -> dict:
    return {s["name"]: int(s.get("value") or 0) for s in p.get("stats") or []}


def _store_side(conn: sqlite3.Connection, match_id: int, team_id: int, roster: dict, out: dict) -> None:
    has = lambda t: conn.execute(  # noqa: E731
        f"SELECT 1 FROM {t} WHERE match_id = ? AND team_id = ? LIMIT 1", (match_id, team_id)
    ).fetchone()
    if has("lineups"):
        return  # 11 baska kaynaktan var: dokunma
    players = roster.get("roster") or []
    squad = lineup_editor.squad(conn, team_id)
    names = [p["athlete"]["displayName"] for p in players]
    found = lineup_editor.match_text("\n".join(names), squad) if squad and names else []
    by_name = {r["input"]: r["player"] for r in found if r["status"] == "ok"}
    starters = [p for p in players if p.get("starter")]
    ids = [by_name.get(p["athlete"]["displayName"].strip(" .-\t"), {}) for p in starters]
    pids = [x.get("player_id") for x in ids]
    if len(starters) != 11 or None in pids or len(set(pids)) != 11:
        out["eslesmeyen_oyuncu"] += [
            p["athlete"]["displayName"] for p, i in zip(starters, pids, strict=True) if i is None
        ]
        out["atlanan_kadro"] += 1
        return
    fetched = datetime.now(UTC).isoformat(timespec="seconds")
    write_stats = not has("player_match_stats")
    used = set()
    for p in players:
        hit = by_name.get(p["athlete"]["displayName"].strip(" .-\t"))
        if not hit or hit["player_id"] in used:
            continue
        pid, pos = hit["player_id"], position((p.get("position") or {}).get("abbreviation"))
        used.add(pid)
        conn.execute(
            "INSERT OR IGNORE INTO lineups (match_id, team_id, player_id, is_starter, position, source,"
            " fetched_at_utc, number, formation) VALUES (?, ?, ?, ?, ?, 'espn', ?, ?, ?)",
            (
                match_id,
                team_id,
                pid,
                int(bool(p.get("starter"))),
                pos,
                fetched,
                p.get("jersey"),
                roster.get("formation"),
            ),
        )
        mins = minutes(p)
        if write_stats and mins > 0:
            s = _stats(p)
            conn.execute(
                "INSERT OR IGNORE INTO player_match_stats (match_id, player_id, minutes, goals, assists,"
                " shots, shots_on_target, saves, cards, goals_conceded, position, substitute, team_id,"
                " source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'espn')",
                (
                    match_id,
                    pid,
                    mins,
                    s.get("totalGoals"),
                    s.get("goalAssists"),
                    s.get("totalShots"),
                    s.get("shotsOnTarget"),
                    s.get("saves"),
                    s.get("yellowCards", 0) + s.get("redCards", 0),
                    s.get("goalsConceded"),
                    pos or hit.get("position"),
                    int(not p.get("starter")),
                    team_id,
                ),
            )
            out["istatistik"] += 1
    out["kadro"] += 1


def load_lineups(conn: sqlite3.Connection, today: date | None = None) -> dict:
    """Sezon basindan bugune bitmis maclarin eksik kadro ve istatistiklerini doldurur (gunde bir).

    Gecmis gunlerin fikstur yaniti ve mac ozetleri bir kez indirilir (data/raw/espn); sonraki gunlerde
    yalnizca son 3 gun ve yeni maclar icin istek atilir.
    """
    if not enabled():
        return {}
    today = today or datetime.now(UTC).date()
    out = {"kadro": 0, "istatistik": 0, "atlanan_kadro": 0, "eslesmeyen_takim": [], "eslesmeyen_oyuncu": []}
    for code, league in LEAGUES.items():
        season = season_start(today)
        teams = [
            t
            for (t,) in conn.execute(
                "SELECT home_team_id FROM matches WHERE competition = ? AND season = ?"
                " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season = ?",
                (league, season, league, season),
            )
        ]
        if not teams:
            continue
        day = date(season, 7, 1)
        while day <= today:
            recent = (today - day).days <= 3
            board = json.loads(
                _download(
                    f"{BASE}/{code}/scoreboard?dates={day:%Y%m%d}",
                    f"{code}_{day:%Y%m%d}.json",
                    6 if recent else None,
                    conn,
                    "espn",
                )
                or "{}"
            )
            day += timedelta(days=1)
            for ev in board.get("events") or []:
                if not ev.get("status", {}).get("type", {}).get("completed"):
                    continue
                comp = {c["homeAway"]: c["team"]["displayName"] for c in ev["competitions"][0]["competitors"]}
                ids = {side: _resolve_team(conn, name, teams, source="espn") for side, name in comp.items()}
                if None in ids.values():
                    out["eslesmeyen_takim"] += [comp[s] for s, i in ids.items() if i is None]
                    continue
                match_id = find_duplicate(
                    conn, ids["home"], ids["away"], ev["date"].replace("Z", ":00+00:00")
                )
                if match_id is None:
                    continue
                summary = json.loads(
                    _download(
                        f"{BASE}/{code}/summary?event={ev['id']}",
                        f"summary_{ev['id']}.json",
                        None,
                        conn,
                        "espn",
                    )
                    or "{}"
                )
                for roster in summary.get("rosters") or []:
                    team_id = ids.get(roster.get("homeAway"))
                    if team_id is not None:
                        _store_side(conn, match_id, team_id, roster, out)
                conn.commit()
    out["eslesmeyen_takim"] = sorted(set(out["eslesmeyen_takim"]))
    out["eslesmeyen_oyuncu"] = sorted(set(out["eslesmeyen_oyuncu"]))
    return out
