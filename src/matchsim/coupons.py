"""Kalici kupon kaydi, otomatik sonuclandirma ve pazar bazli oz-ogrenme guvenilirlik motoru."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

import numpy as np

from matchsim.model.lambdas import DOMESTIC_CUP_IDS

UEFA_AND_INTL_IDS = frozenset({1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 13, 22, 32, 34, 35, 36, 531, 536, 848, 960})
SCORE_RE = re.compile(r"^(?:Skor\s+)?(\d+)\s*[-–:]\s*(\d+)$", re.IGNORECASE)
OU_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(Üst|Ust|Alt)$", re.IGNORECASE)


def market_group(pick: str) -> str:
    """Secim metninden pazar grubunu cikarir."""
    p = (pick or "").strip()
    if p in ("MS 1", "MS X", "MS 2"):
        return "Maç sonucu"
    if p in ("1X", "X2", "12") or p.startswith("Çifte Şans"):
        return "Çifte şans"
    if OU_RE.match(p):
        return "Alt / Üst"
    if p in ("KG Var", "KG Yok"):
        return "Karşılıklı gol"
    if SCORE_RE.match(p):
        return "Tam skor"
    return "Diğer"


def evaluate_pick(pick: str, home_goals: int, away_goals: int) -> bool | None:
    """Bitmis mac skoru icin secimin tutup tutmadigini (True/False) dondurur; taninmazsa None."""
    p = (pick or "").strip()
    hg, ag = int(home_goals), int(away_goals)
    tot = hg + ag
    if p == "MS 1":
        return hg > ag
    if p == "MS X":
        return hg == ag
    if p == "MS 2":
        return hg < ag
    if p in ("1X", "Çifte Şans 1X"):
        return hg >= ag
    if p in ("X2", "Çifte Şans X2"):
        return hg <= ag
    if p in ("12", "Çifte Şans 12"):
        return hg != ag
    if p == "KG Var":
        return hg > 0 and ag > 0
    if p == "KG Yok":
        return hg == 0 or ag == 0
    m_ou = OU_RE.match(p)
    if m_ou:
        line = float(m_ou.group(1).replace(",", "."))
        side = m_ou.group(2).lower()
        return tot > line if side in ("üst", "ust") else tot < line
    m_sc = SCORE_RE.match(p)
    if m_sc:
        return hg == int(m_sc.group(1)) and ag == int(m_sc.group(2))
    return None


def save_coupon(
    conn: sqlite3.Connection,
    legs: list[dict],
    *,
    name: str | None = None,
    risk_level: str | None = None,
    source: str = "auto",
    ai_review: str | None = None,
) -> int:
    """Kuponu ve tum ayaklarini SQLite'a kaydeder; yeni coupon_id dondurur."""
    if not legs:
        raise ValueError("Kupon en az 1 ayak icermelidir.")
    probs = [max(1e-6, min(1.0, float(x.get("prob") if "prob" in x else x.get("p", 0.5)))) for x in legs]
    combined = float(np.prod(probs))
    fair_odds = (1.0 / combined) if combined > 1e-6 else None
    now = datetime.now(UTC).isoformat(timespec="seconds")
    title = (name or "").strip() or f"{len(legs)} maçlık kupon ({now[:10]})"
    cur = conn.execute(
        "INSERT INTO coupons (created_at_utc, name, risk_level, source, combined_prob, fair_odds,"
        " status, ai_review) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
        (now, title, risk_level, source, combined, fair_odds, ai_review),
    )
    cid = int(cur.lastrowid)
    for leg, prob in zip(legs, probs, strict=True):
        pick = str(leg["pick"])
        conn.execute(
            "INSERT INTO coupon_legs (coupon_id, match_id, sim_id, kickoff_utc, league, home_name,"
            " away_name, pick, market_group, prob, data_tier, market_applied, outcome)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')",
            (
                cid,
                leg.get("match_id"),
                leg.get("sim_id"),
                leg.get("kickoff_utc"),
                leg.get("league"),
                str(leg.get("home_name") or leg.get("home") or ""),
                str(leg.get("away_name") or leg.get("away") or ""),
                pick,
                leg.get("market_group") or market_group(pick),
                prob,
                leg.get("data_tier") or leg.get("tier"),
                1 if leg.get("market_applied") else 0,
            ),
        )
    conn.commit()
    return cid


def update_ai_review(conn: sqlite3.Connection, coupon_id: int, text: str) -> None:
    conn.execute("UPDATE coupons SET ai_review = ? WHERE id = ?", (text, int(coupon_id)))
    conn.commit()


def delete_coupon(conn: sqlite3.Connection, coupon_id: int) -> None:
    conn.execute("DELETE FROM coupon_legs WHERE coupon_id = ?", (int(coupon_id),))
    conn.execute("DELETE FROM coupons WHERE id = ?", (int(coupon_id),))
    conn.commit()


def settle_coupons(conn: sqlite3.Connection) -> dict[str, int]:
    """Bitmis maclara bagli bekleyen kupon ayaklarini ve ust kupon durumlarini sonuclandirir."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT cl.id, cl.coupon_id, cl.pick, m.home_goals, m.away_goals"
        " FROM coupon_legs cl"
        " JOIN matches m ON m.id = cl.match_id"
        " WHERE cl.outcome = 'pending' AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL"
    ).fetchall()
    settled_legs = 0
    touched_coupons: set[int] = set()
    for r in rows:
        hit = evaluate_pick(r["pick"], r["home_goals"], r["away_goals"])
        if hit is None:
            continue
        outcome = "won" if hit else "lost"
        score = f"{int(r['home_goals'])}-{int(r['away_goals'])}"
        conn.execute(
            "UPDATE coupon_legs SET outcome = ?, actual_score = ?, settled_at_utc = ? WHERE id = ?",
            (outcome, score, now, r["id"]),
        )
        settled_legs += 1
        touched_coupons.add(int(r["coupon_id"]))

    # Ayaklari sonuclanmis ama kendisi hala pending olan tum kuponlari da kontrol et
    pending_cids = {
        int(r[0]) for r in conn.execute("SELECT id FROM coupons WHERE status = 'pending'")
    } | touched_coupons
    settled_coupons = 0
    for cid in pending_cids:
        outs = [
            r[0] for r in conn.execute("SELECT outcome FROM coupon_legs WHERE coupon_id = ?", (cid,))
        ]
        if not outs:
            continue
        if any(o == "lost" for o in outs):
            new_status = "lost"
        elif all(o == "won" for o in outs):
            new_status = "won"
        else:
            new_status = "pending"
        if new_status != "pending":
            cur = conn.execute(
                "UPDATE coupons SET status = ?, settled_at_utc = coalesce(settled_at_utc, ?)"
                " WHERE id = ? AND status != ?",
                (new_status, now, cid, new_status),
            )
            settled_coupons += cur.rowcount
    conn.commit()
    return {"settled_legs": settled_legs, "settled_coupons": settled_coupons}


def list_coupons(
    conn: sqlite3.Connection,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Kayitli kuponlari ayaklariyla birlikte en yeniden eskiye dondurur."""
    sql = "SELECT * FROM coupons"
    args: list = []
    if status and status != "all":
        sql += " WHERE status = ?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    coupons = [dict(r) for r in conn.execute(sql, args).fetchall()]
    if not coupons:
        return []
    cids = [c["id"] for c in coupons]
    ph = ",".join("?" * len(cids))
    legs_by: dict[int, list[dict]] = {cid: [] for cid in cids}
    for lr in conn.execute(
        f"SELECT * FROM coupon_legs WHERE coupon_id IN ({ph}) ORDER BY kickoff_utc, id", cids
    ):
        legs_by[int(lr["coupon_id"])].append(dict(lr))
    for c in coupons:
        c["legs"] = legs_by.get(c["id"], [])
    return coupons


def market_reliability(conn: sqlite3.Connection) -> dict:
    """Gecmis sonuclanan kupon ayaklari + bitmis tahminlerden pazar ve kademe guvenilirligi hesaplar.

    Modelin oz-ogrenme kupon siralamasi icin her pazar grubuna ve veri kademesine gerceklesen tutma
    orani / beklenen olasilik dengesinden turetilen guvenilirlik katsayisi (0.72..1.12) uretir.
    """
    by_market: dict[str, dict[str, float]] = {}
    by_tier: dict[str, dict[str, float]] = {}

    def _acc(bucket: dict, key: str, pred_p: float, hit: bool, weight: float = 1.0) -> None:
        st = bucket.setdefault(key, {"n": 0.0, "hits": 0.0, "pred_sum": 0.0})
        st["n"] += weight
        st["hits"] += weight if hit else 0.0
        st["pred_sum"] += weight * float(pred_p)

    # 1) Sonuclanan kupon ayaklari (dogrudan kullanici kupon deneyimi: 2x agirlik)
    leg_rows = conn.execute(
        "SELECT market_group, prob, data_tier, outcome FROM coupon_legs WHERE outcome IN ('won', 'lost')"
    ).fetchall()
    for r in leg_rows:
        hit = r["outcome"] == "won"
        _acc(by_market, r["market_group"] or "Diğer", float(r["prob"]), hit, weight=2.0)
        if r["data_tier"]:
            _acc(by_tier, str(r["data_tier"]), float(r["prob"]), hit, weight=2.0)

    # 2) Bitmis maclarin kilitli/kayitli tahminleri (1x agirlik — genis istatistiksel taban)
    pred_rows = conn.execute(
        "SELECT p.match_id, p.p_home, p.p_draw, p.p_away, p.p_over25, p.p_btts, p.data_tier,"
        " m.home_goals, m.away_goals, m.competition"
        " FROM predictions p JOIN matches m ON m.id = p.match_id"
        " WHERE m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL"
        " ORDER BY p.id DESC"
    ).fetchall()
    seen_m: set[int] = set()
    cup_n = cup_hit = league_n = league_hit = 0
    for r in pred_rows:
        mid = int(r["match_id"])
        if mid in seen_m:
            continue
        seen_m.add(mid)
        hg, ag = int(r["home_goals"]), int(r["away_goals"])
        actual = "1" if hg > ag else ("X" if hg == ag else "2")
        p1, px, p2 = float(r["p_home"]), float(r["p_draw"]), float(r["p_away"])
        top_side, top_p = max((("1", p1), ("X", px), ("2", p2)), key=lambda t: t[1])
        top_hit = top_side == actual
        _acc(by_market, "Maç sonucu", top_p, top_hit, weight=1.0)
        if r["data_tier"]:
            _acc(by_tier, str(r["data_tier"]), top_p, top_hit, weight=1.0)

        # Cifte sans (en olasi)
        dcs = [
            ("1X", p1 + px, actual in ("1", "X")),
            ("X2", px + p2, actual in ("X", "2")),
            ("12", p1 + p2, actual in ("1", "2")),
        ]
        _, dc_p, dc_hit = max(dcs, key=lambda t: t[1])
        _acc(by_market, "Çifte şans", dc_p, dc_hit, weight=1.0)

        # 2.5 Alt/Ust
        if r["p_over25"] is not None:
            po = float(r["p_over25"])
            if po >= 0.5:
                _acc(by_market, "Alt / Üst", po, (hg + ag) >= 3, weight=1.0)
            else:
                _acc(by_market, "Alt / Üst", 1.0 - po, (hg + ag) <= 2, weight=1.0)

        # KG Var/Yok
        if r["p_btts"] is not None:
            pb = float(r["p_btts"])
            if pb >= 0.5:
                _acc(by_market, "Karşılıklı gol", pb, hg > 0 and ag > 0, weight=1.0)
            else:
                _acc(by_market, "Karşılıklı gol", 1.0 - pb, hg == 0 or ag == 0, weight=1.0)

        comp = r["competition"]
        if comp in DOMESTIC_CUP_IDS or comp in UEFA_AND_INTL_IDS:
            cup_n += 1
            cup_hit += int(top_hit)
        else:
            league_n += 1
            league_hit += int(top_hit)

    def _finalize(bucket: dict[str, dict[str, float]]) -> dict[str, dict]:
        out = {}
        for k, st in bucket.items():
            n = st["n"]
            if n <= 0:
                continue
            hit_rate = st["hits"] / n
            avg_pred = st["pred_sum"] / n
            gap = hit_rate - avg_pred  # pozitif = modelden iyi tutuyor, negatif = asiri iyimser
            # Daraltilmis (shrinkage) oz-ogrenme agirligi: en az 15 gozlemde tam etki
            conf = min(1.0, n / 25.0)
            mult = float(np.clip(1.0 + conf * gap * 0.85, 0.72, 1.12))
            out[k] = {
                "n": int(round(n)),
                "hit_rate": round(hit_rate, 4),
                "avg_pred": round(avg_pred, 4),
                "gap": round(gap, 4),
                "weight": round(mult, 4),
            }
        return out

    # Kupon ozet sayilari
    c_stats = {"total": 0, "won": 0, "lost": 0, "pending": 0}
    for st_name, cnt in conn.execute("SELECT status, count(*) FROM coupons GROUP BY status"):
        c_stats["total"] += int(cnt)
        if st_name in c_stats:
            c_stats[st_name] = int(cnt)

    return {
        "markets": _finalize(by_market),
        "tiers": _finalize(by_tier),
        "coupons": c_stats,
        "settled_legs": len(leg_rows),
        "finished_predictions": len(seen_m),
        "league_acc": (league_hit / league_n) if league_n else None,
        "cup_acc": (cup_hit / cup_n) if cup_n else None,
    }
