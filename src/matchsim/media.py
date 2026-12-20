"""Oyuncu fotograflari ve takim logolari (media.api-sports.io; gunluk kotadan dusmez).

Yerel onbellek: data/media/<tur>/<api_id>.png. UI render sirasinda ag istegi atilmaz
(allow_network=False varsayilani); eksik logolar icin aninda bas harfli SVG rozet doner,
diskteki gorseller lru_cache ile bellekte tutulur.
"""

import base64
import functools
import hashlib
import html
import threading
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

_BADGE_COLORS = ("#1f8a5b", "#2c6fb8", "#8b5cf6", "#b45309", "#0f766e", "#be123c", "#475569", "#1d4ed8")


@functools.lru_cache(maxsize=2048)
def team_badge_uri(label: str) -> str:
    """Diskte logosu olmayan takimlar icin bas harfli SVG rozet veri URI'si."""
    words = [w for w in label.strip().split() if any(ch.isalnum() for ch in w)]
    if len(words) >= 2:
        initials = (words[0][0] + words[1][0]).upper()
    elif words:
        initials = words[0][:2].upper()
    else:
        return CREST
    digest = hashlib.md5(label.encode("utf-8"), usedforsecurity=False).digest()
    bg = _BADGE_COLORS[digest[0] % len(_BADGE_COLORS)]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<path d="M32 4l24 8v18c0 16-11 26-24 30C19 56 8 46 8 30V12z" fill="{bg}"/>'
        '<text x="32" y="39" text-anchor="middle" fill="#ffffff" '
        'font-family="system-ui, -apple-system, sans-serif" font-size="22" font-weight="700">'
        f"{html.escape(initials)}</text></svg>"
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode()


@functools.lru_cache(maxsize=2048)
def _read_png_cached(path_str: str, mtime_ns: int) -> str:
    del mtime_ns  # lru_cache anahtari dosya degisince yenilensin
    return "data:image/png;base64," + base64.b64encode(Path(path_str).read_bytes()).decode()


def _path(kind: str, api_id: int) -> Path:
    return config.DATA_DIR / "media" / kind / f"{api_id}.png"


def has_cached(kind: str, item_id: int | None) -> bool:
    return item_id is not None and _path(kind, int(item_id)).exists()


def url_data_uri(
    kind: str,
    item_id: int | None,
    url: str | None,
    allow_network: bool = False,
    label: str | None = None,
) -> str:
    """Harici CDN URL'sini (or. Sportmonks image_path) yerel disk onbellegiyle (data_uri) dondurur."""
    fallback = SILHOUETTE if kind.startswith("players") else (team_badge_uri(label) if label else CREST)
    if item_id is None or not url:
        return fallback
    path = _path(kind, int(item_id))
    try:
        st = path.stat()
        return _read_png_cached(str(path), st.st_mtime_ns)
    except OSError:
        pass
    if not allow_network:
        return fallback
    missing = path.with_suffix(".yok")
    recent_miss = missing.exists() and time.time() - missing.stat().st_mtime < 24 * 3600
    if not recent_miss:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                path.write_bytes(r.content)
            else:
                missing.touch()
        except requests.RequestException:
            missing.touch()
            return fallback
    try:
        st = path.stat()
        return _read_png_cached(str(path), st.st_mtime_ns)
    except OSError:
        return fallback


def prefetch_urls(
    kind: str,
    items: list[tuple[int, str]],
    background: bool = True,
    max_wait: float | None = None,
) -> None:
    """Eksik harici CDN gorsellerini paralel olarak onbellege indirir."""
    from concurrent.futures import ThreadPoolExecutor

    seen: dict[int, str] = {}
    for item_id, url in items:
        if item_id is not None and url and not _path(kind, int(item_id)).exists():
            seen.setdefault(int(item_id), str(url))
    if not seen:
        return

    def _run() -> None:
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda kv: url_data_uri(kind, kv[0], kv[1], allow_network=True), seen.items()))

    if background and not max_wait:
        threading.Thread(target=_run, name=f"media-prefetch-{kind}", daemon=True).start()
    elif max_wait:
        t = threading.Thread(target=_run, name=f"media-prefetch-{kind}", daemon=True)
        t.start()
        t.join(timeout=float(max_wait))
    else:
        _run()


def data_uri(
    kind: str,
    api_id: int | None,
    download: bool = False,
    allow_network: bool | None = None,
    label: str | None = None,
) -> str:
    """kind: 'players', 'teams' veya 'crests'. Varsayilan olarak ag istegi atmaz (UI bloklanmaz)."""
    fallback = SILHOUETTE if kind == "players" else (team_badge_uri(label) if label else CREST)
    if api_id is None:
        return fallback
    path = _path(kind, api_id)
    try:
        st = path.stat()
        return _read_png_cached(str(path), st.st_mtime_ns)
    except OSError:
        pass
    net = download if allow_network is None else bool(allow_network)
    if not net:
        return fallback
    missing = path.with_suffix(".yok")  # indirilemedi: bir gun boyunca yeniden denenmez
    recent_miss = missing.exists() and time.time() - missing.stat().st_mtime < 24 * 3600
    if not recent_miss:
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
    try:
        st = path.stat()
        return _read_png_cached(str(path), st.st_mtime_ns)
    except OSError:
        return fallback


def prefetch(kind: str, api_ids, background: bool = True, max_wait: float | None = None) -> None:
    """Eksik gorselleri onbellege indirir.

    max_wait verilirse en fazla o kadar saniye (ornegin 2,0 sn) bekleyip gorselleri ilk cizimde hazir eder;
    suresi dolarsa kalanlar arka planda tamamlanir (UI kilitlenmez).
    """
    from concurrent.futures import ThreadPoolExecutor

    todo = list(dict.fromkeys(i for i in api_ids if i is not None and not _path(kind, i).exists()))
    if not todo:
        return

    def _run() -> None:
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda i: data_uri(kind, i, allow_network=True), todo))

    if background and not max_wait:
        threading.Thread(target=_run, name=f"media-prefetch-{kind}", daemon=True).start()
    elif max_wait:
        t = threading.Thread(target=_run, name=f"media-prefetch-{kind}", daemon=True)
        t.start()
        t.join(timeout=float(max_wait))
    else:
        _run()
