"""Mac basina lambda: ayni lig -> Dixon-Coles; farkli lig / veri yok -> Elo koprusu (Bolum 5).

Yalnizca baslama saatinden onceki veri kullanilir. Eksik veri sessizce yutulmaz: 'notes' listesi
neyin eksik oldugunu ve nedenini kullaniciya soyler.
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from matchsim.features.data_tier import team_tier
from matchsim.model import dixon_coles, elo

MODEL_VERSION = "0.1.0"
SEASONS_BACK = 3
MIN_TEAM_MATCHES = 10
STALE_DAYS = 120
LAMBDA_MIN = 0.15


@dataclass
class Prediction:
    lambda_home: float
    lambda_away: float
    rho: float
    method: str
    tiers: dict
    notes: list[str] = field(default_factory=list)
    contributions: dict = field(default_factory=dict)
    model_version: str = MODEL_VERSION


def _rows(conn, sql, args):
    return conn.execute(sql, args).fetchall()


def team_name(conn, team_id: int) -> str:
    return conn.execute("SELECT name FROM teams WHERE id = ?", (team_id,)).fetchone()[0]


def domestic_league(conn, team_id: int, before: str) -> int | None:
    """Takimin mac oncesindeki son yerel ligi (UEFA turnuvalari 'World' ulkesiyle gelir)."""
    row = conn.execute(
        "SELECT m.competition FROM matches m JOIN leagues l ON l.id = m.competition"
        " WHERE ? IN (m.home_team_id, m.away_team_id) AND m.kickoff_utc < ?"
        " AND coalesce(l.country, 'World') != 'World' ORDER BY m.kickoff_utc DESC LIMIT 1",
        (team_id, before),
    ).fetchone()
    return row[0] if row else None


def _finished(conn, before: str, where: str = "1", args: tuple = ()):
    return _rows(
        conn,
        "SELECT home_team_id, away_team_id, home_goals, away_goals, neutral, kickoff_utc, competition"
        f" FROM matches WHERE home_goals IS NOT NULL AND kickoff_utc < ? AND {where} ORDER BY kickoff_utc",
        (before, *args),
    )


_CACHE: dict[tuple, object] = {}


def _cached(conn, name: str, *args):
    """Veritabani degisince (yeni sonuc) gecersiz olan model onbellegi."""
    n = conn.execute("SELECT count(*), max(kickoff_utc) FROM matches WHERE home_goals IS NOT NULL").fetchone()
    key = (name, n[0], n[1], *args)
    if key not in _CACHE:
        if len(_CACHE) > 256:
            _CACHE.clear()
        _CACHE[key] = {"league": _league_model, "elo": _elo_state}[name](conn, *args)
    return _CACHE[key]


def _league_model(conn, league: int, day: str):
    t0 = datetime.fromisoformat(f"{day}T00:00:00+00:00")
    since = (t0 - timedelta(days=365 * SEASONS_BACK)).isoformat()
    rows = _finished(conn, day, "competition = ? AND kickoff_utc >= ?", (league, since))
    if len(rows) < 50:
        return None
    days = [(t0 - datetime.fromisoformat(r[5])).days for r in rows]
    cols = list(zip(*rows, strict=True))
    return dixon_coles.fit(cols[0], cols[1], cols[2], cols[3], days, cols[4])


def _elo_state(conn, day: str):
    rows = _finished(conn, day)
    ratings, diffs = elo.run([(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows])
    per_100 = elo.fit_per_100(diffs, [r[2] - r[3] for r in rows]) or 0.25
    counts: dict[int, int] = {}
    for r in rows:
        counts[r[0]] = counts.get(r[0], 0) + 1
        counts[r[1]] = counts.get(r[1], 0) + 1
    euro = [r for r in rows if r[6] in (2, 3)]
    goals_eu = (
        np.mean([r[2] + r[3] for r in euro]) if len(euro) > 30 else np.mean([r[2] + r[3] for r in rows])
    )
    return ratings, per_100, counts, float(goals_eu)


def clubelo_rating(conn, team_id: int, before: str) -> float | None:
    row = conn.execute(
        "SELECT elo FROM elo WHERE team_id = ? AND source = 'clubelo' AND date < ?"
        " ORDER BY date DESC LIMIT 1",
        (team_id, before[:10]),
    ).fetchone()
    return row[0] if row else None


def predict(
    conn: sqlite3.Connection, home_id: int, away_id: int, kickoff_utc: str, neutral: bool = False
) -> Prediction:
    day = kickoff_utc[:10]
    names = {home_id: team_name(conn, home_id), away_id: team_name(conn, away_id)}
    tiers = {side: team_tier(conn, tid, kickoff_utc) for side, tid in (("home", home_id), ("away", away_id))}
    notes = []
    leagues = {t: domestic_league(conn, t, kickoff_utc) for t in (home_id, away_id)}

    for t in (home_id, away_id):
        last = conn.execute(
            "SELECT max(kickoff_utc) FROM matches WHERE ? IN (home_team_id, away_team_id)"
            " AND home_goals IS NOT NULL AND kickoff_utc < ?",
            (t, kickoff_utc),
        ).fetchone()[0]
        if last is None:
            notes.append(f"{names[t]}: hiç maç sonucu yok; ortalama takım kabul edildi (Kademe M).")
        elif (datetime.fromisoformat(kickoff_utc) - datetime.fromisoformat(last)).days > STALE_DAYS:
            notes.append(
                f"{names[t]}: son maç sonucu {last[:10]} tarihli; güncel sezon verisi eksik "
                "(ücretsiz plan bu sezonu toplu vermiyor, toplayıcı/tarama tamamlanınca güncellenir)."
            )

    model = None
    if leagues[home_id] is not None and leagues[home_id] == leagues[away_id]:
        model = _cached(conn, "league", leagues[home_id], day)
    ratings, per_100, counts, goals_eu = _cached(conn, "elo", day)
    ce = (clubelo_rating(conn, home_id, kickoff_utc), clubelo_rating(conn, away_id, kickoff_utc))
    hfa = 0 if neutral else elo.HOME_ADV
    if None not in ce:
        diff, src = ce[0] - ce[1] + hfa, "ClubElo"
    else:
        diff = ratings.get(home_id, elo.START) - ratings.get(away_id, elo.START) + hfa
        src = "kendi Elo hesabımız"
        notes.append(
            "ClubElo puanı yok (bu bilgisayardan erişilemedi veya takım listede değil); "
            f"Elo farkı kendi hesabımızdan ({counts.get(home_id, 0)} / {counts.get(away_id, 0)} maç)."
        )
    sup = elo.to_goal_supremacy(diff, per_100)

    if model and all(model.n_matches.get(t, 0) >= MIN_TEAM_MATCHES for t in (home_id, away_id)):
        h, a = model.index(home_id), model.index(away_id)
        g = 0.0 if neutral else model.home
        base = float(np.exp(model.mu))
        dh, da = model.lambdas(home_id, away_id, neutral)
        lh, la = dixon_coles.blend_with_elo(dh, da, sup)
        contrib = {
            "home": [
                ("Lig gol ortalaması", base),
                ("Ev avantajı", base * (np.exp(g) - 1)),
                ("Hücum gücü", base * np.exp(g) * (np.exp(model.att[h]) - 1)),
                ("Rakip savunması", dh - base * np.exp(g + model.att[h])),
                (f"Güç farkı düzeltmesi ({src})", lh - dh),
            ],
            "away": [
                ("Lig gol ortalaması", base),
                ("Hücum gücü", base * (np.exp(model.att[a]) - 1)),
                ("Rakip savunması", da - base * np.exp(model.att[a])),
                (f"Güç farkı düzeltmesi ({src})", la - da),
            ],
        }
        return Prediction(
            lh,
            la,
            model.rho,
            "Dixon-Coles + Elo (lig içi)",
            tiers,
            notes,
            {k: [(n, float(v)) for n, v in c] for k, c in contrib.items()},
        )

    # Elo koprusu: gol farki Elo'dan, toplam gol lig parametrelerinden
    rel = {}
    for t in (home_id, away_id):
        lm = _cached(conn, "league", leagues[t], day) if leagues[t] is not None else None
        i = lm.index(t) if lm else None
        rel[t] = (float(np.exp(lm.att[i])), float(np.exp(lm.defence[i]))) if i is not None else (1.0, 1.0)
        if i is None:
            notes.append(
                f"{names[t]}: kendi liginin sonuç verisi yok; hücum/savunma lig ortalaması kabul edildi."
            )
    total = goals_eu / 2 * (rel[home_id][0] / rel[away_id][1] + rel[away_id][0] / rel[home_id][1])
    lh, la = max((total + sup) / 2, LAMBDA_MIN), max((total - sup) / 2, LAMBDA_MIN)
    contrib = {
        "home": [("Toplam gol seviyesi / 2", total / 2), (f"Elo farkı ({src})", lh - total / 2)],
        "away": [("Toplam gol seviyesi / 2", total / 2), (f"Elo farkı ({src})", la - total / 2)],
    }
    return Prediction(lh, la, -0.05, f"Elo köprüsü ({src})", tiers, notes, contrib)
