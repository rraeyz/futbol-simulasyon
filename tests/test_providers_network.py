"""Gercek API istekleri. Anahtar yoksa atlanir (basarisiz sayilmaz)."""

import os

import pytest
import requests

from matchsim.ingest.providers.paid import ALL

pytestmark = pytest.mark.network


@pytest.mark.skipif(not os.environ.get("API_FOOTBALL_KEY"), reason="API_FOOTBALL_KEY yok")
def test_api_football_status():
    # /status gunluk kotadan dusmez
    r = requests.get(
        "https://v3.football.api-sports.io/status",
        headers={"x-apisports-key": os.environ["API_FOOTBALL_KEY"]},
        timeout=30,
    ).json()
    if "suspended" in str(r["errors"]):  # hesap durumu, kod hatasi degil (anahtar yokmus gibi)
        pytest.skip("API-Football hesabi askida")
    assert not r["errors"] and r["response"]["requests"]["limit_day"] >= 100


@pytest.mark.skipif(not os.environ.get("FOOTBALL_DATA_ORG_KEY"), reason="FOOTBALL_DATA_ORG_KEY yok")
def test_football_data_org_has_champions_league():
    r = requests.get(
        "https://api.football-data.org/v4/competitions",
        headers={"X-Auth-Token": os.environ["FOOTBALL_DATA_ORG_KEY"]},
        timeout=30,
    )
    assert r.status_code == 200 and "CL" in {c["code"] for c in r.json()["competitions"]}


@pytest.mark.parametrize("cls", ALL, ids=lambda c: c.source)
def test_paid_provider_skipped_without_key(cls):
    if not os.environ.get(cls.key_env):
        pytest.skip(f"{cls.key_env} yok")
    pytest.skip("saglayici henuz uygulanmadi (iskelet)")
