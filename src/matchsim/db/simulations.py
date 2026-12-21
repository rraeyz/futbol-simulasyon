"""Simülasyon arşivi ve tekrar kayıt denetimi."""

import json

from matchsim.db import repo


def store(conn, res):
    match_id = res["match_id"]
    home_id, away_id = res["home"]["id"], res["away"]["id"]
    kickoff_utc, match_type = res["kickoff_utc"], res["match_type"]
    retrospective, fp = int(res["retrospective"]), res["fingerprint"]

    def _save_simulation():
        existing = (
            conn.execute(
                "SELECT id, fingerprint FROM simulations WHERE match_id = ? AND retrospective = ?"
                " ORDER BY id DESC LIMIT 1",
                (match_id, retrospective),
            ).fetchone()
            if match_id is not None
            else None
        )
        if existing is not None and existing["fingerprint"] == fp:
            res["id"] = existing["id"]
            res["updated_existing"] = True
            conn.execute(
                "UPDATE simulations SET created_at_utc = ?, result_json = ?, fingerprint = ? WHERE id = ?",
                (res["created_at_utc"], json.dumps(res), fp, existing["id"]),
            )
        else:
            res["id"] = conn.execute(
                "INSERT INTO simulations (created_at_utc, home_team_id, away_team_id, match_id,"
                " kickoff_utc, match_type, result_json, retrospective, fingerprint)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    res["created_at_utc"],
                    home_id,
                    away_id,
                    match_id,
                    kickoff_utc,
                    match_type,
                    json.dumps(res),
                    retrospective,
                    fp,
                ),
            ).lastrowid
            conn.execute("UPDATE simulations SET result_json = ? WHERE id = ?", (json.dumps(res), res["id"]))

    repo.write_retry(conn, _save_simulation)


def history(conn, limit: int = 50, offset: int = 0) -> list[dict]:
    rows = conn.execute(
        "SELECT id, result_json FROM simulations ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)
    ).fetchall()
    return [json.loads(r["result_json"]) | {"id": r["id"]} for r in rows]


def load(conn, sim_id: int) -> dict | None:
    row = conn.execute("SELECT result_json FROM simulations WHERE id = ?", (sim_id,)).fetchone()
    return json.loads(row[0]) | {"id": sim_id} if row else None


def delete(conn, sim_id: int) -> None:
    conn.execute("DELETE FROM simulations WHERE id = ?", (sim_id,))
    conn.commit()
