from matchsim import config
from matchsim.eval import self_learn


def test_paired_decision_requires_days_and_reliable_gain():
    base = {(i % 20, i): 0.2 for i in range(200)}
    assert self_learn.paired_check(base, {k: 0.19 for k in base})["accepted"]
    assert not self_learn.paired_check(base, {k: 0.19999 for k in base})["accepted"]
    assert not self_learn.paired_check(base, {k: 0.19 if k[0] % 2 else 0.209 for k in base})["accepted"]
    few = {(1, i): 0.2 for i in range(200)}
    assert not self_learn.paired_check(few, {k: 0.1 for k in few})["accepted"]
    assert not self_learn.paired_check(base, few)["accepted"]


def test_no_data_preserves_working_params(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    self_learn._save_learned({"enabled": True, "goal_w": 0.35, "sup_scale": 1.1})
    before = self_learn.learned_path().read_bytes()
    out = self_learn.fit_model_params(conn)
    assert not out["promoted"] and out["goal_w"] == 0.35
    assert before == self_learn.learned_path().read_bytes()


def test_lineup_pairs_only_before_kickoff_and_same_context(conn):
    conn.execute("INSERT INTO teams(id,name) VALUES (1,'A'),(2,'B')")
    conn.execute(
        "INSERT INTO matches(id,competition,kickoff_utc,home_team_id,away_team_id) "
        "VALUES(1,39,'2026-05-05',1,2)"
    )
    target = dict(
        status="FT",
        match_id=1,
        kickoff_utc="2026-05-05",
        home="A",
        away="B",
        home_goals=1,
        away_goals=0,
        model_version="a",
        hybrid=False,
    )
    for day, p, blend in [(1, 0.3, 0), (2, 0.6, 0), (3, 0.8, 1), (6, 0.95, 0)]:
        source = "Resmi 11" if day > 1 else "Tahmini"
        conn.execute(
            "INSERT INTO forecast_history VALUES(NULL,1,?,'2026-05-05','a',?,?,0,?,?,?,'x')",
            (f"2026-05-0{day}", p, 1 - p, source, source, blend),
        )
    pairs = self_learn.lineup_pairs(conn, [target])
    assert len(pairs) == 1 and round(pairs[0]["Sonra"], 3) == 0.08


def test_journal_lock_and_undo(conn, tmp_path, monkeypatch):
    from matchsim.eval import journal

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    previous = {"enabled": True, "goal_w": 0.35, "sup_scale": 1.2}
    selected = {"enabled": True, "goal_w": 0.5, "sup_scale": 1.1, "promoted": True}
    with journal.writer() as db:
        assert self_learn.run_all(conn) == {"busy": True}
        self_learn._save_learned(selected)
        journal.record(db, "Etkinleştirme", selected, previous)
    run = journal.history()[0]
    assert self_learn.undo_parameters(run["id"])
    assert self_learn.load_learned() == previous
    assert not self_learn.undo_parameters(run["id"])


def test_refit_excludes_late_and_extra_time(conn, tmp_path, monkeypatch):
    from matchsim.eval import calibration

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    conn.execute("INSERT INTO teams(id,name) VALUES(1,'A'),(2,'B')")
    for mid, status, created in [(1, "FT", "2025-01-01"), (2, "FT", "2025-02-02"), (3, "AET", "2025-01-01")]:
        conn.execute(
            "INSERT INTO matches(id,competition,kickoff_utc,home_team_id,away_team_id,status,"
            "home_goals,away_goals) VALUES(?,39,'2025-02-01',1,2,?,1,1)",
            (mid, status),
        )
        conn.execute(
            "INSERT INTO predictions(match_id,model_version,created_at_utc,seed,lambda_home,"
            "lambda_away,p_home,p_draw,p_away,locked) VALUES(?,'v',?,1,1,1,.4,.3,.3,1)",
            (mid, created),
        )
    assert calibration.refit(conn)["n"] == 1
