"""ESPN (site.api.espn.com, anahtarsiz, kotasiz): 42 lig, ulusal kupa ve Avrupa turnuvasinda ilk 11,
yedekler, skorlar ve oyuncu istatistikleri (bitmis maclar).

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
import time
from datetime import UTC, date, datetime, timedelta

from matchsim import config
from matchsim.ingest import backup, control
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
    "aut.1": 218,
    "sui.1": 207,
    "den.1": 119,
    "nor.1": 103,
    "swe.1": 113,
    "cze.1": 345,
    "rou.1": 283,
    "rus.1": 235,
    "ksa.1": 307,
    "mex.1": 262,
    "jpn.1": 98,
    "bra.1": 71,
    "usa.1": 253,
    "arg.1": 128,
    "uefa.champions": 2,
    "uefa.europa": 3,
    "uefa.europa.conf": 848,
    "eng.fa": 45,
    "esp.copa_del_rey": 143,
    "ger.dfb_pokal": 81,
    "ita.coppa_italia": 137,
    "fra.coupe_de_france": 66,
    "conmebol.libertadores": 13,
    "uefa.nations": 5,
    "fifa.world": 1,
}
SINGLE_YEAR = {71, 253, 128, 103, 113, 98, 13, 1}  # sezonu takvim yili olan lig/turnuvalar
LEAGUE_LABELS = {
    "tur.1": "Süper Lig",
    "tur.2": "TFF 1. Lig",
    "eng.1": "Premier League",
    "eng.2": "Championship",
    "esp.1": "La Liga",
    "esp.2": "La Liga 2",
    "ita.1": "Serie A",
    "ita.2": "Serie B",
    "ger.1": "Bundesliga",
    "ger.2": "2. Bundesliga",
    "fra.1": "Ligue 1",
    "fra.2": "Ligue 2",
    "ned.1": "Eredivisie",
    "por.1": "Primeira Liga",
    "bel.1": "Belçika Pro Lig",
    "sco.1": "İskoçya Premiership",
    "aut.1": "Avusturya Bundesliga",
    "sui.1": "İsviçre Süper Ligi",
    "gre.1": "Yunanistan Süper Ligi",
    "den.1": "Danimarka Superliga",
    "nor.1": "Norveç Eliteserien",
    "swe.1": "İsveç Allsvenskan",
    "cze.1": "Çekya 1. Ligi",
    "rou.1": "Romanya Liga 1",
    "rus.1": "Rusya Premier Ligi",
    "ksa.1": "Suudi Pro Lig",
    "mex.1": "Meksika Liga MX",
    "jpn.1": "Japonya J1 League",
    "bra.1": "Brasileirão",
    "usa.1": "MLS",
    "arg.1": "Arjantin Primera",
    "uefa.champions": "Şampiyonlar Ligi",
    "uefa.europa": "Avrupa Ligi",
    "uefa.europa.conf": "Konferans Ligi",
    "eng.fa": "İngiltere FA Cup",
    "esp.copa_del_rey": "İspanya Copa del Rey",
    "ger.dfb_pokal": "Almanya DFB-Pokal",
    "ita.coppa_italia": "İtalya Coppa Italia",
    "fra.coupe_de_france": "Fransa Coupe de France",
    "conmebol.libertadores": "Copa Libertadores",
    "uefa.nations": "UEFA Uluslar Ligi",
    "fifa.world": "FIFA Dünya Kupası",
}
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": "https://www.espn.com/",
}


def enabled() -> bool:
    return bool((config.settings().get("espn") or {}).get("enabled", False))


WINDOW_OPTIONS = (
    "Son 7 gün + gelecek fikstür",
    "Son 30 gün + gelecek fikstür",
    "Son 90 gün",
    "Son 1 yıl",
    "Son 2 yıl",
    "Son 3 yıl",
    "Tüm aktif sezon",
    "Özel gün aralığı",
)


def _date_range(today: date, league: int, cfg: dict) -> tuple[date, date]:
    window = cfg.get("window", "Son 30 gün + gelecek fikstür")
    if window == "Tüm aktif sezon":
        if league in SINGLE_YEAR:
            return date(today.year, 1, 1), date(today.year, 12, 31)
        season = season_start(today)
        return date(season, 7, 1), date(season + 1, 6, 30)
    fixed_days = {
        "Son 90 gün": 90,
        "Son 1 yıl": 365,
        "Son 2 yıl": 730,
        "Son 3 yıl": 1095,
    }
    if window in fixed_days:
        return today - timedelta(days=fixed_days[window]), today
    past = (
        7
        if window == "Son 7 gün + gelecek fikstür"
        else 30
        if window == "Son 30 gün + gelecek fikstür"
        else int(cfg.get("past_days", 30))
    )
    future = (
        int(cfg.get("future_days", 14))
        if ("gelecek fikstür" in window or window == "Özel gün aralığı")
        else 0
    )
    return today - timedelta(days=max(0, past)), today + timedelta(days=max(0, future))


def _request(url: str, cache_name: str, max_age: float | None, conn: sqlite3.Connection) -> str:
    return _download(url, cache_name, max_age, conn, "espn", headers=HEADERS)


def _is_cached_summary(event_id: str | int) -> bool:
    """summary_{event_id}.json yerel disk onbelleginde gecerli JSON olarak hazir mi?"""
    path = config.RAW_DIR / "espn" / f"summary_{event_id}.json"
    if not path.exists():
        return False
    head = path.read_bytes()[:128].lstrip().lower()
    return bool(head) and not head.startswith((b"<html", b"<!doctype"))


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
        "external_id": p["athlete"].get("id"),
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
    started = time.monotonic()
    today = today or datetime.now(UTC).date()
    cfg = config.settings().get("espn") or {}
    out = {
        **backup.new_report(),
        "skor": 0,
        "tarayilan_mac": 0,
        "ag_istegi": 0,
        "hatalar": [],
        "sure_sn": 0.0,
    }
    selected = set(cfg.get("leagues", list(LEAGUES)))
    raw_limit = int(cfg.get("batch_limit", 20))
    limit = 10**9 if raw_limit <= 0 else raw_limit
    details = cfg.get("details", "lineup_stats") == "lineup_stats"
    for code, league in LEAGUES.items():
        if control.should_stop():
            break
        if code not in selected:
            continue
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
        start, end = _date_range(today, league, cfg)
        # Zaten hem skoru hem 2 takimin kadrosu tamamlanmis eski gunleri tekrar okuma (hizli artimli tarama)
        if details:
            day_rows = conn.execute(
                """SELECT DISTINCT substr(m.kickoff_utc, 1, 10)
                   FROM matches m
                   WHERE m.competition = ?
                     AND m.kickoff_utc >= ? AND m.kickoff_utc < ?
                     AND (
                         m.home_goals IS NULL
                         OR (SELECT count(DISTINCT l.team_id) FROM lineups l WHERE l.match_id = m.id) < 2
                     )""",
                (league, start.isoformat(), (end + timedelta(days=1)).isoformat()),
            ).fetchall()
        else:
            day_rows = conn.execute(
                """SELECT DISTINCT substr(m.kickoff_utc, 1, 10)
                   FROM matches m
                   WHERE m.competition = ?
                     AND m.kickoff_utc >= ? AND m.kickoff_utc < ?
                     AND m.home_goals IS NULL""",
                (league, start.isoformat(), (end + timedelta(days=1)).isoformat()),
            ).fetchall()
        days = sorted({date.fromisoformat(r[0]) for r in day_rows if r[0]}, reverse=True)
        for day in days:
            if control.should_stop():
                break
            recent = (today - day).days <= 3
            board_cache = config.RAW_DIR / "espn" / f"{code}_{day:%Y%m%d}.json"
            if out["ag_istegi"] >= limit and not board_cache.exists():
                continue
            try:
                board = json.loads(
                    _request(
                        f"{BASE}/{code}/scoreboard?dates={day:%Y%m%d}",
                        f"{code}_{day:%Y%m%d}.json",
                        6 if recent else None,
                        conn,
                    )
                    or "{}"
                )
            except Exception as e:
                msg = f"ESPN {code} {day}: {type(e).__name__}: {e}"
                out["hatalar"].append(msg)
                if any(tok in str(e) for tok in ("403", "429", "Access Denied", "Forbidden")):
                    out["hatalar"].append(
                        "ESPN erişim/hız sınırı (403/429) döndürdü; kalan ligler durduruldu."
                    )
                    conn.commit()
                    out["sure_sn"] = round(time.monotonic() - started, 2)
                    return backup.finish(out)
                continue
            for ev in board.get("events") or []:
                if control.should_stop():
                    break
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
                completed = ev.get("status", {}).get("type", {}).get("completed")
                # Biten macin eksik skorunu kadro/limit kosuluna bakmadan her zaman kaydet
                if completed:
                    scores = {c["homeAway"]: c.get("score") for c in ev["competitions"][0]["competitors"]}
                    try:
                        hg, ag = int(scores["home"]), int(scores["away"])
                    except (TypeError, ValueError, KeyError):
                        hg = ag = None
                    if hg is not None and ag is not None:
                        cur = conn.execute(
                            "UPDATE matches SET home_goals = ?, away_goals = ?, status = 'FT'"
                            " WHERE id = ? AND home_goals IS NULL",
                            (hg, ag, match_id),
                        )
                        if cur.rowcount:
                            out["skor"] += 1
                            conn.commit()
                wanted = backup.wanted(conn, match_id, (ids["home"], ids["away"]), "espn")
                if not details or not completed or not wanted:
                    continue
                summary_cached = _is_cached_summary(ev["id"])
                if not summary_cached and out["ag_istegi"] >= limit:
                    continue
                out["tarayilan_mac"] += 1
                if not summary_cached:
                    out["ag_istegi"] += 1
                if conn.in_transaction:
                    conn.commit()  # ag istegi beklenirken SQLite yazma kilidi tutulmasin
                try:
                    summary = json.loads(
                        _request(
                            f"{BASE}/{code}/summary?event={ev['id']}",
                            f"summary_{ev['id']}.json",
                            None,
                            conn,
                        )
                        or "{}"
                    )
                except Exception as e:
                    out["hatalar"].append(f"ESPN {code} mac {ev['id']}: {type(e).__name__}: {e}")
                    if any(tok in str(e) for tok in ("403", "429", "Access Denied", "Forbidden")):
                        out["hatalar"].append(
                            "ESPN erişim/hız sınırı (403/429) döndürdü; kalan maçlar durduruldu."
                        )
                        conn.commit()
                        out["sure_sn"] = round(time.monotonic() - started, 2)
                        return backup.finish(out)
                    continue
                for roster in summary.get("rosters") or []:
                    team_id = ids.get(roster.get("homeAway"))
                    if team_id is not None:
                        _store_side(conn, match_id, team_id, roster, out)
                conn.commit()
        conn.commit()
    conn.commit()
    out["sure_sn"] = round(time.monotonic() - started, 2)
    return backup.finish(out)
