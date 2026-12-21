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
