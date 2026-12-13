"""soccerdata kaynaklari (https://github.com/probberechts/soccerdata); programla birlikte kurulur.

- Understat: buyuk 5 ligin bos mac xG'si (varsayilan acik).
- WhoScored: ilk 11, yedekler, oyuncu puani, dakika, gol, sut (istege bagli).
- FBref: ilk 11, dakika, gol, asist, sut, kart, varsa oyuncu xG'si (istege bagli).
- Sofascore: bitmis maclarin eksik skoru (istege bagli).
Her biri Ayarlar'dan ayri acilip kapatilir. Kadrolar yedek kaynak kuraliyla yazilir (ingest/backup.py):
API-Football verisine dokunulmaz, yarim 11 yazilmaz. Kutuphane ya da site hata verirse hicbir sey cokmez;
program diger kaynaklarla devam eder. Indirilen sayfalar data/soccerdata altinda onbellekte kalir.
"""

import ast
import difflib
import importlib.util
import json
import logging
import os
import re
import shutil
import sqlite3
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from matchsim import config
from matchsim.db import aliases, repo
from matchsim.ingest import backup, control
from matchsim.ingest.fixtures import find_duplicate
from matchsim.ingest.free_sources import _ensure_league, _resolve_team, season_start, store_match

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
UNDERSTAT_SLUGS = {
    "ENG-Premier League": "EPL",
    "ESP-La Liga": "La_liga",
    "ITA-Serie A": "Serie_A",
    "GER-Bundesliga": "Bundesliga",
    "FRA-Ligue 1": "Ligue_1",
}
_BROWSER_BATCH_USED = 0


def reset_browser_batch() -> None:
    global _BROWSER_BATCH_USED
    _BROWSER_BATCH_USED = 0


def _use_scanned_empty_cache() -> bool:
    return bool(_cfg().get("scanned_empty_cache", True))


WINDOW_OPTIONS = (
    "Son 7 gün",
    "Son 30 gün",
    "Son 90 gün",
    "Tüm aktif sezon",
    "Özel gün aralığı",
)


def _date_cutoff(today: date | None = None) -> str | None:
    """soccerdata tarih araligi ayarina gore ISO baslangic tarihi; 'Tüm aktif sezon' icin None."""
    cfg = _cfg()
    window = cfg.get("window", "Tüm aktif sezon")
    if not window or window == "Tüm aktif sezon":
        return None
    base = today or datetime.now(UTC).date()
    if window == "Son 7 gün":
        days = 7
    elif window == "Son 30 gün":
        days = 30
    elif window == "Son 90 gün":
        days = 90
    else:
        days = max(0, int(cfg.get("past_days", 30)))
    return (base - timedelta(days=days)).isoformat()


def _browser_candidates(conn: sqlite3.Connection, source: str, info: dict, games: list, out: dict) -> list:
    global _BROWSER_BATCH_USED
    cfg = _cfg()
    if info["id"] not in cfg.get("browser_leagues", [203, 39, 140, 78, 135, 61, 2, 3]):
        return []
    raw_limit = int(cfg.get("browser_batch_limit", 20))
    limit = 10**9 if raw_limit <= 0 else raw_limit
    use_empty_cache = _use_scanned_empty_cache()
    cutoff = _date_cutoff()
    enriched = []
    for row, match, home, away in games:
        ko_row = conn.execute("SELECT kickoff_utc FROM matches WHERE id = ?", (match,)).fetchone()
        ko = ko_row[0] if ko_row else ""
        if cutoff and ko and ko[:10] < cutoff:
            continue
        enriched.append((ko, row, match, home, away))
    # En guncel maclar oncelikli: browser_batch_limit sezon basinda takilmasin
    enriched.sort(key=lambda item: item[0], reverse=True)
    selected = []
    for _ko, row, match, home, away in enriched:
        if control.should_stop() or _BROWSER_BATCH_USED >= limit:
            break
        empty = (
            conn.execute(
                "SELECT 1 FROM soccerdata_scans WHERE match_id = ? AND source = ?"
                " AND status = 'scanned_empty'",
                (match, source),
            ).fetchone()
            if use_empty_cache
            else None
        )
        if empty or not backup.wanted(conn, match, (home, away), source):
            continue
        selected.append((row, match, home, away))
        _BROWSER_BATCH_USED += 1
    out["tarayilan_mac"] = out.get("tarayilan_mac", 0) + len(selected)
    return selected


def _record_scan(conn: sqlite3.Connection, match: int, source: str, empty: bool) -> None:
    if empty and not _use_scanned_empty_cache():
        return
    conn.execute(
        "INSERT INTO soccerdata_scans (match_id, source, status, scanned_at_utc)"
        " VALUES (?, ?, ?, ?) ON CONFLICT(match_id, source) DO UPDATE SET"
        " status = excluded.status, scanned_at_utc = excluded.scanned_at_utc",
        (match, source, "scanned_empty" if empty else "scanned", datetime.now(UTC).isoformat()),
    )


def installed() -> bool:
    return importlib.util.find_spec("soccerdata") is not None


def _cfg() -> dict:
    return config.settings().get("soccerdata") or {}


def on(key: str = "enabled") -> bool:
    return bool(_cfg().get(key, False))


def enabled() -> bool:
    """Understat (ve ortak okuyucular) acik mi."""
    return on("enabled")


def league_info() -> dict[str, dict]:
    """soccerdata lig adi -> {'id': API-Football lig kimligi, 'country', 'name', 'create', 'single_year'}."""
    out = {}
    for key, v in (_cfg().get("leagues") or {}).items():
        out[key] = {"id": int(v)} if isinstance(v, int | str) else {**v, "id": int(v["id"])}
    return out


def leagues() -> dict[str, int]:
    return {k: v["id"] for k, v in league_info().items()}


def _first_existing(candidates: list[str | Path | None]) -> str | None:
    return next((str(p) for p in candidates if p and Path(p).exists()), None)


def available_browsers() -> list[dict]:
    """Chromium tabanli tarayicilari bulur: Chrome, Microsoft Edge, Chromium, Vivaldi, Opera, Brave.

    Firefox desteklenmez (soccerdata tarayici modu yalnizca Chromium tabanlilarla calisir).
    """
    env = os.environ
    pf = [Path(env.get(v, "-")) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    specs = [
        (
            "Google Chrome",
            True,
            [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chrome")]
            + [p / "Google/Chrome/Application/chrome.exe" for p in pf]
            + [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")],
        ),
        (
            "Microsoft Edge",
            False,
            [shutil.which(n) for n in ("microsoft-edge", "microsoft-edge-stable", "msedge")]
            + [p / "Microsoft/Edge/Application/msedge.exe" for p in pf]
            + [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")],
        ),
        (
            "Chromium",
            False,
            [shutil.which(n) for n in ("chromium", "chromium-browser")]
            + [p / "Chromium/Application/chrome.exe" for p in pf]
            + [Path("/snap/bin/chromium"), Path("/Applications/Chromium.app/Contents/MacOS/Chromium")],
        ),
        (
            "Brave",
            False,
            [shutil.which(n) for n in ("brave-browser", "brave", "brave-browser-stable")]
            + [p / "BraveSoftware/Brave-Browser/Application/brave.exe" for p in pf]
            + [
                Path("/opt/brave.com/brave/brave"),
                Path("/snap/bin/brave"),
                Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
            ],
        ),
        (
            "Vivaldi",
            False,
            [shutil.which(n) for n in ("vivaldi", "vivaldi-stable")]
            + [p / "Vivaldi/Application/vivaldi.exe" for p in pf]
            + [Path("/Applications/Vivaldi.app/Contents/MacOS/Vivaldi")],
        ),
        (
            "Opera",
            False,
            [shutil.which(n) for n in ("opera", "opera-stable")]
            + [p / "Opera/opera.exe" for p in pf]
            + [Path("/Applications/Opera.app/Contents/MacOS/Opera")],
        ),
    ]
    found = []
    for label, auto_none, candidates in specs:
        hit = _first_existing(candidates)
        if hit:
            found.append({"name": label, "path": hit, "auto_none": auto_none})
    return found


def find_browser() -> tuple[str | None, str]:
    """(kutuphaneye verilecek yol, ekranda gosterilecek durum).

    Desteklenenler: Chrome, Microsoft Edge, Chromium, Brave, Vivaldi, Opera (Firefox desteklenmez).
    """
    custom = (_cfg().get("browser_path") or "").strip()
    if custom:
        return custom, (
            f"Ayarlanan tarayıcı: {custom}" if Path(custom).exists() else f"Yol bulunamadı: {custom}"
        )
    browsers = available_browsers()
    if browsers:
        first = browsers[0]
        return (None if first["auto_none"] else first["path"]), f"{first['name']} bulundu: {first['path']}"
    return (
        None,
        "Chromium tabanlı tarayıcı bulunamadı (Chrome, Edge, Chromium, Brave, Vivaldi veya Opera; "
        "Firefox desteklenmez)",
    )


def browser_path() -> str | None:
    return find_browser()[0]


def _import():
    """Kutuphaneyi veri klasorune yonlendirir; Super Lig gibi ek ligleri ve site adlarini tanitir."""
    os.environ.setdefault("SOCCERDATA_DIR", str(config.DATA_DIR / "soccerdata"))  # ev dizinine yazmasin
    import soccerdata as sd

    table = sd._config.LEAGUE_DICT  # kutuphanenin lig tablosu: ek ligler bellekte eklenir
    for key, names in (_cfg().get("custom_leagues") or {}).items():
        table.setdefault(key, {}).update(names)
    for reader in READERS:  # okuyucular tabloyu ilk kullanimda onbellege alir
        cls = getattr(sd, reader, None)
        if cls is not None and "_all_leagues_dict" in vars(cls):
            delattr(cls, "_all_leagues_dict")
    return sd


def _short(e: Exception) -> str:
    text = (str(e).strip().splitlines() or [""])[0][:200]
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def _close_driver(obj) -> None:
    """Selenium tarayici oturumunu (ozellikle InvalidSessionIdException sonrasi) guvenle kapatir."""
    driver = getattr(obj, "_driver", None)
    quit_fn = getattr(driver, "quit", None)
    if callable(quit_fn):
        try:
            quit_fn()
        except Exception:
            pass


def _call(reader: str, method: str, init: dict | None = None, **kw):
    """(sonuc, hata metni). Okuyucu kapali ya da kutuphane yoksa (None, None)."""
    if reader not in READERS:
        raise ValueError(f"{reader}: bilinmeyen soccerdata okuyucusu")
    if not (on(READERS[reader]) and installed()):
        return None, None
    obj = None
    try:
        sd = _import()
        extra = {}
        if reader in ("WhoScored", "FBref"):  # tarayiciyla calisanlar
            extra = {"path_to_browser": browser_path(), "headless": not on("show_browser")}
        obj = getattr(sd, reader)(data_dir=config.DATA_DIR / "soccerdata" / reader, **extra, **(init or {}))
        if reader in ("WhoScored", "FBref") and not hasattr(obj, "_driver"):
            return None, "tarayıcı başlatılamadı (Chrome ya da Brave bulunamadı; Ayarlar'dan yolu girin)"
        return getattr(obj, method)(**kw), None
    except Exception as e:  # ag, zaman asimi, robot dogrulamasi, site degisikligi: raporlanir, devam edilir
        log.warning("soccerdata %s.%s basarisiz: %s", reader, method, e)
        return None, _short(e)
    finally:
        if obj is not None and reader in ("WhoScored", "FBref"):
            _close_driver(obj)


def read(reader: str, method: str, init: dict | None = None, **kw):
    """sd.<reader>(**init).<method>(**kw); kapali, kurulu degil ya da hata -> None."""
    return _call(reader, method, init, **kw)[0]


def _num(v) -> float | None:
    """pandas NA/NaN ve bos degerler None olur."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _embedded_json(page: str, variable: str):
    marker = page.find(variable)
    start = page.find("JSON.parse('", marker)
    if marker < 0 or start < 0:
        return None
    start += len("JSON.parse('")
    escaped = False
    for end in range(start, len(page)):
        char = page[end]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "'":
            return json.loads(ast.literal_eval("'" + page[start:end] + "'"))
    return None


_UNDERSTAT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _parse_understat_dates(league: str, data: list) -> list[dict]:
    out = []
    for row in data:
        if not isinstance(row, dict):
            continue
        home, away = row.get("h") or {}, row.get("a") or {}
        xg = row.get("xG") or {}
        if not home.get("title") or not away.get("title") or not xg:
            continue
        raw_gid = row.get("id")
        try:
            gid = int(raw_gid) if raw_gid is not None else None
        except (TypeError, ValueError):
            gid = None
        out.append({
            "league": league,
            "game_id": gid,
            "is_result": bool(row.get("isResult")),
            "home_team": home["title"],
            "away_team": away["title"],
            "home_xg": _num(xg.get("h")),
            "away_xg": _num(xg.get("a")),
            "date": row.get("datetime"),
        })
    return out


def _understat_http_fallback(league: str, year: int) -> list[dict]:
    """Understat XHR + gomulu JSON yedek okuyucusu; bozuk/bakim HTML asla onbellege yazilmaz."""
    import requests

    slug = UNDERSTAT_SLUGS[league]
    cache_dir = config.RAW_DIR / "understat"
    safe_name = re.sub(r"[^A-Za-z0-9]+", "_", league).strip("_")
    json_path = cache_dir / f"{safe_name}_{year}.json"
    html_path = cache_dir / f"{league.replace('-', '_')}_{year}.html"
    now_ts = datetime.now(UTC).timestamp()

    if json_path.exists() and now_ts - json_path.stat().st_mtime < 86400:
        try:
            cached = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(cached, list) and cached:
                parsed = _parse_understat_dates(league, cached)
                if parsed:
                    return parsed
        except ValueError:
            pass
    if html_path.exists() and now_ts - html_path.stat().st_mtime < 86400:
        old_page = html_path.read_text(encoding="utf-8", errors="replace")
        old_data = _embedded_json(old_page, "datesData")
        if isinstance(old_data, list) and old_data:
            parsed = _parse_understat_dates(league, old_data)
            if parsed:
                return parsed

    league_url = f"https://understat.com/league/{slug}/{year}"
    xhr_url = f"https://understat.com/getLeagueData/{slug}/{year}"
    data = None
    with requests.Session() as sess:
        page_resp = sess.get(league_url, headers=_UNDERSTAT_HEADERS, timeout=30)
        page_resp.raise_for_status()
        data = _embedded_json(page_resp.text, "datesData")
        if not (isinstance(data, list) and _parse_understat_dates(league, data)):
            xhr_headers = {
                **_UNDERSTAT_HEADERS,
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": league_url,
            }
            xhr_resp = sess.get(xhr_url, headers=xhr_headers, timeout=30)
            xhr_resp.raise_for_status()
            payload = xhr_resp.json()
            if isinstance(payload, dict) and isinstance(payload.get("dates"), list):
                data = payload["dates"]
    if not isinstance(data, list):
        raise ValueError("Understat dates/datesData JSON yanıtı alınamadı")
    parsed = _parse_understat_dates(league, data)
    if not parsed:
        raise ValueError("Understat geçerli maç xG kaydı döndürmedi")
    cache_dir.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return parsed


def _understat_embedded(league: str, year: int) -> list[dict]:
    return _understat_http_fallback(league, year)


def _parse_understat_rosters(data: dict) -> list[dict]:
    """Understat rostersData / getMatchData.rosters yapisindan oyuncu xG listesi uretir."""
    out = []
    if not isinstance(data, dict):
        return out
    for side in ("h", "a"):
        bucket = data.get(side)
        items = bucket.values() if isinstance(bucket, dict) else (bucket if isinstance(bucket, list) else ())
        for row in items:
            if not isinstance(row, dict):
                continue
            name = str(row.get("player") or "").strip()
            xg_val = _num(row.get("xG") if "xG" in row else row.get("xg"))
            if name and xg_val is not None:
                out.append({"side": side, "player": name, "xg": xg_val})
    return out


def _understat_match_players_http(game_id: int) -> list[dict]:
    """Understat tek mac oyuncu xG okuyucusu (30 gun disk onbellekli, HTML + XHR yedekli)."""
    import requests

    cache_dir = config.RAW_DIR / "understat"
    cache_path = cache_dir / f"match_{int(game_id)}.json"
    now_ts = datetime.now(UTC).timestamp()
    if cache_path.exists() and now_ts - cache_path.stat().st_mtime < 30 * 86400:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            parsed = _parse_understat_rosters(cached)
            if parsed:
                return parsed
        except ValueError:
            pass

    match_url = f"https://understat.com/match/{int(game_id)}"
    xhr_url = f"https://understat.com/getMatchData/{int(game_id)}"
    rosters = None
    with requests.Session() as sess:
        page_resp = sess.get(match_url, headers=_UNDERSTAT_HEADERS, timeout=30)
        page_resp.raise_for_status()
        rosters = _embedded_json(page_resp.text, "rostersData")
        if not (isinstance(rosters, dict) and _parse_understat_rosters(rosters)):
            xhr_headers = {
                **_UNDERSTAT_HEADERS,
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": match_url,
            }
            xhr_resp = sess.get(xhr_url, headers=xhr_headers, timeout=30)
            xhr_resp.raise_for_status()
            payload = xhr_resp.json()
            if isinstance(payload, dict) and isinstance(payload.get("rosters"), dict):
                rosters = payload["rosters"]
    parsed = _parse_understat_rosters(rosters or {})
    if not parsed:
        raise ValueError(f"Understat match {game_id} rostersData yanıtı alınamadı")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(rosters, ensure_ascii=False), encoding="utf-8")
    return parsed


def _fetch_understat_match_players(league: str, year: int, game_id: int, use_sd: bool) -> list[dict]:
    """Tek macin Understat oyuncu xG listesini dondurur (once disk onbellek, sonra soccerdata, sonra HTTP)."""
    cache_path = config.RAW_DIR / "understat" / f"match_{int(game_id)}.json"
    if cache_path.exists():
        try:
            parsed = _parse_understat_rosters(json.loads(cache_path.read_text(encoding="utf-8")))
            if parsed:
                return parsed
        except ValueError:
            pass
    if use_sd and installed():
        pdf, _err = _call(
            "Understat",
            "read_player_match_stats",
            {"leagues": [league], "seasons": year},
            match_id=int(game_id),
        )
        if pdf is not None and len(pdf):
            recs = pdf.reset_index().to_dict("records")
            rows = []
            for rec in recs:
                name = str(rec.get("player") or "").strip()
                xg_val = _num(rec.get("xg") if "xg" in rec else rec.get("xG"))
                if name and xg_val is not None:
                    rows.append({
                        "team": str(rec.get("team") or "").strip(),
                        "player": name,
                        "xg": xg_val,
                    })
            if rows:
                return rows
    return _understat_match_players_http(int(game_id))


def _apply_understat_player_xg(
    conn: sqlite3.Connection,
    match_id: int,
    home_id: int,
    away_id: int,
    rows: list[dict],
) -> int:
    """Understat oyuncu xG satirlarini ilgili macin bos player_match_stats.xg alanlarina yazar."""
    from matchsim.features import lineup_editor

    by_team: dict[int, list[dict]] = {home_id: [], away_id: []}
    for r in rows:
        side = r.get("side")
        if side == "h":
            tid = home_id
        elif side == "a":
            tid = away_id
        else:
            tid = _resolve_team(conn, str(r.get("team") or ""), [home_id, away_id], source="understat")
        if tid in by_team:
            by_team[tid].append(r)

    updated = 0
    for tid, plist in by_team.items():
        if not plist:
            continue
        # Oncelik o macta istatistigi olan oyuncular; yoksa tum takim kadrosu
        squad_rows = conn.execute(
            "SELECT DISTINCT p.id AS player_id, p.api_id, p.name, p.position"
            " FROM player_match_stats s JOIN players p ON p.id = s.player_id"
            " WHERE s.match_id = ? AND s.team_id = ?",
            (match_id, tid),
        ).fetchall()
        squad = [dict(x) for x in squad_rows] or lineup_editor.squad(conn, tid)
        if not squad:
            continue
        names = [p["player"] for p in plist if p.get("player")]
        if not names:
            continue
        matched = {
            res["input"]: (res["status"], res["player"])
            for res in lineup_editor.match_text("\n".join(names), squad)
        }
        for p in plist:
            status, hit = matched.get(p["player"].strip(" .-\t"), ("yok", None))
            if status != "ok" or not hit:
                continue
            cur = conn.execute(
                "UPDATE player_match_stats SET xg = ? WHERE match_id = ? AND player_id = ? AND xg IS NULL",
                (float(p["xg"]), match_id, hit["player_id"]),
            )
            updated += cur.rowcount
    return updated


def _load_understat_player_xg(
    conn: sqlite3.Connection,
    matched_games: list[tuple[str, int, int, int, int, str]],
    season: int,
    use_sd: bool,
    out: dict,
) -> int:
    """Eslesen 5 buyuk lig maclarinda xg'si bos kalan oyuncular icin Understat oyuncu xG'sini doldurur."""
    use_empty_cache = _use_scanned_empty_cache()
    candidates = []
    for ko_date, match_id, home_id, away_id, game_id, league_key in matched_games:
        has_gap = conn.execute(
            "SELECT 1 FROM player_match_stats WHERE match_id = ? AND minutes > 0 AND xg IS NULL LIMIT 1",
            (match_id,),
        ).fetchone()
        if not has_gap:
            continue
        if use_empty_cache:
            empty = conn.execute(
                "SELECT 1 FROM soccerdata_scans WHERE match_id = ? AND source = 'understat_player'"
                " AND status = 'scanned_empty'",
                (match_id,),
            ).fetchone()
            if empty:
                continue
        candidates.append((ko_date, match_id, home_id, away_id, game_id, league_key))

    candidates.sort(key=lambda item: item[0], reverse=True)
    total_updated = 0
    consecutive_errors = 0
    for _ko, match_id, home_id, away_id, game_id, league_key in candidates:
        if control.should_stop():
            break
        try:
            rows = _fetch_understat_match_players(league_key, season, game_id, use_sd=use_sd)
            consecutive_errors = 0
        except Exception as e:
            consecutive_errors += 1
            log.warning("Understat oyuncu xG alinamadi (game_id=%s): %s", game_id, e)
            if consecutive_errors >= 3:
                out.setdefault("hatalar", []).append(
                    f"Understat oyuncu xG durduruldu (3 ardışık hata): {_short(e)}"
                )
                break
            continue
        n = _apply_understat_player_xg(conn, match_id, home_id, away_id, rows)
        total_updated += n
        _record_scan(conn, match_id, "understat_player", empty=(n == 0))
        conn.commit()
    return total_updated


def load_understat_xg(conn: sqlite3.Connection) -> dict:
    """Buyuk 5 ligde var olan maclarin bos mac ve oyuncu xG alanlarini Understat'tan doldurur.

    Var olan xG ezilmez; mac eklenmez (sonuclarin kaynagi football-data.co.uk kalir).
    Eslesmeyen takimlar raporda listelenir.
    """
    if not enabled():
        return {}
    s = season_start()
    allowed_ids = _cfg().get("understat_leagues")
    selected_leagues = (
        {k: v for k, v in UNDERSTAT_LEAGUES.items() if v in allowed_ids}
        if allowed_ids is not None
        else dict(UNDERSTAT_LEAGUES)
    )
    if not selected_leagues:
        return {"xg": 0, "oyuncu_xg": 0, "eslesmeyen": []}
    cutoff = _date_cutoff()
    df, reader_error = (
        _call("Understat", "read_schedule", {"leagues": list(selected_leagues), "seasons": s})
        if installed()
        else (None, None)
    )
    if df is None:
        records = []
        errors = []
        for name in selected_leagues:
            try:
                records.extend(_understat_embedded(name, s))
            except Exception as e:
                errors.append(f"{name}: {type(e).__name__}: {e}")
                if isinstance(e, ValueError) or "JSONDecodeError" in type(e).__name__:
                    break
        if not records:
            first_err = (
                errors[0]
                if errors
                else (f"Understat soccerdata: {reader_error}" if reader_error else "Understat: boş yanıt")
            )
            return {"hatalar": [first_err]}
    else:
        records = df.reset_index().to_dict("records")
    out: dict = {"xg": 0, "oyuncu_xg": 0, "eslesmeyen": []}
    teams = {  # lig -> bu sezon o ligde oynayan takimlar (bulanik esleme yalnizca bunlar arasinda)
        lg: [
            t
            for (t,) in conn.execute(
                "SELECT home_team_id FROM matches WHERE competition = ? AND season = ?"
                " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season = ?",
                (lg, s, lg, s),
            )
        ]
        for lg in selected_leagues.values()
    }
    processed = 0
    matched_games: list[tuple[str, int, int, int, int, str]] = []
    for r in records:
        if control.should_stop():
            break
        league_key = r["league"]
        league = selected_leagues.get(league_key)
        xg = (_num(r.get("home_xg")), _num(r.get("away_xg")))
        if not teams.get(league) or r.get("is_result") is not True or None in xg:
            continue
        date_str = str(r.get("date") or "")
        if cutoff and date_str[:10] < cutoff:
            continue
        ids = [
            _resolve_team(conn, r[k], teams[league], source="understat") for k in ("home_team", "away_team")
        ]
        if None in ids:
            out["eslesmeyen"] += [
                r[k] for k, i in zip(("home_team", "away_team"), ids, strict=True) if i is None
            ]
            continue
        match = find_duplicate(conn, ids[0], ids[1], date_str)
        if match is None:
            continue
        out["xg"] += repo.set_xg(conn, match, *xg, "understat")
        raw_gid = r.get("game_id")
        try:
            gid = int(raw_gid) if raw_gid is not None and raw_gid == raw_gid else None
        except (TypeError, ValueError):
            gid = None
        if gid is not None:
            matched_games.append((date_str, match, ids[0], ids[1], gid, league_key))
        processed += 1
        if processed % 10 == 0:
            conn.commit()
    conn.commit()
    if matched_games and not control.should_stop():
        out["oyuncu_xg"] = _load_understat_player_xg(
            conn, matched_games, s, use_sd=(df is not None), out=out
        )
    out["eslesmeyen"] = sorted(set(out["eslesmeyen"]))
    return out


# --- WhoScored / FBref / Sofascore ---------------------------------------------------------------
SITE_LIST = {"WhoScored": "tiers.json", "FBref": "leagues.html", "Sofascore": "leagues.json"}


def _season(s: int, single_year: bool = False) -> str:
    return str(s) if single_year else f"{s % 100:02d}{(s + 1) % 100:02d}"  # soccerdata kodu: 2626 / 2627


_SOFASCORE_FAIL_FAST = (
    "ConnectionError",
    "Timeout",
    "ReadTimeout",
    "ConnectTimeout",
    "HTTPError",
    "MaxRetryError",
    "RequestsError",
    "CurlError",
)


def _is_sofascore_fatal(err: str | None) -> bool:
    if not err:
        return False
    return err.startswith(_SOFASCORE_FAIL_FAST) or any(
        code in err for code in ("403", "429", "503", "Forbidden")
    )


def _site_names_result(reader: str) -> tuple[list[str] | None, str | None]:
    """(lig adlari, hata metni): sitenin kendi lig listesini indirip onbellege yazar."""
    path = config.DATA_DIR / "soccerdata" / reader / SITE_LIST[reader]
    err = None
    if not path.exists():
        _, err = _call(reader, "read_leagues", {"leagues": "ENG-Premier League"})
    if not path.exists():
        return None, err
    text = path.read_text(encoding="utf-8", errors="replace")
    if reader == "WhoScored":
        return [
            f"{r['name']} - {t['name']}" for r in json.loads(text) for t in r.get("tournaments", [])
        ], None
    if reader == "Sofascore":
        return [t["name"] for t in json.loads(text).get("uniqueTournaments", [])], None
    from lxml import html  # soccerdata ile gelir

    return [str(a) for a in html.fromstring(text).xpath("//th[@data-stat='league_name']/a/text()")], None


def _site_names(reader: str) -> list[str] | None:
    """Sitenin kendi lig listesi (kutuphane read_leagues ile indirip onbellege yazar)."""
    return _site_names_result(reader)[0]


def _check_names(reader: str, out: dict) -> list[str]:
    """Ayarlardaki site adlarini sitenin listesiyle karsilastirir; tek ve yakin ad varsa onu kullanir.

    Donen: bu okuyucuyla cekilecek ligler. Bulunamayan lig raporlanir ve atlanir (digerleri etkilenmez).
    """
    sd = _import()
    table = sd._config.LEAGUE_DICT
    wanted = [k for k in league_info() if reader in table.get(k, {})]
    if reader in ("WhoScored", "FBref"):
        allowed = set(_cfg().get("browser_leagues", [203, 39, 140, 78, 135, 61, 2, 3]))
        wanted = [k for k in wanted if league_info()[k]["id"] in allowed]
    elif reader == "Sofascore" and "sofascore_leagues" in _cfg():
        allowed = set(_cfg().get("sofascore_leagues") or [])
        wanted = [k for k in wanted if league_info()[k]["id"] in allowed]
    if not wanted:
        return []
    names, site_err = _site_names_result(reader)
    if names is None or (reader == "Sofascore" and not names):
        if reader == "Sofascore":
            detail = site_err or "lig listesi alınamadı (erişim engeli veya boş yanıt)"
            out["hatalar"].append(f"Sofascore durduruldu (ilk istek başarısız): {detail}")
            return []
        out["hatalar"].append(f"{reader}: lig listesi alınamadı; ligler ayarlardaki adlarla denenecek")
        return wanted
    norm = {aliases._key(n): n for n in names}
    keep = []
    for key in wanted:
        given = table[key][reader]
        if given in names:
            keep.append(key)
            continue
        close = difflib.get_close_matches(aliases._key(given), list(norm), n=2, cutoff=0.8)
        if len(close) == 1:
            table[key][reader] = norm[close[0]]
            out["notlar"].append(f"{reader}: '{given}' sitede yok, '{norm[close[0]]}' kullanıldı")
            keep.append(key)
        else:
            hint = difflib.get_close_matches(aliases._key(given), list(norm), n=3, cutoff=0.5)
            out["hatalar"].append(
                f"{reader}: '{given}' ({key}) sitede bulunamadı"
                + (f"; en yakın: {', '.join(norm[h] for h in hint)}" if hint else "")
                + " — config/settings.yaml soccerdata.custom_leagues"
            )
    cls = getattr(sd, reader)
    if "_all_leagues_dict" in vars(cls):
        delattr(cls, "_all_leagues_dict")
    return keep


def _teams(conn: sqlite3.Connection, league: int, season: int) -> list[int]:
    return [
        t
        for (t,) in conn.execute(
            "SELECT home_team_id FROM matches WHERE competition = ? AND season = ?"
            " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season = ?",
            (league, season, league, season),
        )
    ]


def _score(r: dict) -> tuple[int | None, int | None]:
    if "home_score" in r:
        return _int(r.get("home_score")), _int(r.get("away_score"))
    parts = re.findall(r"\d+", str(r.get("score") or ""))  # FBref: '2–1'
    return (int(parts[0]), int(parts[1])) if len(parts) == 2 else (None, None)


def _games(conn: sqlite3.Connection, df, source: str, info: dict, out: dict, finished: bool = True):
    """Fikstur satirlarini maclara baglar: (satir, mac, ev, deplasman).

    Ligde baska kaynak yoksa (create: true, ornegin TFF 1. Lig) bitmis maclar ve takimlari acilir.
    """
    s, league = season_start(), info["id"]
    cand = _teams(conn, league, s)
    create = bool(info.get("create"))
    if not cand and not create:
        out["notlar"].append(f"{source}: {info.get('name') or league} için programda bu sezon maç yok")
        return
    now = datetime.now(UTC).isoformat()
    for r in df.reset_index().to_dict("records"):
        hg, ag = _score(r)
        ids = []
        for k in ("home_team", "away_team"):
            t = _resolve_team(conn, r[k], cand, source=source) if cand else None
            if t is None and create and hg is not None:
                t = aliases.find_or_create(conn, source, r[k], r[k], info.get("country"))
                cand.append(t)
            ids.append(t)
        if None in ids:
            out["eslesmeyen_takim"] += [
                r[k] for k, i in zip(("home_team", "away_team"), ids, strict=True) if i is None
            ]
            continue
        kickoff = pd_iso(r["date"])
        match = find_duplicate(conn, ids[0], ids[1], kickoff)
        if match is None and create and hg is not None:
            _ensure_league(conn, league, info.get("name") or league, info.get("country"), s)
            match, _ = store_match(conn, league, s, kickoff, ids[0], ids[1], hg, ag, source)
            out["yeni_mac"] = out.get("yeni_mac", 0) + 1
        if match is None:
            continue
        row = conn.execute("SELECT kickoff_utc, home_goals FROM matches WHERE id = ?", (match,)).fetchone()
        if finished and (row["home_goals"] is None or row["kickoff_utc"] > now):
            continue
        yield r, match, ids[0], ids[1]


def pd_iso(value) -> str:
    """pandas zamani -> ISO (saat dilimi yoksa UTC kabul edilir)."""
    text = str(value).replace(" ", "T")
    return text if ("+" in text[10:] or text.endswith("Z")) else text + "+00:00"


def _int(v) -> int | None:
    n = _num(v)
    return None if n is None else int(n)


def _report() -> dict:
    return {**backup.new_report(), "bosluk": 0, "hatalar": [], "notlar": []}


def _done(out: dict) -> dict:
    backup.finish(out)
    return out


def _each_league(conn: sqlite3.Connection, reader: str, source: str, out: dict, finished: bool = True):
    """Lig lig okur (bir ligin hatasi digerlerini durdurmaz): (lig ayari, init, fikstur, mac listesi)."""
    info_all = league_info()
    for key in _check_names(reader, out):
        if control.should_stop():
            break
        info = info_all[key]
        init = {"leagues": key, "seasons": _season(season_start(), bool(info.get("single_year")))}
        df, err = _call(reader, "read_schedule", init)
        if err:
            out["hatalar"].append(f"{reader} {key}: {err}")
            if reader == "Sofascore" and _is_sofascore_fatal(err):
                break
            continue
        if df is None or len(df) == 0:
            continue
        yield info, init, df, list(_games(conn, df, source, info, out, finished))
        conn.commit()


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
                "rating_ws": float(ratings[max(ratings, key=int)]) if ratings else None,
            }
        )
    formation = ((team.get("formations") or [{}])[0] or {}).get("formationName")
    return out, formation


def load_whoscored(conn: sqlite3.Connection) -> dict:
    """WhoScored: bitmis maclarin kadrosu, oyuncu puani, dakika, gol, sut; ana kaynakta bosluk doldurur."""
    if not (on("whoscored") and installed()):
        return {}
    out = _report()
    committed = 0
    for info, init, _df, games in _each_league(conn, "WhoScored", "whoscored", out):
        pending = {
            int(r["game_id"]): (r, m, h, a)
            for r, m, h, a in _browser_candidates(conn, "whoscored", info, games, out)
            if str(r.get("game_id") or "nan") != "nan"
        }
        if not pending:
            continue
        _, err = _call(
            "WhoScored", "read_events", init, match_id=list(pending), output_fmt=None, on_error="skip"
        )
        if err:
            out["hatalar"].append(f"WhoScored {init['leagues']} maç sayfaları: {err}")
        root = config.DATA_DIR / "soccerdata" / "WhoScored" / "events"
        missing = 0
        for gid, (r, match, home, away) in pending.items():
            if control.should_stop():
                break
            path = root / f"{r['league']}_{r['season']}" / f"{gid}.json"
            data = json.loads(path.read_text(encoding="utf-8") or "null") if path.exists() else None
            if not data:
                missing += 1
                if not err:
                    _record_scan(conn, match, "whoscored", True)
                committed += 1
                if committed % 10 == 0:
                    conn.commit()
                continue
            kadro_before = out.get("kadro", 0)
            bosluk_before = out.get("bosluk", 0)
            for side, team_id in (("home", home), ("away", away)):
                players, formation = whoscored_players(data, side)
                backup.store_team(conn, match, team_id, "whoscored", players, formation, out)
            wrote_any = out.get("kadro", 0) > kadro_before or out.get("bosluk", 0) > bosluk_before
            has_ws = (
                wrote_any
                or conn.execute(
                    "SELECT 1 FROM lineups WHERE match_id = ? AND source = 'whoscored' LIMIT 1",
                    (match,),
                ).fetchone()
                is not None
                or conn.execute(
                    "SELECT 1 FROM player_match_stats WHERE match_id = ? AND rating_ws IS NOT NULL LIMIT 1",
                    (match,),
                ).fetchone()
                is not None
            )
            _record_scan(conn, match, "whoscored", not has_ws)
            committed += 1
            if committed % 10 == 0:
                conn.commit()
        conn.commit()
        if missing:
            out["hatalar"].append(f"WhoScored {init['leagues']}: {missing} maçın sayfası alınamadı")
    return _done(out)


MISSING_DAYS = 4  # bu kadar gun icindeki maclarin sakat/cezali listesi her gun yenilenir


def load_whoscored_missing(conn: sqlite3.Connection, days: int = MISSING_DAYS) -> dict:
    """WhoScored mac onu sayfasindan sakat ve cezali oyuncular (yaklasan maclar).

    Tahmini 11 bu listeyle kurulur; serbest eslesmede de takimin en son listesi kullanilir. Sayfa her gun
    yeniden indirilir (sakatlik durumu degisir). Satirlar source='whoscored' ile yazilir; ayni macin
    eski WhoScored satirlari silinir, baska kaynagin (API-Football) satirlarina dokunulmaz.
    """
    global _BROWSER_BATCH_USED
    if not (on("whoscored") and installed()):
        return {}
    out = {**_report(), "eksik": 0}
    now = datetime.now(UTC)
    limit = (now + timedelta(days=days)).isoformat()
    for _info, init, _df, games in _each_league(conn, "WhoScored", "whoscored", out, finished=False):
        soon = {}
        for r, m, h, a in games:
            if control.should_stop() or _BROWSER_BATCH_USED >= min(
                20, max(1, int(_cfg().get("browser_batch_limit", 20)))
            ):
                break
            ko = conn.execute("SELECT kickoff_utc FROM matches WHERE id = ?", (m,)).fetchone()[0]
            if now.isoformat() < ko <= limit and str(r.get("game_id") or "nan") != "nan":
                soon[int(r["game_id"])] = (r, m, h, a)
                _BROWSER_BATCH_USED += 1
        if not soon:
            continue
        root = config.DATA_DIR / "soccerdata" / "WhoScored" / "previews"
        for gid, (r, *_x) in soon.items():  # onbellekteki eski sayfa: guncel liste icin silinir
            (root / f"{r['league']}_{r['season']}" / f"{gid}.html").unlink(missing_ok=True)
        df, err = _call("WhoScored", "read_missing_players", init, match_id=list(soon))
        if err:
            out["hatalar"].append(f"WhoScored {init['leagues']} sakat/cezalı listesi: {err}")
            continue
        rows = df.reset_index().to_dict("records") if df is not None and len(df) else []
        fetched = now.isoformat(timespec="seconds")
        for gid, (r, match, home, away) in soon.items():
            conn.execute("DELETE FROM unavailable WHERE match_id = ? AND source = 'whoscored'", (match,))
            for team_name, team_id in ((r["home_team"], home), (r["away_team"], away)):
                players = [x for x in rows if _int(x.get("game_id")) == gid and x.get("team") == team_name]
                found = backup._match(conn, team_id, [{"name": x["player"]} for x in players])
                for x in players:
                    status, hit = found.get(str(x["player"]).strip(" .-\t"), ("yok", None))
                    if status == "belirsiz":
                        out["eslesmeyen_oyuncu"].append(x["player"])
                        continue
                    pid = (
                        hit["player_id"]
                        if status == "ok"
                        else conn.execute(
                            "INSERT INTO players (team_id, name) VALUES (?, ?)", (team_id, x["player"])
                        ).lastrowid
                    )
                    kind = "doubtful" if "doubt" in str(x.get("status") or "").lower() else "missing"
                    conn.execute(
                        "INSERT OR REPLACE INTO unavailable (match_id, team_id, player_id, kind, reason,"
                        " fetched_at_utc, source) VALUES (?, ?, ?, ?, ?, ?, 'whoscored')",
                        (match, team_id, pid, kind, x.get("reason"), fetched),
                    )
                    out["eksik"] += 1
            conn.commit()
    return _done(out)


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


def load_fbref(conn: sqlite3.Connection) -> dict:
    """FBref: bitmis maclarin kadrosu, dakika, gol, asist, sut, kart, oyuncu xG'si ve bos mac xG'si."""
    if not (on("fbref") and installed()):
        return {}
    out = _report()
    committed = 0
    for info, init, df, games in _each_league(conn, "FBref", "fbref", out):
        for r, match, _h, _a in games:  # mac xG'si fiksturde: bos olani doldur
            xg = (_num(r.get("home_xg")), _num(r.get("away_xg")))
            out["bosluk"] += repo.set_xg(conn, match, *xg, "fbref")
        pending = {
            r["game"]: (m, h, a)
            for r, m, h, a in _browser_candidates(conn, "fbref", info, games, out)
            if str(r.get("game_id") or "nan") != "nan"
        }
        ids = list({str(r["game_id"]) for r in df.reset_index().to_dict("records") if r["game"] in pending})
        if not ids:
            for match, _, _ in pending.values():
                _record_scan(conn, match, "fbref", True)
            conn.commit()
            continue
        lineup, err = _call("FBref", "read_lineup", init, match_id=ids)
        stats, err2 = _call("FBref", "read_player_match_stats", init, stat_type="summary", match_id=ids)
        for e in (err, err2):
            if e:
                out["hatalar"].append(f"FBref {init['leagues']} maç sayfaları: {e}")
        if lineup is None:
            if not err and not err2:
                for match, _, _ in pending.values():
                    _record_scan(conn, match, "fbref", True)
                conn.commit()
            continue
        by_player = (
            {(s.get("game"), s.get("team"), s.get("player")): s for s in _flat(stats)}
            if stats is not None
            else {}
        )
        games_by: dict = {}
        for row in _flat(lineup):
            games_by.setdefault(row["game"], {}).setdefault(row["team"], []).append(row)
        for game, sides in games_by.items():
            if control.should_stop():
                break
            if game not in pending:
                continue
            match, home, away = pending[game]
            kadro_before = out.get("kadro", 0)
            bosluk_before = out.get("bosluk", 0)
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
            wrote_any = out.get("kadro", 0) > kadro_before or out.get("bosluk", 0) > bosluk_before
            has_fb = (
                wrote_any
                or conn.execute(
                    "SELECT 1 FROM lineups WHERE match_id = ? AND source = 'fbref' LIMIT 1", (match,)
                ).fetchone()
                is not None
                or conn.execute(
                    "SELECT 1 FROM player_match_stats WHERE match_id = ? AND xg IS NOT NULL LIMIT 1",
                    (match,),
                ).fetchone()
                is not None
            )
            _record_scan(conn, match, "fbref", not has_fb)
            committed += 1
            if committed % 10 == 0:
                conn.commit()
        processed = {pending[g][0] for g in games_by if g in pending}
        if not control.should_stop() and not err and not err2:
            for match, _, _ in pending.values():
                if match not in processed:
                    _record_scan(conn, match, "fbref", True)
        conn.commit()
    return _done(out)


def load_sofascore(conn: sqlite3.Connection) -> dict:
    """Sofascore: eksik mac skorlari; baska kaynagi olmayan ligde (create) bitmis maclari acar.

    soccerdata'da Sofascore yalniz fikstur ve skor veriyor; kutuphane yalniz bitmis maca skor yazar.
    """
    if not (on("sofascore") and installed()):
        return {}
    out = {"sonuc": 0, "yeni_mac": 0, "eslesmeyen_takim": [], "hatalar": [], "notlar": []}
    cutoff = _date_cutoff()
    processed = 0
    for _info, _init, _df, games in _each_league(conn, "Sofascore", "sofascore", out, finished=False):
        if control.should_stop():
            break
        for r, match, _, _ in games:
            if control.should_stop():
                break
            if cutoff and str(r.get("date") or "")[:10] < cutoff:
                continue
            hg, ag = _score(r)
            if hg is None or ag is None:
                continue
            cur = conn.execute(
                "UPDATE matches SET home_goals = ?, away_goals = ?, status = 'FT'"
                " WHERE id = ? AND home_goals IS NULL",
                (hg, ag, match),
            )
            out["sonuc"] += cur.rowcount
            processed += 1
            if processed % 10 == 0:
                conn.commit()
    conn.commit()
    out["eslesmeyen_takim"] = sorted(set(out["eslesmeyen_takim"]))
    return out
