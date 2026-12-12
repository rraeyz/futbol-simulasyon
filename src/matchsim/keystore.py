"""Anahtarlar yalnizca yerel .env dosyasina yazilir (CLAUDE.md 0.2). Hicbir yere gonderilmez, loglanmaz."""

import os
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
    if name not in KEYS and name != "API_FOOTBALL_DAILY_LIMIT":
        raise KeyError(name)
    value = value.strip()
    config.ENV_PATH.touch(exist_ok=True)
    if sys.platform != "win32":
        config.ENV_PATH.chmod(0o600)
    set_key(config.ENV_PATH, name, value, quote_mode="never")
    os.environ[name] = value
