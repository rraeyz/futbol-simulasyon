from datetime import UTC, datetime, timedelta

import pytest

from matchsim import coupons, explore
from matchsim.ingest import fixtures
from tests.conftest import make_fixture


def test_ticket_count_distribution():
    legs = [{"match_id": 1, "p": 0.6}, {"match_id": 2, "p": 0.7}]
    assert coupons.hit_distribution(legs) == pytest.approx([0.12, 0.46, 0.42])
    assert coupons.hit_distribution(legs[::-1]) == pytest.approx([0.12, 0.46, 0.42])
    assert coupons.hit_distribution([dict(match_id=1, p=0), dict(match_id=2, p=1)]) == [0, 1, 0]
    with pytest.raises(ValueError):
        coupons.hit_distribution(legs * 2)
    with pytest.raises(ValueError):
        coupons.hit_distribution([dict(match_id=1, p=float("nan"))])


def test_fixture_single_prediction_and_lineups(conn):
    now = datetime.now(UTC)
    ko = (now + timedelta(days=1)).isoformat()
    mid = fixtures.upsert_fixture(conn, make_fixture(date=ko))
    for p in (0.25, 0.50):
        conn.execute(
            "INSERT INTO predictions(match_id,model_version,created_at_utc,seed,p_home)"
            " VALUES (?,'test',?,0,?)",
            (mid, now.isoformat(), p),
        )
    for tid in conn.execute("SELECT home_team_id,away_team_id FROM matches").fetchone():
        conn.execute(
            "INSERT INTO prematch_xi VALUES(?,?,?,?,?,?)",
            (mid, tid, now.isoformat(), now.isoformat(), "test", "[]"),
        )
    rows = explore.fixtures(conn, explore.Filter())
    assert len(rows) == 1 and rows[0]["p_home"] == 0.5 and rows[0]["confirmed"] == 2
    conn.execute("UPDATE prematch_xi SET observed=?", (ko,))
    assert explore.fixtures(conn, explore.Filter())[0]["confirmed"] == 0
    for status in ("PST", "SUSP", "CANC", "ABD", "AWD", "WO"):
        conn.execute("UPDATE matches SET status=?", (status,))
        assert not explore.fixtures(conn, explore.Filter())


def test_draft_removal_and_restore(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from matchsim import config

    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    app = AppTest.from_string(
        """
import streamlit as st
from components.coupon import draft
legs=[dict(match_id=i,home="A",away="B",competition=i,p=0.5) for i in [1,2]]
st.session_state["current"]=draft({"picks":legs})
""",
        default_timeout=30,
    ).run()
    assert not app.exception
    assert app.session_state["current"]["p"] == 0.25
    app.session_state["kp_ai_review"] = {"text": "eski"}
    app.button(key="edit_leg_1").click().run()
    assert app.session_state["current"]["p"] == 0.5
    assert app.button(key="edit_leg_2").disabled
    assert "kp_ai_review" not in app.session_state
    app.button(key="edit_leg_1").click().run()
    assert app.session_state["current"]["p"] == 0.25
    app.session_state["kp_saved_id"] = 10
    app.run()
    assert not app.exception and not app.button


def test_coupon_search_and_pending_counts(conn):
    from matchsim.ingest.fixtures import upsert_fixture

    mid = upsert_fixture(conn, make_fixture())
    leg = dict(match_id=mid, pick="2.5 Üst", p=0.55, home="İstanbul", away="Başakşehir", league="Süper Lig")
    first = coupons.save_coupon(conn, [leg], name="Çarşamba", source="manual")
    assert coupons.list_coupons(conn)[0]["legs"][0]["kickoff_utc"]
    other = coupons.save_coupon(conn, [dict(leg, home="A", away="B", league="Liga")], name="50%")
    assert coupons.open_matches(conn) == {mid: 2}
    for query in ("istanbul", "BASAKSEHIR", "super lig", "carsamba", f"#{first}"):
        assert [r["id"] for r in coupons.list_coupons(conn, query=query, limit=1)] == [first]
    assert [r["id"] for r in coupons.list_coupons(conn, query="%")] == [other]
    assert not coupons.list_coupons(conn, query="istanbul", source="auto")
    assert not coupons.list_coupons(conn, query="%' OR 1=1 --")
    conn.execute("UPDATE coupons SET status='lost' WHERE id=?", (other,))
    assert coupons.open_matches(conn) == {mid: 1}
    conn.execute("UPDATE coupon_legs SET outcome='won' WHERE coupon_id=?", (first,))
    assert not coupons.open_matches(conn)


def test_alternative_switch_keeps_edited_selection(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from matchsim import config

    monkeypatch.syspath_prepend(str(config.ROOT / "app"))
    app = AppTest.from_string("""
import streamlit as st
from components.coupon import compare_drafts, draft
legs=[dict(match_id=i,home="A",away="B",pick="MS 1",competition=1,p=.5) for i in [1,2,3]]
st.session_state.setdefault("kp_generated",dict(picks=legs[:2],p=.25))
st.session_state.setdefault("kp_other",dict(picks=legs[2:],p=.5))
compare_drafts(st.session_state["kp_generated"],st.session_state["kp_other"])
st.session_state["visible"]=draft(st.session_state["kp_generated"])
""").run()
    app.session_state["kp_excluded"] = {2}
    app.button(key="kp_swap").click().run()
    assert not app.exception
    assert app.session_state["kp_generated"]["picks"][0]["match_id"] == 3
    app.button(key="kp_swap").click().run()
    assert [r["match_id"] for r in app.session_state["visible"]["picks"]] == [1]
    assert app.session_state["visible"]["p"] == 0.5
    app.button(key="edit_leg_2").click().run()
    assert app.session_state["visible"]["p"] == 0.25
