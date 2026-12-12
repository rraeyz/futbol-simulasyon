"""Gecmis sezon tablo testleri (Bolum 7): sezon ortasindan baslayan simulasyon sezon sonuyla kiyaslanir.

Sizinti yok: as_of anindan sonraki sonuclar bilinmiyormus gibi davranilir, takim gucu de o ana kadarki
veriyle hesaplanir. Kiyas cubugu: "simdiki puan ortalamasiyla devam" (naif tahmin).
"""

import sqlite3

import numpy as np

from matchsim import service


def _final_table(rows) -> dict[int, tuple[int, int, int]]:
    t: dict[int, list[int]] = {}
    for h, a, hg, ag, *_ in rows:
        for x, gf, ga in ((h, hg, ag), (a, ag, hg)):
            v = t.setdefault(x, [0, 0, 0])
            v[0] += 3 * (gf > ga) + (gf == ga)
            v[1] += gf - ga
            v[2] += gf
    return {k: tuple(v) for k, v in t.items()}


def _spearman(x, y) -> float:
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    return float(np.corrcoef(rx, ry)[0, 1])


def season(
    conn: sqlite3.Connection, competition: int, year: int, fractions=(0.25, 0.5, 0.75), n: int = 4000
) -> list[dict]:
    rows = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals, kickoff_utc FROM matches"
        " WHERE competition = ? AND season = ? AND home_goals IS NOT NULL ORDER BY kickoff_utc",
        (competition, year),
    ).fetchall()
    final = _final_table(rows)
    rank = sorted(final, key=lambda t: final[t], reverse=True)
    champion, T = rank[0], len(rank)
    games = 2 * (T - 1)
    out = []
    for f in fractions:
        as_of = rows[int(f * len(rows))][4]
        r = service.season_outlook(conn, competition, n, season=year, as_of=as_of)
        ids = {name: t for t, name in r["teams"].items()}
        so_far = _final_table([x for x in rows if x[4] < as_of])
        model, naive, actual, p_pos = [], [], [], []
        for i, row in enumerate(r["table"]):
            t = ids[row["team"]]
            pts, played = so_far.get(t, (0, 0, 0))[0], sum(t in x[:2] for x in rows if x[4] < as_of)
            model.append(row["xpts"])
            naive.append(pts + (pts / played if played else 1.35) * (games - played))
            actual.append(final[t][0])
            p_pos.append(r["positions"][i][rank.index(t)])
        model, naive, actual = np.array(model), np.array(naive), np.array(actual)
        champ = {ids[row["team"]]: row["champion"] for row in r["table"]}
        out.append(
            {
                "sezon": year,
                "oynanan_oran": f,
                "as_of": as_of[:10],
                "puan_hatasi_model": float(np.abs(model - actual).mean()),
                "puan_hatasi_naif": float(np.abs(naive - actual).mean()),
                "sira_korelasyonu": _spearman(model, actual),
                "sampiyona_verilen": champ[champion],
                "brier_sampiyon": float(sum((p - (t == champion)) ** 2 for t, p in champ.items())),
                "gercek_sira_log": float(np.mean(np.log(np.maximum(p_pos, 1e-4)))),
            }
        )
    return out


def tournament(conn: sqlite3.Connection, competition: int, year: int, n: int = 4000) -> list[dict]:
    """UEFA lig asamasi: her hafta basindan simulasyon, gercek ilk 8 / ilk 24 ile kiyas (Brier)."""
    rows = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals, kickoff_utc FROM matches"
        " WHERE competition = ? AND season = ? AND round LIKE 'League Stage%' ORDER BY kickoff_utc",
        (competition, year),
    ).fetchall()
    per_round = len(rows) // 8
    end = rows[-1][4][:10] + "T23:59:59+00:00"
    truth = service.tournament_outlook(conn, competition, end, 200, season=year)
    real = {r["team"]: (r["top8"], r["top24"]) for r in truth["table"]}  # kalan mac yok: 0/1
    last = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals FROM matches WHERE competition = ?"
        " AND season = ? AND home_goals IS NOT NULL ORDER BY kickoff_utc DESC LIMIT 1",
        (competition, year),
    ).fetchone()
    winner = None
    if last and last[2] != last[3]:
        winner = service.team_info(conn, last[0] if last[2] > last[3] else last[1])["name"]
    out = []
    for k in range(8):
        as_of = rows[k * per_round][4]
        r = service.tournament_outlook(conn, competition, as_of, n, season=year)
        b8 = np.mean([(x["top8"] - real[x["team"]][0]) ** 2 for x in r["table"]])
        b24 = np.mean([(x["top24"] - real[x["team"]][1]) ** 2 for x in r["table"]])
        top8 = sorted(r["table"], key=lambda x: -x["top8"])[:8]
        out.append(
            {
                "sezon": year,
                "hafta": k + 1,
                "as_of": as_of[:10],
                "brier_ilk8": float(b8),
                "brier_ilk24": float(b24),
                "ilk8_isabet": sum(real[x["team"]][0] for x in top8),
                "kupa_sahibine_verilen": next((x["winner"] for x in r["table"] if x["team"] == winner), None),
                "kupa_sahibi": winner,
            }
        )
    return out
