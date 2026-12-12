"""Oyuncu fotograflari ve takim logolari (media.api-sports.io; gunluk kotadan dusmez).

Yerel onbellek: data/media/<tur>/<api_id>.png. Indirilemeyen gorsel icin notr silüet / arma.
"""

import base64
import time
from pathlib import Path

import requests

from matchsim import config

URL = "https://media.api-sports.io/football/{kind}/{api_id}.png"
CREST_URL = "https://crests.football-data.org/{api_id}.png"  # API-Football kimligi olmayan takimlar

SILHOUETTE = (
    "data:image/svg+xml;base64,"
    + base64.b64encode(
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        b'<rect width="64" height="64" fill="#cfd8d3"/>'
        b'<circle cx="32" cy="24" r="12" fill="#8a9a92"/>'
        b'<path d="M10 62c2-14 11-22 22-22s20 8 22 22z" fill="#8a9a92"/></svg>'
    ).decode()
)

CREST = (
    "data:image/svg+xml;base64,"
    + base64.b64encode(
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        b'<path d="M32 4l24 8v18c0 16-11 26-24 30C19 56 8 46 8 30V12z" fill="#8a9a92"/></svg>'
    ).decode()
)


def _path(kind: str, api_id: int) -> Path:
    return config.DATA_DIR / "media" / kind / f"{api_id}.png"


def data_uri(kind: str, api_id: int | None, download: bool = True) -> str:
    """kind: 'players' veya 'teams'. Gorsel yoksa yer tutucu dondurur, hata yukseltmez."""
    fallback = SILHOUETTE if kind == "players" else CREST
    if api_id is None:
        return fallback
    path = _path(kind, api_id)
    missing = path.with_suffix(".yok")  # indirilemedi: bir gun boyunca her acilista yeniden denenmez
    recent_miss = missing.exists() and time.time() - missing.stat().st_mtime < 24 * 3600
    if not path.exists() and download and not recent_miss:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            url = CREST_URL if kind == "crests" else URL
            r = requests.get(url.format(kind=kind, api_id=api_id), timeout=10)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                path.write_bytes(r.content)
            else:
                missing.touch()
        except requests.RequestException:
            missing.touch()
            return fallback
    if not path.exists():
        return fallback
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def prefetch(kind: str, api_ids) -> None:
    """Ilk gorunumu hizlandirmak icin eksik gorselleri paralel indirir."""
    from concurrent.futures import ThreadPoolExecutor

    todo = [i for i in api_ids if i is not None and not _path(kind, i).exists()]
    if todo:
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda i: data_uri(kind, i), todo))
