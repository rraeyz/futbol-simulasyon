from datetime import UTC, datetime, timedelta

from matchsim import batch, config, service
from matchsim.db import repo, rosters
from matchsim.eval import coupon_test, journal, monitor, self_learn
from matchsim.ingest import scheduler, sportmonks


def seed(conn):
    conn.execute("INSERT INTO teams(id,name,national) VALUES (1,'A',0),(2,'B',0)")
    for i in range(1, 5):
        conn.execute(
            "INSERT INTO matches(id,competition,kickoff_utc,home_team_id,away_team_id,status,"
            "home_goals,away_goals) VALUES (?,?,?,1,2,'FT',2,1)",
            (i, i, f"2026-03-01T1{i}:00:00+00:00"),
        )
    conn.commit()


def test_replay_does_not_peek_at_later_predictions(conn):
    seed(conn)
    for i in range(1, 5):
        hour = (8, 9, 11, 14)[i - 1]
        conn.execute(
            "INSERT INTO predictions(match_id,model_version,created_at_utc,seed,locked,"
            "p_home,p_draw,p_away,p_over25,p_btts) VALUES (?,'test',?,0,1,.65,.2,.15,.4,.6)",
            (i, f"2026-03-01T{hour:02}:00:00+00:00"),
        )
    rows, details, skipped = coupon_test.replay(conn, (0.62, 0.88), 2)
    assert len(rows) == 2 and not skipped
    assert {d["Maç"] for d in details} == {1, 2}
    assert all(r["Tuttu"] == 1 for r in rows)
    assert len(monitor.diagnostics(conn)) == 15
    assert coupon_test.replay(conn, (0.62, 0.88), 3)[2] == 1


def test_queue_resumes_stops_and_recovers(tmp_path, monkeypatch):
    path = tmp_path / "queue.sqlite"
    conn = repo.connect(path)
    seed(conn)
    items = [dict(id=i) for i in range(1, 5)]

    def simulate(db, row):
        if row["id"] == 2:
            raise ValueError()
        return {"updated_existing": row["id"] == 4}

    monkeypatch.setattr(service, "run_fixture", simulate)
    job = batch.Queue(path, items, False)
    job.command("paused")
    job.worker.start()
    assert job.snapshot()[1] == 0
    job.command("running")
    job.worker.join(10)
    state, n, counts, errors = job.snapshot()
    assert state == "done" and n == 4 and counts["created"] == 2 and counts["updated"] == 1
    assert errors == [(2, "ValueError")]
    job = batch.Queue(path, items, False)
    job.command("paused")
    job.worker.start()
    job.command("stopping")
    job.worker.join(10)
    assert job.snapshot()[:2] == ("stopped", 0)
    conn.close()


def test_monitor_rollback_only_for_matching_activation(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    old = {"enabled": True, "goal_w": 0.35, "sup_scale": 1.2}
    active = {
        "enabled": True,
        "goal_w": 0.5,
        "sup_scale": 1.1,
        "previous": [0.35, 1.2],
        "leagues": [39],
        "date_utc": "2026-03-01T00:00:00+00:00",
        "promoted": True,
    }
    with journal.writer() as db:
        journal.record(db, "Etkinleştirme", active, old)
        assert monitor.follow_up(conn, db, old) is None
        assert monitor.guard(conn, db, active, {}) == ("İzleme", None)
    self_learn._save_learned(active)
    monkeypatch.setattr(
        self_learn, "paired_check", lambda a, b: {"accepted": True, "interval": [-0.1, -0.01]}
    )
    monkeypatch.setattr(self_learn, "_run_all", lambda c: {"model_params": {"promoted": True}})
    self_learn.run_all(conn)
    assert self_learn.load_learned() == old
    assert journal.history()[0]["mode"] == "Geri alma"


def test_squad_checks_explain_missing_and_exclude_wrong_teams(conn, monkeypatch):
    seed(conn)
    assert scheduler.check_squads(conn)["Maç"] == 0
    kickoff = datetime.now(UTC) + timedelta(minutes=30)
    conn.execute(
        "UPDATE matches SET competition=203,kickoff_utc=?,home_goals=NULL,away_goals=NULL,"
        "status='NS' WHERE id=1",
        (kickoff.isoformat(),),
    )
    monkeypatch.setattr(sportmonks, "enabled", lambda: False)
    assert scheduler.check_squads(conn)["Bekleyen"] == 1
    conn.execute("INSERT INTO players(id,name) VALUES(5,'X')")
    for mid in [1, 2]:
        conn.execute("INSERT INTO unavailable VALUES(?,1,5,'out','x','2026-01-01','test')", (mid,))
    assert len(rosters.availability(conn, 1, datetime.now(UTC).isoformat())) == 1
    assert not rosters.availability(conn, 1, (kickoff + timedelta(days=1)).isoformat())


def test_challenger_keeps_inputs():
    sample = dict(
        match_id=1,
        kickoff_utc="2026-03-01",
        outcome=0,
        hybrid=dict(p1x2=[0.4, 0.3, 0.3]),
        market=dict(p1x2=[0.6, 0.2, 0.2]),
    )
    r = monitor.challenger([sample])["rows"]
    assert r[2]["RPS"] < r[1]["RPS"] < r[0]["RPS"]
    assert sample["hybrid"]["p1x2"] == [0.4, 0.3, 0.3]


def test_squad_scheduler_independent(monkeypatch):
    cfg = {"auto_update_enabled": False}
    monkeypatch.setattr(config, "settings", lambda: {"collector": cfg})
    assert not scheduler.squads_enabled()
    cfg["auto_squads_enabled"] = True
    assert scheduler.squads_enabled()
    cfg.update(auto_squads_enabled=False, auto_update_enabled=True)
    assert not scheduler.squads_enabled()


def test_source_consistency_does_not_compare_sportmonks_to_itself(conn):
    seed(conn)
    for name in ("sportmonks_pre", "sportmonks"):
        rosters.observe(conn, 1, 1, name, list(range(11)))
    assert not rosters.agreement(conn)
    rosters.observe(conn, 1, 1, "espn", list(range(1, 12)))
    assert all(r["Ortak oyuncu"] == 10 for r in rosters.agreement(conn))


def test_squad_delivery_refreshes_prediction(conn, monkeypatch):
    seed(conn)
    now = datetime.now(UTC)
    conn.execute(
        "UPDATE matches SET competition=203,kickoff_utc=?,home_goals=NULL,away_goals=NULL,"
        "status='NS' WHERE id=1",
        ((now + timedelta(minutes=30)).isoformat(),),
    )
    monkeypatch.setattr(sportmonks, "enabled", lambda: True)
    monkeypatch.setattr(sportmonks, "configured_leagues", lambda: [1])
    monkeypatch.setattr(sportmonks, "LEAGUES", {1: (203,)})
    monkeypatch.setattr(config, "env", lambda name: "test")

    def load(db, **kwargs):
        for tid in (1, 2):
            db.execute(
                "INSERT INTO prematch_xi VALUES(1,?,?,?,?,?)",
                (tid, now.isoformat(), now.isoformat(), "sportmonks_pre", "[]"),
            )
        return {"istek": 1}

    monkeypatch.setattr(sportmonks, "load", load)
    seen = []
    monkeypatch.setattr(service, "refresh_predictions", lambda db, match_id: seen.append(match_id))
    assert scheduler.check_squads(conn)["Yeni 11"] == 2
    assert scheduler.check_squads(conn)["Bekleyen"] == 0
    assert seen == [1]


def test_followup_uses_only_future_results(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    seed(conn)
    start = datetime(2023, 1, 1, tzinfo=UTC)
    conn.executemany(
        "INSERT INTO matches(competition,kickoff_utc,home_team_id,away_team_id,status,"
        "home_goals,away_goals) VALUES (39,?,1,2,'FT',1,1)",
        [((start + timedelta(days=i)).isoformat(),) for i in range(230)],
    )
    active = dict(
        previous=[0.35, 1.2],
        goal_w=0.5,
        sup_scale=1.1,
        enabled=True,
        date_utc=(start + timedelta(days=99)).isoformat(),
        leagues=[39],
    )

    def fake(rows, ratings, w, s, left, right, **kwargs):
        assert left == 100
        return {(r["kickoff_utc"][:10], r["id"]): w for r in rows[left:right]}

    monkeypatch.setattr(self_learn, "_eval_league_combo", fake)
    with journal.writer() as db:
        journal.record(db, "Etkinleştirme", active, {"enabled": False})
        report = monitor.follow_up(conn, db, active)
        assert report["check"]["n"] == 130 and report["restore"] == {"enabled": False}
