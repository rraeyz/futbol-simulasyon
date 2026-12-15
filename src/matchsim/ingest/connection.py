"""Ayarlar sekmesi icin 'Baglantiyi test et': kaynak basina tek kucuk istek."""

import requests

from matchsim import config
from matchsim.db import repo

LLM = {
    "ANTHROPIC_API_KEY": "anthropic",
    "OPENAI_API_KEY": "openai",
    "GEMINI_API_KEY": "gemini",
}


def check(conn, name: str, key: str | None = None) -> tuple[str, str]:
    """(durum, mesaj); durum: 'bagli' | 'anahtar yok' | 'hata' | 'test yok'. key: havuzdaki anahtar."""
    key = key or config.env(name)
    if not key:
        return "anahtar yok", "Anahtar girilmemiş."
    try:
        if name == "API_FOOTBALL_KEY":  # /status gunluk kotadan dusmez
            r = requests.get(
                "https://v3.football.api-sports.io/status", headers={"x-apisports-key": key}, timeout=20
            ).json()
            if r.get("errors"):
                if "suspended" in str(r["errors"]):
                    return "hata", "Hesap askıda; nedeni için dashboard.api-football.com paneline bakın."
                return "hata", str(r["errors"])
            sub, req = r["response"]["subscription"], r["response"]["requests"]
            return "bagli", f"Bağlı. Plan: {sub['plan']}, bugün {req['current']}/{req['limit_day']} istek"
        if name == "FOOTBALL_DATA_ORG_KEY":
            r = requests.get(
                "https://api.football-data.org/v4/competitions/PL", headers={"X-Auth-Token": key}, timeout=20
            )
            repo.add_usage(conn, "football_data_org")
            return (
                ("bagli", "Bağlı, yanıt alındı.")
                if r.status_code == 200
                else ("hata", f"HTTP {r.status_code}")
            )
        if name == "SPORTMONKS_KEY":
            r = requests.get(
                "https://api.sportmonks.com/v3/football/leagues",
                params={"api_token": key, "per_page": 1},
                timeout=20,
            )
            repo.add_usage(conn, "sportmonks")
            if r.status_code != 200:
                return "hata", f"HTTP {r.status_code}: anahtar geçersiz ya da yetkisiz."
            rem = (r.json().get("rate_limit") or {}).get("remaining", "?")
            return "bagli", f"Bağlı. Bu saat kalan istek: {rem}"
        if name == "ODDS_API_KEY":  # /sports kredi harcamaz (2026-12-12 olculdu)
            r = requests.get("https://api.the-odds-api.com/v4/sports", params={"apiKey": key}, timeout=20)
            if r.status_code != 200:
                return "hata", f"HTTP {r.status_code}: anahtar geçersiz ya da kapalı."
            return "bagli", f"Bağlı. Bu ay kalan kredi: {r.headers.get('x-requests-remaining', '?')}"
        if name == "BEYONDELO_KEY":  # tek kucuk istek; gunluk 100'den duser
            r = requests.get(
                "https://public-api.beyondelo.com/v1/competitions", headers={"X-API-Key": key}, timeout=20
            )
            repo.add_usage(conn, "beyondelo")
            if r.status_code != 200:
                return "hata", f"HTTP {r.status_code}: anahtar geçersiz ya da kapalı."
            return "bagli", f"Bağlı. Bugün kalan istek: {r.headers.get('X-RateLimit-Remaining', '?')}"
        if name == "OPENROUTER_API_KEY":
            r = requests.get(
                "https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"}, timeout=20
            )
            if r.status_code != 200:
                return "hata", f"HTTP {r.status_code}: anahtar geçersiz ya da kapalı."
            d = r.json()["data"]
            plan = "ücretsiz hesap" if d.get("is_free_tier") else "kredili hesap"
            return "bagli", f"Bağlı ({plan})."
        if name in LLM:  # model listesi istegi ucret dusmez
            from matchsim import preview

            n = len(preview.models(LLM[name], key))
            return "bagli", f"Bağlı. {n} model listelendi."
    except requests.HTTPError as e:
        return "hata", f"HTTP {e.response.status_code}: anahtar geçersiz ya da kapalı."
    except requests.RequestException as e:
        return "hata", f"Bağlantı kurulamadı ({type(e).__name__})."
    except Exception as e:  # saglayici SDK'sinin anahtar hatasi vb.
        return "hata", f"Anahtar doğrulanamadı ({type(e).__name__})."
    return "test yok", "Bu kaynak için bağlantı testi henüz yok; anahtar kaydedildi."
