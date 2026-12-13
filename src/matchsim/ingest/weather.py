"""Open-Meteo mac saati hava durumu (ucretsiz, anahtarsiz, ticari olmayan kullanimda serbest).

Stadyum koordinatlari config/stadiums.yaml dosyasindan okunur; yanitlar data/raw/weather altinda
onbellekte tutulur. Ag hatasi ya da bilinmeyen stadyumda hicbir zaman cokmez, None doner.
"""

import json
import logging
import math
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import requests
import yaml

from matchsim import config
from matchsim.db import aliases

log = logging.getLogger("matchsim.weather")

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


@lru_cache(maxsize=1)
def _stadium_index() -> dict[str, dict]:
    path = config.ROOT / "config" / "stadiums.yaml"
    if not path.exists():
        return {}
    raw = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("stadiums") or {}
    out: dict[str, dict] = {}
    for name, info in raw.items():
        if isinstance(info, dict) and "lat" in info and "lon" in info:
            out[aliases._key(name)] = {"name": name, **info}
    return out


def stadium_for(team_name: str | None) -> dict | None:
    """Takim adindan stadyum koordinati ve rakimi; yoksa None."""
    if not team_name:
        return None
    idx = _stadium_index()
    key = aliases._key(team_name)
    if key in idx:
        return idx[key]
    for k, v in idx.items():
        if len(k) >= 4 and (k in key or key in k):
            return v
    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Iki koordinat arasi kus ucusu mesafe (km)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 1)


def _extract_hour(payload: dict, hour_iso: str) -> dict | None:
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    if not times:
        return None
    idx = times.index(hour_iso) if hour_iso in times else min(len(times) - 1, int(hour_iso[11:13]))
    temps = hourly.get("temperature_2m") or []
    winds = hourly.get("wind_speed_10m") or []
    precs = hourly.get("precipitation") or []
    return {
        "temp_c": float(temps[idx]) if idx < len(temps) and temps[idx] is not None else None,
        "wind_kmh": float(winds[idx]) if idx < len(winds) and winds[idx] is not None else None,
        "precip_mm": float(precs[idx]) if idx < len(precs) and precs[idx] is not None else None,
    }


def match_weather(home_team: str, kickoff_utc: str, fetch: bool = True) -> dict | None:
    """Mac saatindeki sicaklik (°C), ruzgar (km/s) ve yagis (mm); stadyum yoksa veya ag kapaliysa None."""
    st = stadium_for(home_team)
    if not st:
        return None
    try:
        dt = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None
    day = dt.strftime("%Y-%m-%d")
    hour_iso = dt.strftime("%Y-%m-%dT%H:00")
    now = datetime.now(UTC)
    # Open-Meteo tahmini en fazla +14 gun ileri gider
    if dt > now + timedelta(days=14):
        return {
            "city": st.get("city"),
            "altitude_m": int(st.get("alt", 0)),
            "temp_c": None,
            "wind_kmh": None,
            "precip_mm": None,
            "source": "open-meteo",
            "note": "Maç 14 günden uzak; hava tahmini yaklaşınca açılır.",
        }

    cache_dir = config.RAW_DIR / "weather"
    cache_path = cache_dir / f"{aliases._key(st['name'])}_{day}.json"
    is_past = dt < now - timedelta(hours=3)
    payload = None
    if cache_path.exists():
        age_sec = now.timestamp() - cache_path.stat().st_mtime
        if is_past or age_sec < 6 * 3600:
            try:
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
            except ValueError:
                payload = None

    if payload is None:
        if not fetch:
            return {
                "city": st.get("city"),
                "altitude_m": int(st.get("alt", 0)),
                "temp_c": None,
                "wind_kmh": None,
                "precip_mm": None,
                "source": "open-meteo",
            }
        url = ARCHIVE_URL if is_past else FORECAST_URL
        params = {
            "latitude": st["lat"],
            "longitude": st["lon"],
            "start_date": day,
            "end_date": day,
            "hourly": "temperature_2m,precipitation,wind_speed_10m",
            "timezone": "UTC",
        }
        try:
            resp = requests.get(url, params=params, timeout=8)
            resp.raise_for_status()
            payload = resp.json()
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(payload), encoding="utf-8")
        except Exception as e:
            log.debug("Open-Meteo alinamadi (%s %s): %s", home_team, day, e)
            return {
                "city": st.get("city"),
                "altitude_m": int(st.get("alt", 0)),
                "temp_c": None,
                "wind_kmh": None,
                "precip_mm": None,
                "source": "open-meteo",
            }

    hour_data = _extract_hour(payload, hour_iso) or {}
    return {
        "city": st.get("city"),
        "altitude_m": int(st.get("alt", 0)),
        "temp_c": hour_data.get("temp_c"),
        "wind_kmh": hour_data.get("wind_kmh"),
        "precip_mm": hour_data.get("precip_mm"),
        "source": "open-meteo",
    }
