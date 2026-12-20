"""Anahtarlar yalnizca yerel .env dosyasina yazilir (CLAUDE.md 0.2). Hicbir yere gonderilmez, loglanmaz."""

import hashlib
import os
import re
import sys

from dotenv import set_key

from matchsim import config

KEYS = {
    "API_FOOTBALL_KEY": "API-Football",
    "FOOTBALL_DATA_ORG_KEY": "football-data.org",
    "SPORTMONKS_KEY": "Sportmonks",
    "THESTATSAPI_KEY": "TheStatsAPI",
    "ODDS_API_KEY": "The Odds API",
    "BEYONDELO_KEY": "beyondELO",
    "ANTHROPIC_API_KEY": "Anthropic (Faz 5)",
    "OPENAI_API_KEY": "OpenAI (Faz 5)",
    "GEMINI_API_KEY": "Google Gemini (Faz 5)",
    "OPENROUTER_API_KEY": "OpenRouter (Faz 5)",
}


def mask(value: str | None) -> str:
    if not value:
        return "anahtar yok"
    return "•" * 8 + value[-4:] if len(value) > 8 else "•" * len(value)


def save(name: str, value: str) -> None:
    base = re.sub(r"_\d+$", "", name)  # havuzdaki yedek anahtarlar: API_FOOTBALL_KEY_2, _3, ...
    if name not in KEYS and base not in KEYS and name != "API_FOOTBALL_DAILY_LIMIT":
        raise KeyError(name)
    value = value.strip()
    config.ENV_PATH.touch(exist_ok=True)
    if sys.platform != "win32":
        config.ENV_PATH.chmod(0o600)
    set_key(config.ENV_PATH, name, value, quote_mode="never")
    os.environ[name] = value
    config.clear_cache()


def pool(name: str) -> list[str]:
    """Bir saglayicinin anahtar havuzu, sirasiyla: NAME, NAME_2, NAME_3, ..."""
    keys, i = [], 1
    while True:
        value = config.env(name if i == 1 else f"{name}_{i}")
        if not value and i > 1:
            return keys
        if value:
            keys.append(value)
        i += 1


def save_pool(name: str, keys: list[str]) -> None:
    """Havuzu verilen sirayla yazar; fazla kalan eski yerler bosaltilir."""
    keys = [k.strip() for k in keys if k.strip()]
    old = len(pool(name))
    for i in range(max(old, len(keys), 1)):
        save(name if i == 0 else f"{name}_{i + 1}", keys[i] if i < len(keys) else "")


def key_id(key: str) -> str:
    """Anahtarin kendisini gostermeden ayirt eden kisa kimlik (kullanim sayaci ve durum icin)."""
    return hashlib.sha256(key.encode()).hexdigest()[:10]
