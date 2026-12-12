"""Istege bagli soccerdata kaynagi (https://github.com/probberechts/soccerdata).

Kutuphane projenin bagimliligi degildir (seleniumbase gibi agir paketler getirir); kullanici isterse
`uv pip install soccerdata` ile kurar ve Ayarlar'dan acar (varsayilan kapali).
Yalnizca bot korumasi olmayan kaynaklarin okuyuculari cagrilir. FBref, Sofascore, WhoScored ve SoFIFA
okuyuculari tarayici otomasyonu / koruma asma ile calistigi icin kullanilmaz (karar gunlugu 2026-12-12).
Kutuphane yoksa, kapaliysa ya da uzak sunucu hata verirse hicbir sey cokmez: None/bos rapor doner ve
program football-data.co.uk ve API-Football ile devam eder.
"""

import importlib.util
import logging
import sqlite3

from matchsim import config
from matchsim.ingest.fixtures import find_duplicate
from matchsim.ingest.free_sources import _resolve_team, season_start

log = logging.getLogger("matchsim.soccerdata")

SAFE_READERS = {"ClubElo", "MatchHistory", "ESPN", "Understat"}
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


def enabled() -> bool:
    return bool((config.settings().get("soccerdata") or {}).get("enabled", False))


def read(reader: str, method: str, init: dict | None = None, **kw):
    """sd.<reader>(**init).<method>(**kw); kapali, kurulu degil ya da hata -> None."""
    if reader not in SAFE_READERS:
        raise ValueError(f"{reader}: izinli soccerdata okuyucusu degil")
    if not (enabled() and installed()):
        return None
    try:
        import soccerdata as sd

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
