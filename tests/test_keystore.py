import os
import sys

import pytest

from matchsim import config, keystore
from matchsim.ingest import connection


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / "test.env"
    monkeypatch.setattr(config, "ENV_PATH", path)
    monkeypatch.delenv("SPORTMONKS_KEY", raising=False)
    yield path
    os.environ.pop("SPORTMONKS_KEY", None)


def test_mask_shows_only_last_four():
    assert keystore.mask("abcdefghijkl1234") == "••••••••1234"
    assert keystore.mask("short") == "•••••"
    assert keystore.mask(None) == "anahtar yok"


def test_save_writes_env_and_updates_process(env_file):
    keystore.save("SPORTMONKS_KEY", "  deneme-anahtar-9876 ")
    assert "SPORTMONKS_KEY=deneme-anahtar-9876" in env_file.read_text()
    assert config.env("SPORTMONKS_KEY") == "deneme-anahtar-9876"
    keystore.save("SPORTMONKS_KEY", "yeni-0000")  # ustune yazar, cogaltmaz
    assert env_file.read_text().count("SPORTMONKS_KEY") == 1
    if sys.platform != "win32":
        assert env_file.stat().st_mode & 0o777 == 0o600


def test_unknown_name_rejected(env_file):
    with pytest.raises(KeyError):
        keystore.save("PATH", "x")


def test_check_without_key(conn, env_file):
    assert connection.check(conn, "SPORTMONKS_KEY")[0] == "anahtar yok"


def test_connection_check_odds_api(conn, monkeypatch):
    import requests

    class Resp:
        def __init__(self, code):
            self.status_code, self.headers = code, {"x-requests-remaining": "482"}

    monkeypatch.setattr(connection.config, "env", lambda name: "k")
    monkeypatch.setattr(requests, "get", lambda url, params, timeout: Resp(200))
    assert connection.check(conn, "ODDS_API_KEY") == ("bagli", "Bağlı. Bu ay kalan kredi: 482")
    monkeypatch.setattr(requests, "get", lambda url, params, timeout: Resp(401))
    assert connection.check(conn, "ODDS_API_KEY")[0] == "hata"
    assert connection.check(conn, "THESTATSAPI_KEY")[0] == "test yok"


def test_env_reads_keys_saved_by_another_process(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    monkeypatch.setattr(config, "ENV_PATH", env_file)
    monkeypatch.setenv("SPORTMONKS_KEY", "eski")
    assert config.env("SPORTMONKS_KEY") == "eski"
    env_file.write_text("SPORTMONKS_KEY=yeni\n")  # arayuz sureci kaydetti
    assert config.env("SPORTMONKS_KEY") == "yeni"
    env_file.write_text("SPORTMONKS_KEY=\n")  # arayuzden silindi
    assert config.env("SPORTMONKS_KEY") is None
