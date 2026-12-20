import pytest

from matchsim import coupons, service


def test_joint_market_and_league_limits():
    def fixture(mid, league, *opts):
        return {"match_id": mid, "competition": league, "kickoff_utc": str(mid), "options": opts}

    matches = [
        fixture(1, 1, ("MS 1", 0.9), ("KG Var", 0.8)),
        fixture(2, 2, ("MS 2", 0.85)),
        fixture(3, 1, ("KG Yok", 0.3)),
    ]
    result = service.pick_coupon(matches * 2, 2, max_same_market=1, max_same_league=1)
    assert [c["pick"] for c in result["picks"]] == ["KG Var", "MS 2"]
    assert result["p"] == pytest.approx(0.68)
    for seed in range(8):
        result = service.pick_coupon(matches * 2, 3, seed, max_same_market=1, max_same_league=1)
        legs = result["picks"]
        assert len(legs) == len({c["competition"] for c in legs}) == 2
        assert len({coupons.market_group(c["pick"]) for c in legs}) == 2


def test_manual_conjunction_and_double_chance():
    assert coupons.evaluate_pick("Çifte şans X2", 1, 1)
    assert coupons.evaluate_pick("MS 1, 2.5 Üst, KG Var", 2, 1)
    assert not coupons.evaluate_pick("MS 1, 2.5 Üst, KG Var", 3, 0)
    assert coupons.evaluate_pick("MS 1, ?", 3, 0) is None
    assert coupons.market_group("Çifte şans X2") == "Çifte şans"


def test_no_live_settlement_and_no_repeated_or_late_learning(conn):
    conn.execute("INSERT INTO teams(id,name) VALUES(1,'a'),(2,'b')")
    conn.execute(
        "INSERT INTO matches(id,competition,kickoff_utc,home_team_id,away_team_id,status,"
        "home_goals,away_goals) VALUES(1,39,'2025-01-01',1,2,'HT',1,1)"
    )
    leg = {"match_id": 1, "pick": "Çifte şans 1X", "p": 0.8}
    with pytest.raises(ValueError):
        coupons.save_coupon(conn, [leg, leg])
    for _ in range(3):
        coupons.save_coupon(conn, [leg])
    conn.execute("UPDATE coupons SET created_at_utc='2024-12-31' WHERE id<3")
    conn.execute("UPDATE coupons SET created_at_utc='2025-01-02' WHERE id=3")
    assert coupons.settle_coupons(conn)["settled_legs"] == 0
    conn.execute("UPDATE matches SET status='FT'")
    assert coupons.settle_coupons(conn)["settled_legs"] == 3
    stats = coupons.market_reliability(conn)
    assert stats["settled_legs"] == 1
    assert stats["markets"]["Çifte şans"]["brier"] == pytest.approx(0.04)
