import pytest

from matchsim.db import repo


@pytest.fixture(autouse=True)
def _no_real_env_file(tmp_path, monkeypatch):
    """Testler gercek .env'deki anahtarlari okumaz; anahtar gereken test ortam degiskeniyle verir."""
    from matchsim import config

    monkeypatch.setattr(config, "ENV_PATH", tmp_path / "test.env")


@pytest.fixture
def conn(tmp_path):
    c = repo.connect(tmp_path / "test.sqlite")
    yield c
    c.close()


def make_fixture(
    fid=1,
    league=203,
    season=2026,
    date="2026-12-11T17:00:00+00:00",
    status="NS",
    home=(10, "Fenerbahçe"),
    away=(20, "Galatasaray"),
    goals=(None, None),
):
    """API-Football /fixtures yanit ogesiyle ayni yapida, elle yazilmis ornek."""
    return {
        "fixture": {"id": fid, "date": date, "status": {"short": status}},
        "league": {
            "id": league,
            "name": "Süper Lig",
            "country": "Turkey",
            "season": season,
            "round": "Regular Season - 15",
        },
        "teams": {"home": {"id": home[0], "name": home[1]}, "away": {"id": away[0], "name": away[1]}},
        "goals": {"home": goals[0], "away": goals[1]},
    }


@pytest.fixture(autouse=True)
def offline_by_default(request, monkeypatch):
    """Ağ işareti taşımayan testler dış servislere istek göndermez."""
    if request.node.get_closest_marker("network") is None:
        import socket

        original_connect = socket.socket.connect
        original_resolve = socket.getaddrinfo
        local = ("127.0.0.1", "::1")

        def connect(sock, address):
            # Windows asyncio, socketpair için yerel TCP bağlantısı kurar.
            if isinstance(address, tuple) and address[0] in local:
                return original_connect(sock, address)
            raise OSError("Çevrimdışı test")

        def resolve(host, *args, **kwargs):
            if host in local:
                return original_resolve(host, *args, **kwargs)
            raise OSError("Çevrimdışı test")

        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket, "getaddrinfo", resolve)
