"""Ayarlar sekmesi icin 'Baglantiyi test et': kaynak basina tek kucuk istek."""

import requests

from matchsim import config
from matchsim.db import repo


def check(conn, name: str) -> tuple[str, str]:
    """(durum, mesaj); durum: 'bagli' | 'anahtar yok' | 'hata' | 'test yok'."""
    key = config.env(name)
    if not key:
        return "anahtar yok", "Anahtar girilmemis."
    try:
        if name == "API_FOOTBALL_KEY":  # /status gunluk kotadan dusmez
            r = requests.get(
                "https://v3.football.api-sports.io/status", headers={"x-apisports-key": key}, timeout=20
            ).json()
            if r.get("errors"):
                return "hata", str(r["errors"])
            sub, req = r["response"]["subscription"], r["response"]["requests"]
            return "bagli", f"Plan: {sub['plan']}, bugun {req['current']}/{req['limit_day']} istek"
        if name == "FOOTBALL_DATA_ORG_KEY":
            r = requests.get(
                "https://api.football-data.org/v4/competitions/PL", headers={"X-Auth-Token": key}, timeout=20
            )
            repo.add_usage(conn, "football_data_org")
            return ("bagli", "Yanit alindi") if r.status_code == 200 else ("hata", f"HTTP {r.status_code}")
    except requests.RequestException as e:
        return "hata", type(e).__name__
    return "test yok", "Bu saglayici henuz uygulanmadi; anahtar kaydedildi."
