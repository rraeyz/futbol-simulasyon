from matchsim import config
from matchsim.db import repo
from matchsim.ingest import keypool, router


def test_order_and_fallback(conn, monkeypatch):
    valid = ("API_FOOTBALL_KEY", "SPORTMONKS_KEY", "THESTATSAPI_KEY")
    monkeypatch.setattr(config, "env", lambda n: "x" if n in valid else None)
    names = [n for n, ok, _ in router.chain(conn, "fixtures") if ok]
    assert names == ["sportmonks", "api_football"]
    ok_ts, _ = router.status(conn, "thestatsapi")
    assert not ok_ts  # anahtarli ama baglayici pasif -> atlanir
    repo.add_usage(conn, keypool.counter("api_football", "x"), 100)  # sinir anahtar basina
    ok, why = router.status(conn, "api_football")
    assert not ok and "kullanılabilir anahtar yok" in why


def test_call_switches_source_on_quota(conn, monkeypatch):
    calls = []

    class Full:
        def __init__(self, conn):
            pass

        def odds(self, fid):
            calls.append("full")
            raise router.QuotaExceededError("dolu")

    class Spare(Full):
        def odds(self, fid):
            calls.append("spare")
            return [fid]

    monkeypatch.setattr(router, "_FACTORIES", {"odds_api": Full, "api_football": Spare})
    monkeypatch.setattr(router, "status", lambda conn, n: (True, "hazir"))
    assert router.Routed(conn).odds(7) == [7]
    assert calls == ["full", "spare"]


def test_user_order_saved(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "s.yaml")
    config.save_local("routing.odds", ["api_football"])
    assert router.order("odds") == ["api_football", "odds_api"]
