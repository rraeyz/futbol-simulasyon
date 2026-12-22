"""Kilitli tahminlerde pazar ağırlığının zamana göre sıralama deneyi."""

from collections import defaultdict
from datetime import datetime, timedelta
from heapq import heappop, heappush

import numpy as np


def evaluate(conn, minimum=50):
    rows = conn.execute("""SELECT p.p_home,p.p_draw,p.p_away,p.p_over25,p.p_btts,p.created_at_utc,
        m.home_goals,m.away_goals,m.kickoff_utc FROM predictions p JOIN matches m ON m.id=p.match_id
        WHERE p.locked=1 AND m.status='FT' AND m.home_team_id<>m.away_team_id
        AND p.created_at_utc<m.kickoff_utc AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
        AND p.p_over25 IS NOT NULL AND p.p_btts IS NOT NULL ORDER BY p.created_at_utc,p.id""")
    pending = []
    totals = defaultdict(float)
    n = 0
    compared = []
    for h, x, a, over, btts, created, hg, ag, kick in rows:
        cutoff = datetime.fromisoformat(created) - timedelta(days=1)
        while pending and pending[0][0] < cutoff:
            _, history = heappop(pending)
            for k, (p, hit) in enumerate(history):
                totals[k] += int(hit) - p
            n += 1
        ms = (h, x, a)
        idx = int(np.argmax(ms))
        opts = [
            (ms[idx], idx == (0 if hg > ag else 1 if hg == ag else 2)),
            (max(over, 1 - over), (over >= 0.5) == (hg + ag > 2)),
            (max(btts, 1 - btts), (btts >= 0.5) == (hg > 0 and ag > 0)),
        ]
        if n >= minimum:
            raw = max(range(3), key=lambda j: opts[j][0])
            weighted = max(range(3), key=lambda j: opts[j][0] * np.clip(1 + 0.85 * totals[j] / n, 0.72, 1.12))
            compared.append((opts[raw], opts[weighted], raw != weighted))
        heappush(pending, (datetime.fromisoformat(kick), opts))
    if not compared:
        return None

    def summary(idx):
        values = [row[idx] for row in compared]
        return {
            "İsabet": float(np.mean([hit for _, hit in values])),
            "Brier": float(np.mean([(prob - hit) ** 2 for prob, hit in values])),
        }

    return {
        "n": len(compared),
        "changed": sum(row[2] for row in compared),
        "raw": summary(0),
        "weighted": summary(1),
    }


def replay(conn, band, size, market_cap=2, league_cap=2):
    """Her UTC gününde ilk maçtan önce var olan tahminlerle tek kupon kur."""
    from itertools import groupby

    from matchsim import coupons

    rows = conn.execute("""WITH prior AS (
       SELECT p.*,m.competition,m.kickoff_utc,m.home_goals hg,m.away_goals ag,l.name league,
        row_number() OVER (PARTITION BY p.match_id ORDER BY p.created_at_utc DESC,p.id DESC) seq
       FROM predictions p JOIN matches m ON m.id=p.match_id LEFT JOIN leagues l ON l.id=m.competition
       WHERE p.locked=1 AND p.created_at_utc<m.kickoff_utc AND m.status='FT'
       AND m.home_team_id<>m.away_team_id AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
       AND p.p_over25 IS NOT NULL AND p.p_btts IS NOT NULL)
       SELECT * FROM prior WHERE seq=1 ORDER BY kickoff_utc,match_id""")
    history = defaultdict(lambda: [0, 0.0])
    pending = []
    results = []
    details = []
    skipped = 0
    for day, group in groupby(rows, lambda r: r["kickoff_utc"][:10]):
        matches = list(group)
        first = datetime.fromisoformat(matches[0]["kickoff_utc"])
        while pending and pending[0][0] < first - timedelta(days=1):
            _, key, error = heappop(pending)
            history[key][0] += 1
            history[key][1] += error
        pool = []
        scores = {}
        for r in matches:
            mid = r["match_id"]
            scores[mid] = (r["hg"], r["ag"])
            opts = []
            for pick, p in (
                ("MS 1", r["p_home"]),
                ("MS X", r["p_draw"]),
                ("MS 2", r["p_away"]),
                ("2.5 Üst", r["p_over25"]),
                ("2.5 Alt", 1 - r["p_over25"]),
                ("KG Var", r["p_btts"]),
                ("KG Yok", 1 - r["p_btts"]),
            ):
                if p is None or not band[0] <= p <= band[1]:
                    continue
                key = (str(r["competition"]), pick)
                hit = coupons.evaluate_pick(pick, *scores[mid])
                heappush(pending, (datetime.fromisoformat(r["kickoff_utc"]), key, int(hit) - p))
                n, err = history[key]
                opts.append((pick, p, max(0.001, min(0.999, p + err / (n + 60)))))
            if datetime.fromisoformat(r["created_at_utc"]) < first:
                pool.append(
                    dict(
                        match_id=mid,
                        competition=r["competition"],
                        league=r["league"],
                        kickoff_utc=r["kickoff_utc"],
                        options=opts,
                    )
                )
        for weighted in [False, True]:
            candidates = pool if weighted else [m | {"options": [x[:2] for x in m["options"]]} for m in pool]
            ticket = coupons.select_picks(candidates, size, None, market_cap, league_cap)
            legs = ticket["picks"]
            if len(legs) != size:
                skipped += int(not weighted)
                break
            method = "Lig düzeltmeli" if weighted else "Ham"
            hits = 0
            for leg in legs:
                hit = int(coupons.evaluate_pick(leg["pick"], *scores[leg["match_id"]]))
                hits += hit
                details.append(
                    dict(
                        Gün=day,
                        Yöntem=method,
                        Lig=leg["league"] or str(leg["competition"]),
                        Seçim=leg["pick"],
                        Maç=leg["match_id"],
                        Beklenen=leg["p"],
                        İsabet=hit,
                        Brier=(leg["p"] - hit) ** 2,
                    )
                )
            results.append(
                dict(
                    Gün=day,
                    Yöntem=method,
                    Doğru=hits,
                    Beklenen=ticket["p"],
                    Tuttu=int(hits == size),
                    Brier=(ticket["p"] - int(hits == size)) ** 2,
                )
            )
    return results, details, skipped


def failures(conn):
    return [
        dict(row)
        for row in conn.execute("""
        SELECT coalesce(l.league,'—') Lig,l.market_group Pazar,
        count(*) Seçim, sum(l.outcome='lost') Kayıp,
        sum(l.outcome='lost' AND losses=1) AS 'Tek hatalı kupon',
        round(avg(l.prob),3) Beklenen,round(avg(l.outcome='won'),3) İsabet,
        round(avg((l.prob-(l.outcome='won'))*(l.prob-(l.outcome='won'))),4) Brier
        FROM coupon_legs l JOIN (
        SELECT coupon_id,sum(outcome='lost') losses FROM coupon_legs GROUP BY coupon_id
        HAVING sum(outcome='pending')=0) t ON l.coupon_id=t.coupon_id
        WHERE l.outcome IN ('won','lost')
        GROUP BY l.league,l.market_group ORDER BY Kayıp DESC,Seçim DESC""")
    ]
