"""ESPN (site.api.espn.com, anahtarsiz, kotasiz): 23 lig ve Avrupa kupasinda ilk 11, yedekler ve oyuncu
istatistikleri (bitmis maclar).

Yalnizca bosluklari doldurur, var olan veriyle cakismaz:
- Mac eklenmez; ESPN maci var olan maca (iki takim + 1 gun) baglanir, bulunamazsa atlanir.
- Takim `team_aliases` ile eslenir; emin olunamayan ad baglanmaz, 'eslesmeyen_takim' listesine yazilir.
- Bir takimin o mactaki 11'i baska kaynaktan (API-Football) varsa ESPN o takima dokunmaz.
- Oyuncu takimin kadrosuyla eslenir (Turkce karakter + benzerlik); kadroda yoksa acilir (ingest/backup.py).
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
from matchsim.ingest import backup
from matchsim.ingest.fixtures import find_duplicate
from matchsim.ingest.free_sources import _download, _resolve_team, season_start

log = logging.getLogger("matchsim.espn")

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
# ESPN lig kodu -> API-Football lig kimligi (kodlar 2026-12-12'de tek tarihli istekle dogrulandi)
LEAGUES = {
    "tur.1": 203,
    "tur.2": 204,
    "eng.1": 39,
    "eng.2": 40,
    "esp.1": 140,
    "esp.2": 141,
    "ita.1": 135,
    "ita.2": 136,
    "ger.1": 78,
    "ger.2": 79,
    "fra.1": 61,
    "fra.2": 62,
    "ned.1": 88,
    "por.1": 94,
    "bel.1": 144,
    "sco.1": 179,
    "gre.1": 197,
    "bra.1": 71,
    "usa.1": 253,
    "arg.1": 128,
    "uefa.champions": 2,
    "uefa.europa": 3,
    "uefa.europa.conf": 848,
}
SINGLE_YEAR = {71, 253, 128}  # sezonu takvim yili olan ligler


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


def _player(p: dict) -> dict:
    s = _stats(p)
    return {
        "name": p["athlete"]["displayName"],
        "starter": bool(p.get("starter")),
        "position": position((p.get("position") or {}).get("abbreviation")),
        "number": p.get("jersey"),
        "minutes": minutes(p),
        "goals": s.get("totalGoals"),
        "assists": s.get("goalAssists"),
        "shots": s.get("totalShots"),
        "shots_on_target": s.get("shotsOnTarget"),
        "saves": s.get("saves"),
        "cards": s.get("yellowCards", 0) + s.get("redCards", 0),
        "goals_conceded": s.get("goalsConceded"),
    }


def _store_side(conn: sqlite3.Connection, match_id: int, team_id: int, roster: dict, out: dict) -> None:
    players = [_player(p) for p in roster.get("roster") or []]
    backup.store_team(conn, match_id, team_id, "espn", players, roster.get("formation"), out)


def load_lineups(conn: sqlite3.Connection, today: date | None = None) -> dict:
    """Sezon basindan bugune bitmis maclarin eksik kadro ve istatistiklerini doldurur (gunde bir).

    Gecmis gunlerin fikstur yaniti ve mac ozetleri bir kez indirilir (data/raw/espn); sonraki gunlerde
    yalnizca son 3 gun ve yeni maclar icin istek atilir.
    """
    if not enabled():
        return {}
    today = today or datetime.now(UTC).date()
    out = backup.new_report()
    for code, league in LEAGUES.items():
        season = today.year if league in SINGLE_YEAR else season_start(today)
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
        day = date(season, 1, 1) if league in SINGLE_YEAR else date(season, 7, 1)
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
    return backup.finish(out)
