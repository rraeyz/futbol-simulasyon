"""soccerdata kaynaklari (https://github.com/probberechts/soccerdata); programla birlikte kurulur.

- Understat: buyuk 5 ligin bos mac xG'si (varsayilan acik).
- WhoScored: ilk 11, yedekler, oyuncu puani, dakika, gol, sut (istege bagli).
- FBref: ilk 11, dakika, gol, asist, sut, kart, varsa oyuncu xG'si (istege bagli).
- Sofascore: bitmis maclarin eksik skoru (istege bagli).
Her biri Ayarlar'dan ayri acilip kapatilir. Kadrolar yedek kaynak kuraliyla yazilir (ingest/backup.py):
API-Football verisine dokunulmaz, yarim 11 yazilmaz. Kutuphane ya da site hata verirse hicbir sey cokmez;
program diger kaynaklarla devam eder. Indirilen sayfalar data/soccerdata altinda onbellekte kalir.
"""

import importlib.util
import json
import logging
import os
import sqlite3
from collections import Counter
from datetime import UTC, datetime

from matchsim import config
from matchsim.ingest import backup
from matchsim.ingest.fixtures import find_duplicate
from matchsim.ingest.free_sources import _resolve_team, season_start

log = logging.getLogger("matchsim.soccerdata")

# okuyucu -> Ayarlar'daki ac/kapa anahtari (config/settings.yaml soccerdata.*)
READERS = {
    "ClubElo": "enabled",
    "MatchHistory": "enabled",
    "ESPN": "enabled",
    "Understat": "enabled",
    "WhoScored": "whoscored",
    "FBref": "fbref",
    "Sofascore": "sofascore",
}
# soccerdata lig adi -> API-Football lig kimligi (config/settings.yaml divisions ile ayni)
UNDERSTAT_LEAGUES = {
    "ENG-Premier League": 39,
    "ESP-La Liga": 140,
    "ITA-Serie A": 135,
    "GER-Bundesliga": 78,
    "FRA-Ligue 1": 61,
}


def installed() -> bool:
    return importlib.util.find_spec("soccerdata") is not None


def _cfg() -> dict:
    return config.settings().get("soccerdata") or {}


def on(key: str = "enabled") -> bool:
    return bool(_cfg().get(key, False))


def enabled() -> bool:
    """Understat (ve ortak okuyucular) acik mi."""
    return on("enabled")


def leagues() -> dict[str, int]:
    """soccerdata lig adi -> API-Football lig kimligi (Ayarlar/settings.yaml soccerdata.leagues)."""
    return {k: int(v) for k, v in (_cfg().get("leagues") or {}).items()}


def _import():
    """Kutuphaneyi veri klasorune yonlendirir; Super Lig gibi ek ligler league_dict.json ile tanitilir."""
    home = config.DATA_DIR / "soccerdata"
    os.environ.setdefault("SOCCERDATA_DIR", str(home))  # ev dizinine yazmasin
    custom = _cfg().get("custom_leagues") or {}
    if custom:  # kutuphane bu dosyayi ice aktarilirken okur
        (home / "config").mkdir(parents=True, exist_ok=True)
        (home / "config" / "league_dict.json").write_text(
            json.dumps(custom, ensure_ascii=False), encoding="utf-8"
        )
    import soccerdata as sd

    return sd


def read(reader: str, method: str, init: dict | None = None, **kw):
    """sd.<reader>(**init).<method>(**kw); kapali, kurulu degil ya da hata -> None."""
    if reader not in READERS:
        raise ValueError(f"{reader}: bilinmeyen soccerdata okuyucusu")
    if not (on(READERS[reader]) and installed()):
        return None
    try:
        sd = _import()

        obj = getattr(sd, reader)(data_dir=config.DATA_DIR / "soccerdata" / reader, **(init or {}))
        return getattr(obj, method)(**kw)
    except Exception as e:  # ag, zaman asimi, site degisikligi: diger kaynaklarla devam
        log.warning("soccerdata %s.%s basarisiz: %s", reader, method, e)
        return None


def _num(v) -> float | None:
    """pandas NA/NaN ve bos degerler None olur."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def load_understat_xg(conn: sqlite3.Connection) -> dict:
    """Buyuk 5 ligde var olan maclarin bos xG alanlarini Understat'tan doldurur (var olan xG ezilmez).

    Mac eklenmez: sonuclarin kaynagi football-data.co.uk kalir. Eslesmeyen takimlar raporda listelenir.
    """
    if not (enabled() and installed()):
        return {}
    s = season_start()
    season = f"{s % 100:02d}{(s + 1) % 100:02d}"  # soccerdata sezon kodu, ornek 2526
    df = read("Understat", "read_schedule", {"leagues": list(UNDERSTAT_LEAGUES), "seasons": season})
    if df is None:
        return {"durum": "soccerdata/Understat yanıt vermedi; diğer kaynaklarla devam edildi"}
    out = {"xg": 0, "eslesmeyen": []}
    teams = {  # lig -> bu sezon o ligde oynayan takimlar (bulanik esleme yalnizca bunlar arasinda)
        lg: [
            t
            for (t,) in conn.execute(
                "SELECT home_team_id FROM matches WHERE competition = ? AND season = ?"
                " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season = ?",
                (lg, s, lg, s),
            )
        ]
        for lg in UNDERSTAT_LEAGUES.values()
    }
    for r in df.reset_index().to_dict("records"):
        league = UNDERSTAT_LEAGUES.get(r["league"])
        xg = (_num(r.get("home_xg")), _num(r.get("away_xg")))
        if not teams.get(league) or r.get("is_result") is not True or None in xg:
            continue
        ids = [
            _resolve_team(conn, r[k], teams[league], source="understat") for k in ("home_team", "away_team")
        ]
        if None in ids:
            out["eslesmeyen"] += [
                r[k] for k, i in zip(("home_team", "away_team"), ids, strict=True) if i is None
            ]
            continue
        match = find_duplicate(conn, ids[0], ids[1], str(r["date"]))
        if match is None:
            continue
        cur = conn.execute(
            "UPDATE matches SET home_xg = ?, away_xg = ?"
            " WHERE id = ? AND home_xg IS NULL AND away_xg IS NULL",
            (*xg, match),
        )
        out["xg"] += cur.rowcount
    conn.commit()
    out["eslesmeyen"] = sorted(set(out["eslesmeyen"]))
    return out


# --- WhoScored / FBref / Sofascore ---------------------------------------------------------------
def _season(s: int) -> str:
    return f"{s % 100:02d}{(s + 1) % 100:02d}"  # soccerdata sezon kodu, ornek 2627


def _teams(conn: sqlite3.Connection, league: int, season: int) -> list[int]:
    return [
        t
        for (t,) in conn.execute(
            "SELECT home_team_id FROM matches WHERE competition = ? AND season = ?"
            " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season = ?",
            (league, season, league, season),
        )
    ]


def _games(conn: sqlite3.Connection, df, source: str, out: dict, finished: bool = True):
    """Fikstur satirlarini var olan maclara baglar: (satir, mac, ev takimi, deplasman takimi)."""
    s, lg = season_start(), leagues()
    teams = {league: _teams(conn, league, s) for league in set(lg.values())}
    now = datetime.now(UTC).isoformat()
    for r in df.reset_index().to_dict("records"):
        cand = teams.get(lg.get(r.get("league")), [])
        if not cand:
            continue
        ids = [_resolve_team(conn, r[k], cand, source=source) for k in ("home_team", "away_team")]
        if None in ids:
            out["eslesmeyen_takim"] += [
                r[k] for k, i in zip(("home_team", "away_team"), ids, strict=True) if i is None
            ]
            continue
        match = find_duplicate(conn, ids[0], ids[1], str(r["date"]))
        if match is None:
            continue
        row = conn.execute("SELECT kickoff_utc, home_goals FROM matches WHERE id = ?", (match,)).fetchone()
        if finished and (row["home_goals"] is None or row["kickoff_utc"] > now):
            continue
        yield r, match, ids[0], ids[1]


def _ws_position(pos: str | None) -> str | None:
    """WhoScored mevkisi (GK, DC, DL, DMC, MC, AML, FW, Sub ...) -> GK/DF/MF/FW."""
    p = (pos or "").upper()
    if not p or p == "SUB":
        return None
    if p == "GK":
        return "GK"
    if p.startswith("D") and not p.startswith("DM"):
        return "DF"
    if p.startswith(("FW", "ST", "CF")):
        return "FW"
    return "MF"


def whoscored_players(data: dict, side: str) -> tuple[list[dict], str | None]:
    """matchCentreData (WhoScored mac sayfasi verisi) -> backup.store_team oyuncu listesi.

    Dakikalar uzatmali sureden 90'a olceklenir. Gol, sut ve isabetli sut olaylardan sayilir.
    shortcut: isabetli sut = Goal + SavedShot olaylari (engellenen sut da SavedShot sayilabilir).
    """
    team = data[side]
    end = float(data.get("expandedMaxMinute") or 90)
    ev = [
        e
        for e in data.get("events") or []
        if e.get("teamId") == team.get("teamId") and not e.get("isOwnGoal")
    ]
    shots = Counter(e.get("playerId") for e in ev if e.get("isShot"))
    goals = Counter(e.get("playerId") for e in ev if e.get("isGoal"))
    on_target = Counter(
        e.get("playerId") for e in ev if (e.get("type") or {}).get("displayName") in ("Goal", "SavedShot")
    )
    out = []
    for p in team.get("players") or []:
        starter = bool(p.get("isFirstEleven"))
        start = 0.0 if starter else p.get("subbedInExpandedMinute")
        stop = p.get("subbedOutExpandedMinute") or end
        mins = 0 if start is None else max(1, round((float(stop) - float(start)) * 90 / end))
        ratings = (p.get("stats") or {}).get("ratings") or {}
        pid = p.get("playerId")
        out.append(
            {
                "name": p.get("name") or "",
                "starter": starter,
                "position": _ws_position(p.get("position")),
                "number": p.get("shirtNo"),
                "minutes": mins,
                "goals": goals.get(pid, 0),
                "shots": shots.get(pid, 0),
                "shots_on_target": on_target.get(pid, 0),
                "rating": float(ratings[max(ratings, key=int)]) if ratings else None,
            }
        )
    formation = ((team.get("formations") or [{}])[0] or {}).get("formationName")
    return out, formation


def load_whoscored(conn: sqlite3.Connection) -> dict:
    """WhoScored: bitmis maclarin eksik (ya da daha az oncelikli yedekten gelen) kadro ve oyuncu puanlari."""
    if not (on("whoscored") and installed()):
        return {}
    init = {"leagues": list(leagues()), "seasons": _season(season_start())}
    df = read("WhoScored", "read_schedule", init)
    if df is None:
        return {"durum": "WhoScored yanıt vermedi; diğer kaynaklarla devam edildi"}
    out = backup.new_report()
    pending = {
        int(r["game_id"]): (r, m, h, a)
        for r, m, h, a in _games(conn, df, "whoscored", out)
        if backup.needed(conn, m, h, "whoscored") or backup.needed(conn, m, a, "whoscored")
    }
    if pending:  # sayfalar kutuphanenin onbellegine yazilir (output_fmt=None: bellekte tutulmaz)
        read("WhoScored", "read_events", init, match_id=list(pending), output_fmt=None, on_error="skip")
    root = config.DATA_DIR / "soccerdata" / "WhoScored" / "events"
    for gid, (r, match, home, away) in pending.items():
        path = root / f"{r['league']}_{r['season']}" / f"{gid}.json"
        data = json.loads(path.read_text(encoding="utf-8") or "null") if path.exists() else None
        if not data:
            continue
        for side, team_id in (("home", home), ("away", away)):
            players, formation = whoscored_players(data, side)
            backup.store_team(conn, match, team_id, "whoscored", players, formation, out)
        conn.commit()
    return backup.finish(out)


def _flat(df) -> list[dict]:
    """FBref tablolarinin cok katmanli sutunlarini 'performance_gls' gibi tek ada indirir."""
    df = df.reset_index()
    df.columns = [
        "_".join(
            str(x) for x in (c if isinstance(c, tuple) else (c,)) if x and not str(x).startswith("Unnamed")
        )
        .lower()
        .replace(" ", "_")
        for c in df.columns
    ]
    return df.to_dict("records")


def _fb_position(pos: str | None) -> str | None:
    p = str(pos or "").split(",")[0].strip().upper()
    if not p or p == "NAN":
        return None
    if p == "GK":
        return "GK"
    if p in {"CB", "LB", "RB", "WB", "DF"}:
        return "DF"
    if p in {"FW", "LW", "RW"}:
        return "FW"
    return "MF"


def _int(v) -> int | None:
    n = _num(v)
    return None if n is None else int(n)


def load_fbref(conn: sqlite3.Connection) -> dict:
    """FBref: bitmis maclarin eksik kadro, dakika, gol, asist, sut, kart ve (varsa) oyuncu xG'si."""
    if not (on("fbref") and installed()):
        return {}
    init = {"leagues": list(leagues()), "seasons": _season(season_start())}
    df = read("FBref", "read_schedule", init)
    if df is None:
        return {"durum": "FBref yanıt vermedi; diğer kaynaklarla devam edildi"}
    out = backup.new_report()
    pending = {
        r["game"]: (m, h, a)
        for r, m, h, a in _games(conn, df, "fbref", out)
        if r.get("game_id")
        and str(r.get("game_id")) != "nan"
        and (backup.needed(conn, m, h, "fbref") or backup.needed(conn, m, a, "fbref"))
    }
    ids = list({str(r["game_id"]) for r in df.reset_index().to_dict("records") if r["game"] in pending})
    if not ids:
        return backup.finish(out)
    lineup = read("FBref", "read_lineup", init, match_id=ids)
    stats = read("FBref", "read_player_match_stats", init, stat_type="summary", match_id=ids)
    if lineup is None:
        return {**backup.finish(out), "durum": "FBref kadro sayfaları alınamadı"}
    by_player = (
        {(s.get("game"), s.get("team"), s.get("player")): s for s in _flat(stats)}
        if stats is not None
        else {}
    )
    games: dict = {}
    for row in _flat(lineup):
        games.setdefault(row["game"], {}).setdefault(row["team"], []).append(row)
    for game, sides in games.items():
        if game not in pending:
            continue
        match, home, away = pending[game]
        for team_name, rows in sides.items():
            team_id = _resolve_team(conn, team_name, [home, away], source="fbref")
            if team_id is None:
                out["eslesmeyen_takim"].append(team_name)
                continue
            players = []
            for row in rows:
                s = by_player.get((game, team_name, row["player"]), {})
                cards = (_int(s.get("performance_crdy")) or 0) + (_int(s.get("performance_crdr")) or 0)
                players.append(
                    {
                        "name": row["player"],
                        "starter": bool(row.get("is_starter")),
                        "position": _fb_position(row.get("position")),
                        "number": _int(row.get("jersey_number")),
                        "minutes": _int(row.get("minutes_played")) or 0,
                        "goals": _int(s.get("performance_gls")),
                        "assists": _int(s.get("performance_ast")),
                        "shots": _int(s.get("performance_sh")),
                        "shots_on_target": _int(s.get("performance_sot")),
                        "xg": _num(s.get("expected_xg")),
                        "cards": cards if s else None,
                    }
                )
            backup.store_team(conn, match, team_id, "fbref", players, None, out)
        conn.commit()
    return backup.finish(out)


def load_sofascore(conn: sqlite3.Connection) -> dict:
    """Sofascore: var olan maclardan sonucu eksik kalanlarin skoru (soccerdata'da Sofascore yalniz fikstur
    ve skor veriyor). Mac eklenmez."""
    if not (on("sofascore") and installed()):
        return {}
    df = read("Sofascore", "read_schedule", {"leagues": list(leagues()), "seasons": _season(season_start())})
    if df is None:
        return {"durum": "Sofascore yanıt vermedi; diğer kaynaklarla devam edildi"}
    out = {"sonuc": 0, "eslesmeyen_takim": []}
    for r, match, _, _ in _games(conn, df, "sofascore", out, finished=False):
        hg, ag = _int(r.get("home_score")), _int(r.get("away_score"))
        if hg is None or ag is None:  # kutuphane yalniz bitmis maca (durum 100) skor yazar; canli skor yok
            continue
        cur = conn.execute(
            "UPDATE matches SET home_goals = ?, away_goals = ?, status = 'FT'"
            " WHERE id = ? AND home_goals IS NULL",
            (hg, ag, match),
        )
        out["sonuc"] += cur.rowcount
    conn.commit()
    out["eslesmeyen_takim"] = sorted(set(out["eslesmeyen_takim"]))
    return out
