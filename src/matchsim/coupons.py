"""Kalici kupon kaydi, otomatik sonuclandirma ve pazar bazli oz-ogrenme guvenilirlik motoru."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from matchsim import config
from matchsim.model.lambdas import DOMESTIC_CUP_IDS

_PRIOR_CACHE: dict[str, object] = {"path": None, "sig": None, "data": None}
WF_PRIOR_WEIGHT = 0.25  # gecmis walk-forward mac basina agirlik (canli kilitli 1.0, kupon 2.0)
WF_PRIOR_CAP = 80.0  # pazar/kademe basina gecmis tabanin en fazla esdeger gozlem agirligi


def prior_path() -> Path:
    return config.DATA_DIR / "kupon_pazar_tabani.json"


def load_walkforward_prior() -> dict | None:
    """Walk-forward gecmis maclardan ogrenilmis pazar/kademe tabanini mtime onbellekli okur."""
    p = prior_path()
    try:
        st = p.stat()
    except OSError:
        return None
    sig = (st.st_mtime_ns, st.st_size)
    if _PRIOR_CACHE["path"] == str(p) and _PRIOR_CACHE["sig"] == sig and _PRIOR_CACHE["data"]:
        return _PRIOR_CACHE["data"]  # type: ignore[return-value]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("n_matches"):
        return None
    _PRIOR_CACHE.update(path=str(p), sig=sig, data=data)
    return data


def fit_walkforward_prior(
    conn: sqlite3.Connection,
    samples: list[dict] | None = None,
    limit: int = 1500,
    *,
    save: bool = True,
) -> dict:
    """Gecmis oranli maclarda sizintisiz walk-forward hibrit tahminleriyle pazar tabani ogrenir."""
    from matchsim.eval import journal, walkforward

    if samples is None:
        samples = walkforward.collect(conn, limit=limit)
    by_market: dict[str, dict[str, float]] = {}
    by_tier: dict[str, dict[str, float]] = {}

    def _add(bucket: dict, key: str, pred_p: float, hit: bool) -> None:
        s = bucket.setdefault(key, {"count": 0, "hits": 0.0, "pred_sum": 0.0, "squared": 0.0})
        s["count"] += 1
        s["hits"] += 1.0 if hit else 0.0
        s["pred_sum"] += float(pred_p)
        s["squared"] += (float(pred_p) - int(hit)) ** 2

    for s in samples:
        d = s.get("hybrid") or s.get("model")
        if not d or "p1x2" not in d:
            continue
        hg, ag = int(s["home_goals"]), int(s["away_goals"])
        actual = "1" if hg > ag else ("X" if hg == ag else "2")
        p1, px, p2 = (float(d["p1x2"][0]), float(d["p1x2"][1]), float(d["p1x2"][2]))
        top_side, top_p = max((("1", p1), ("X", px), ("2", p2)), key=lambda t: t[1])
        top_hit = top_side == actual
        _add(by_market, "Maç sonucu", top_p, top_hit)
        tier = s.get("tier")
        if tier:
            _add(by_tier, str(tier), top_p, top_hit)

        dc = d.get("double_chance") or {"1X": p1 + px, "X2": px + p2, "12": p1 + p2}
        dcs = [
            ("1X", float(dc["1X"]), actual in ("1", "X")),
            ("X2", float(dc["X2"]), actual in ("X", "2")),
            ("12", float(dc["12"]), actual in ("1", "2")),
        ]
        _, dc_p, dc_hit = max(dcs, key=lambda t: t[1])
        _add(by_market, "Çifte şans", dc_p, dc_hit)

        if d.get("ou25_over") is not None:
            po = float(d["ou25_over"])
            if po >= 0.5:
                _add(by_market, "Alt / Üst", po, (hg + ag) >= 3)
            else:
                _add(by_market, "Alt / Üst", 1.0 - po, (hg + ag) <= 2)

        if d.get("btts_yes") is not None:
            pb = float(d["btts_yes"])
            if pb >= 0.5:
                _add(by_market, "Karşılıklı gol", pb, hg > 0 and ag > 0)
            else:
                _add(by_market, "Karşılıklı gol", 1.0 - pb, hg == 0 or ag == 0)

    def _pack(bucket: dict[str, dict[str, float]]) -> dict[str, dict]:
        packed = {}
        for k, st in bucket.items():
            cnt = int(st["count"])
            if cnt <= 0:
                continue
            hit_rate = st["hits"] / cnt
            avg_pred = st["pred_sum"] / cnt
            packed[k] = {
                "n": cnt,
                "hits": round(st["hits"], 4),
                "pred_sum": round(st["pred_sum"], 4),
                "squared": round(st["squared"], 5),
                "hit_rate": round(hit_rate, 4),
                "avg_pred": round(avg_pred, 4),
                "gap": round(hit_rate - avg_pred, 4),
                "brier": round(st["squared"] / cnt, 5),
            }
        return packed

    dates = [str(s["kickoff_utc"])[:10] for s in samples if s.get("kickoff_utc")]
    out = {
        "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "n_matches": len(samples),
        "date_range": [min(dates), max(dates)] if dates else [],
        "markets": _pack(by_market),
        "tiers": _pack(by_tier),
    }
    if save and samples:
        journal.atomic_json(prior_path(), out)
        _PRIOR_CACHE.update(path=None, sig=None, data=None)
    return out

UEFA_AND_INTL_IDS = frozenset({1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 13, 22, 32, 34, 35, 36, 531, 536, 848, 960})
SCORE_RE = re.compile(r"^(?:Skor\s+)?(\d+)\s*[-–:]\s*(\d+)$", re.IGNORECASE)
OU_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(Üst|Ust|Alt)$", re.IGNORECASE)


def market_group(pick: str) -> str:
    """Secim metninden pazar grubunu cikarir."""
    p = (pick or "").strip().replace("Çifte şans ", "Çifte Şans ")
    if ", " in p:
        return "Aynı maç birleşik"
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
    p = (pick or "").strip().replace("Çifte şans ", "Çifte Şans ")
    if ", " in p:
        outcomes = [evaluate_pick(part, home_goals, away_goals) for part in p.split(", ")]
        return None if None in outcomes else all(outcomes)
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


def tracking_issue(conn, legs):
    """Yalnızca başlamamış, fikstüre bağlı benzersiz maçlar izlenebilir."""
    now = datetime.now(UTC)
    seen = set()
    for leg in legs:
        match = conn.execute(
            "SELECT home_team_id,away_team_id,kickoff_utc,status,home_goals FROM matches WHERE id=?",
            (leg.get("match_id"),),
        ).fetchone()
        if not match:
            return "Serbest eşleşmelerde otomatik sonuç takibi yok. Fikstürden bir maç seç."
        home, away, ko, status, goals = match
        when = datetime.fromisoformat(ko)
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        if home == away or when <= now or goals is not None or status not in (None, "NS", "TBD"):
            return "Maç başladı veya fikstür değişti. Güncel maçları seç."
        key = (home, away, when.astimezone(UTC).date())
        if key in seen:
            return "Aynı karşılaşma iki kez seçilemez."
        seen.add(key)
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
    ids = [leg["match_id"] for leg in legs if leg.get("match_id") is not None]
    if len(ids) != len(set(ids)):
        raise ValueError("Aynı maç kupona iki kez eklenemez.")
    probs = [float(leg.get("prob", leg.get("p", 0))) for leg in legs]
    if not all(0 < prob <= 1 for prob in probs):
        raise ValueError("Geçersiz veya çelişen seçim var.")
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
        if source == "manual" and leg.get("match_id") and not (leg.get("kickoff_utc") and leg.get("league")):
            fixture = conn.execute(
                "SELECT m.kickoff_utc,l.name FROM matches m LEFT JOIN leagues l ON l.id=m.competition"
                " WHERE m.id=?",
                (leg["match_id"],),
            ).fetchone()
            if fixture:
                leg = {
                    **leg,
                    "kickoff_utc": leg.get("kickoff_utc") or fixture[0],
                    "league": leg.get("league") or fixture[1],
                }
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
    rows = conn.execute("""
        SELECT cl.id,cl.coupon_id,cl.pick,m.status,
            CASE WHEN m.status='FT' THEN m.home_goals ELSE rs.home END home_goals,
            CASE WHEN m.status='FT' THEN m.away_goals ELSE rs.away END away_goals
        FROM coupon_legs cl JOIN matches m ON m.id=cl.match_id
        LEFT JOIN regulation_scores rs ON rs.match_id=m.id
        WHERE cl.outcome='pending' AND m.status IN ('FT','AET','PEN','CANC')
    """).fetchall()
    settled_legs = 0
    touched_coupons: set[int] = set()
    for r in rows:
        if r["status"] == "CANC":
            outcome, score = "void", "İptal"
        else:
            if r["home_goals"] is None or r["away_goals"] is None:
                continue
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
        outs = [r[0] for r in conn.execute("SELECT outcome FROM coupon_legs WHERE coupon_id = ?", (cid,))]
        if not outs:
            continue
        if any(o == "lost" for o in outs):
            new_status = "lost"
        elif all(o == "void" for o in outs):
            new_status = "void"
        elif all(o in ("won", "void") for o in outs):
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


def open_matches(conn):
    """Maç başına henüz sonuçlanmamış ve açık kuponların sayısı."""
    return dict(
        conn.execute(
            "SELECT l.match_id,count(DISTINCT l.coupon_id) FROM coupon_legs l"
            " JOIN coupons c ON c.id=l.coupon_id WHERE c.status='pending'"
            " AND l.outcome='pending' AND l.match_id IS NOT NULL GROUP BY l.match_id"
        )
    )


def _fold_sql(field):
    # SQLite lower() yalnızca ASCII harfleri dönüştürür.
    for letter, replacement in zip("İıŞşĞğÇçÖöÜü", "iissggccoouu", strict=True):
        field = f"replace({field},'{letter}','{replacement}')"
    return f"lower({field})"


def list_coupons(
    conn: sqlite3.Connection,
    status: str | None = None,
    limit: int = 50,
    *,
    query: str = "",
    source: str | None = None,
) -> list[dict]:
    """Kayitli kuponlari ayaklariyla birlikte en yeniden eskiye dondurur."""
    sql = "SELECT * FROM coupons c WHERE 1"
    args: list = []
    if status and status != "all":
        sql += " AND c.status = ?"
        args.append(status)
    if source and source != "all":
        sql += " AND c.source = ?"
        args.append(source)
    query = query.strip()
    if query.startswith("#") and query[1:].isdecimal():
        sql += " AND c.id=?"
        args.append(query[1:])
    elif query:
        fields = "l.home_name || ' ' || l.away_name || ' ' || coalesce(l.league,'') || ' ' || l.pick"
        sql += (
            " AND (instr(" + _fold_sql("coalesce(c.name,'')") + ", " + _fold_sql("?") + ")>0"
            " OR EXISTS (SELECT 1 FROM coupon_legs l WHERE l.coupon_id=c.id AND instr("
            + _fold_sql(fields)
            + ", "
            + _fold_sql("?")
            + ")>0))"
        )
        args.extend([query, query])
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    coupons = [dict(r) for r in conn.execute(sql, args).fetchall()]
    if not coupons:
        return []
    cids = [c["id"] for c in coupons]
    ph = ",".join("?" * len(cids))
    legs_by: dict[int, list[dict]] = {cid: [] for cid in cids}
    for lr in conn.execute(
        "SELECT l.*,m.status AS fixture_status FROM coupon_legs l LEFT JOIN matches m ON l.match_id=m.id "
        f"WHERE l.coupon_id IN ({ph}) ORDER BY l.kickoff_utc,l.id",
        cids,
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
        st = bucket.setdefault(key, {"n": 0.0, "hits": 0.0, "pred_sum": 0.0, "count": 0, "squared": 0.0})
        st["n"] += weight
        st["count"] += 1
        st["squared"] += weight * (float(pred_p) - int(hit)) ** 2
        st["hits"] += weight if hit else 0.0
        st["pred_sum"] += weight * float(pred_p)

    # 1) Sonuclanan kupon ayaklari (dogrudan kullanici kupon deneyimi: 2x agirlik)
    leg_rows = conn.execute(
        "SELECT l.match_id,l.pick,l.prob,l.data_tier,l.outcome FROM coupon_legs l"
        " JOIN coupons c ON c.id=l.coupon_id JOIN matches m ON m.id=l.match_id"
        " WHERE l.outcome IN ('won','lost') AND m.status='FT' AND c.created_at_utc<m.kickoff_utc"
        " AND m.home_team_id<>m.away_team_id ORDER BY l.id DESC"
    ).fetchall()
    seen_legs = set()
    seen_tiers = set()
    for r in leg_rows:
        key = (r["match_id"], market_group(r["pick"]))
        if key in seen_legs:
            continue
        seen_legs.add(key)
        hit = r["outcome"] == "won"
        _acc(by_market, market_group(r["pick"]), float(r["prob"]), hit, weight=2.0)
        if r["data_tier"] and r["match_id"] not in seen_tiers:
            seen_tiers.add(r["match_id"])
            _acc(by_tier, str(r["data_tier"]), float(r["prob"]), hit, weight=2.0)

    # 2) Bitmis maclarin kilitli/kayitli tahminleri (1x agirlik — genis istatistiksel taban)
    pred_rows = conn.execute(
        "SELECT p.match_id, p.p_home, p.p_draw, p.p_away, p.p_over25, p.p_btts, p.data_tier,"
        " m.home_goals, m.away_goals, m.competition"
        " FROM predictions p JOIN matches m ON m.id = p.match_id"
        " WHERE m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL AND m.status='FT'"
        " AND p.locked=1 AND p.created_at_utc<m.kickoff_utc AND m.home_team_id<>m.away_team_id"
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
        if (mid, "Maç sonucu") not in seen_legs:
            _acc(by_market, "Maç sonucu", top_p, top_hit, weight=1.0)
        if r["data_tier"] and mid not in seen_tiers:
            _acc(by_tier, str(r["data_tier"]), top_p, top_hit, weight=1.0)

        # Cifte sans (en olasi)
        dcs = [
            ("1X", p1 + px, actual in ("1", "X")),
            ("X2", px + p2, actual in ("X", "2")),
            ("12", p1 + p2, actual in ("1", "2")),
        ]
        _, dc_p, dc_hit = max(dcs, key=lambda t: t[1])
        if (mid, "Çifte şans") not in seen_legs:
            _acc(by_market, "Çifte şans", dc_p, dc_hit, weight=1.0)

        # 2.5 Alt/Ust
        if r["p_over25"] is not None and (mid, "Alt / Üst") not in seen_legs:
            po = float(r["p_over25"])
            if po >= 0.5:
                _acc(by_market, "Alt / Üst", po, (hg + ag) >= 3, weight=1.0)
            else:
                _acc(by_market, "Alt / Üst", 1.0 - po, (hg + ag) <= 2, weight=1.0)

        # KG Var/Yok
        if r["p_btts"] is not None and (mid, "Karşılıklı gol") not in seen_legs:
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

    # 3) Gecmis walk-forward pazar tabani (dusuk agirlikli, tavanli istatistiksel taban)
    wf_prior = load_walkforward_prior()
    if wf_prior:
        for bucket, src_key in ((by_market, "markets"), (by_tier, "tiers")):
            for k, info in (wf_prior.get(src_key) or {}).items():
                cnt = int(info.get("n") or 0)
                if cnt <= 0:
                    continue
                eff_w = min(WF_PRIOR_CAP, cnt * WF_PRIOR_WEIGHT)
                scale = eff_w / cnt
                st = bucket.setdefault(
                    k, {"n": 0.0, "hits": 0.0, "pred_sum": 0.0, "count": 0, "squared": 0.0}
                )
                st["n"] += eff_w
                st["count"] += cnt
                st["hits"] += float(info.get("hits", info["hit_rate"] * cnt)) * scale
                st["pred_sum"] += float(info.get("pred_sum", info["avg_pred"] * cnt)) * scale
                st["squared"] += float(info.get("squared", info["brier"] * cnt)) * scale

    def _finalize(bucket: dict[str, dict[str, float]]) -> dict[str, dict]:
        out = {}
        for k, st in bucket.items():
            n = st["n"]
            if n <= 0:
                continue
            hit_rate = st["hits"] / n
            avg_pred = st["pred_sum"] / n
            gap = hit_rate - avg_pred  # pozitif = modelden iyi tutuyor, negatif = asiri iyimser
            # Daraltilmis (shrinkage) oz-ogrenme agirligi: 25 gözlemde tam etki
            conf = min(1.0, st["count"] / 25.0)
            mult = float(np.clip(1.0 + conf * gap * 0.85, 0.72, 1.12))
            out[k] = {
                "n": int(st["count"]),
                "brier": round(st["squared"] / n, 5),
                "hit_rate": round(hit_rate, 4),
                "avg_pred": round(avg_pred, 4),
                "gap": round(gap, 4),
                "weight": round(mult, 4),
            }
        return out

    # Kupon ozet sayilari
    c_stats = {"total": 0, "won": 0, "lost": 0, "pending": 0, "void": 0}
    for st_name, cnt in conn.execute("SELECT status, count(*) FROM coupons GROUP BY status"):
        c_stats["total"] += int(cnt)
        if st_name in c_stats:
            c_stats[st_name] = int(cnt)

    return {
        "markets": _finalize(by_market),
        "tiers": _finalize(by_tier),
        "coupons": c_stats,
        "settled_legs": len(seen_legs),
        "finished_predictions": len(seen_m),
        "wf_prior": {
            "active": bool(wf_prior),
            "n_matches": int(wf_prior.get("n_matches", 0)) if wf_prior else 0,
            "date_utc": wf_prior.get("date_utc") if wf_prior else None,
            "date_range": wf_prior.get("date_range") if wf_prior else [],
        },
        "league_acc": (league_hit / league_n) if league_n else None,
        "cup_acc": (cup_hit / cup_n) if cup_n else None,
    }


def select_picks(candidates, picks, seed, max_same_market, max_same_league):
    """Lig sırasıyla ilerle. Her pazar sayımı için en iyi kısmi kuponu sakla."""
    from collections import Counter
    from itertools import groupby

    limit = max_same_market or picks
    per_league = max_same_league or picks
    rng = np.random.default_rng(seed) if seed is not None else None
    matches = {}
    for c in candidates:
        if c["options"]:
            matches.setdefault(c["match_id"], c)

    def league(c):
        return str(c.get("competition") or c.get("league") or "")

    groups = sorted({market_group(o[0]) for c in matches.values() for o in c["options"]})
    states = {((0,) * len(groups), 0): (0.0, [])}
    ranked = sorted(matches.values(), key=lambda c: (league(c), -max(o[1] for o in c["options"])))
    for _, batch in groupby(ranked, key=league):
        compressed = {}
        for (counts, _used), entry in states.items():
            key = (counts, 0)
            if key not in compressed or compressed[key][0] < entry[0]:
                compressed[key] = entry
        states = compressed
        for match in batch:
            best = {}
            for opt in match["options"]:
                idx = groups.index(market_group(opt[0]))
                weight = float(opt[2] if len(opt) > 2 else opt[1])
                score = float(np.log(max(weight, 1e-10)))
                if rng is not None:
                    score += float(rng.gumbel())
                if idx not in best or best[idx][0] < score:
                    best[idx] = (score, opt)
            for (counts, used), (total, chosen) in list(states.items()):
                if used >= per_league or len(chosen) >= picks:
                    continue
                for idx, (score, opt) in best.items():
                    if counts[idx] >= limit:
                        continue
                    key = (counts[:idx] + (counts[idx] + 1,) + counts[idx + 1 :], used + 1)
                    if key in states and states[key][0] >= total + score:
                        continue
                    pick = {k: v for k, v in match.items() if k != "options"}
                    pick.update(pick=opt[0], p=round(float(opt[1]), 6))
                    states[key] = (total + score, chosen + [pick])
    _, chosen = max(states.values(), key=lambda item: (len(item[1]), item[0]))
    return {
        "picks": sorted(chosen, key=lambda c: c["kickoff_utc"]),
        "p": float(np.prod([c["p"] for c in chosen])) if chosen else 0.0,
        "candidates": len(matches),
        "market_counts": dict(Counter(c["pick"] for c in chosen)),
    }


def hit_distribution(legs):
    """Farklı ve bağımsız maçlarda tam k seçimin tutma olasılığı."""
    dist = np.array([1.0])
    seen = set()
    for leg in legs:
        mid = leg["match_id"]
        p = float(leg["p"])
        if mid is None or mid in seen or not 0 <= p <= 1:
            raise ValueError("Tekil maçlar ve geçerli olasılıklar gerekli.")
        seen.add(mid)
        dist = np.convolve(dist, [1 - p, p])
    return dist.tolist()


def generate_batch(
    candidates: list[dict],
    count: int,
    picks: int = 3,
    *,
    mode: str = "En güvenilir",
    seed_start: int = 1,
    max_same_market: int = 1,
    max_same_league: int | None = None,
    disjoint: bool = False,
) -> list[dict]:
    """Ayni ayarlarla benzersiz toplu kupon listesi uretir (istege bagli ayrik maclarla)."""
    target = max(1, min(int(count), 50))
    if not candidates:
        return []
    tickets: list[dict] = []
    seen_sigs: set[tuple[tuple[int, str], ...]] = set()
    used_match_ids: set[int] = set()
    seed = int(seed_start)
    max_attempts = target * 8

    for attempt in range(max_attempts):
        if len(tickets) >= target:
            break
        pool = [c for c in candidates if c["match_id"] not in used_match_ids] if disjoint else candidates
        if not pool:
            break
        use_seed = None if (mode != "Rastgele" and attempt == 0) else seed
        if use_seed is not None:
            seed += 1
        t = select_picks(pool, picks, use_seed, max_same_market, max_same_league)
        legs = t.get("picks") or []
        if not legs:
            break
        if disjoint and len(legs) < picks and tickets:
            break
        sig = tuple(sorted((int(leg["match_id"]), str(leg["pick"])) for leg in legs))
        if sig in seen_sigs:
            if disjoint:
                break
            continue
        seen_sigs.add(sig)
        tickets.append(t)
        if disjoint:
            used_match_ids.update(int(leg["match_id"]) for leg in legs)
    return tickets


def save_coupons_batch(
    conn: sqlite3.Connection,
    tickets: list[dict],
    *,
    base_name: str | None = None,
    risk_level: str | None = None,
    source: str = "auto",
) -> dict:
    """Toplu kupon listesini tek seferde dogrulayip kaydeder."""
    saved_ids: list[int] = []
    saved_by_index: dict[int, int] = {}
    skipped: list[str] = []
    prefix = (base_name or "").strip()
    for i, t in enumerate(tickets):
        legs = t.get("picks") or []
        if not legs:
            skipped.append(f"#{i + 1}: Boş kupon.")
            continue
        issue = tracking_issue(conn, legs)
        if issue:
            skipped.append(f"#{i + 1}: {issue}")
            continue
        name = f"{prefix} #{i + 1}" if prefix else None
        cid = save_coupon(conn, legs, name=name, risk_level=risk_level, source=source)
        saved_ids.append(cid)
        saved_by_index[i] = cid
    return {"saved_ids": saved_ids, "saved_by_index": saved_by_index, "skipped": skipped}
