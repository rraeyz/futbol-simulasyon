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
