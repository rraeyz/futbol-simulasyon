"""Kotasiz, anahtarsiz sonuc kaynaklari.

- football-data.co.uk: Avrupa'nin 17 ligi + 16 ek lig; sonuc, bazi liglerde xG, kapanis oranlari.
- martj42/international_results (CC0): milli maclar.

Ham dosyalar data/raw/ altinda onbellege alinir; gecmis sezonlar bir kez, guncel sezon gunde iki kez
indirilir.
Ayni mac API-Football'dan da geldiyse tekrar yazilmaz (takim + tarih eslemesi).
"""

import csv
import difflib
import io
import json
import logging
import socket
import sqlite3
import time
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from matchsim import config
from matchsim.db import aliases, repo
from matchsim.ingest import control, keypool
from matchsim.ingest.fixtures import find_duplicate

log = logging.getLogger("matchsim.free")
FD_BASE = "https://www.football-data.co.uk"
INTL_URL = "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"
LONDON = ZoneInfo("Europe/London")
_LAST_SOURCE_REQUEST: dict[str, float] = {}

# Milli mac arsivindeki turnuva adi -> API-Football kimligi (9000/9001 bizim kodumuz).
TOURNAMENTS = {
    "FIFA World Cup": 1,
    "UEFA Euro": 4,
    "UEFA Nations League": 5,
    "African Cup of Nations": 6,
    "AFC Asian Cup": 7,
    "Copa América": 9,
    "Friendly": 10,
    "Gold Cup": 22,
    "AFC Asian Cup qualification": 35,
    "African Cup of Nations qualification": 36,
    "CONCACAF Nations League": 536,
    "UEFA Euro qualification": 960,
    "FIFA World Cup qualification": 9001,
}
OWN_LEAGUES = {9000: "Diğer milli turnuvalar", 9001: "Dünya Kupası elemeleri"}


def season_start(today: date | None = None) -> int:
    today = today or datetime.now(UTC).date()
    return today.year if today.month >= 7 else today.year - 1


def _download(
    url: str, name: str, max_age_h: float | None, conn: sqlite3.Connection, source: str, headers=None
) -> str:
    """max_age_h=None: bir kez indir, hep onbellekten oku."""
    path = config.RAW_DIR / source / name
    if path.exists() and _is_html(path.read_bytes()):  # eski surumun onbellege aldigi engel sayfasi
        path.unlink()
    if path.exists() and (max_age_h is None or time.time() - path.stat().st_mtime < max_age_h * 3600):
        return path.read_bytes().decode("utf-8-sig", errors="replace")
    resp = _get_with_pool(conn, source, url, headers)
    if resp.status_code == 404:
        return ""
    if not resp.ok:  # adresi hata metnine koyma: bazi kaynaklarda anahtar adreste (loga dusmesin)
        raise RuntimeError(f"{source}: HTTP {resp.status_code}")
    if name.endswith((".csv", ".json")) and _is_html(resp.content):  # erisim engeli / yonlendirme sayfasi
        raise RuntimeError(f"{source}: veri yerine web sayfası geldi (site bu ağdan engelli olabilir)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(resp.content)
    return resp.content.decode("utf-8-sig", errors="replace")


# anahtarli kaynaklar: cagiran adreste/basliklarda ilk anahtari verir, havuzdaki digerleri onun yerine konur
KEY_ENVS = {
    "football_data_org": "FOOTBALL_DATA_ORG_KEY",
    "odds_api": "ODDS_API_KEY",
    "beyondelo": "BEYONDELO_KEY",
}


def _get_with_pool(conn: sqlite3.Connection, source: str, url: str, headers=None) -> requests.Response:
    """Anahtar 401/403/429 ya da baglanti hatasi verirse havuzdaki siradaki anahtarla tekrar dener."""
    env = KEY_ENVS.get(source)
    primary = config.env(env) if env else None
    keys = keypool.usable(conn, source, env) if primary else [None]
    if not keys:
        raise RuntimeError(f"{source}: kullanılabilir anahtar kalmadı (hepsi bugün hata verdi)")
    for i, key in enumerate(keys):
        last = i == len(keys) - 1
        u, h = url, headers
        if key:
            u = url.replace(primary, key)
            h = {k: v.replace(primary, key) for k, v in (headers or {}).items()}
        if control.should_stop():
            raise InterruptedError("Durdurma isteği alındı")
        conn.commit()  # yazma kilidi ag beklenirken tutulmasin (arayuz ayni veritabanini okuyor)
        if source == "espn":
            delay = 1 - (time.monotonic() - _LAST_SOURCE_REQUEST.get(source, 0))
            if delay > 0:
                if control.wait_stop(delay):
                    raise InterruptedError("Durdurma isteği alındı")
        try:
            resp = requests.get(u, headers=h, timeout=(8, 20))
            _LAST_SOURCE_REQUEST[source] = time.monotonic()
        except requests.exceptions.SSLError as e:
            raise RuntimeError(_ssl_hint(source, url)) from e
        except (requests.ConnectionError, requests.Timeout) as e:
            if key is None or last:
                raise
            log.warning("%s: baglanti hatasi (%s), siradaki anahtar", source, type(e).__name__)
            continue
        repo.add_usage(conn, source)
        if key:
            repo.add_usage(conn, keypool.counter(source, key))
            if resp.status_code in keypool.HTTP_FAIL:
                keypool.mark(conn, source, key, keypool.HTTP_FAIL[resp.status_code])
                if not last:
                    continue
        return resp
    raise AssertionError("ulasilamaz")  # son anahtarin yaniti her zaman dondurulur


def _ssl_hint(source: str, url: str) -> str:
    """Sertifika hatasi cogunlukla agdaki engelden gelir; kullaniciya adin nereye cozuldugunu soyler."""
    host = urlsplit(url).hostname or "?"  # yalnizca ad: adresteki anahtar hata metnine girmesin
    try:
        ips = sorted({a[4][0] for a in socket.getaddrinfo(host, 443)})
    except OSError:
        ips = ["çözülemedi"]
    return (
        f"{source}: {host} ile güvenli bağlantı kurulamadı (sertifika doğrulanamadı; bu ağda ad "
        f"{', '.join(ips)} adresine çözülüyor). İnternet sağlayıcısı siteyi engelliyor olabilir: "
        "bilgisayarın DNS sunucusunu değiştirmeyi (ör. 1.1.1.1 veya 8.8.8.8) deneyin."
    )


def _is_html(content: bytes) -> bool:
    return content.lstrip()[:15].lower().startswith((b"<!doctype", b"<html", b"<head", b"<?xml"))


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _kickoff(d: str, t: str | None) -> str:
    day = datetime.strptime(d, "%d/%m/%Y" if len(d.split("/")[-1]) == 4 else "%d/%m/%y")
    if t:
        hh, mm = t.split(":")[:2]
        local = day.replace(hour=int(hh), minute=int(mm), tzinfo=LONDON)  # sitenin saatleri Ingiltere saati
        return local.astimezone(UTC).isoformat(timespec="seconds")
    return day.replace(hour=12, tzinfo=UTC).isoformat(timespec="seconds")


def _ensure_league(conn, league_id: int, name: str, country: str, season: int) -> None:
    conn.execute(
        "INSERT INTO leagues (id, name, country, season) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET season = max(coalesce(season, 0), excluded.season),"
        " name = excluded.name",
        (league_id, name, country, season),
    )


def store_match(
    conn: sqlite3.Connection,
    competition: int,
    season: int,
    kickoff: str,
    home: int,
    away: int,
    hg: int,
    ag: int,
    source: str,
    neutral: bool = False,
    xg: tuple[float | None, float | None] = (None, None),
    round_: str | None = None,
    stats: dict | None = None,
) -> tuple[int, bool]:
    """(match_id, yeni_mi). Var olan kayitta yalniz eksik skor/xG tamamlanir.

    stats: {home_ht, away_ht, home_sot, away_sot, home_red, away_red} (ilk yari golu, isabetli sut, kirmizi).
    """
    stats = {k: v for k, v in (stats or {}).items() if v is not None}
    dup = find_duplicate(conn, home, away, kickoff)
    if dup is not None:
        conn.execute(
            "UPDATE matches SET home_goals = coalesce(home_goals, ?), away_goals = coalesce(away_goals, ?),"
            " status = CASE WHEN home_goals IS NULL THEN 'FT' ELSE status END WHERE id = ?",
            (hg, ag, dup),
        )
        repo.set_xg(conn, dup, *xg, source)
        mid = dup
    else:
        mid = conn.execute(
            "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id, away_team_id,"
            " neutral, status, home_goals, away_goals, home_xg, away_xg, xg_source, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'FT', ?, ?, ?, ?, ?, ?)",
            (
                competition,
                season,
                round_,
                kickoff,
                home,
                away,
                int(neutral),
                hg,
                ag,
                *xg,
                source if None not in xg else None,
                source,
            ),
        ).lastrowid
    if stats:  # sutun adlari sabit kumeden (STATS), kullanici girdisi degil
        cols = ", ".join(f"{k} = coalesce({k}, ?)" for k in stats if k in STATS)
        conn.execute(
            f"UPDATE matches SET {cols} WHERE id = ?", (*[stats[k] for k in stats if k in STATS], mid)
        )
    return mid, dup is None


STATS = {  # matches sutunu -> football-data.co.uk sutunu
    "home_ht": "HTHG",
    "away_ht": "HTAG",
    "home_sot": "HST",
    "away_sot": "AST",
    "home_red": "HR",
    "away_red": "AR",
}


def _int(v):
    f = _float(v)
    return None if f is None else int(f)


CLOSING = {  # (bahisci, pazar, sonuc) -> sutun
    ("Pinnacle", "1x2"): ("PSCH", "PSCD", "PSCA"),
    ("Ortalama", "1x2"): ("AvgCH", "AvgCD", "AvgCA"),
    ("Pinnacle", "ou"): ("PC>2.5", "PC<2.5"),
    ("Ortalama", "ou"): ("AvgC>2.5", "AvgC<2.5"),
}
OUTCOMES = {"1x2": ("Home", "Draw", "Away"), "ou": ("Over 2.5", "Under 2.5")}


def _store_closing(conn, match_id: int, kickoff: str, row: dict) -> None:
    if conn.execute(
        "SELECT 1 FROM odds WHERE match_id = ? AND minutes_before_kickoff = 0 AND missing = 0", (match_id,)
    ).fetchone():
        return
    rows = []
    for (bm, market), cols in CLOSING.items():
        prices = [_float(row.get(c)) for c in cols]
        if all(p and p > 1 for p in prices):
            rows += [
                (match_id, bm, market, o, p, kickoff) for o, p in zip(OUTCOMES[market], prices, strict=True)
            ]
    conn.executemany(
        "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
        " minutes_before_kickoff, source_updated_utc, missing, source)"
        " VALUES (?, ?, ?, ?, ?, ?, 0, NULL, 0, 'football_data_uk')",
        rows,
    )


def _load_rows(conn, rows: list[dict], league: int, country: str, season_of, src_name: str) -> dict:
    source = "football_data_uk"
    out = {"new": 0, "known": 0}
    team_cache: dict[str, int] = {}
    existing: set[tuple[str, int, int]] = {
        (r[0][:10], r[1], r[2])
        for r in conn.execute(
            "SELECT kickoff_utc, home_team_id, away_team_id FROM matches"
            " WHERE competition = ? AND source = 'football_data_uk' AND home_goals IS NOT NULL",
            (league,),
        )
    }
    dirty = 0
    for r in rows:
        if control.should_stop():
            break
        home_name, away_name = r.get("HomeTeam") or r.get("Home"), r.get("AwayTeam") or r.get("Away")
        hg, ag = r.get("FTHG", r.get("HG")), r.get("FTAG", r.get("AG"))
        if not home_name or not away_name or hg in (None, "") or ag in (None, ""):
            continue
        season = season_of(r)
        if season is None:
            continue
        kickoff = _kickoff(r["Date"], r.get("Time"))
        home = team_cache.get(home_name)
        if home is None:
            home = team_cache[home_name] = aliases.find_or_create(conn, source, home_name, home_name, country)
        away = team_cache.get(away_name)
        if away is None:
            away = team_cache[away_name] = aliases.find_or_create(conn, source, away_name, away_name, country)
        if home == away:
            continue
        sig = (kickoff[:10], home, away)
        if sig in existing:
            out["known"] += 1
            continue
        mid, new = store_match(
            conn,
            league,
            season,
            kickoff,
            home,
            away,
            int(float(hg)),
            int(float(ag)),
            source,
            xg=(_float(r.get("HxG")), _float(r.get("AxG"))),
            stats={k: _int(r.get(c)) for k, c in STATS.items()},
        )
        _store_closing(conn, mid, kickoff, r)
        existing.add(sig)
        out["new" if new else "known"] += 1
        dirty += 1
        if dirty >= 200:
            conn.commit()
            dirty = 0
    if dirty:
        conn.commit()
    return out


def football_data_uk_enabled() -> bool:
    """football-data.co.uk acik mi (Ayarlar -> Veri kaynaklari; VPN ile ayri calistirmak icin)."""
    fd = (config.settings().get("free_sources") or {}).get("football_data_uk") or {}
    return bool(fd.get("enabled", True))


def load_football_data_uk(conn: sqlite3.Connection, only: set[int] | None = None) -> dict:
    """Ayarlardaki tum ligler; only: sadece bu API-Football lig kimlikleri."""
    if not football_data_uk_enabled():
        return {}
    cfg = config.settings()["free_sources"]["football_data_uk"]
    current = season_start()
    first = current - cfg["seasons_back"]
    report = {}
    ssl_fails = 0
    for code, (league, country, title) in cfg["divisions"].items():
        if control.should_stop() or ssl_fails >= 2:
            break
        if only and league not in only:
            continue
        for season in range(first, current + 1):
            if control.should_stop() or ssl_fails >= 2:
                break
            yy = f"{season % 100:02d}{(season + 1) % 100:02d}"
            try:
                text = _download(
                    f"{FD_BASE}/mmz4281/{yy}/{code}.csv",
                    f"{code}_{yy}.csv",
                    cfg["refresh_hours"] if season == current else None,
                    conn,
                    "football_data_uk",
                )
            except InterruptedError:
                break
            except Exception as e:
                log.warning("football-data.co.uk %s %s alinamadi: %s", code, yy, e)
                report.setdefault("hatalar", []).append(f"{code}-{season}: {e}")
                if "güvenli bağlantı" in str(e) or "web sayfası geldi" in str(e):
                    ssl_fails += 1
                continue
            ssl_fails = 0
            rows = list(csv.DictReader(io.StringIO(text)))
            if not rows:
                continue
            _ensure_league(conn, league, title, country, season)
            r = _load_rows(conn, rows, league, country, lambda _r, s=season: s, code)
            report[f"{code}-{season}"] = r["new"]
    for code, (league, country, title) in cfg.get("extra", {}).items():
        if control.should_stop() or ssl_fails >= 2:
            break
        if only and league not in only:
            continue
        try:
            text = _download(
                f"{FD_BASE}/new/{code}.csv", f"{code}.csv", cfg["refresh_hours"], conn, "football_data_uk"
            )
        except InterruptedError:
            break
        except Exception as e:
            log.warning("football-data.co.uk %s alinamadi: %s", code, e)
            report.setdefault("hatalar", []).append(f"{code}: {e}")
            if "güvenli bağlantı" in str(e) or "web sayfası geldi" in str(e):
                ssl_fails += 1
            continue
        ssl_fails = 0
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            continue

        def season_of(r):
            s = int(str(r.get("Season", "0"))[:4] or 0)
            return s if s >= first else None

        _ensure_league(conn, league, title, country, current)
        report[code] = _load_rows(conn, rows, league, country, season_of, code)["new"]
    log.info("football-data.co.uk: %s", report)
    return report


def load_international(conn: sqlite3.Connection) -> dict:
    if control.should_stop():
        return {"new": 0, "known": 0}
    cfg = config.settings()["free_sources"]["international"]
    text = _download(INTL_URL, "results.csv", 12, conn, "intl")
    for lid, name in OWN_LEAGUES.items():
        _ensure_league(conn, lid, name, "World", season_start())
    # Mevcut milli maclari ve takim adlarini bellege al: 33 bin bilindik satirda binlerce fsync yapma
    team_cache: dict[str, int] = dict(
        conn.execute("SELECT source_key, team_id FROM team_aliases WHERE source = 'intl'").fetchall()
    )
    existing: set[tuple[str, int, int]] = {
        (r[0][:10], r[1], r[2])
        for r in conn.execute(
            "SELECT kickoff_utc, home_team_id, away_team_id FROM matches"
            " WHERE source = 'intl' AND home_goals IS NOT NULL"
        )
    }
    out = {"new": 0, "known": 0}
    dirty = 0
    for r in csv.DictReader(io.StringIO(text)):
        if control.should_stop():
            break
        if r["date"] < cfg["since"] or r["home_score"] in ("", "NA") or r["away_score"] in ("", "NA"):
            continue
        hname, aname = r["home_team"], r["away_team"]
        home = team_cache.get(hname)
        if home is None:
            home = team_cache[hname] = aliases.find_or_create(conn, "intl", hname, hname, None, national=True)
        away = team_cache.get(aname)
        if away is None:
            away = team_cache[aname] = aliases.find_or_create(conn, "intl", aname, aname, None, national=True)
        sig = (r["date"][:10], home, away)
        if sig in existing:
            out["known"] += 1
            continue
        comp = TOURNAMENTS.get(r["tournament"], 9000)
        _, new = store_match(
            conn,
            comp,
            int(r["date"][:4]),
            f"{r['date']}T12:00:00+00:00",
            home,
            away,
            int(r["home_score"]),
            int(r["away_score"]),
            "intl",
            neutral=r["neutral"].upper() == "TRUE",
            round_=r["tournament"],
        )
        existing.add(sig)
        out["new" if new else "known"] += 1
        dirty += 1
        if dirty >= 500:
            conn.commit()
            dirty = 0
    conn.commit()
    log.info("milli maclar: %s", out)
    return out


def load_fixtures(conn: sqlite3.Connection) -> int:
    """Onumuzdeki gunlerin maclari (football-data.co.uk haftalik fikstur dosyalari); API gerekmez."""
    if control.should_stop() or not football_data_uk_enabled():
        return 0
    cfg = config.settings()["free_sources"]["football_data_uk"]
    by_country = {country: league for league, country, _ in cfg.get("extra", {}).values()}
    n = 0
    files = (("fixtures.csv", "fixtures.csv"), ("new_league_fixtures.csv", "new_fixtures.csv"))
    for path, name in files:
        if control.should_stop():
            break
        text = _download(f"{FD_BASE}/{path}", name, 6, conn, "football_data_uk")
        dirty = 0
        for r in csv.DictReader(io.StringIO(text)):
            if control.should_stop():
                break
            if r.get("Div"):
                league, country, _ = cfg["divisions"].get(r["Div"], (None, None, None))
            else:
                country = r.get("Country")
                league = by_country.get(country)
            home_name, away_name = r.get("HomeTeam") or r.get("Home"), r.get("AwayTeam") or r.get("Away")
            if league is None or not home_name or not away_name:
                continue
            kickoff = _kickoff(r["Date"], r.get("Time"))
            home = aliases.find_or_create(conn, "football_data_uk", home_name, home_name, country)
            away = aliases.find_or_create(conn, "football_data_uk", away_name, away_name, country)
            if find_duplicate(conn, home, away, kickoff) is None:
                conn.execute(
                    "INSERT INTO matches (competition, season, kickoff_utc, home_team_id, away_team_id,"
                    " status, source) VALUES (?, ?, ?, ?, ?, 'NS', 'football_data_uk')",
                    (league, season_start(), kickoff, home, away),
                )
                n += 1
                dirty += 1
                if dirty >= 100:
                    conn.commit()
                    dirty = 0
    conn.commit()
    log.info("fikstur: %s yeni mac", n)
    return n


FDORG_BASE = "https://api.football-data.org/v4"
FDORG_COMPETITIONS = {"CL": (2, "UEFA Champions League")}  # ucretsiz planda UEFA'dan yalniz Sampiyonlar Ligi
FDORG_ROUNDS = {
    "LEAGUE_STAGE": "League Stage",
    "PLAYOFFS": "Knockout Round Play-offs",
    "LAST_16": "Round of 16",
    "QUARTER_FINALS": "Quarter-finals",
    "SEMI_FINALS": "Semi-finals",
    "FINAL": "Final",
}


def load_football_data_org(conn: sqlite3.Connection) -> dict:
    """football-data.org (ucretsiz anahtar): guncel sezon UEFA sonuclari ve kalan fikstur.

    Lig basina 2 istek (takimlar + maclar), 6 saat onbellek; ucretsiz sinir dakikada 10 istek.
    """
    key = config.env("FOOTBALL_DATA_ORG_KEY")
    if not key:
        return {}
    headers = {"X-Auth-Token": key}
    out = {}
    for code, (league, title) in FDORG_COMPETITIONS.items():
        teams = json.loads(
            _download(
                f"{FDORG_BASE}/competitions/{code}/teams",
                f"{code}_teams.json",
                24,
                conn,
                "football_data_org",
                headers,
            )
            or "{}"
        ).get("teams", [])
        country = {t["id"]: t["area"]["name"] for t in teams}
        data = json.loads(
            _download(
                f"{FDORG_BASE}/competitions/{code}/matches",
                f"{code}_matches.json",
                6,
                conn,
                "football_data_org",
                headers,
            )
            or "{}"
        )
        new = 0
        for m in data.get("matches", []):
            h, a = m["homeTeam"], m["awayTeam"]
            if not h.get("id") or not a.get("id"):  # kurasi cekilmemis eleme maci
                continue
            season = int(m["season"]["startDate"][:4])
            _ensure_league(conn, league, title, "World", season)
            home = aliases.find_or_create(
                conn, "football_data_org", str(h["id"]), h["name"], country.get(h["id"])
            )
            away = aliases.find_or_create(
                conn, "football_data_org", str(a["id"]), a["name"], country.get(a["id"])
            )
            kickoff = m["utcDate"].replace("Z", "+00:00")
            stage = FDORG_ROUNDS.get(m["stage"], m["stage"])
            round_ = f"{stage} - {m['matchday']}" if m["stage"] == "LEAGUE_STAGE" else stage
            score = m["score"].get("regularTime") or m["score"]["fullTime"]  # uzatma golleri ayri
            if m["status"] == "FINISHED" and score["home"] is not None:
                _, created = store_match(
                    conn,
                    league,
                    season,
                    kickoff,
                    home,
                    away,
                    score["home"],
                    score["away"],
                    "football_data_org",
                    neutral=m["stage"] == "FINAL",
                    round_=round_,
                )
                new += created
            elif find_duplicate(conn, home, away, kickoff) is None:
                conn.execute(
                    "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id,"
                    " away_team_id, neutral, status, source)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 'NS', 'football_data_org')",
                    (league, season, round_, kickoff, home, away, int(m["stage"] == "FINAL")),
                )
                new += 1
        out[code] = new
    if linked := _link_fdorg_teams(conn, headers):
        out["arma"] = linked
    conn.commit()
    log.info("football-data.org: %s", out)
    return out


# ucretsiz planin lig takim listeleri: takim armasi (crests.football-data.org) icin kimlik eslemesi
FDORG_TEAM_LISTS = {"PL": 39, "PD": 140, "BL1": 78, "SA": 135, "FL1": 61, "DED": 88, "PPL": 94, "ELC": 40}


def _link_fdorg_teams(conn: sqlite3.Connection, headers: dict) -> int:
    """Lig takimlarini football-data.org kimligine baglar (haftada bir, lig basina 1 istek).

    Yalnizca o ligde mac oynamis takimlar arasinda eslenir; yeni takim acilmaz.
    """
    linked, season = 0, season_start()
    for code, league in FDORG_TEAM_LISTS.items():
        if control.should_stop():
            break
        known = [
            r[0]
            for r in conn.execute(
                "SELECT home_team_id FROM matches WHERE competition = ? AND season >= ?"
                " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season >= ?",
                (league, season - 1, league, season - 1),
            )
        ]
        if not known:
            continue
        cached = config.RAW_DIR / "football_data_org" / f"{code}_teams.json"
        if not cached.exists() or time.time() - cached.stat().st_mtime > 7 * 24 * 3600:
            if control.wait_stop(6.5):  # ucretsiz sinir dakikada 10 istek; durdurma sinyali hemen uyandirir
                break
        teams = json.loads(
            _download(
                f"{FDORG_BASE}/competitions/{code}/teams",
                f"{code}_teams.json",
                7 * 24,
                conn,
                "football_data_org",
                headers,
            )
            or "{}"
        ).get("teams", [])
        for t in teams:
            team_id = _resolve_team(conn, t["name"], known, source="football_data_org_name") or (
                _resolve_team(conn, t["shortName"], known, source="football_data_org_name")
                if t.get("shortName")
                else None
            )
            if team_id is not None:
                aliases.add(conn, team_id, "football_data_org", str(t["id"]))
                linked += 1
    return linked


ODDS_BASE = "https://api.the-odds-api.com/v4/sports"
# spor -> yarisma; /odds pazar basina 1 kredi (h2h + totals = 2), gunde bir: ~240/ay (500 ucretsiz)
ODDS_SPORTS = {
    "soccer_turkey_super_league": 203,
    "soccer_uefa_champs_league": 2,
    "soccer_uefa_europa_league": 3,
    "soccer_uefa_europa_conference_league": 848,
}
UEFA_TITLES = {2: "UEFA Champions League", 3: "UEFA Europa League", 848: "UEFA Europa Conference League"}


def _resolve_team(
    conn: sqlite3.Connection,
    name: str,
    candidates: list[int] | None = None,
    source: str = "odds_api",
    fuzzy: bool = True,
    country: str | None = None,
) -> int | None:
    """Var olan takima bagla; emin olunamazsa None (yeni takim acilmaz, eslesmeyen listelenir).

    fuzzy=False: yalnizca kesin esleme (kaynak adi, baska kaynakta ayni ad, elle esleme, ayni yazilis).
    Bulanik/_contains asamasinda ayni kaynakta zaten takma adi olan takima ve farkli ulkeye baglanmaz.
    """
    team_id = aliases.lookup(conn, source, name)
    if team_id is not None:
        return team_id
    same_rows = conn.execute(
        "SELECT DISTINCT t.id, t.country FROM team_aliases a JOIN teams t ON t.id = a.team_id"
        " WHERE a.source_key = ?",
        (name,),
    ).fetchall()
    if country:
        same_rows = [r for r in same_rows if r["country"] is None or r["country"] == country]
    same = {r["id"] for r in same_rows}
    if len(same) == 1 and (not candidates or same <= set(candidates)):  # baska kaynakta ayni ad, tek takim
        aliases.add(conn, same.pop(), source, name)
        return aliases.lookup(conn, source, name)
    source_name = name
    name = aliases._manual_name(source, name) or name
    where = f"t.id IN ({','.join('?' * len(candidates))})" if candidates else "t.national = 0"
    rows = conn.execute(
        "SELECT t.id, t.name, t.country,"
        " EXISTS (SELECT 1 FROM team_aliases a WHERE a.team_id = t.id AND a.source = ?) AS has_source"
        f" FROM teams t WHERE {where}",
        (source, *(candidates or ())),
    ).fetchall()
    target_keys = aliases._equivalent_keys(source_name, source) | aliases._equivalent_keys(name, source)
    exact_rows = [r for r in rows if aliases._key(r["name"]) in target_keys]
    if country:
        exact_rows = [r for r in exact_rows if r["country"] is None or r["country"] == country]
    hit = [r["id"] for r in exact_rows]
    if not hit and fuzzy:
        fuzzy_rows = [
            r
            for r in rows
            if not r["has_source"] and (not country or r["country"] is None or r["country"] == country)
        ]
        keys: dict[str, list[int]] = {}
        for r in fuzzy_rows:
            keys.setdefault(aliases._key(r["name"]), []).append(r["id"])
        target = aliases._key(name)
        close = difflib.get_close_matches(target, list(keys), n=2, cutoff=0.88)
        if len(close) != 1:
            close = [k for k in keys if aliases._contains(target, k)]
        hit = keys[close[0]] if len(close) == 1 else []
    if len(hit) != 1:
        return None
    aliases.add(conn, hit[0], source, source_name)
    return hit[0]


def _uefa_round(kickoff: datetime) -> str:
    """Lig asamasi ocak sonunda biter; subattan sonraki maclar eleme turudur."""
    season = season_start(kickoff.date())
    return "League Stage" if kickoff.date().isoformat() < f"{season + 1}-02-01" else "Knockout"


def load_odds_scores(conn: sqlite3.Connection) -> dict:
    """The Odds API /scores: son 3 gunde biten UEFA maclarinin sonucu (tablo elle girilmeden guncel kalir).

    Kredi korunur: bir turnuva icin ancak son 3 gunde sonucu eksik maci varsa istek atilir (2 kredi).
    """
    key = config.env("ODDS_API_KEY")
    if not key:
        return {}
    now = datetime.now(UTC)
    out = {"sonuc": 0, "eslesmeyen": []}
    for sport, league in ODDS_SPORTS.items():
        if (
            league not in UEFA_TITLES
            or not conn.execute(
                "SELECT 1 FROM matches WHERE competition = ? AND home_goals IS NULL"
                " AND kickoff_utc < ? AND kickoff_utc >= ?",
                (league, (now - timedelta(hours=2)).isoformat(), (now - timedelta(days=3)).isoformat()),
            ).fetchone()
        ):
            continue
        events = json.loads(
            _download(
                f"{ODDS_BASE}/{sport}/scores/?apiKey={key}&daysFrom=3",
                f"{sport}_scores_{now:%Y%m%d%H}.json",
                6,
                conn,
                "odds_api",
            )
            or "[]"
        )
        for ev in events:
            if not ev.get("completed") or not ev.get("scores"):
                continue
            kickoff = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
            ko = kickoff.isoformat(timespec="seconds")
            home, away = _resolve_team(conn, ev["home_team"]), _resolve_team(conn, ev["away_team"])
            if home is None or away is None:
                out["eslesmeyen"] += [
                    n for n, t in ((ev["home_team"], home), (ev["away_team"], away)) if t is None
                ]
                continue
            goals = {sc["name"]: int(sc["score"]) for sc in ev["scores"]}
            hg, ag = goals[ev["home_team"]], goals[ev["away_team"]]
            mid = find_duplicate(conn, home, away, ko)
            if mid is None:
                _ensure_league(conn, league, UEFA_TITLES[league], "World", season_start(kickoff.date()))
                conn.execute(
                    "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id,"
                    " away_team_id, status, home_goals, away_goals, source)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'FT', ?, ?, 'odds_api')",
                    (league, season_start(kickoff.date()), _uefa_round(kickoff), ko, home, away, hg, ag),
                )
                out["sonuc"] += 1
            elif conn.execute(
                "UPDATE matches SET home_goals = ?, away_goals = ?, status = 'FT'"
                " WHERE id = ? AND home_goals IS NULL",
                (hg, ag, mid),
            ).rowcount:
                out["sonuc"] += 1
    conn.commit()
    if out["eslesmeyen"]:
        log.warning("The Odds API sonuclari: eslesmeyen takimlar: %s", sorted(set(out["eslesmeyen"])))
    log.info("The Odds API sonuclari: %s", out)
    return out


def load_odds_api(conn: sqlite3.Connection) -> dict:
    """The Odds API (ucretsiz anahtar): UEFA kalan fikstur (kredisiz) ve mac oncesi oranlar (gunde bir)."""
    key = config.env("ODDS_API_KEY")
    if not key:
        return {}
    now = datetime.now(UTC)
    out = {"fikstur": 0, "oran": 0, "eslesmeyen": []}
    for sport, league in ODDS_SPORTS.items():
        events = json.loads(
            _download(
                f"{ODDS_BASE}/{sport}/odds?apiKey={key}&regions=eu&markets=h2h,totals&oddsFormat=decimal",
                f"{sport}_{now:%Y%m%d}.json",
                20,
                conn,
                "odds_api",
            )
            or "[]"
        )
        for ev in events:
            kickoff = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
            ko = kickoff.isoformat(timespec="seconds")
            near = conn.execute(
                "SELECT id, home_team_id, away_team_id FROM matches"
                " WHERE abs(julianday(kickoff_utc) - julianday(?)) < 0.3",
                (ko,),
            ).fetchall()
            pool = [t for r in near for t in (r[1], r[2])]
            home = _resolve_team(conn, ev["home_team"], pool) or _resolve_team(conn, ev["home_team"])
            away = _resolve_team(conn, ev["away_team"], pool) or _resolve_team(conn, ev["away_team"])
            if home is None or away is None:
                out["eslesmeyen"] += [
                    n for n, t in ((ev["home_team"], home), (ev["away_team"], away)) if t is None
                ]
                continue
            mid = find_duplicate(conn, home, away, ko)
            if mid is None:
                if league not in UEFA_TITLES:  # lig fiksturu football-data.co.uk'tan gelir
                    continue
                _ensure_league(conn, league, UEFA_TITLES[league], "World", season_start(kickoff.date()))
                mid = conn.execute(
                    "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id,"
                    " away_team_id, status, source) VALUES (?, ?, ?, ?, ?, ?, 'NS', 'odds_api')",
                    (league, season_start(kickoff.date()), _uefa_round(kickoff), ko, home, away),
                ).lastrowid
                out["fikstur"] += 1
            if kickoff <= now:
                continue
            rows = []
            for bm in ev.get("bookmakers", []):
                if conn.execute(  # ayni guncelleme zamanli oran zaten kayitli (onbellekten tekrar okuma)
                    "SELECT 1 FROM odds WHERE match_id = ? AND bookmaker = ? AND source_updated_utc = ?",
                    (mid, bm["title"], bm.get("last_update")),
                ).fetchone():
                    continue
                for mk in bm["markets"]:
                    for o in mk["outcomes"]:
                        if mk["key"] == "h2h":
                            outcome = {ev["home_team"]: "Home", ev["away_team"]: "Away", "Draw": "Draw"}.get(
                                o["name"]
                            )
                            market = "1x2"
                        elif mk["key"] == "totals" and o.get("point") == 2.5:
                            outcome, market = f"{o['name']} 2.5", "ou"
                        else:
                            continue
                        if outcome:
                            rows.append(
                                (
                                    mid,
                                    bm["title"],
                                    market,
                                    outcome,
                                    o["price"],
                                    now.isoformat(timespec="seconds"),
                                    int((kickoff - now).total_seconds() // 60),
                                    bm.get("last_update"),
                                )
                            )
            conn.executemany(
                "INSERT INTO odds (match_id, bookmaker, market, outcome, price, captured_at_utc,"
                " minutes_before_kickoff, source_updated_utc, missing, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'odds_api')",
                rows,
            )
            out["oran"] += len(rows)
    conn.commit()
    if out["eslesmeyen"]:
        log.warning(
            "The Odds API: eslesmeyen takimlar (config/team_aliases.yaml'a eklenmeli): %s",
            sorted(set(out["eslesmeyen"])),
        )
    log.info("The Odds API: %s", out)
    return out


BEYONDELO_BASE = "https://public-api.beyondelo.com/v1"
BEYONDELO_COMPETITIONS = {"ucl": 2, "uel": 3, "uecl": 848}
BEYONDELO_CREDIT = "beyondELO (https://beyondelo.com), CC BY 4.0"
UEFA_COUNTRIES = {  # beyondELO ulke kodu -> veritabanindaki ulke adi
    "ALB": "Albania", "AND": "Andorra", "ARM": "Armenia", "AUT": "Austria", "AZE": "Azerbaijan",
    "BEL": "Belgium", "BIH": "Bosnia and Herzegovina", "BLR": "Belarus", "BUL": "Bulgaria", "CRO": "Croatia",
    "CYP": "Cyprus", "CZE": "Czech Republic", "DEN": "Denmark", "ENG": "England", "ESP": "Spain",
    "EST": "Estonia", "FIN": "Finland", "FRA": "France", "FRO": "Faroe Islands", "GEO": "Georgia",
    "GER": "Germany", "GIB": "Gibraltar", "GRE": "Greece", "HUN": "Hungary", "IRL": "Ireland",
    "ISL": "Iceland", "ISR": "Israel", "ITA": "Italy", "KAZ": "Kazakhstan", "KOS": "Kosovo",
    "LIE": "Liechtenstein", "LTU": "Lithuania", "LUX": "Luxembourg", "LVA": "Latvia", "MDA": "Moldova",
    "MKD": "North Macedonia", "MLT": "Malta", "MNE": "Montenegro", "NED": "Netherlands",
    "NIR": "Northern Ireland", "NOR": "Norway", "POL": "Poland", "POR": "Portugal", "ROU": "Romania",
    "RUS": "Russia", "SCO": "Scotland", "SMR": "San Marino", "SRB": "Serbia", "SUI": "Switzerland",
    "SVK": "Slovakia", "SVN": "Slovenia", "SWE": "Sweden", "TUR": "Turkey", "UKR": "Ukraine", "WAL": "Wales",
}  # fmt: skip


def _beyondelo_team(conn: sqlite3.Connection, name: str, ratings: dict, candidates: list[int]) -> int | None:
    """Var olan takima bagla; yoksa ve ulkesinde benzer adli takim da yoksa yeni takim ac (Sirbistan,
    Hirvatistan ya da ikinci lig kulupleri gibi verisi olmayanlar). Benzer ad varsa elle eslenir.
    """
    # bulanik esleme yalnizca turnuvanin bilinen takimlari arasinda: tum kulupler arasinda yanlis kulube
    # baglayabiliyordu ("U. Craiova" -> "U Craiova 1948")
    country = UEFA_COUNTRIES.get(ratings[name][0]) if name in ratings else None
    team_id = (
        _resolve_team(conn, name, candidates, source="beyondelo", country=country) if candidates else None
    ) or _resolve_team(conn, name, source="beyondelo", fuzzy=False, country=country)
    if team_id is not None or name not in ratings:
        return team_id
    if not country:
        return None
    # ayni ulkede benzer adli takim varsa yeni takim acilmaz (yinelenen takim olmasin; elle eslenir).
    # ilk anlamli koku farkli olan kulupler ('sparta praha' vs 'slavia praha') veya ayirt edici kulup
    # niteligi tasiyanlar ('dundee' vs 'dundee utd') 0.75 orani yuzunden engellenmez.
    target = aliases._key(name)
    target_words = target.split()
    target_first = target_words[0] if target_words else ""
    for (other,) in conn.execute("SELECT name FROM teams WHERE country = ? AND national = 0", (country,)):
        key = aliases._key(other)
        key_words = key.split()
        key_first = key_words[0] if key_words else ""
        diff = set(target_words) ^ set(key_words)
        if diff and (diff & aliases.DISTINCT_CLUB_TOKENS):
            continue
        ratio = difflib.SequenceMatcher(None, target, key).ratio()
        same_first = bool(target_first and target_first == key_first)
        if ratio >= 0.90 or (same_first and ratio >= 0.75) or aliases._contains(target, key):
            return None
    return aliases.find_or_create(conn, "beyondelo", name, name, country)


def load_beyondelo(conn: sqlite3.Connection) -> dict:
    """beyondELO (ucretsiz anahtar, CC BY 4.0): kulup puanlari ve guncel sezon UEFA lig asamasi sonuclari.

    Gunde ~8 istek (puan listesi 1 + turnuva basina 1-4 sayfa, 20 saat onbellek); sinir 10/dk, 100/gun.
    Puanlar 'elo' tablosuna yazilir (kaynak beyondelo): liste tarihiyle, maclarin 'elo_before' alani macin
    bir gun oncesiyle; model yalnizca tahmin gununden once tarihli puani kullanir (sizinti yok).
    Maclarda saat yok: yeni kayit gunun sonuna (23:00 UTC) yazilir, ayni gunun erken maclarina sizmaz.
    shortcut: eleme turu skorlari alinmaz (uzatma golunun dahil olup olmadigi belgede yok); subatta bakilir.
    """
    key = config.env("BEYONDELO_KEY")
    if not key:
        return {}
    headers = {"X-API-Key": key}
    season, today = season_start(), date.today().isoformat()
    out = {"sonuc": 0, "puan": 0, "yeni_takim": 0, "eslesmeyen": []}
    teams_before = conn.execute("SELECT count(*) FROM teams").fetchone()[0]
    text = _download(
        f"{BEYONDELO_BASE}/datasets/club-ratings.csv",
        f"club-ratings_{today}.csv",
        20,
        conn,
        "beyondelo",
        headers,
    )
    table = list(csv.DictReader(io.StringIO(text)))
    ratings = {r["name"]: (r["country_code"], float(r["elo"]), r["as_of"]) for r in table}
    elo_rows = []
    for code, league in BEYONDELO_COMPETITIONS.items():
        page, rows = 1, []
        while True:
            data = json.loads(
                _download(
                    f"{BEYONDELO_BASE}/matches?competition={code}&season={season}-{season + 1}"
                    f"&page={page}&per_page=100",
                    f"{code}_{season}_p{page}.json",
                    20,
                    conn,
                    "beyondelo",
                    headers,
                )
                or "{}"
            )
            rows += data.get("data", [])
            meta = data.get("meta", {})
            if page * meta.get("per_page", 100) >= meta.get("total", 0):
                break
            page += 1
        known = [  # turnuvanin baska kaynaklardan (fikstur, oranlar) bilinen takimlari
            r[0]
            for r in conn.execute(
                "SELECT home_team_id FROM matches WHERE competition = ? AND season = ?"
                " UNION SELECT away_team_id FROM matches WHERE competition = ? AND season = ?",
                (league, season, league, season),
            )
        ]
        for m in rows:
            home, away = (_beyondelo_team(conn, m[s], ratings, known) for s in ("home", "away"))
            before = (date.fromisoformat(m["date"]) - timedelta(days=1)).isoformat()
            for t, side in ((home, "home"), (away, "away")):
                if t is not None and m.get(f"{side}_elo_before") is not None:
                    elo_rows.append((t, before, float(m[f"{side}_elo_before"])))
            if m.get("stage") != "League Phase" or m.get("home_score") is None:
                continue
            if home is None or away is None:
                out["eslesmeyen"] += [m[s] for s, t in (("home", home), ("away", away)) if t is None]
                continue
            ko = f"{m['date']}T23:00:00+00:00"
            mid = find_duplicate(conn, home, away, ko)
            if mid is None:
                _ensure_league(conn, league, UEFA_TITLES[league], "World", season)
                conn.execute(
                    "INSERT INTO matches (competition, season, round, kickoff_utc, home_team_id,"
                    " away_team_id, status, home_goals, away_goals, source)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'FT', ?, ?, 'beyondelo')",
                    (
                        league,
                        season,
                        f"League Stage - {m['matchday']}",
                        ko,
                        home,
                        away,
                        m["home_score"],
                        m["away_score"],
                    ),
                )
                out["sonuc"] += 1
            elif conn.execute(
                "UPDATE matches SET home_goals = ?, away_goals = ?, status = 'FT'"
                " WHERE id = ? AND home_goals IS NULL",
                (m["home_score"], m["away_score"], mid),
            ).rowcount:
                out["sonuc"] += 1
    # O(1) toplu bellek ici eslestirme: 3500+ kulup icin N+1 SQL taramasini (~245 sn -> <0.3 sn) onler
    alias_map = {
        str(k): int(tid)
        for tid, k in conn.execute("SELECT team_id, source_key FROM team_aliases WHERE source = 'beyondelo'")
    }
    by_key: dict[str, list[tuple[int, str | None]]] = {}
    for tid, tname, tcountry in conn.execute("SELECT id, name, country FROM teams WHERE national = 0"):
        by_key.setdefault(aliases._key(tname), []).append((int(tid), aliases._norm_country(tcountry)))
    new_aliases: list[tuple[int, str]] = []
    for name, (ccode, rating, as_of) in ratings.items():
        team_id = alias_map.get(name)
        if team_id is None:
            cand_c = aliases._norm_country(UEFA_COUNTRIES.get(ccode))
            eq_keys = aliases._equivalent_keys(name)
            hits: list[int] = []
            for ek in eq_keys:
                for tid, tc in by_key.get(ek, ()):
                    if cand_c is None or tc is None or tc == cand_c:
                        hits.append(tid)
            uniq = list(dict.fromkeys(hits))
            if len(uniq) == 1:
                team_id = uniq[0]
                alias_map[name] = team_id
                new_aliases.append((team_id, name))
        if team_id is not None:
            elo_rows.append((team_id, as_of, rating))
    if new_aliases:
        conn.executemany(
            "INSERT INTO team_aliases (team_id, source, source_key) VALUES (?, 'beyondelo', ?)"
            " ON CONFLICT (source, source_key) DO NOTHING",
            new_aliases,
        )
    conn.executemany(
        "INSERT OR REPLACE INTO elo (team_id, date, elo, source) VALUES (?, ?, ?, 'beyondelo')", elo_rows
    )
    out["puan"] = len(elo_rows)
    out["yeni_takim"] = conn.execute("SELECT count(*) FROM teams").fetchone()[0] - teams_before
    conn.commit()
    if out["eslesmeyen"]:
        log.warning("beyondELO: eslesmeyen takimlar: %s", sorted(set(out["eslesmeyen"])))
    out["eslesmeyen"] = sorted(set(out["eslesmeyen"]))
    log.info("beyondELO: %s", out)
    return out
