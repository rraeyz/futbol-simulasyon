from matchsim import config
from matchsim.db import repo
from matchsim.ingest import router


def test_order_and_fallback(conn, monkeypatch):
    monkeypatch.setattr(config, "env", lambda n: "x" if n in ("API_FOOTBALL_KEY", "SPORTMONKS_KEY") else None)
    names = [n for n, ok, _ in router.chain(conn, "fixtures") if ok]
    assert names == ["api_football"]  # sportmonks anahtarli ama baglayici dogrulanmadi -> atlanir
    repo.add_usage(conn, "api_football", 100)
    ok, why = router.status(conn, "api_football")
    assert not ok and "kota doldu" in why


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
