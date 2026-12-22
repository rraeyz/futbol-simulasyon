"""Sportmonks Football API v3 veri toplayicisi (47 lig: skor, fikstur, gercek mac/oyuncu xG, resmi 11).

Canli API dogrulamasi (2026-12-15, Sportmonks v3):
- xgfixture: type_id=5304 (EXPECTED_GOALS)
- statistics: type_id=86 (SHOTS_ON_TARGET), 83 (REDCARDS), 85 (YELLOWRED_CARDS)
- lineups: type_id=11 (ilk 11), 12 (yedek); position_id={24:GK, 25:DF, 26:MF, 27:FW}
- lineups.details: 119 (minutes), 52 (goals), 79 (assists), 42 (shots), 86 (sot), 5304 (xg),
  57 (saves), 88/1535 (goals_conceded), 118 (rating), 84 (yellow), 83/85 (red)
- fixtures/between/{start}/{end} en fazla 100 gunluk pencere kabul eder -> 90 gunluk bloklarla cekilir.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import requests

from matchsim import config
from matchsim.db import aliases, repo
from matchsim.ingest import backup, control
from matchsim.ingest.free_sources import _resolve_team

log = logging.getLogger("matchsim.sportmonks")

BASE = "https://api.sportmonks.com/v3/football"
INCLUDE = (
    "participants;scores;state;statistics;xGFixture;lineups.details;lineups.player;formations;round;metadata"
)

# Sportmonks league_id -> (uygulama competition_id, ulke, Turkce etiket)
LEAGUES: dict[int, tuple[int, str, str]] = {
    # Turkiye
    600: (203, "Turkey", "Süper Lig"),
    603: (204, "Turkey", "TFF 1. Lig"),
    # Buyuk 5 + 2. ligleri
    8: (39, "England", "Premier League"),
    9: (40, "England", "Championship"),
    564: (140, "Spain", "La Liga"),
    567: (141, "Spain", "La Liga 2"),
    384: (135, "Italy", "Serie A"),
    387: (136, "Italy", "Serie B"),
    82: (78, "Germany", "Bundesliga"),
    85: (79, "Germany", "2. Bundesliga"),
    301: (61, "France", "Ligue 1"),
    304: (62, "France", "Ligue 2"),
    # UEFA Kupalari
    2: (2, "World", "UEFA Champions League"),
    5: (3, "World", "UEFA Europa League"),
    2286: (848, "World", "UEFA Europa Conference League"),
    # Avrupa (mevcut ligler)
    72: (88, "Netherlands", "Eredivisie"),
    462: (94, "Portugal", "Primeira Liga"),
    208: (144, "Belgium", "Jupiler Pro League"),
    501: (179, "Scotland", "Premiership"),
    325: (197, "Greece", "Super League 1"),
    181: (218, "Austria", "Bundesliga (Avusturya)"),
    591: (207, "Switzerland", "Super League (İsviçre)"),
    271: (119, "Denmark", "Superliga"),
    444: (103, "Norway", "Eliteserien"),
    573: (113, "Sweden", "Allsvenskan"),
    262: (345, "Czech Republic", "Chance Liga"),
    453: (106, "Poland", "Ekstraklasa"),
    474: (283, "Romania", "Liga I"),
    486: (235, "Russia", "Premier League (Rusya)"),
    292: (244, "Finland", "Veikkausliiga"),
    360: (357, "Ireland", "Premier Division (İrlanda)"),
    # Avrupa (ESPN'de eksik 10 ust lig)
    531: (286, "Serbia", "Super Liga (Sırbistan)"),
    244: (210, "Croatia", "1. HNL (Hırvatistan)"),
    609: (333, "Ukraine", "Premier League (Ukrayna)"),
    372: (383, "Israel", "Ligat ha'Al (İsrail)"),
    253: (318, "Cyprus", "1. Division (Kıbrıs)"),
    334: (271, "Hungary", "NB I (Macaristan)"),
    540: (332, "Slovakia", "Niké Liga (Slovakya)"),
    555: (373, "Slovenia", "1. SNL (Slovenya)"),
    229: (172, "Bulgaria", "First League (Bulgaristan)"),
    190: (419, "Azerbaijan", "Premier League (Azerbaycan)"),
    # Avrupa disi
    648: (71, "Brazil", "Serie A (Brezilya)"),
    636: (128, "Argentina", "Liga Profesional Argentina"),
    779: (253, "USA", "Major League Soccer"),
    743: (262, "Mexico", "Liga MX"),
    968: (98, "Japan", "J1 League"),
    944: (307, "Saudi Arabia", "Pro League"),
    # Buyuk kulup kupalari (15)
    606: (206, "Turkey", "Türkiye Kupası"),
    1403: (551, "Turkey", "Türkiye Süper Kupa"),
    24: (45, "England", "İngiltere FA Cup"),
    27: (48, "England", "İngiltere Carabao Cup"),
    570: (143, "Spain", "İspanya Copa del Rey"),
    109: (81, "Germany", "Almanya DFB-Pokal"),
    390: (137, "Italy", "İtalya Coppa Italia"),
    307: (66, "France", "Fransa Coupe de France"),
    78: (90, "Netherlands", "Hollanda KNVB Beker"),
    468: (96, "Portugal", "Portekiz Taça de Portugal"),
    214: (147, "Belgium", "Belçika Kupası"),
    507: (181, "Scotland", "İskoçya Kupası"),
    1328: (531, "World", "UEFA Süper Kupa"),
    1122: (13, "World", "Copa Libertadores"),
    1116: (11, "World", "Copa Sudamericana"),
    # Uluslararasi milli turnuvalar (9)
    732: (1, "World", "FIFA Dünya Kupası"),
    1326: (4, "World", "UEFA Avrupa Şampiyonası (EURO)"),
    1538: (5, "World", "UEFA Uluslar Ligi"),
    1325: (960, "World", "EURO Elemeleri"),
    720: (32, "World", "Dünya Kupası Elemeleri (Avrupa)"),
    726: (34, "World", "Dünya Kupası Elemeleri (Güney Amerika)"),
    1114: (9, "World", "Copa América"),
    1117: (6, "World", "Afrika Uluslar Kupası (AFCON)"),
    1105: (7, "World", "Asya Kupası (AFC)"),
}

TOP_SM_IDS = [600, 603, 8, 564, 384, 82, 301, 2, 5, 2286]
MISSING_EURO_SM_IDS = [531, 244, 609, 372, 253, 334, 540, 555, 229, 190]
CUPS_SM_IDS = [606, 1403, 24, 27, 570, 109, 390, 307, 78, 468, 214, 507, 1328, 1122, 1116]
INTL_SM_IDS = [732, 1326, 1538, 1325, 720, 726, 1114, 1117, 1105]
NATIONAL_SM_IDS = set(INTL_SM_IDS)

WINDOW_OPTIONS = (
    "Son 14 gün + gelecek fikstür",
    "Son 30 gün + gelecek fikstür",
    "Son 1 yıl + gelecek fikstür",
    "Son 2 yıl + gelecek fikstür",
    "Son 3 yıl + gelecek fikstür",
)
_WINDOW_DAYS = {
    "Son 14 gün + gelecek fikstür": 14,
    "Son 30 gün + gelecek fikstür": 30,
    "Son 1 yıl + gelecek fikstür": 365,
    "Son 2 yıl + gelecek fikstür": 730,
    "Son 3 yıl + gelecek fikstür": 1095,
}

POSITION_MAP = {24: "GK", 25: "DF", 26: "MF", 27: "FW"}
FINISHED_STATES = {"FT", "AET", "FT_PEN"}
UPCOMING_STATES = {"NS", "TBA"}


def _cfg() -> dict:
    return config.settings().get("sportmonks") or {}


def enabled() -> bool:
    return bool(_cfg().get("enabled", True))


def configured_leagues() -> list[int]:
    raw = _cfg().get("leagues")
    if isinstance(raw, list) and raw:
        valid = [int(x) for x in raw if int(x) in LEAGUES]
        if valid:
            return valid
    return list(LEAGUES)


def _chunk_cache_path() -> Path:
    return config.DATA_DIR / "sportmonks_chunks.json"


def _load_done_chunks() -> set[str]:
    p = _chunk_cache_path()
    if not p.exists():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()


def _save_done_chunks(done: set[str]) -> None:
    p = _chunk_cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sorted(done), ensure_ascii=False), encoding="utf-8")


def _to_iso_utc(starting_at: str | None) -> str | None:
    if not starting_at:
        return None
    s = str(starting_at).strip().replace(" ", "T")
    if "+" not in s and not s.endswith("Z"):
        s += "+00:00"
    elif s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s).astimezone(UTC).isoformat(timespec="seconds")
    except ValueError:
        return None


def _season_year(kickoff_utc: str, comp_id: int) -> int:
    dt = datetime.fromisoformat(kickoff_utc)
    if comp_id in (71, 128, 253, 103, 113, 98, 244, 357, 11, 13, 1, 4, 6, 7, 9):
        return dt.year
    return dt.year if dt.month >= 7 else dt.year - 1


def _num(val) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def parse_fixture(fx: dict) -> dict | None:
    """Sportmonks v3 mac JSON'unu uygulama ic yapisina cevirir (saf fonksiyon)."""
    sm_lid = fx.get("league_id")
    if sm_lid not in LEAGUES:
        return None
    comp_id, country, league_label = LEAGUES[sm_lid]
    ko = _to_iso_utc(fx.get("starting_at"))
    if not ko:
        return None

    home_p = away_p = None
    for part in fx.get("participants") or []:
        loc = (part.get("meta") or {}).get("location")
        if loc == "home":
            home_p = part
        elif loc == "away":
            away_p = part
    if not home_p or not away_p:
        return None

    state = (fx.get("state") or {}).get("developer_name") or ""
    if state in FINISHED_STATES:
        status = "FT" if state == "FT" else "AET" if state == "AET" else "PEN"
    elif state in UPCOMING_STATES:
        status = "NS"
    else:
        status = state or "NS"

    hg = ag = hht = aht = None
    for sc in fx.get("scores") or []:
        desc = sc.get("description")
        info = sc.get("score") or {}
        who = info.get("participant")
        goals = info.get("goals")
        if goals is None:
            continue
        if desc == "CURRENT":
            if who == "home":
                hg = int(goals)
            elif who == "away":
                ag = int(goals)
        elif desc == "1ST_HALF":
            if who == "home":
                hht = int(goals)
            elif who == "away":
                aht = int(goals)

    hxg = axg = None
    for xg_row in fx.get("xgfixture") or []:
        if xg_row.get("type_id") != 5304:
            continue
        val = _num((xg_row.get("data") or {}).get("value"))
        if val is None:
            continue
        if xg_row.get("location") == "home":
            hxg = val
        elif xg_row.get("location") == "away":
            axg = val

    hsot = asot = None
    hred = ared = 0
    has_red_stat = False
    for st_row in fx.get("statistics") or []:
        tid = st_row.get("type_id")
        loc = st_row.get("location")
        val = _num((st_row.get("data") or {}).get("value"))
        if val is None:
            continue
        if tid == 86:
            if loc == "home":
                hsot = int(val)
            elif loc == "away":
                asot = int(val)
        elif tid in (83, 85):
            has_red_stat = True
            if loc == "home":
                hred += int(val)
            elif loc == "away":
                ared += int(val)

    formations: dict[str, str | None] = {"home": None, "away": None}
    for fm in fx.get("formations") or []:
        loc = fm.get("location")
        if loc in formations and fm.get("formation"):
            formations[loc] = str(fm["formation"])

    home_sm_id, away_sm_id = home_p.get("id"), away_p.get("id")
    players_by_side: dict[str, list[dict]] = {"home": [], "away": []}
    for lu in fx.get("lineups") or []:
        ltype = lu.get("type_id")
        if ltype not in (11, 12):
            continue
        tid = lu.get("team_id")
        side = "home" if tid == home_sm_id else "away" if tid == away_sm_id else None
        if side is None:
            continue
        name = (lu.get("player_name") or "").strip()
        if not name:
            continue
        pos = POSITION_MAP.get(lu.get("position_id"))
        det: dict[int, float] = {}
        for d in lu.get("details") or []:
            v = _num((d.get("data") or {}).get("value"))
            if v is not None and d.get("type_id") is not None:
                det[int(d["type_id"])] = v

        yellow = int(det.get(84, 0))
        red = int(det.get(83, 0) + det.get(85, 0))
        cards = (yellow + red) if (84 in det or 83 in det or 85 in det) else None
        gc_val = det.get(1535) if (pos == "GK" and 1535 in det) else det.get(88)
        pl_obj = lu.get("player") if isinstance(lu.get("player"), dict) else {}
        photo_url = pl_obj.get("image_path") if isinstance(pl_obj.get("image_path"), str) else None
        sm_pid = lu.get("player_id") or pl_obj.get("id")
        players_by_side[side].append(
            {
                "name": name,
                "sportmonks_id": int(sm_pid) if sm_pid is not None else None,
                "photo_url": photo_url,
                "starter": ltype == 11,
                "position": pos,
                "number": lu.get("jersey_number"),
                "minutes": (
                    int(det[119])
                    if 119 in det
                    else (90 if ltype == 11 and status in ("FT", "AET", "PEN") else None)
                ),
                "goals": int(det[52]) if 52 in det else 0,
                "assists": int(det[79]) if 79 in det else 0,
                "shots": int(det[42]) if 42 in det else None,
                "shots_on_target": int(det[86]) if 86 in det else None,
                "xg": float(det[5304]) if 5304 in det else None,
                "saves": int(det[57]) if 57 in det else None,
                "cards": cards,
                "goals_conceded": int(gc_val) if gc_val is not None else None,
                "rating": float(det[118]) if 118 in det else None,
            }
        )

    # Sportmonks bazi eleme/eski maclarda rakip 11'ini position=None olarak kopyalayabiliyor: engelle
    h_st = [p for p in players_by_side["home"] if p.get("starter")]
    a_st = [p for p in players_by_side["away"] if p.get("starter")]
    if h_st and a_st:
        h_names = {p["name"].lower() for p in h_st}
        a_names = {p["name"].lower() for p in a_st}
        if len(h_names & a_names) >= 5:
            h_null = sum(1 for p in h_st if p.get("position") is None)
            a_null = sum(1 for p in a_st if p.get("position") is None)
            if h_null > a_null:
                players_by_side["home"] = [p for p in players_by_side["home"] if not p.get("starter")]
            elif a_null > h_null:
                players_by_side["away"] = [p for p in players_by_side["away"] if not p.get("starter")]

    rnd = fx.get("round")
    round_name = f"Round {rnd['name']}" if isinstance(rnd, dict) and rnd.get("name") else None

    return {
        "sm_id": fx.get("id"),
        "sm_league_id": sm_lid,
        "is_national": sm_lid in NATIONAL_SM_IDS,
        "comp_id": comp_id,
        "country": country,
        "league_label": league_label,
        "season": _season_year(ko, comp_id),
        "round": round_name,
        "kickoff_utc": ko,
        "confirmed": any(
            m.get("type_id") == 572 and (m.get("values") or {}).get("confirmed") is True
            for m in fx.get("metadata") or []
        ),
        "status": status,
        "home_name": str(home_p.get("name") or "").strip(),
        "away_name": str(away_p.get("name") or "").strip(),
        "home_logo": home_p.get("image_path") if isinstance(home_p.get("image_path"), str) else None,
        "away_logo": away_p.get("image_path") if isinstance(away_p.get("image_path"), str) else None,
        "home_goals": hg if status in ("FT", "AET", "PEN") else None,
        "away_goals": ag if status in ("FT", "AET", "PEN") else None,
        "home_ht": hht,
        "away_ht": aht,
        "home_xg": hxg,
        "away_xg": axg,
        "home_sot": hsot,
        "away_sot": asot,
        "home_red": hred if has_red_stat else None,
        "away_red": ared if has_red_stat else None,
        "formations": formations,
        "players": players_by_side,
    }


def _league_teams(conn: sqlite3.Connection, comp_id: int, cache: dict[int, list[int]]) -> list[int]:
    if comp_id not in cache:
        rows = conn.execute(
            "SELECT DISTINCT t FROM ("
            "  SELECT home_team_id AS t FROM matches WHERE competition = ?"
            "  UNION SELECT away_team_id AS t FROM matches WHERE competition = ?"
            ")",
            (comp_id, comp_id),
        ).fetchall()
        cache[comp_id] = [int(r[0]) for r in rows]
    return cache[comp_id]


def _upsert_team(
    conn: sqlite3.Connection,
    name: str,
    comp_id: int,
    country: str,
    cache: dict[int, list[int]],
    is_national: bool = False,
) -> int:
    if is_national:
        if -1 not in cache:
            cache[-1] = [int(r[0]) for r in conn.execute("SELECT id FROM teams WHERE national = 1")]
        nat_cands = cache[-1]
        tid = _resolve_team(conn, name, nat_cands or None, source="sportmonks", country=None)
        if tid is not None:
            if tid not in nat_cands:
                nat_cands.append(tid)
            return tid
        cur = conn.execute("INSERT INTO teams (name, country, national) VALUES (?, NULL, 1)", (name,))
        tid = int(cur.lastrowid)
        aliases.add(conn, tid, "sportmonks", name)
        nat_cands.append(tid)
        return tid

    cands = _league_teams(conn, comp_id, cache)
    team_country = None if country == "World" else country
    # Yerel kupalarda (henuz kupa maci yoksa) ayni ulkenin kulup takimlari aday havuzuna alinir
    if not cands and team_country:
        country_cands = [
            int(r[0])
            for r in conn.execute("SELECT id FROM teams WHERE national = 0 AND country = ?", (team_country,))
        ]
        tid = _resolve_team(conn, name, country_cands or None, source="sportmonks", country=team_country)
        if tid is not None:
            cands.append(tid)
            return tid
    tid = _resolve_team(conn, name, cands or None, source="sportmonks", country=team_country)
    if tid is not None:
        if tid not in cands:
            cands.append(tid)
        return tid
    # Ulke genelinde kesin eslesme dene (yeni lige eklenen mevcut takimlar, or. Crvena Zvezda)
    if cands:
        tid = _resolve_team(conn, name, None, source="sportmonks", country=team_country)
        if tid is not None:
            cands.append(tid)
            return tid
    cur = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES (?, ?, 0)",
        (name, team_country),
    )
    tid = int(cur.lastrowid)
    aliases.add(conn, tid, "sportmonks", name)
    cands.append(tid)
    return tid


def _store_fixture(
    conn: sqlite3.Connection,
    parsed: dict,
    out: dict,
    team_cache: dict[int, list[int]],
    ensured_leagues: set[int],
) -> None:
    comp_id = parsed["comp_id"]
    if comp_id not in ensured_leagues:
        conn.execute(
            "INSERT OR IGNORE INTO leagues (id, name, country) VALUES (?, ?, ?)",
            (comp_id, parsed["league_label"], parsed["country"]),
        )
        ensured_leagues.add(comp_id)

    is_nat = bool(parsed.get("is_national"))
    hid = _upsert_team(conn, parsed["home_name"], comp_id, parsed["country"], team_cache, is_national=is_nat)
    aid = _upsert_team(conn, parsed["away_name"], comp_id, parsed["country"], team_cache, is_national=is_nat)
    if hid == aid:
        out["eslesmeyen_takim"].extend([parsed["home_name"], parsed["away_name"]])
        return
    if parsed.get("home_logo"):
        conn.execute(
            "UPDATE teams SET logo_url = coalesce(logo_url, ?) WHERE id = ?", (parsed["home_logo"], hid)
        )
    if parsed.get("away_logo"):
        conn.execute(
            "UPDATE teams SET logo_url = coalesce(logo_url, ?) WHERE id = ?", (parsed["away_logo"], aid)
        )

    row = conn.execute(
        "SELECT id, home_goals, away_goals, home_ht, away_ht, home_sot, away_sot, home_red, away_red"
        " FROM matches"
        " WHERE competition = ? AND home_team_id = ? AND away_team_id = ?"
        " AND abs(julianday(kickoff_utc) - julianday(?)) <= 1.5"
        " LIMIT 1",
        (comp_id, hid, aid, parsed["kickoff_utc"]),
    ).fetchone()

    if row is None:
        cur = conn.execute(
            "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id, away_team_id,"
            " neutral, status, home_goals, away_goals, home_ht, away_ht, home_sot, away_sot,"
            " home_red, away_red, source)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sportmonks')",
            (
                comp_id,
                parsed["season"],
                parsed["round"],
                parsed["kickoff_utc"],
                hid,
                aid,
                parsed["status"],
                parsed["home_goals"],
                parsed["away_goals"],
                parsed["home_ht"],
                parsed["away_ht"],
                parsed["home_sot"],
                parsed["away_sot"],
                parsed["home_red"],
                parsed["away_red"],
            ),
        )
        match_id = int(cur.lastrowid)
        out["yeni_mac"] += 1
    else:
        match_id = int(row[0])
        if parsed["home_goals"] is not None:
            conn.execute(
                "UPDATE matches SET"
                " status = CASE WHEN home_goals IS NULL THEN ? ELSE status END,"
                " home_goals = coalesce(home_goals, ?),"
                " away_goals = coalesce(away_goals, ?),"
                " home_ht = coalesce(home_ht, ?),"
                " away_ht = coalesce(away_ht, ?),"
                " home_sot = coalesce(home_sot, ?),"
                " away_sot = coalesce(away_sot, ?),"
                " home_red = coalesce(home_red, ?),"
                " away_red = coalesce(away_red, ?)"
                " WHERE id = ?",
                (
                    parsed["status"],
                    parsed["home_goals"],
                    parsed["away_goals"],
                    parsed["home_ht"],
                    parsed["away_ht"],
                    parsed["home_sot"],
                    parsed["away_sot"],
                    parsed["home_red"],
                    parsed["away_red"],
                    match_id,
                ),
            )
            if row[1] is None:
                out["guncellenen_skor"] += 1

    if parsed["home_xg"] is not None and parsed["away_xg"] is not None:
        if repo.set_xg(conn, match_id, parsed["home_xg"], parsed["away_xg"], source="sportmonks"):
            out["xg"] += 1

    if (
        parsed["status"] == "NS"
        and parsed.get("confirmed")
        and parsed["kickoff_utc"] > datetime.now(UTC).isoformat()
    ):
        from matchsim.db import prematch

        for side, tid in (("home", hid), ("away", aid)):
            players = [pl | {"minutes": None} for pl in parsed["players"].get(side) or []]
            if players and backup.store_team(
                conn, match_id, tid, "sportmonks_pre", players, parsed["formations"].get(side), out
            ):
                prematch.capture(conn, match_id, tid, "sportmonks_pre")

    if parsed["home_goals"] is not None:
        for side, tid in (("home", hid), ("away", aid)):
            pls = parsed["players"].get(side) or []
            if pls:
                backup.store_team(
                    conn,
                    match_id,
                    tid,
                    "sportmonks",
                    pls,
                    parsed["formations"].get(side),
                    out,
                )


def _date_chunks(start: date, end: date, step_days: int = 90) -> list[tuple[date, date]]:
    chunks = []
    cur = start
    while cur <= end:
        nxt = min(cur + timedelta(days=step_days - 1), end)
        chunks.append((cur, nxt))
        cur = nxt + timedelta(days=1)
    return chunks


def load(
    conn: sqlite3.Connection,
    *,
    leagues: list[int] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    force: bool = False,
    progress=None,
) -> dict:
    """Sportmonks v3'ten secili liglerin mac, xG ve kadro verilerini parcali olarak ceker."""
    tok = config.env("SPORTMONKS_KEY")
    if not tok:
        return {}
    if start_date is None and not enabled():
        return {}

    sm_leagues = [int(x) for x in (leagues or configured_leagues()) if int(x) in LEAGUES]
    if not sm_leagues:
        return {}

    today = datetime.now(UTC).date()
    if start_date is None:
        win = _cfg().get("window", WINDOW_OPTIONS[1])
        days = _WINDOW_DAYS.get(win, 30)
        start_date = today - timedelta(days=days)
    if end_date is None:
        end_date = today + timedelta(days=14)

    out = backup.new_report()
    out.update(yeni_mac=0, guncellenen_skor=0, xg=0, istek=0, atlanan_blok=0)

    chunks = _date_chunks(start_date, end_date, step_days=90)
    # Ligleri 10'arli gruplara bol (URL kisa, hata durumunda yalniz o grup etkilenir)
    groups = [sm_leagues[i : i + 10] for i in range(0, len(sm_leagues), 10)]
    done_chunks = set() if force else _load_done_chunks()
    team_cache: dict[int, list[int]] = {}
    ensured_leagues: set[int] = set()
    sess = requests.Session()
    total_tasks = len(chunks) * len(groups)
    step_idx = 0

    for cs, ce in chunks:
        is_historical = ce < (today - timedelta(days=3))
        for grp in groups:
            step_idx += 1
            if control.should_stop():
                conn.commit()
                _save_done_chunks(done_chunks)
                raise InterruptedError("Durdurma isteği alındı")

            key = f"{cs.isoformat()}_{ce.isoformat()}_{','.join(str(x) for x in sorted(grp))}"
            if is_historical and key in done_chunks:
                out["atlanan_blok"] += 1
                continue

            if progress:
                progress(step_idx, total_tasks, f"{cs}..{ce} ({len(grp)} lig)")

            flt = "fixtureLeagues:" + ",".join(str(x) for x in grp)
            page = 1
            group_ok = True
            while True:
                if control.should_stop():
                    conn.commit()
                    _save_done_chunks(done_chunks)
                    raise InterruptedError("Durdurma isteği alındı")
                # Ag isteginden once yazma kilidini serbest birak
                conn.commit()
                try:
                    r = sess.get(
                        f"{BASE}/fixtures/between/{cs.isoformat()}/{ce.isoformat()}",
                        params={
                            "api_token": tok,
                            "filters": flt,
                            "include": INCLUDE,
                            "per_page": 50,
                            "page": page,
                        },
                        timeout=45,
                    )
                except requests.RequestException as e:
                    log.warning("Sportmonks ag hatasi (%s..%s p%s): %s", cs, ce, page, type(e).__name__)
                    out["request_errors"] = out.get("request_errors", 0) + 1
                    group_ok = False
                    break
                out["istek"] += 1
                repo.add_usage(conn, "sportmonks")
                if r.status_code != 200:
                    log.warning("Sportmonks HTTP %s (%s..%s p%s)", r.status_code, cs, ce, page)
                    out["request_errors"] = out.get("request_errors", 0) + 1
                    if r.status_code in (401, 403, 429):
                        conn.commit()
                        _save_done_chunks(done_chunks)
                        raise RuntimeError(f"Sportmonks HTTP {r.status_code}")
                    group_ok = False
                    break
                payload = r.json()
                for fx in payload.get("data") or []:
                    parsed = parse_fixture(fx)
                    if parsed is not None:
                        if parsed.get("confirmed") and parsed["status"] == "NS":
                            out["confirmed_fixtures"] = out.get("confirmed_fixtures", 0) + 1
                        _store_fixture(conn, parsed, out, team_cache, ensured_leagues)
                conn.commit()
                if not (payload.get("pagination") or {}).get("has_more"):
                    break
                page += 1

            if group_ok and is_historical:
                done_chunks.add(key)
                _save_done_chunks(done_chunks)

    conn.commit()
    return backup.finish(out)
