import pytest

from matchsim.db import repo
from matchsim.ingest.providers import base
from matchsim.ingest.providers.base import MissingKeyError, Provider, QuotaExceededError


class Resp:
    status_code, content = 200, b'{"ok": 1}'


class Dummy(Provider):
    source = "api_football"


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(base.requests, "get", lambda url, **kw: seen.append(url) or Resp())
    return seen


def test_cache_avoids_second_request(conn, tmp_path, calls):
    p = Dummy(conn, tmp_path)
    assert p.get("https://x/a", {"q": 1}) == (b'{"ok": 1}', False)
    assert p.get("https://x/a", {"q": 1}) == (b'{"ok": 1}', True)
    assert len(calls) == 1 and repo.usage_today(conn, "api_football") == 1


def test_volatile_data_refetched_and_counted(conn, tmp_path, calls):
    p = Dummy(conn, tmp_path)
    p.get("https://x/odds", cache=False)
    p.get("https://x/odds", cache=False)
    assert len(calls) == 2 and repo.usage_today(conn, "api_football") == 2


def test_daily_limit_and_bulk_stop(conn, tmp_path, calls):
    p = Dummy(conn, tmp_path)
    repo.add_usage(conn, "api_football", 80)
    with pytest.raises(QuotaExceededError, match="toplu"):
        p.get("https://x/bulk", bulk=True)
    p.get("https://x/prematch", cache=False)  # mac oncesi is 80'den sonra da calisir
    repo.add_usage(conn, "api_football", 19)
    with pytest.raises(QuotaExceededError, match="gunluk"):
        p.get("https://x/prematch2", cache=False)
    assert len(calls) == 1


def test_missing_key(conn, tmp_path, calls, monkeypatch):
    class Keyed(Dummy):
        key_env = "MATCHSIM_TEST_NO_SUCH_KEY"

    with pytest.raises(MissingKeyError):
        Keyed(conn, tmp_path).get("https://x/a")
    assert calls == []
