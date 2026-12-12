"""Anahtar havuzu: siralama, anahtar basina sayac, hata veren anahtarin atlanmasi. Ag yok."""

import json

import pytest
import requests

from matchsim import config, keystore
from matchsim.ingest import free_sources as fs
from matchsim.ingest import keypool
from matchsim.ingest.providers.api_football import ApiFootball
from matchsim.ingest.providers.base import QuotaExceededError


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / "test.env")
    for n in (
        "API_FOOTBALL_KEY",
        "API_FOOTBALL_KEY_2",
        "API_FOOTBALL_KEY_3",
        "ODDS_API_KEY",
        "ODDS_API_KEY_2",
    ):
        monkeypatch.setenv(n, "")  # keystore.save ortami degistirir; test sonunda geri alinir
    monkeypatch.setattr(ApiFootball, "_throttle", lambda self: None)  # dakikalik sinir beklemesi yok
    yield


class Resp:
    def __init__(self, status, body):
        self.status_code, self.content = status, json.dumps(body).encode()
        self.ok = status < 400


def test_pool_order_add_delete(env_file):
    keystore.save_pool("API_FOOTBALL_KEY", ["aaaa1111", "bbbb2222", "cccc3333"])
    assert keystore.pool("API_FOOTBALL_KEY") == ["aaaa1111", "bbbb2222", "cccc3333"]
    assert config.env("API_FOOTBALL_KEY") == "aaaa1111"  # tek anahtar bekleyen kod ilkini gorur
    keystore.save_pool("API_FOOTBALL_KEY", ["cccc3333", "aaaa1111"])
    assert keystore.pool("API_FOOTBALL_KEY") == ["cccc3333", "aaaa1111"]
    keystore.save_pool("API_FOOTBALL_KEY", [])
    assert keystore.pool("API_FOOTBALL_KEY") == []


def test_api_football_fails_over_to_next_key(conn, env_file, monkeypatch, tmp_path):
    keystore.save_pool("API_FOOTBALL_KEY", ["askida-1111", "gecersiz-2222", "iyi-3333"])
    answers = {
        "askida-1111": Resp(200, {"errors": {"access": "Your account is suspended"}, "response": []}),
        "gecersiz-2222": Resp(403, {}),
        "iyi-3333": Resp(200, {"errors": [], "response": [{"ok": 1}]}),
    }
    seen = []

    def get(url, params=None, headers=None, timeout=None):
        seen.append(headers["x-apisports-key"])
        return answers[headers["x-apisports-key"]]

    monkeypatch.setattr(requests, "get", get)
    api = ApiFootball(conn, raw_dir=tmp_path)
    assert api.call("status", {}, cache=False) == [{"ok": 1}]
    assert seen == ["askida-1111", "gecersiz-2222", "iyi-3333"]
    assert keypool.blocked(conn, "api_football", "askida-1111")
    assert keypool.blocked(conn, "api_football", "gecersiz-2222")
    seen.clear()
    api.call("status", {}, cache=False)  # kapali anahtarlar bugun tekrar denenmez
    assert seen == ["iyi-3333"]
    rows = keypool.rows(conn, "api_football", "API_FOOTBALL_KEY", 100)
    assert [r["Bugün"] for r in rows] == ["1/100", "1/100", "2/100"]
    assert "hesap askıda" in rows[0]["Durum"] and rows[2]["Durum"].startswith("✅")


def test_per_key_limit_and_connection_error(conn, env_file, monkeypatch, tmp_path):
    keystore.save_pool("API_FOOTBALL_KEY", ["dolu-1111", "kopuk-2222", "iyi-3333"])
    conn.execute(
        "INSERT INTO api_usage VALUES (date('now'), ?, 100)", (keypool.counter("api_football", "dolu-1111"),)
    )

    def get(url, params=None, headers=None, timeout=None):
        if headers["x-apisports-key"] == "kopuk-2222":
            raise requests.ConnectionError("kopuk")
        return Resp(200, {"errors": [], "response": [1]})

    monkeypatch.setattr(requests, "get", get)
    assert ApiFootball(conn, raw_dir=tmp_path).call("x", {}, cache=False) == [1]
    assert not keypool.blocked(conn, "api_football", "kopuk-2222")  # baglanti hatasi anahtari kapatmaz
    for k in ("kopuk-2222", "iyi-3333"):
        keypool.mark(conn, "api_football", k, "test")
    with pytest.raises(QuotaExceededError):
        ApiFootball(conn, raw_dir=tmp_path).call("x", {}, cache=False)


def test_free_source_download_fails_over(conn, env_file, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "RAW_DIR", tmp_path)
    keystore.save_pool("ODDS_API_KEY", ["bitti-1111", "iyi-2222"])
    urls = []

    def get(url, headers=None, timeout=None):
        urls.append(url)
        return Resp(429, {}) if "bitti-1111" in url else Resp(200, [{"id": 1}])

    monkeypatch.setattr(fs.requests, "get", get)
    text = fs._download("https://x/odds?apiKey=bitti-1111", "o.json", 1, conn, "odds_api")
    assert json.loads(text) == [{"id": 1}]
    assert urls == ["https://x/odds?apiKey=bitti-1111", "https://x/odds?apiKey=iyi-2222"]
    assert keypool.blocked(conn, "odds_api", "bitti-1111")
