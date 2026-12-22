"""Etkin katsayıların ileri dönem denetimi ve tahmin sapmaları."""

import json
from collections import defaultdict
from datetime import UTC, datetime

import numpy as np

from matchsim.eval import self_learn
from matchsim.model import elo


def challenger(samples):
    if not samples:
        return {}
    y = np.array([r["outcome"] for r in samples])
    p, m = [np.array([r[k]["p1x2"] for r in samples]) for k in ("hybrid", "market")]
    scores = {}
    rows = []
    for label, probs in (("Hibrit", p), ("Aday", 0.75 * p + 0.25 * m), ("Piyasa", m)):
        loss = (np.cumsum(probs - np.eye(3)[y], axis=1)[:, :2] ** 2).mean(axis=1)
        scores[label] = {
            (r["kickoff_utc"][:10], r["match_id"]): v for r, v in zip(samples, loss, strict=True)
        }
        rows.append(
            {
                "Yöntem": label,
                "RPS": float(loss.mean()),
                "İsabet": float((probs.argmax(axis=1) == y).mean()),
                "Log kaybı": float(-np.log(probs[np.arange(len(y)), y].clip(1e-12, 1)).mean()),
            }
        )
    return {
        "rows": rows,
        "n": len(samples),
        "check": self_learn.paired_check(scores["Hibrit"], scores["Aday"]),
    }


def diagnostics(conn):
    groups = defaultdict(list)
    for r in conn.execute("""
      SELECT m.competition, l.name, p.p_home,p.p_draw,p.p_away,p.p_over25,p.p_btts,
        m.home_goals,m.away_goals FROM predictions p JOIN matches m ON p.match_id=m.id
        LEFT JOIN leagues l ON l.id=m.competition
        WHERE p.locked=1 AND m.status='FT' AND p.created_at_utc<m.kickoff_utc
        AND m.home_team_id<>m.away_team_id AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
        AND p.id=(SELECT max(x.id) FROM predictions x WHERE x.match_id=m.id AND x.locked=1
                  AND x.created_at_utc<m.kickoff_utc)"""):
        cid, league, h, x, a, o, b, hg, ag = r
        for name, p, hit in (
            ("Ev", h, hg > ag),
            ("Beraberlik", x, hg == ag),
            ("Deplasman", a, hg < ag),
            ("2,5 Üst", o, hg + ag > 2),
            ("KG Var", b, hg > 0 and ag > 0),
        ):
            if p is not None:
                groups[cid, league, name].append((p, int(hit)))
    out = []
    for (cid, league, name), items in groups.items():
        p, y = np.array(items).T
        out.append(
            {
                "Lig": f"{league or '—'} ({cid})",
                "Pazar": name,
                "Maç": len(p),
                "Tahmin": float(p.mean()),
                "Gerçek": float(y.mean()),
                "Sapma (puan)": round(float((p - y).mean() * 100), 1),
                "Brier": float(((p - y) ** 2).mean()),
            }
        )
    return out


def follow_up(conn, db, active):
    """Yalnızca kaydı birebir eşleşen son etkinleştirmeyi ilk bağımsız dönemde bir kez sına."""
    event = db.execute(
        "SELECT id,mode,result,previous FROM runs WHERE mode IN "
        "('Etkinleştirme','Geri alma') ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not event or event[1] != "Etkinleştirme" or json.loads(event[2]) != active:
        return None
    if not active.get("previous") or not active.get("date_utc") or not active.get("leagues"):
        return None
    if db.execute("SELECT 1 FROM runs WHERE id>? AND mode='İzleme tamamlandı'", (event[0],)).fetchone():
        return None
    date = active["date_utc"]
    now = datetime.now(UTC).isoformat()
    losses = [{}, {}]
    for cid in active["leagues"]:
        rows = [r for r in self_learn._league_rows(conn, cid) if r["kickoff_utc"] < now]
        start = next((i for i, r in enumerate(rows) if r["kickoff_utc"] > date), len(rows))
        if start < 80 or start == len(rows):
            continue
        _, diff = elo.run(
            [
                (r["home_team_id"], r["away_team_id"], r["home_goals"], r["away_goals"], bool(r["neutral"]))
                for r in rows
            ]
        )
        scale = elo.fit_per_100(diff[:start], [r["home_goals"] - r["away_goals"] for r in rows[:start]])
        ratings = {r["id"]: elo.to_goal_supremacy(diff[i], scale) for i, r in enumerate(rows)}
        cache = {}
        for values, pair in zip(
            losses, [(active["goal_w"], active["sup_scale"]), active["previous"]], strict=True
        ):
            values.update(
                self_learn._eval_league_combo(rows, ratings, *pair, start, len(rows), step=15, cache=cache)
            )
    check = self_learn.paired_check(*losses)
    ready = bool(check.get("interval"))
    return {
        "ready": ready,
        "restore": json.loads(event[3]) if check["accepted"] else None,
        "check": check,
        "activation": event[0],
    }


def guard(conn, db, active, candidate):
    review = follow_up(conn, db, active)
    if not review:
        return None
    check = review["check"]
    candidate["promoted"] = False
    candidate["goal_w"] = active["goal_w"]
    candidate["sup_scale"] = active["sup_scale"]
    candidate["enabled"] = active["enabled"]
    candidate["follow_up"] = check
    if review["restore"] is not None:
        candidate["reason"] = "Yeni maçlarda önceki katsayılar üstün geldi. Önceki ayarlar geri yüklendi."
        return ("Geri alma", review["restore"])
    if review["ready"]:
        candidate["reason"] = "İleri dönem kontrolü tamamlandı. Etkin katsayılar korundu."
        return ("İzleme tamamlandı", None)
    candidate["reason"] = f"Etkinleştirme sonrası bağımsız dönem bekleniyor · {check.get('n', 0)} maç."
    return ("İzleme", None)
