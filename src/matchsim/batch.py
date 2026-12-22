"""Arayüzden bağımsız, tek iş parçacıklı fikstür kuyruğu."""

from contextlib import closing
from threading import Condition, Thread

from matchsim import service
from matchsim.db import repo


class Queue:
    def __init__(self, path, selected, refresh):
        self.path = path
        self.rows = tuple(dict(m) for m in selected)
        self.refresh = refresh
        self.condition = Condition()
        self.state = "running"
        self.counts = dict(created=0, updated=0, skipped=0, errors=0, retrospective=0)
        self.errors = []
        self.index = 0
        self.worker = Thread(target=self.run, daemon=True, name="fixture-queue")

    def command(self, action):
        with self.condition:
            if self.state in ("running", "paused") and action in ("running", "paused", "stopping"):
                self.state = action
                self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return self.state, self.index, self.counts.copy(), list(self.errors)

    def run(self):
        try:
            with closing(repo.connect(self.path)) as conn:
                for m in self.rows:
                    with self.condition:
                        self.condition.wait_for(lambda: self.state != "paused")
                        if self.state == "stopping":
                            break
                    retro = False
                    try:
                        old = (
                            not self.refresh
                            and conn.execute(
                                "SELECT 1 FROM simulations WHERE match_id=? LIMIT 1", (m["id"],)
                            ).fetchone()
                        )
                        row = conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
                        if old or not row or row["status"] in {"PST", "CANC", "ABD", "AWD", "WO", "SUSP"}:
                            outcome = "skipped"
                        else:
                            result = service.run_fixture(conn, row)
                            outcome = "updated" if result.get("updated_existing") else "created"
                            retro = bool(result.get("retrospective"))
                    except Exception as exc:
                        conn.rollback()
                        outcome = "errors"
                        with self.condition:
                            self.errors.append((m["id"], type(exc).__name__))
                    with self.condition:
                        self.counts[outcome] += 1
                        self.counts["retrospective"] += int(retro)
                        self.index += 1
        except Exception as exc:
            with self.condition:
                self.errors.append((None, type(exc).__name__))
                self.state = "failed"
            return
        with self.condition:
            self.state = "done" if self.index == len(self.rows) else "stopped"
