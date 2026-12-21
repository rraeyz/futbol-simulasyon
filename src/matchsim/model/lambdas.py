"""Mac basina lambda: ayni lig -> Dixon-Coles; farkli lig / veri yok -> Elo koprusu (Bolum 5).

Yalnizca baslama saatinden onceki veri kullanilir. Eksik veri sessizce yutulmaz: 'notes' listesi
neyin eksik oldugunu ve nedenini kullaniciya soyler.
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import yaml

from matchsim import config
from matchsim.features.data_tier import team_tier
from matchsim.model import dixon_coles, elo, league_params

MODEL_VERSION = "0.21.0"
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


DOMESTIC_CUP_IDS = frozenset({45, 48, 66, 81, 90, 96, 137, 143, 147, 181, 206, 551})


def domestic_league(conn, team_id: int, before: str) -> int | None:
    """Takimin mac oncesindeki son yerel ligi (UEFA turnuvalari ve ulusal kupalar haric)."""
    cup_sql = ",".join(str(c) for c in sorted(DOMESTIC_CUP_IDS))
    row = conn.execute(
        "SELECT m.competition FROM matches m JOIN leagues l ON l.id = m.competition"
        " WHERE ? IN (m.home_team_id, m.away_team_id) AND m.kickoff_utc < ?"
        f" AND coalesce(l.country, 'World') != 'World' AND m.competition NOT IN ({cup_sql})"
        " ORDER BY m.kickoff_utc DESC LIMIT 1",
        (team_id, before),
    ).fetchone()
    return row[0] if row else None


def _finished(conn, before: str, where: str = "1", args: tuple = ()):
    return _rows(
        conn,
        "SELECT home_team_id, away_team_id, home_goals, away_goals, neutral, kickoff_utc, competition,"
        " home_xg, away_xg, home_sot, away_sot, xg_source"
        " FROM matches WHERE home_goals IS NOT NULL AND home_team_id<>away_team_id"
        f" AND kickoff_utc < ? AND {where} ORDER BY kickoff_utc",
        (before, *args),
    )


_CACHE: dict[tuple, object] = {}


_STAMP: dict[int, tuple] = {}


def _results_stamp(conn) -> tuple:
    """Maç kaydı veya düzeltmesi olduğunda tetikleyicinin artırdığı sürüm."""
    version = conn.execute("SELECT rev FROM model_revision WHERE id=1").fetchone()[0]
    hit = _STAMP.get(id(conn))
    if hit and hit[0] is conn and hit[1] == version:  # baglanti nesnesi de tutulur: id yeniden kullanilabilir
        return hit[2]
    n = tuple(
        conn.execute("SELECT count(*), max(kickoff_utc) FROM matches WHERE home_goals IS NOT NULL").fetchone()
    )
    if len(_STAMP) > 32:
        _STAMP.clear()
    _STAMP[id(conn)] = (conn, version, n)
    return n


def _cached(conn, name: str, *args):
    """Veritabani degisince (yeni sonuc) gecersiz olan model onbellegi."""
    n = conn.execute("SELECT rev FROM model_revision WHERE id=1").fetchone()[0]
    learned = config.DATA_DIR / "ogrenilen_parametreler.yaml"
    try:
        version = learned.stat().st_mtime_ns
    except FileNotFoundError:
        version = None
    extra = (league_params.signature(), str(learned), version) if name == "league" else ()
    key = (name, conn, n, *extra, *args)
    if key not in _CACHE:
        if len(_CACHE) > 256:
            _CACHE.clear()
        result = {
            "league": _league_model,
            "league_elo": _league_elo_state,
            "elo": _elo_state,
        }[name](conn, *args)
        _CACHE[key] = result
        return result
    return _CACHE[key]


def _league_model(conn, league: int, day: str):
    t0 = datetime.fromisoformat(f"{day}T00:00:00+00:00")
    since = (t0 - timedelta(days=365 * SEASONS_BACK)).isoformat()
    rows = _finished(conn, day, "competition = ? AND kickoff_utc >= ?", (league, since))
    if len(rows) < 50:
        return None
    days = [(t0 - datetime.fromisoformat(r[5])).days for r in rows]
    cols = list(zip(*rows, strict=True))
    xi = league_params.get(league, "xi", dixon_coles.XI)
    fast_w = league_params.get(league, "fast_w", dixon_coles.FAST_W)
    hg, ag = dixon_coles.targets(cols[2], cols[3], cols[7], cols[8], cols[9], cols[10], xg_src=cols[11])
    long_m = dixon_coles.fit(cols[0], cols[1], hg, ag, days, cols[4], xi=xi, goals=(cols[2], cols[3]))
    if fast_w > 0.0:
        hg_f, ag_f = dixon_coles.targets(
            cols[2],
            cols[3],
            cols[7],
            cols[8],
            cols[9],
            cols[10],
            goal_w=dixon_coles.FAST_GOAL_W,
            xg_src=cols[11],
            sot_floor=True,
        )
        fast_m = dixon_coles.fit(cols[0], cols[1], hg_f, ag_f, days, cols[4], xi=dixon_coles.FAST_XI)
        return dixon_coles.combine(long_m, fast_m, fast_w)
    return long_m


def _league_elo_state(conn, league: int, day: str):
    """Yalniz yerel lig maclarindan Elo (Avrupa kupasi yenilgileri yerel lig gucunu kirletmesin)."""
    rows = _finished(conn, day, "competition = ?", (league,))
    if len(rows) < 100:
        return None
    ratings, diffs = elo.run([(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows])
    per_100 = elo.fit_per_100(diffs, [r[2] - r[3] for r in rows]) or 0.25
    return ratings, per_100


def _elo_state(conn, day: str):
    rows = _finished(conn, day)
    ratings, diffs = elo.run([(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows])
    per_100 = elo.fit_per_100(diffs, [r[2] - r[3] for r in rows]) or 0.25
    counts: dict[int, int] = {}
    for r in rows:
        counts[r[0]] = counts.get(r[0], 0) + 1
        counts[r[1]] = counts.get(r[1], 0) + 1
    euro = [r for r in rows if r[6] in (2, 3, 848)]
    goals_eu = (
        np.mean([r[2] + r[3] for r in euro])
        if len(euro) > 30
        else (np.mean([r[2] + r[3] for r in rows]) if rows else 2.6)
    )
    since = (datetime.fromisoformat(f"{day}T00:00:00+00:00") - timedelta(days=4 * 365)).isoformat()
    nat = {r[0] for r in conn.execute("SELECT id FROM teams WHERE national = 1")}
    intl = [r[2] + r[3] for r in rows if r[0] in nat and r[5] >= since]
    goals_intl = float(np.mean(intl)) if len(intl) > 30 else float(goals_eu)
    offsets = _league_offsets(conn, rows, diffs, per_100)
    return ratings, per_100, counts, {"club": float(goals_eu), "national": goals_intl}, offsets


EURO_CUPS = (2, 3, 848)
OFFSET_RIDGE = 4.0  # ulke basina ~4 macin agirligi kadar sifira cekme


def _league_offsets(conn, rows, diffs, per_100: float) -> dict[str, float]:
    """Ulke (lig) gucu farki, Elo puani cinsinden.

    Her lig kendi icinde kapali bir Elo havuzu oldugundan ligler arasi fark Avrupa kupasi maclarindan
    olculur: gol farki ~ per_100 * (Elo farki + ofset_ev - ofset_dep) / 100, ridge ile en kucuk kareler.
    """
    country = dict(conn.execute("SELECT id, country FROM teams WHERE national = 0 AND country IS NOT NULL"))
    data = [
        (country[r[0]], country[r[1]], d, r[2] - r[3])
        for r, d in zip(rows, diffs, strict=True)
        if r[6] in EURO_CUPS and r[0] in country and r[1] in country and country[r[0]] != country[r[1]]
    ]
    if len(data) < 30 or per_100 <= 0:  # Avrupa kupasi verisi yok: programla gelen olculmus degerler
        path = config.ROOT / "config" / "league_offsets.yaml"
        return (
            (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("offsets", {})
            if path.exists()
            else {}
        )
    names = sorted({c for h, a, _, _ in data for c in (h, a)})
    idx = {c: i for i, c in enumerate(names)}
    x = np.zeros((len(data), len(names)))
    y = np.empty(len(data))
    for k, (h, a, d, gd) in enumerate(data):
        x[k, idx[h]], x[k, idx[a]] = 1.0, -1.0
        y[k] = gd * 100 / per_100 - d  # Elo farkinin aciklamadigi kisim, Elo puani cinsinden
    off = np.linalg.solve(x.T @ x + OFFSET_RIDGE * np.eye(len(names)), x.T @ y)
    return {c: float(off[i]) for c, i in idx.items()}


def clubelo_rating(conn, team_id: int, before: str) -> float | None:
    """Dis kulup puani (beyondELO; ClubElo calisirsa o da): tahmin gununden once, en fazla 60 gunluk."""
    since = (date.fromisoformat(before[:10]) - timedelta(days=60)).isoformat()
    row = conn.execute(
        "SELECT elo FROM elo WHERE team_id = ? AND source IN ('beyondelo', 'clubelo') AND date < ?"
        " AND date >= ? ORDER BY date DESC LIMIT 1",
        (team_id, before[:10], since),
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
                f"{names[t]}: son maç sonucu {last[:10]} tarihli; güncel sonuç verisi eksik "
                "(takımın ligi ücretsiz kaynaklarda yok ya da takım uzun süredir maç oynamadı)."
            )

    model = None
    if leagues[home_id] is not None and leagues[home_id] == leagues[away_id]:
        model = _cached(conn, "league", leagues[home_id], day)
    ratings, per_100, counts, goal_levels, offsets = _cached(conn, "elo", day)
    national = all(
        conn.execute("SELECT national FROM teams WHERE id = ?", (t,)).fetchone()[0]
        for t in (home_id, away_id)
    )
    goals_eu = goal_levels["national" if national else "club"]
    ce = (clubelo_rating(conn, home_id, kickoff_utc), clubelo_rating(conn, away_id, kickoff_utc))
    hfa = 0 if neutral else elo.HOME_ADV
    countries = [
        conn.execute("SELECT country FROM teams WHERE id = ?", (t,)).fetchone()[0] for t in (home_id, away_id)
    ]
    # ligler arasi macta dis puan: UEFA lig asamasinda 2025-26 RPS 0,2071 -> 0,1978, 2026-27 0,2175 -> 0,1892
    if None not in ce and not national and countries[0] != countries[1]:
        diff, src = ce[0] - ce[1] + hfa, "beyondELO"
    elif national:
        diff = ratings.get(home_id, elo.START) - ratings.get(away_id, elo.START) + hfa
        src = "milli takım Elo'su"
    else:
        diff = ratings.get(home_id, elo.START) - ratings.get(away_id, elo.START) + hfa
        src = "kendi Elo hesabımız"
        if countries[0] != countries[1]:
            diff += offsets.get(countries[0], 0.0) - offsets.get(countries[1], 0.0)
            src += " + lig gücü farkı"
        few = [names[t] for t in (home_id, away_id) if counts.get(t, 0) < 30]
        if few:  # az macli takimin Elo'su henuz oturmamistir
            notes.append(
                f"{', '.join(few)}: veritabanında 30'dan az maç var; güç tahmini belirsiz "
                f"({counts.get(home_id, 0)} / {counts.get(away_id, 0)} maç)."
            )
    sup = elo.to_goal_supremacy(diff, per_100)

    if model and all(model.n_matches.get(t, 0) >= MIN_TEAM_MATCHES for t in (home_id, away_id)):
        # Lig ici macta yalnizca yerel lig maclarindan Elo (n=596 gorulmemis test: RPS 0,19862 -> 0,19848)
        dom_elo = _cached(conn, "league_elo", leagues[home_id], day)
        if dom_elo is not None:
            dom_r, dom_p100 = dom_elo
            dom_diff = dom_r.get(home_id, elo.START) - dom_r.get(away_id, elo.START) + hfa
            sup = elo.to_goal_supremacy(dom_diff, dom_p100)
            src = "yerel lig Elo'su"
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

    # Elo koprusu: gol farki Elo'dan, toplam gol lig parametrelerinden (alt-lig / kupa sonumlemeli)
    rel = {}
    cross_league = not national and leagues[home_id] != leagues[away_id]
    for t in () if national else (home_id, away_id):
        lm = _cached(conn, "league", leagues[t], day) if leagues[t] is not None else None
        i = lm.index(t) if lm else None
        if i is not None:
            n_m = lm.n_matches.get(t, 0)
            # Farkli lig / kupa / yeni yukselen takimda alt ligin sisik hucum/savunmasini ortalamaya cek
            shrink = min(1.0, n_m / 20.0) * (0.55 if cross_league else 0.85)
            rel[t] = (float(np.exp(lm.att[i] * shrink)), float(np.exp(lm.defence[i] * shrink)))
        else:
            rel[t] = (1.0, 1.0)
            notes.append(
                f"{names[t]}: kendi liginin sonuç verisi yok; hücum/savunma lig ortalaması kabul edildi."
            )
    if cross_league:
        notes.append(
            "Farklı lig eşleşmesi (kupa/Avrupa veya lig geçişi): hücum/savunma oranları lig farkına "
            "göre sönümlendi ve parametre belirsizliği genişletildi."
        )
    if national:
        rel = {home_id: (1.0, 1.0), away_id: (1.0, 1.0)}
    raw_total = goals_eu / 2 * (rel[home_id][0] / rel[away_id][1] + rel[away_id][0] / rel[home_id][1])
    total = float(np.clip(raw_total, 1.45, 3.90))
    lh, la = max((total + sup) / 2, LAMBDA_MIN), max((total - sup) / 2, LAMBDA_MIN)
    contrib = {
        "home": [("Toplam gol seviyesi / 2", total / 2), (f"Elo farkı ({src})", lh - total / 2)],
        "away": [("Toplam gol seviyesi / 2", total / 2), (f"Elo farkı ({src})", la - total / 2)],
    }
    return Prediction(lh, la, -0.08, f"Elo köprüsü ({src})", tiers, notes, contrib)


def predict_league_pairs(
    conn: sqlite3.Connection,
    competition: int,
    teams: list[int],
    pairs: list[tuple[int, int]],
    kickoff_utc: str,
) -> dict[tuple[int, int], tuple[float, float]]:
    """Sezon simulasyonu icin ligdeki tum (ev, dep) ciftlerinin lambdalarini tek model uyumuyla uretir."""
    if not pairs:
        return {}
    day = kickoff_utc[:10]
    model = _cached(conn, "league", competition, day)
    ratings, per_100, _counts, goal_levels, offsets = _cached(conn, "elo", day)
    placeholders = ",".join("?" * len(teams))
    tmeta = {
        r[0]: (r[1], bool(r[2]))
        for r in conn.execute(f"SELECT id, country, national FROM teams WHERE id IN ({placeholders})", teams)
    }
    since = (date.fromisoformat(day) - timedelta(days=60)).isoformat()
    ext: dict[int, float] = {}
    for tid, val in conn.execute(
        f"SELECT team_id, elo FROM elo WHERE team_id IN ({placeholders})"
        " AND source IN ('beyondelo', 'clubelo') AND date < ? AND date >= ?"
        " ORDER BY date DESC",
        (*teams, day, since),
    ):
        ext.setdefault(tid, float(val))

    rel: dict[int, tuple[float, float]] = {}
    for t in teams:
        idx = model.index(t) if model else None
        if idx is not None:
            rel[t] = (float(np.exp(model.att[idx])), float(np.exp(model.defence[idx])))
        else:
            rel[t] = (1.0, 1.0)

    out: dict[tuple[int, int], tuple[float, float]] = {}
    hfa = elo.HOME_ADV
    for h, a in pairs:
        ch, nh = tmeta.get(h, (None, False))
        ca, na = tmeta.get(a, (None, False))
        national = nh and na
        goals_eu = goal_levels["national" if national else "club"]
        ce_h, ce_a = ext.get(h), ext.get(a)
        if ce_h is not None and ce_a is not None and not national and ch != ca:
            diff = ce_h - ce_a + hfa
        else:
            diff = ratings.get(h, elo.START) - ratings.get(a, elo.START) + hfa
            if not national and ch != ca:
                diff += offsets.get(ch, 0.0) - offsets.get(ca, 0.0)
        sup = elo.to_goal_supremacy(diff, per_100)
        if (
            model
            and model.n_matches.get(h, 0) >= MIN_TEAM_MATCHES
            and model.n_matches.get(a, 0) >= MIN_TEAM_MATCHES
        ):
            dh, da = model.lambdas(h, a, False)
            lh, la = dixon_coles.blend_with_elo(dh, da, sup)
        else:
            rh = (1.0, 1.0) if national else rel[h]
            ra = (1.0, 1.0) if national else rel[a]
            total = float(np.clip(goals_eu / 2 * (rh[0] / ra[1] + ra[0] / rh[1]), 1.45, 3.90))
            lh, la = max((total + sup) / 2, LAMBDA_MIN), max((total - sup) / 2, LAMBDA_MIN)
        out[(h, a)] = (float(lh), float(la))
    return out


def pair_matrix(conn: sqlite3.Connection, teams: list[int], kickoff_utc: str) -> dict[str, np.ndarray]:
    """Turnuva simulasyonu icin her takim cifti icin lambda (Elo koprusu, vektorize).

    Donen: home[i, j] = (i evinde j'ye karsi) lambda_i, lambda_j; neutral[i, j] ayni, tarafsiz sahada.
    shortcut: ayni ligden iki takimda da kopru kullanilir (predict karma modeli kullanir); turnuva
    eslesmelerinin cogu ligler arasi oldugu icin fark kucuk.
    """
    day = kickoff_utc[:10]
    ratings, per_100, _, goal_levels, offsets = _cached(conn, "elo", day)
    ext = [clubelo_rating(conn, t, kickoff_utc) for t in teams]
    use_ext = None not in ext  # dis puan yalnizca butun takimlarda varsa (iki olcek karismasin)
    e, att, dfn = [], [], []
    for t, x in zip(teams, ext, strict=True):
        country = conn.execute("SELECT country FROM teams WHERE id = ?", (t,)).fetchone()[0]
        e.append(x if use_ext else ratings.get(t, elo.START) + offsets.get(country, 0.0))
        lg = domestic_league(conn, t, kickoff_utc)
        lm = _cached(conn, "league", lg, day) if lg is not None else None
        i = lm.index(t) if lm else None
        att.append(float(np.exp(lm.att[i])) if i is not None else 1.0)
        dfn.append(float(np.exp(lm.defence[i])) if i is not None else 1.0)
    e, att, dfn = np.array(e), np.array(att), np.array(dfn)
    total = np.clip(
        goal_levels["club"] / 2 * (att[:, None] / dfn[None, :] + att[None, :] / dfn[:, None]), 1.45, 3.90
    )
    out = {}
    for name, hfa in (("home", elo.HOME_ADV), ("neutral", 0.0)):
        sup = per_100 * (e[:, None] - e[None, :] + hfa) / 100
        out[name] = np.stack(
            [np.maximum((total + sup) / 2, LAMBDA_MIN), np.maximum((total - sup) / 2, LAMBDA_MIN)]
        )
    return out
