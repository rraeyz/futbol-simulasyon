"""Arayuz ve komut satiri icin tek giris: tahmin + simulasyon + kalici gecmis."""

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta

import numpy as np

from matchsim import config
from matchsim.db import aliases, repo
from matchsim.eval import calibration, review
from matchsim.features.typical_xi import lineup_for
from matchsim.model import lineup_adjust, market_blend
from matchsim.model.dixon_coles import tau
from matchsim.model.lambdas import Prediction, predict
from matchsim.sim import analytic, montecarlo

MATCH_TYPES = {"league": "Lig maçı", "cup": "Kupa (tek maç, eleme)", "neutral": "Tarafsız saha"}


def teams_info_bulk(conn: sqlite3.Connection, team_ids) -> dict[int, dict]:
    """Birden fazla takimin meta ve arma kimliklerini N+1 sorgu olmadan tek geciste getirir."""
    ids = sorted({int(t) for t in team_ids if t is not None})
    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    p_cols = {c[1] for c in conn.execute("PRAGMA table_info(teams)")}
    logo_sel = ", logo_url" if "logo_url" in p_cols else ""
    rows = conn.execute(
        f"SELECT id, name, country{logo_sel} FROM teams WHERE id IN ({placeholders})", ids
    ).fetchall()
    api_ids: dict[int, int] = {}
    crest_ids: dict[int, int] = {}
    for tid, src, key in conn.execute(
        f"SELECT team_id, source, source_key FROM team_aliases WHERE team_id IN ({placeholders})"
        " AND source IN ('api_football', 'football_data_org')",
        ids,
    ):
        try:
            val = int(key)
        except (TypeError, ValueError):
            continue
        if src == "api_football":
            api_ids.setdefault(tid, val)
        elif src == "football_data_org":
            if tid not in crest_ids or val < crest_ids[tid]:
                crest_ids[tid] = val
    return {
        r["id"]: {
            "id": r["id"],
            "name": r["name"],
            "country": r["country"],
            "api_id": api_ids.get(r["id"]),
            "crest_id": crest_ids.get(r["id"]),
            "logo_url": r["logo_url"] if "logo_url" in r.keys() else None,
        }
        for r in rows
    }


def team_info(conn: sqlite3.Connection, team_id: int) -> dict:
    info = teams_info_bulk(conn, [team_id]).get(int(team_id))
    if info is not None:
        return info
    return {
        "id": int(team_id),
        "name": "",
        "country": None,
        "api_id": None,
        "crest_id": None,
        "logo_url": None,
    }


def predict_full(
    conn: sqlite3.Connection,
    home_id: int,
    away_id: int,
    kickoff_utc: str,
    neutral: bool = False,
    match_id: int | None = None,
    xis: dict | None = None,
    use_market: bool | None = None,
) -> tuple[Prediction, dict]:
    """Takim modeli + baglam + kadro + (varsa) mac oncesi piyasa hibrit kalibrasyonu.

    Kullanilan 11: elle secilen -> resmi 11 -> tahmini 11. Piyasa hibrit kalibrasyonu yalnizca
    mac oncesi oranlarla (minutes_before_kickoff >= 0, captured_at_utc <= kickoff_utc) calisir.
    """
    from matchsim.features import context as ctx_mod

    if home_id == away_id:
        raise ValueError("Bir takım kendisiyle eşleşemez.")
    if match_id is not None:
        venue = conn.execute("SELECT neutral FROM matches WHERE id=?", (match_id,)).fetchone()
        neutral = neutral or bool(venue and venue[0])
    p = predict(conn, home_id, away_id, kickoff_utc, neutral=neutral)
    lh_c, la_c, c_contrib = ctx_mod.adjust(conn, home_id, away_id, kickoff_utc, p.lambda_home, p.lambda_away)
    if c_contrib:
        p.lambda_home, p.lambda_away = lh_c, la_c
        p.contributions.setdefault("home", []).append((c_contrib[0][0], float(c_contrib[0][1])))
        p.contributions.setdefault("away", []).append((c_contrib[1][0], float(c_contrib[1][1])))
        p.method += " + bağlam"
    lus = {
        s: lineup_for(conn, t, kickoff_utc, match_id, as_of=True)
        for s, t in (("home", home_id), ("away", away_id))
    }
    xi, bench = {}, {}
    for s, lu in lus.items():
        if xis and xis.get(s):
            xi[s], lu["source"] = list(xis[s]), "Seçilen 11"
        else:
            xi[s] = [(r["player_id"], r["position"]) for r in lu["starters"]]
        bench[s] = [
            (r["player_id"], r["position"])
            for r in lu["subs"]
            if (r["player_id"], r["position"]) not in xi[s]
        ]
    starters = {side: {pid for pid, _ in pairs} for side, pairs in xi.items()}
    if any(len(starters[k]) != len(xi[k]) for k in xi) or starters["home"] & starters["away"]:
        if xis:
            raise ValueError("Aynı oyuncu maçta yalnızca bir kez seçilebilir.")
        p.notes.append("Çakışan oyuncu kimlikleri nedeniyle kadro katmanı kullanılmadı.")
        for side in xi:
            xi[side], bench[side], lus[side]["source"] = [], [], None
    for side in bench:
        bench[side] = [pair for pair in bench[side] if pair[0] not in starters["home"] | starters["away"]]
    info: dict = {
        "sources": {s: lu["source"] for s, lu in lus.items()},
        "xi": xi,
        "bench": bench,
        "applied": False,
        "market_blend": None,
    }
    beta = lineup_adjust.coefficients()
    if any(beta.values()):
        values = lineup_adjust.values(conn, kickoff_utc, [home_id, away_id])
        d = {}
        for s, t in (("home", home_id), ("away", away_id)):
            dv = lineup_adjust.delta(conn, values, t, xi[s], kickoff_utc) if len(xi[s]) == 11 else None
            if dv is not None and lus[s]["source"] == "Tahmini 11":
                dv = dv * lineup_adjust.EST_XI_SCALE
            d[s] = dv
        lh, la, contrib = lineup_adjust.adjust(p.lambda_home, p.lambda_away, d["home"], d["away"], beta)
        if not contrib:
            p.notes.append(
                "Kadro etkisi hesaplanamadı: iki takımın da ilk 11'i ve geçmiş kadro verisi gerekli."
            )
        else:
            p.lambda_home, p.lambda_away = lh, la
            p.contributions.setdefault("home", []).append((contrib[0][0], float(contrib[0][1])))
            p.contributions.setdefault("away", []).append((contrib[1][0], float(contrib[1][1])))
            p.method += " + kadro"
            info["applied"] = True

    if match_id is not None:
        mk = market_probs(conn, match_id, before_utc=kickoff_utc)
        if mk is not None:
            comp_row = conn.execute("SELECT competition FROM matches WHERE id = ?", (match_id,)).fetchone()
            league_id = int(comp_row[0]) if comp_row and comp_row[0] is not None else None
            info["market_blend"] = market_blend.apply(p, mk, enabled=use_market, league_id=league_id)
    return p, info


def lineup_explanation(conn: sqlite3.Connection, res: dict) -> dict[str, dict]:
    """'Bu 11 olasiligi neden degistirdi': ev/deplasman oyuncu bazli katki dokumu."""
    lu = res.get("lineup") or {}
    xi = lu.get("xi") or {}
    if not any(xi.get(s) for s in ("home", "away")):
        return {}
    values = lineup_adjust.values(conn, res["kickoff_utc"], [res["home"]["id"], res["away"]["id"]])
    return {
        side: lineup_adjust.explain_lineup(
            conn,
            values,
            res[side]["id"],
            [tuple(x) for x in xi.get(side) or []],
            res["kickoff_utc"],
        )
        for side in ("home", "away")
    }


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_jsonable(v) for v in x]
    if isinstance(x, np.ndarray):
        return [float(v) for v in x]
    if isinstance(x, np.floating | np.integer):
        return x.item()
    return x


def analyse(p: Prediction, match_type: str) -> dict:
    """Analitik sonuc (aninda): kademe belirsizligi entegre skor matrisi, tum pazarlar, IY/MS, eleme."""
    sd_h, sd_a = analytic.tier_lambda_sd(p.tiers, p.method)
    m = calibration.apply(analytic.score_matrix_uncertain(p.lambda_home, p.lambda_away, p.rho, sd_h, sd_a))
    out = {
        "markets": analytic.markets(m),
        "ht_ft": analytic.ht_ft(p.lambda_home, p.lambda_away),
        "matrix": m.tolist(),
        "lambda_sd": [round(sd_h, 3), round(sd_a, 3)],
    }
    if match_type == "cup":
        cfg = config.settings()["simulation"]
        out["knockout"] = montecarlo.knockout_single(p.lambda_home, p.lambda_away, 20_000, cfg["seed"])
    return out


def prob_ranges(res: dict, n: int = 200) -> dict[str, tuple[float, float]]:
    """%80 olasilik araliklari: vektorize log-normal lambda orneklemesi (~30x hizli)."""
    sd_h, sd_a = analytic.tier_lambda_sd(res.get("tiers"), res.get("method", ""))
    rng = np.random.default_rng(res["seed"])
    lh = res["lambda_home"] * rng.lognormal(-sd_h * sd_h / 2, sd_h, n)
    la = res["lambda_away"] * rng.lognormal(-sd_a * sd_a / 2, sd_a, n)
    mats = analytic.score_matrices_batch(lh, la, res["rho"])
    cal = calibration.status()
    if cal and cal.get("active") and cal.get("a", 1.0) != 1.0:
        mats = np.stack([calibration.power(m, cal["a"]) for m in mats])
    x, y = np.meshgrid(analytic.GOALS, analytic.GOALS, indexing="ij")
    masks = {
        "1": x > y,
        "X": x == y,
        "2": x < y,
        "ust25": x + y > 2,
        "kg": (x > 0) & (y > 0),
        "dc12": x != y,
    }
    out = {}
    for k, mask in masks.items():
        v = mats[:, mask].sum(axis=1)
        out[k] = (float(np.percentile(v, 10)), float(np.percentile(v, 90)))
    return out


PRECOMPUTE_LEAGUES = [203, 39, 140, 135, 78, 61]  # Super Lig + buyuk 5 lig
PRECOMPUTE_CUPS = [2, 3, 848]  # SL, AL, KL


def _fingerprint(conn: sqlite3.Connection) -> str:
    n = conn.execute("SELECT count(*), max(kickoff_utc) FROM matches WHERE home_goals IS NOT NULL").fetchone()
    return f"{n[0]}|{n[1]}"


def _precomputed_path(kind: str, comp: int):
    return config.DATA_DIR / "onhesap" / f"{kind}_{comp}.json"


def precomputed(conn: sqlite3.Connection, kind: str, comp: int, as_of: str | None = None) -> dict | None:
    """Gece hesaplanmis sonuc; o zamandan beri yeni sonuc geldiyse (veri degistiyse) None."""
    try:
        d = json.loads(_precomputed_path(kind, comp).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("key") != _fingerprint(conn) or d.get("as_of") != as_of:
        return None
    r = d["result"]
    if isinstance(r.get("teams"), dict):
        r["teams"] = {int(k): v for k, v in r["teams"].items()}
    return r


def precompute(conn: sqlite3.Connection, today: str | None = None) -> dict:
    """Gece: yaklasan maci olan oncelikli liglerin ve UEFA turnuvalarinin simulasyonu diske yazilir."""
    from datetime import date

    today = today or date.today().isoformat()
    upcoming = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT competition FROM matches WHERE home_goals IS NULL AND kickoff_utc >= ?", (today,)
        )
    }
    key, done = _fingerprint(conn), {}
    jobs = [("season", c, None) for c in PRECOMPUTE_LEAGUES if c in upcoming]
    jobs += [("tournament", c, f"{today}T00:00:00+00:00") for c in PRECOMPUTE_CUPS]
    for kind, comp, as_of in jobs:
        try:
            if kind == "season":
                r = season_outlook(conn, comp)
            else:
                r = tournament_outlook(conn, comp, as_of)
                if not r or r.get("too_few_teams") is not None:
                    continue
        except Exception as e:  # bir lig bozuksa digerleri yine hesaplansin
            done[f"{kind}_{comp}"] = f"HATA: {type(e).__name__}"
            continue
        path = _precomputed_path(kind, comp)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"key": key, "as_of": as_of, "result": _jsonable(r)}), encoding="utf-8")
        done[f"{kind}_{comp}"] = "tamam"
    return done


def team_form(conn: sqlite3.Connection, team_id: int, before: str, n: int = 5) -> list[dict]:
    """Takimin bu andan onceki son n maci (en yenisi once): rakip, skor, sonuc G/B/M, lig adi."""
    rows = conn.execute(
        "SELECT m.kickoff_utc, m.home_team_id, m.away_team_id, m.home_goals, m.away_goals, l.name"
        " FROM matches m LEFT JOIN leagues l ON l.id = m.competition WHERE ? IN (m.home_team_id,"
        " m.away_team_id) AND m.home_goals IS NOT NULL AND m.kickoff_utc < ? ORDER BY m.kickoff_utc DESC"
        " LIMIT ?",
        (team_id, before, n),
    ).fetchall()
    out = []
    for r in rows:
        home = r[1] == team_id
        gf, ga = (r[3], r[4]) if home else (r[4], r[3])
        opp = team_info(conn, r[2] if home else r[1])["name"]
        out.append(
            {
                "date": r[0][:10],
                "opponent": opp,
                "home": home,
                "gf": gf,
                "ga": ga,
                "league": r[5],
                "result": "G" if gf > ga else "B" if gf == ga else "M",
            }
        )
    return out


def scenario(res: dict, att_h: float, def_h: float, att_a: float, def_a: float) -> dict:
    """Kullanici senaryosu: hucum/savunma gucu yuzde degisimi (orn. eksik golcu, yorgunluk). Kaydedilmez.

    Ev hucumu +%10 -> ev lambdasi x1,10; ev savunmasi +%10 -> deplasman lambdasi /1,10.
    """
    lh = res["lambda_home"] * (1 + att_h) / (1 + def_a)
    la = res["lambda_away"] * (1 + att_a) / (1 + def_h)
    p = Prediction(lh, la, res["rho"], res["method"], res["tiers"])
    result = res | _jsonable(analyse(p, res["match_type"]))
    result.pop("preview", None)
    return result | {
        "lambda_home": lh,
        "lambda_away": la,
        "scenario": True,
        "mc": None,
        "changes": [att_h, def_h, att_a, def_a],
    }


def _match_fingerprint(
    conn: sqlite3.Connection,
    match_id: int | None,
    kickoff_utc: str,
    match_type: str,
    p: Prediction,
    lu: dict,
) -> str:
    goals = None
    if match_id is not None:
        row = conn.execute("SELECT home_goals, away_goals FROM matches WHERE id = ?", (match_id,)).fetchone()
        if row is not None:
            goals = (row[0], row[1])
    raw = json.dumps(
        {
            "match_id": match_id,
            "kickoff_utc": kickoff_utc,
            "match_type": match_type,
            "model_version": p.model_version,
            "method": p.method,
            "lh": round(float(p.lambda_home), 6),
            "la": round(float(p.lambda_away), 6),
            "rho": round(float(p.rho), 6),
            "sources": lu.get("sources"),
            "xi": lu.get("xi"),
            "market_blend": bool((lu.get("market_blend") or {}).get("applied")),
            "goals": goals,
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def run(
    conn: sqlite3.Connection,
    home_id: int,
    away_id: int,
    match_type: str = "league",
    kickoff_utc: str | None = None,
    match_id: int | None = None,
    save: bool = True,
    xis: dict | None = None,
) -> dict:
    now_utc = datetime.now(UTC).isoformat(timespec="seconds")
    kickoff_utc = kickoff_utc or now_utc
    retrospective = int(bool(match_id is not None and kickoff_utc <= now_utc))
    p, lu = predict_full(conn, home_id, away_id, kickoff_utc, match_type == "neutral", match_id, xis)
    fp = _match_fingerprint(conn, match_id, kickoff_utc, match_type, p, lu)
    res = {
        "home": team_info(conn, home_id),
        "away": team_info(conn, away_id),
        "match_type": match_type,
        "match_id": match_id,
        "kickoff_utc": kickoff_utc,
        "created_at_utc": now_utc,
        "method": p.method,
        "model_version": p.model_version,
        "lambda_home": p.lambda_home,
        "lambda_away": p.lambda_away,
        "rho": p.rho,
        "tiers": p.tiers,
        "notes": p.notes,
        "contributions": p.contributions,
        "lineup": lu,
        "market_blend": lu.get("market_blend"),
        "retrospective": bool(retrospective),
        "fingerprint": fp,
        "seed": config.settings()["simulation"]["seed"],
        **analyse(p, match_type),
        "mc": None,
    }
    res = _jsonable(res)
    if save:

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
                    "UPDATE simulations SET created_at_utc = ?, result_json = ?, fingerprint = ?"
                    " WHERE id = ?",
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
                conn.execute(
                    "UPDATE simulations SET result_json = ? WHERE id = ?", (json.dumps(res), res["id"])
                )

        repo.write_retry(conn, _save_simulation)
    return res


def run_batch(conn: sqlite3.Connection, matches: list[dict], progress=None) -> dict:
    """Filtredeki maclari parca parca simule eder; ayni mac/veri kaydini gunceller."""
    total = len(matches)
    created, updated, retrospective, ids = 0, 0, 0, []
    for i, m in enumerate(matches, start=1):
        res = run_fixture(conn, m)
        ids.append(res["id"])
        if res.get("updated_existing"):
            updated += 1
        else:
            created += 1
        if res.get("retrospective"):
            retrospective += 1
        if progress:
            progress(i / max(1, total))
    return {
        "total": total,
        "created": created,
        "updated": updated,
        "retrospective": retrospective,
        "ids": ids,
    }


def monte_carlo(conn, res: dict, progress=None) -> dict:
    """Dinamik simulasyon (skor durumu, kirmizi kart, lambda belirsizligi); sonucu gecmise yazar."""
    cfg = config.settings()["simulation"]
    worst = max(res["tiers"]["home"][0], res["tiers"]["away"][0])  # A < B < C < M
    eff = montecarlo.Effects(lambda_sd=cfg["lambda_sd"][worst])
    lu = res.get("lineup") or {}
    if lu.get("applied"):  # oyuncu degisikligi: kulube derinligi (kadro katmani aciksa)
        values = lineup_adjust.values(conn, res["kickoff_utc"], [res["home"]["id"], res["away"]["id"]])
        as_pairs = {s: [tuple(x) for x in v] for s, v in lu["xi"].items()}
        bench = {s: [tuple(x) for x in v] for s, v in lu.get("bench", {}).items()}
        eff.subs = lineup_adjust.sub_multipliers(values, as_pairs, bench)
    hs, as_ = [], []
    for i, n, (hg, ag) in montecarlo.chunks(
        res["lambda_home"], res["lambda_away"], cfg["n_match"], res["seed"], eff
    ):
        hs.append(hg)
        as_.append(ag)
        if progress:
            progress(i / n)
    hg, ag = np.concatenate(hs), np.concatenate(as_)
    m = montecarlo.to_matrix(hg, ag)
    # Dixon-Coles dusuk skor duzeltmesi (rho) dakika simulasyonunda yok: skorlar tau ile agirliklandirilir;
    # etkiler kapaliyken sonuc analitik matrisle birebir ortusur.
    x, y = np.indices(m.shape)
    m *= tau(x, y, np.full(m.shape, res["lambda_home"]), np.full(m.shape, res["lambda_away"]), res["rho"])
    k = analytic.markets(calibration.apply(m / m.sum()))
    res["mc"] = _jsonable({"n": len(hg), "markets": k, "effects": eff.__dict__})
    if res.get("id") and not res.get("scenario"):
        conn.execute("UPDATE simulations SET result_json = ? WHERE id = ?", (json.dumps(res), res["id"]))
        conn.commit()
    return res


def write_preview(conn, res: dict) -> dict:
    """Mac onu yazisi (sablon ya da dil modeli, sayilar denetlenmis); sonucu gecmise yazar."""
    from matchsim import dossier, preview

    res["dossier"] = dossier.build(conn, res)  # yazinin dayandigi olgular (form, eksikler, kilit oyuncular)
    rv = match_review(conn, res)
    if rv:
        res["review"] = rv
    res["preview"] = preview.write(conn, res)
    res.pop("dossier", None)
    res.pop("review", None)
    if res.get("id") and not res.get("scenario"):
        conn.execute("UPDATE simulations SET result_json = ? WHERE id = ?", (json.dumps(res), res["id"]))
        conn.commit()
    return res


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


def match_review(conn, res: dict) -> dict | None:
    """Simulasyonun bagli oldugu mac bittiyse tahmin-sonuc karsilastirmasi; bitmediyse None."""
    if not res.get("match_id"):
        return None
    row = conn.execute(
        "SELECT home_goals, away_goals FROM matches WHERE id = ?", (res["match_id"],)
    ).fetchone()
    if row is None or row[0] is None:
        return None
    k = res["markets"]
    return review.review(
        k["1x2"],
        row[0],
        row[1],
        k["over_under"]["2.5"]["ust"],
        k["btts"]["var"],
        (res["lambda_home"], res["lambda_away"]),
        matrix=res.get("matrix"),
    )


LIVE_WINDOW_H = 3  # baslama saatinden bu kadar sonrasina kadar sonucu yoksa mac 'oynaniyor' sayilir


def recent(conn, hours: int = 48, limit: int = 200) -> list[dict]:
    """Son saatlerde baslamis maclar: durum, skor, maca kilitli tahmin (yoksa son simulasyon) ve
    mac bittiyse karsilastirma. Baslayan mac listeden kaybolmaz."""
    now = datetime.now(UTC)
    rows = conn.execute(
        "SELECT m.id, m.kickoff_utc, m.home_team_id, m.away_team_id, m.competition, l.name AS league,"
        " m.round, m.status, m.home_goals, m.away_goals, p.p_home, p.p_draw, p.p_away, p.p_over25,"
        " p.p_btts, p.lambda_home, p.lambda_away, p.scores_json"
        " FROM matches m LEFT JOIN leagues l ON l.id = m.competition"
        " LEFT JOIN predictions p ON p.match_id = m.id"
        " WHERE m.kickoff_utc < ? AND m.kickoff_utc >= ? ORDER BY m.kickoff_utc DESC LIMIT ?",
        (now.isoformat(timespec="seconds"), (now - timedelta(hours=hours)).isoformat(), limit),
    ).fetchall()
    mids = [r["id"] for r in rows]
    latest_sims: dict[int, tuple[int, str]] = {}
    if mids:
        placeholders = ",".join("?" * len(mids))
        for sr in conn.execute(
            f"SELECT id, match_id, result_json FROM simulations WHERE match_id IN ({placeholders})"
            " ORDER BY id DESC",
            mids,
        ):
            latest_sims.setdefault(sr["match_id"], (sr["id"], sr["result_json"]))
    out = []
    for r in rows:
        d = dict(r)
        sim = latest_sims.get(r["id"])
        d["sim_id"] = sim[0] if sim else None
        if r["p_home"] is not None:
            d["pred"] = {
                "1x2": {"1": r["p_home"], "X": r["p_draw"], "2": r["p_away"]},
                "over25": r["p_over25"],
                "btts": r["p_btts"],
                "exp": (r["lambda_home"], r["lambda_away"]),
                "scores": json.loads(r["scores_json"] or "[]"),
                "source": "Maç önü dondurulmuş tahmin",
            }
        elif sim:
            res = json.loads(sim[1])
            k = res["markets"]
            d["pred"] = {
                "1x2": k["1x2"],
                "over25": k["over_under"]["2.5"]["ust"],
                "btts": k["btts"]["var"],
                "exp": (res["lambda_home"], res["lambda_away"]),
                "scores": k["top_scores"],
                "source": "Senin simülasyonun",
                "retrospective": bool(res.get("retrospective")),
            }
        else:
            d["pred"] = None
        if r["home_goals"] is not None:
            d["state"] = "Bitti"
        elif datetime.fromisoformat(r["kickoff_utc"]) > now - timedelta(hours=LIVE_WINDOW_H):
            d["state"] = "Oynanıyor"
        else:
            d["state"] = "Sonuç bekleniyor"
        d["review"] = (
            review.review(
                d["pred"]["1x2"],
                r["home_goals"],
                r["away_goals"],
                d["pred"]["over25"],
                d["pred"]["btts"],
                d["pred"]["exp"],
                top_scores=d["pred"]["scores"],
            )
            if d["pred"] and r["home_goals"] is not None
            else None
        )
        out.append(d)
    return out


def match_kind(competition: int | None, round_: str | None) -> str:
    """Fiksturden mac tipi: SL/AL eleme turu kupa (uzatma/penalti), digerleri lig maci."""
    return "cup" if competition in (2, 3, 848) and "League" not in (round_ or "") else "league"


def run_fixture(conn, m) -> dict:
    """Fiksturdeki maci (yaklasan ya da oynanmis) kendi saatiyle simule eder: yalniz o andan onceki veri."""
    return run(
        conn,
        m["home_team_id"],
        m["away_team_id"],
        match_kind(m["competition"], m["round"]),
        m["kickoff_utc"],
        m["id"],
    )


def upcoming(conn, days: int = 7, limit: int = 30, *, hours=None, match_id=None) -> list[sqlite3.Row]:
    now = datetime.now(UTC)
    end = now + timedelta(hours=hours if hours is not None else days * 24)
    where = " AND m.id = ?" if match_id is not None else ""
    return conn.execute(
        "SELECT m.id, m.kickoff_utc, m.home_team_id, m.away_team_id, m.competition, l.name AS league, m.round"
        " FROM matches m LEFT JOIN leagues l ON l.id = m.competition"
        " WHERE m.kickoff_utc > ? AND m.kickoff_utc < ? AND m.home_goals IS NULL"
        " AND m.home_team_id<>m.away_team_id"
        " AND coalesce(m.status,'NS') NOT IN ('PST','CANC','ABD','SUSP','FT','AET','PEN')"
        + where
        + " ORDER BY m.kickoff_utc LIMIT ?",
        (
            now.isoformat(timespec="seconds"),
            end.isoformat(timespec="seconds"),
            *((match_id,) if match_id is not None else ()),
            limit,
        ),
    ).fetchall()


# Kupon onerisinde kullanilan pazarlar (cok bariz olanlar, ornegin 0.5 Ust / 4.5 Alt, haric).
COUPON_MARKETS = [
    ("MS 1", lambda k: k["1x2"]["1"]),
    ("MS X", lambda k: k["1x2"]["X"]),
    ("MS 2", lambda k: k["1x2"]["2"]),
    ("2.5 Üst", lambda k: k["over_under"]["2.5"]["ust"]),
    ("2.5 Alt", lambda k: k["over_under"]["2.5"]["alt"]),
    ("KG Var", lambda k: k["btts"]["var"]),
    ("KG Yok", lambda k: k["btts"]["yok"]),
    ("3.5 Üst", lambda k: k["over_under"]["3.5"]["ust"]),
    ("Çifte şans 1X", lambda k: k["double_chance"]["1X"]),
    ("Çifte şans X2", lambda k: k["double_chance"]["X2"]),
    ("Çifte şans 12", lambda k: k["double_chance"]["12"]),
    ("1.5 Üst", lambda k: k["over_under"]["1.5"]["ust"]),
    ("3.5 Alt", lambda k: k["over_under"]["3.5"]["alt"]),
]

COUPON_MARKET_CATEGORIES: dict[str, tuple[str, ...]] = {
    "MS (1 / X / 2)": ("MS 1", "MS X", "MS 2"),
    "2.5 Alt / Üst": ("2.5 Üst", "2.5 Alt"),
    "KG Var / Yok": ("KG Var", "KG Yok"),
    "3.5 Üst": ("3.5 Üst",),
    "Çifte şans": ("Çifte şans 1X", "Çifte şans X2", "Çifte şans 12"),
    "1.5 Üst / 3.5 Alt": ("1.5 Üst", "3.5 Alt"),
}
DEFAULT_COUPON_CATEGORIES: tuple[str, ...] = ("MS (1 / X / 2)", "2.5 Alt / Üst", "KG Var / Yok")
# Ana analitik pazarlari dolgu seceneklere (Cifte sans 12, 1.5 Ust, 3.5 Alt) gore one cikar
_MARKET_PREF: dict[str, float] = {
    "MS 1": 1.08,
    "MS 2": 1.08,
    "MS X": 1.00,
    "2.5 Üst": 1.05,
    "2.5 Alt": 1.04,
    "KG Var": 1.02,
    "KG Yok": 1.02,
    "3.5 Üst": 1.00,
    "Çifte şans 1X": 0.88,
    "Çifte şans X2": 0.88,
    "1.5 Üst": 0.86,
    "3.5 Alt": 0.84,
    "Çifte şans 12": 0.82,
}


def coupon_candidates(
    conn: sqlite3.Connection,
    days: int = 3,
    min_prob: float = 0.65,
    max_prob: float = 0.95,
    leagues: list[int] | None = None,
    match_ids: set[int] | None = None,
    exclude_uncertain: bool = False,
    allowed_categories: tuple[str, ...] | list[str] | None = None,
) -> list[dict]:
    """Yaklasan maclar ve her macin olasilik araligina giren secenekleri (belirsizlik + kalibrasyon dahil).

    exclude_uncertain=True iken Kademe M, Elo koprusu (farkli lig / kupa / yeni yukselen) ya da az macli
    yuksek belirsizlikli maclar otomatik senaryodan elenir.
    """
    from matchsim import coupons as coupon_mod
    from matchsim.model.lambdas import DOMESTIC_CUP_IDS

    rel = coupon_mod.market_reliability(conn)
    mkt_weights = {k: float(v["weight"]) for k, v in (rel.get("markets") or {}).items()}
    tier_weights = {"A": 1.06, "B": 1.02, "C": 0.94, "M": 0.80}
    for t_k, t_v in (rel.get("tiers") or {}).items():
        if t_v.get("n", 0) >= 15:
            tier_weights[t_k] = float(t_v["weight"])

    rows = [
        m
        for m in upcoming(conn, days=days, limit=500)
        if (not leagues or m["competition"] in leagues) and (match_ids is None or m["id"] in match_ids)
    ]
    tmap = teams_info_bulk(conn, [t for m in rows for t in (m["home_team_id"], m["away_team_id"])])
    cands = []
    for m in rows:
        p, lu = predict_full(conn, m["home_team_id"], m["away_team_id"], m["kickoff_utc"], match_id=m["id"])
        mb = lu.get("market_blend") or {}
        tiers = p.tiers or {}
        tier = max((tiers.get("home") or ("C",))[0], (tiers.get("away") or ("C",))[0])
        raw_unc = (
            tier == "M"
            or "Elo köprüsü" in (p.method or "")
            or any(
                k in n for n in (p.notes or []) for k in ("az maç", "hiç maç", "son maç sonucu", "Farklı lig")
            )
        )
        # Piyasa hibriti uygulanmis ve model-piyasa farki kucuk (<10 puan) maclarda
        # (Kademe M haric) Elo koprusu tek basina "yuksek belirsizlik" damgasi basmaz
        mb_close = (
            bool(mb.get("applied"))
            and tier != "M"
            and (mb.get("max_gap_pp") is None or float(mb["max_gap_pp"]) < 10.0)
        )
        high_unc = False if mb_close else raw_unc
        # Piyasa hibrit kalibrasyonu uygulanmamis yuksek belirsizlikli maclari disla;
        # piyasa uygulanmissa bile saf modelle piyasa arasinda >=15 puan ucurum varsa uyar/disla
        if exclude_uncertain and (
            (high_unc and not mb.get("applied"))
            or (mb.get("max_gap_pp") is not None and float(mb["max_gap_pp"]) >= 15.0)
        ):
            continue
        sd_h, sd_a = analytic.tier_lambda_sd(p.tiers, p.method)
        mat = calibration.apply(
            analytic.score_matrix_uncertain(p.lambda_home, p.lambda_away, p.rho, sd_h, sd_a)
        )
        k = analytic.markets(mat)
        is_cup = m["competition"] in DOMESTIC_CUP_IDS
        cup_mult = 0.90 if is_cup else 1.0
        t_mult = tier_weights.get(tier, 0.95)
        hb_mult = 1.04 if mb.get("applied") else 0.96
        allowed_names: set[str] | None = None
        if allowed_categories:
            allowed_names = {n for cat in allowed_categories for n in COUPON_MARKET_CATEGORIES.get(cat, ())}
        options = []
        for name, f in COUPON_MARKETS:
            if allowed_names is not None and name not in allowed_names:
                continue
            prob = float(f(k))
            if min_prob <= prob <= max_prob:
                mg = coupon_mod.market_group(name)
                pref = _MARKET_PREF.get(name, 1.0)
                score = prob * mkt_weights.get(mg, 1.0) * t_mult * cup_mult * hb_mult * pref
                options.append((name, prob, score))
        if options:
            cands.append(
                {
                    "match_id": m["id"],
                    "competition": m["competition"],
                    "kickoff_utc": m["kickoff_utc"],
                    "league": m["league"],
                    "home": tmap[m["home_team_id"]]["name"],
                    "away": tmap[m["away_team_id"]]["name"],
                    "tier": tier,
                    "method": p.method,
                    "high_uncertainty": high_unc,
                    "is_cup": is_cup,
                    "market_applied": bool(mb.get("applied")),
                    "market_gap_pp": mb.get("max_gap_pp"),
                    "market_divergent": bool(mb.get("divergent")),
                    "options": options,
                }
            )
    return cands


def pick_coupon(
    cands: list[dict],
    picks: int = 3,
    seed: int | None = None,
    max_same_market: int = 2,
) -> dict:
    """Her mactan en fazla bir secenek; ayni pazar en fazla max_same_market kez secilir (cesitlilik).

    seed None: oz-ogrenme guvenilirlik puani en yuksek secenekler. seed verilirse aralik icinden
    guvenilirlik agirlikli rastgele secim yapar.
    """
    cap = max(1, int(max_same_market)) if max_same_market else picks
    counts: dict[str, int] = {}
    chosen = []

    def _opt_score(o: tuple) -> float:
        return float(o[2]) if len(o) >= 3 else float(o[1])

    if seed is None:
        ordered = sorted(cands, key=lambda c: -max(_opt_score(o) for o in c["options"]))
        for c in ordered:
            if len(chosen) >= picks:
                break
            opts = sorted(c["options"], key=lambda o: -_opt_score(o))
            pick = next((o for o in opts if counts.get(o[0], 0) < cap), None)
            if pick is None:
                continue
            counts[pick[0]] = counts.get(pick[0], 0) + 1
            chosen.append({**c, "pick": pick})
    else:
        rng = np.random.default_rng(seed)
        weights = np.array([max(0.05, max(_opt_score(o) for o in c["options"])) for c in cands], dtype=float)
        probs = weights / weights.sum() if len(cands) and weights.sum() > 0 else None
        order = rng.choice(len(cands), size=len(cands), replace=False, p=probs) if probs is not None else []
        for i in order:
            if len(chosen) >= picks:
                break
            c = cands[int(i)]
            avail = [o for o in c["options"] if counts.get(o[0], 0) < cap]
            if not avail:
                continue
            ow = np.array([max(0.05, _opt_score(o)) for o in avail], dtype=float)
            pick = avail[int(rng.choice(len(avail), p=ow / ow.sum()))]
            counts[pick[0]] = counts.get(pick[0], 0) + 1
            chosen.append({**c, "pick": pick})
    out = [
        {k: v for k, v in c.items() if k != "options"}
        | {"pick": c["pick"][0], "p": round(float(c["pick"][1]), 6)}
        for c in chosen
    ]
    total = float(np.prod([c["p"] for c in out])) if out else 0.0
    return {
        "picks": sorted(out, key=lambda c: c["kickoff_utc"]),
        "p": total,
        "candidates": len(cands),
        "market_counts": counts,
    }


def coupon_match_key(res: dict) -> str | int:
    """Kuponda ayni macin iki farkli simulasyondan kendisiyle carpilmasini onleyen kanonik mac anahtari."""
    if res.get("match_id") is not None:
        return f"m:{int(res['match_id'])}"
    home_id = (res.get("home") or {}).get("id")
    away_id = (res.get("away") or {}).get("id")
    if home_id is not None and away_id is not None:
        day = str(res.get("kickoff_utc") or "")[:10]
        return f"t:{home_id}:{away_id}:{day}"
    return res.get("id", "match")


def upsert_coupon_pick(coupon: dict, res: dict, label: str, prob: float) -> tuple[str, bool]:
    """Kupona mac bazli tekil secim ekler; ayni mac zaten varsa uzerine yazar (replaced=True)."""
    key = coupon_match_key(res)
    replaced = key in coupon
    # Eski sim_id anahtarli kalinti varsa ayni maca ait olanlari da temizle
    old_keys = [
        k for k, v in list(coupon.items()) if k != key and isinstance(v, dict) and v.get("match_key") == key
    ]
    for ok in old_keys:
        del coupon[ok]
        replaced = True
    coupon[key] = {
        "match_key": key,
        "match_id": res.get("match_id"),
        "sim_id": res.get("id"),
        "match": f"{res['home']['name']} – {res['away']['name']}",
        "pick": label,
        "p": float(prob),
    }
    return key, replaced


def coupon_summary(coupon: dict) -> dict:
    """Kupondaki benzersiz maclarin bagimsiz bilesik olasiligi ve adil toplam orani."""
    items = [v for v in (coupon or {}).values() if isinstance(v, dict) and "p" in v]
    if not items:
        return {"count": 0, "p": 0.0, "fair_odds": None}
    total_p = float(np.prod([float(v["p"]) for v in items]))
    return {
        "count": len(items),
        "p": total_p,
        "fair_odds": (1.0 / total_p) if total_p > 1e-6 else None,
    }


def suggest_coupon(
    conn: sqlite3.Connection,
    days: int = 3,
    picks: int = 3,
    min_prob: float = 0.65,
    max_prob: float = 0.95,
    leagues: list[int] | None = None,
    seed: int | None = None,
) -> dict:
    return pick_coupon(coupon_candidates(conn, days, min_prob, max_prob, leagues), picks, seed)


def standings(teams, played, base=None, base_played=None) -> dict:
    """Guncel puan durumu: takim -> {rank, played, w, d, l, gf, ga, gd}; sira puan, averaj, atilan gole gore.

    base: elle girilen tablo {takim: (puan, atilan, yenilen, galibiyet)}, base_played: {takim: oynanan}.
    """
    st = {t: {"played": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0} for t in teams}
    for t, (pts, gf, ga, w) in (base or {}).items():
        n = (base_played or {}).get(t, 0)
        d = pts - 3 * w
        st[t].update(played=n, w=w, d=d, l=n - w - d, gf=gf, ga=ga, pts=pts)
    for h, a, hg, ag in played:
        for t, f, g in ((h, hg, ag), (a, ag, hg)):
            r = st[t]
            r["played"] += 1
            r["gf"] += f
            r["ga"] += g
            key = "w" if f > g else "d" if f == g else "l"
            r[key] += 1
            r["pts"] += {"w": 3, "d": 1, "l": 0}[key]
    order = sorted(teams, key=lambda t: (-st[t]["pts"], -(st[t]["gf"] - st[t]["ga"]), -st[t]["gf"]))
    for i, t in enumerate(order, 1):
        st[t]["rank"] = i
        st[t]["gd"] = st[t]["gf"] - st[t]["ga"]
        del st[t]["pts"]
    return st


def season_outlook(
    conn: sqlite3.Connection,
    competition: int,
    n: int | None = None,
    pinned: dict | None = None,
    season: int | None = None,
    as_of: str | None = None,
) -> dict:
    """Ligin sezonunu (varsayilan: guncel) as_of anindan (varsayilan: simdi) sonuna kadar simule eder.

    Gecmis sezon testi icin season + as_of verilir: o andan sonraki sonuclar bilinmiyormus gibi davranilir.

    Cift devreli lig: oynanmamis her ev-deplasman cifti kalan mactir.

    Kalan maclarin lambda'lari bugunku modelden; sezon icinde takim gucu belirsizligi season.simulate'te.
    """
    from pathlib import Path

    import yaml

    from matchsim.model.lambdas import predict_league_pairs
    from matchsim.sim import season as season_sim

    cfg = config.settings()["simulation"]
    year = (
        season
        or conn.execute("SELECT max(season) FROM matches WHERE competition = ?", (competition,)).fetchone()[0]
    )
    now = as_of or datetime.now(UTC).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals, kickoff_utc FROM matches"
        " WHERE competition = ? AND season = ? AND home_team_id<>away_team_id",
        (competition, year),
    ).fetchall()
    teams = sorted({r[0] for r in rows} | {r[1] for r in rows})
    played = [tuple(r[:4]) for r in rows if r[2] is not None and r[4] < now]
    done = {(r[0], r[1]) for r in played}
    rem_pairs = [(h, a) for h in teams for a in teams if h != a and (h, a) not in done]
    lams = predict_league_pairs(conn, competition, teams, rem_pairs, now)
    remaining = [(h, a, *lams[(h, a)]) for h, a in rem_pairs]
    rules_path = Path(config.ROOT / "config" / "seasons" / f"super_lig_{year}.yaml")
    rules = yaml.safe_load(rules_path.read_text(encoding="utf-8")) if rules_path.exists() else {}
    if not rules or rules.get("competition") != competition:  # kurali yazilmamis lig: averaj, atilan gol
        T = len(teams)
        rules = {
            "tiebreakers": ["goal_difference", "goals_for"],
            "places": {"champion": [1], "top4": [1, 2, 3, 4], "relegation": [T - 2, T - 1, T]},
        }
    pins = {i: pinned[(h, a)] for i, (h, a, _, _) in enumerate(remaining) if pinned and (h, a) in pinned}
    res = season_sim.simulate(
        teams, played, remaining, n or cfg["n_season"], cfg["seed"], rules["tiebreakers"], pinned=pins
    )
    names = {t: info["name"] for t, info in teams_info_bulk(conn, teams).items()}
    upcoming_pairs = [
        (r[0], r[1], r[2])
        for r in conn.execute(
            "SELECT home_team_id, away_team_id, kickoff_utc FROM matches WHERE competition = ? AND season = ?"
            " AND (home_goals IS NULL OR kickoff_utc >= ?) ORDER BY kickoff_utc",
            (competition, year, now),
        )
    ]
    table = []
    now_table = standings(teams, played)
    for i, t in enumerate(res.teams):
        row = {
            "team": names[t],
            **now_table[t],
            "points": int(res.current_points[i]),
            "xpts": float(res.expected_points[i]),
        }
        for key, places in rules["places"].items():
            row[key] = float(res.prob(places)[i])
        table.append(row)
    order = np.argsort(-res.expected_points)
    return {
        "season": year,
        "played": len(played),
        "remaining": len(remaining),
        "table": [table[i] for i in order],
        "positions": res.position_probs[order].tolist(),
        "places": list(rules["places"]),
        "generic_rules": competition != 203,
        "teams": {t: names[t] for t in teams},
        "fixtures": upcoming_pairs,  # takvimi bilinen kalan maclar (sabitleme icin)
        "pinned": len(pins),
    }


def refresh_predictions(conn: sqlite3.Connection, hours: int = 48, *, match_id: int | None = None) -> dict:
    """Yaklasan maclarin tahminlerini gunceller; baslamis maclarinkini kilitler (CLAUDE.md 0.3).

    Kilitli satir veritabani tetikleyicisiyle korunur: mac basladiktan sonra degistirilemez/silinemez.
    """
    now = datetime.now(UTC).isoformat(timespec="seconds")
    locked = conn.execute(
        "UPDATE predictions SET locked = 1 WHERE locked = 0 AND match_id IN"
        " (SELECT id FROM matches WHERE kickoff_utc <= ?)",
        (now,),
    ).rowcount
    seed = config.settings()["simulation"]["seed"]
    n = 0
    conn.commit()
    for m in upcoming(conn, hours=hours, limit=2000, match_id=match_id):
        if conn.execute("SELECT 1 FROM predictions WHERE match_id=? AND locked=1", (m["id"],)).fetchone():
            continue
        p, lu = predict_full(conn, m["home_team_id"], m["away_team_id"], m["kickoff_utc"], match_id=m["id"])
        k = analyse(p, "league")["markets"]
        now = datetime.now(UTC).isoformat(timespec="seconds")
        if now >= m["kickoff_utc"]:
            continue
        tier = max(p.tiers["home"][0], p.tiers["away"][0], key="ABCM".index)  # zayif olan belirler
        values = (
            p.model_version,
            now,
            seed,
            p.lambda_home,
            p.lambda_away,
            k["1x2"]["1"],
            k["1x2"]["X"],
            k["1x2"]["2"],
            k["over_under"]["2.5"]["ust"],
            k["btts"]["var"],
            json.dumps(_jsonable(k["top_scores"][:10])),
            tier,
            json.dumps(_jsonable(lu)),
            p.rho,
        )
        cur = conn.execute(
            "UPDATE predictions SET model_version = ?, created_at_utc = ?, seed = ?, lambda_home = ?,"
            " lambda_away = ?, p_home = ?, p_draw = ?, p_away = ?, p_over25 = ?, p_btts = ?, scores_json = ?,"
            " data_tier = ?, lineup_json = ?, rho = ? WHERE match_id = ? AND locked = 0",
            (*values, m["id"]),
        )
        if cur.rowcount == 0:
            conn.execute(
                "INSERT INTO predictions (model_version, created_at_utc, seed, lambda_home, lambda_away,"
                " p_home, p_draw, p_away, p_over25, p_btts, scores_json, data_tier, lineup_json, rho,"
                " match_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, m["id"]),
            )
        signature = _match_fingerprint(conn, m["id"], m["kickoff_utc"], "league", p, lu)
        prev = conn.execute(
            "SELECT signature,p_home,p_draw,p_away FROM forecast_history WHERE match_id=?"
            " ORDER BY id DESC LIMIT 1",
            (m["id"],),
        ).fetchone()
        probs = tuple(k["1x2"][key] for key in ("1", "X", "2"))
        if prev is None or tuple(prev) != (signature, *probs):
            conn.execute(
                "INSERT INTO forecast_history(match_id,at_utc,kickoff_utc,model_version,"
                "p_home,p_draw,p_away,source_home,source_away,blended,signature)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    m["id"],
                    now,
                    m["kickoff_utc"],
                    p.model_version,
                    *probs,
                    lu["sources"]["home"],
                    lu["sources"]["away"],
                    int(bool((lu.get("market_blend") or {}).get("applied"))),
                    signature,
                ),
            )
        n += 1
        conn.commit()
    return {"updated": n, "locked": locked}


def prediction_log(conn: sqlite3.Connection) -> list[dict]:
    """Kilitli tahminler + gercek sonuc + varsa kapanis orani (Pinnacle, Shin)."""
    rows = conn.execute(
        "SELECT p.match_id, m.kickoff_utc, l.name AS league, m.home_team_id, m.away_team_id, m.home_goals,"
        " m.away_goals, p.p_home, p.p_draw, p.p_away, p.p_over25, p.model_version, p.data_tier,"
        " m.status, p.created_at_utc, p.lineup_json, p.lambda_home, p.lambda_away, p.rho,"
        " m.competition, m.round,"
        " (SELECT national FROM teams WHERE id = m.home_team_id) AS national"
        " FROM predictions p"
        " JOIN matches m ON m.id = p.match_id LEFT JOIN leagues l ON l.id = m.competition"
        " WHERE p.locked = 1 ORDER BY m.kickoff_utc"
    ).fetchall()
    from matchsim.eval import metrics

    tmap = teams_info_bulk(conn, [t for r in rows for t in (r["home_team_id"], r["away_team_id"])])
    out = []
    for r in rows:
        d = dict(r)
        lu = json.loads(d.pop("lineup_json") or "{}") or {}
        d["hybrid"] = bool((lu.get("market_blend") or {}).get("applied"))
        d["official"] = sum(v == "Resmi 11" for v in (lu.get("sources") or {}).values())
        d["kind"] = (
            "Milli maç"
            if r["national"]
            else "Lig içi"
            if r["competition"] not in UEFA_NAMES
            else "Ligler arası (lig aşaması)"
            if (r["round"] or "").startswith("League Stage")
            else "Eleme"
        )
        d["home"], d["away"] = (
            tmap[r["home_team_id"]]["name"],
            tmap[r["away_team_id"]]["name"],
        )
        if r["home_goals"] is not None:
            o = 0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2
            d["rps"] = metrics.rps([r["p_home"], r["p_draw"], r["p_away"]], o)
            odds = dict(
                conn.execute(
                    # kapanis orani varsa o, yoksa maca en yakin alinan Pinnacle orani (The Odds API)
                    "SELECT outcome, price FROM odds WHERE match_id = ? AND bookmaker = 'Pinnacle'"
                    " AND market = '1x2' AND minutes_before_kickoff = (SELECT min(minutes_before_kickoff)"
                    " FROM odds WHERE match_id = ? AND bookmaker = 'Pinnacle' AND market = '1x2'"
                    " AND minutes_before_kickoff >= 0)",
                    (r["match_id"], r["match_id"]),
                ).fetchall()
            )
            if all(odds.get(key) for key in ("Home", "Draw", "Away")):
                d["market_rps"] = metrics.rps(analytic.shin([odds["Home"], odds["Draw"], odds["Away"]]), o)
        out.append(d)
    return out


def retrospective_log(conn: sqlite3.Connection) -> list[dict]:
    """Mac basladiktan sonra sizintisiz calistirilan geriye donuk simulasyonlar (dondurulmuslerden ayri)."""
    from matchsim.eval import metrics

    rows = conn.execute(
        "SELECT s.id, s.match_id, s.result_json, m.kickoff_utc, l.name AS league,"
        " th.name AS home, ta.name AS away, m.home_goals, m.away_goals"
        " FROM simulations s"
        " JOIN matches m ON m.id = s.match_id"
        " JOIN teams th ON th.id = m.home_team_id"
        " JOIN teams ta ON ta.id = m.away_team_id"
        " LEFT JOIN leagues l ON l.id = m.competition"
        " WHERE s.retrospective = 1 AND s.match_id IS NOT NULL AND m.home_goals IS NOT NULL"
        " ORDER BY m.kickoff_utc, s.id DESC"
    ).fetchall()
    seen: set[int] = set()
    out: list[dict] = []
    for r in rows:
        if r["match_id"] in seen:
            continue
        seen.add(r["match_id"])
        res = json.loads(r["result_json"])
        k = res["markets"]["1x2"]
        o = 0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2
        tier = max(res["tiers"]["home"][0], res["tiers"]["away"][0], key="ABCM".index)
        out.append(
            {
                "sim_id": r["id"],
                "match_id": r["match_id"],
                "kickoff_utc": r["kickoff_utc"],
                "league": r["league"],
                "home": r["home"],
                "away": r["away"],
                "home_goals": r["home_goals"],
                "away_goals": r["away_goals"],
                "p_home": k["1"],
                "p_draw": k["X"],
                "p_away": k["2"],
                "lambda_home": res["lambda_home"],
                "lambda_away": res["lambda_away"],
                "rho": res["rho"],
                "data_tier": tier,
                "rps": metrics.rps([k["1"], k["X"], k["2"]], o),
            }
        )
    return out


def market_probs(
    conn: sqlite3.Connection, match_id: int | None, before_utc: str | None = None
) -> dict | None:
    """Maca en yakin mac oncesi oran (Pinnacle, yoksa ortalama), Shin ile marjdan arindirilmis olasilik."""
    if match_id is None:
        return None
    time_cond = " AND (captured_at_utc IS NULL OR captured_at_utc <= ?)" if before_utc else ""
    t_args = (before_utc,) if before_utc else ()
    for book in ("Pinnacle", "Ortalama"):
        out = {}
        for market, names in (("1x2", ("Home", "Draw", "Away")), ("ou", ("Over 2.5", "Under 2.5"))):
            rows = dict(
                conn.execute(
                    "SELECT outcome, price FROM odds WHERE match_id = ? AND bookmaker = ? AND market = ?"
                    f"{time_cond}"
                    " AND minutes_before_kickoff = (SELECT min(minutes_before_kickoff) FROM odds"
                    " WHERE match_id = ? AND bookmaker = ? AND market = ? AND minutes_before_kickoff >= 0"
                    f"{time_cond})",
                    (match_id, book, market, *t_args, match_id, book, market, *t_args),
                ).fetchall()
            )
            if all(n in rows for n in names):
                out[market] = analytic.shin([rows[n] for n in names])
        if "1x2" in out:
            when = conn.execute(
                "SELECT max(captured_at_utc) FROM odds WHERE match_id = ? AND bookmaker = ?" + time_cond,
                (match_id, book, *t_args),
            ).fetchone()[0]
            return {"bookmaker": book, "captured_utc": when, **out}
    return None


UEFA_NAMES = {2: "Şampiyonlar Ligi", 3: "Avrupa Ligi", 848: "Konferans Ligi"}


def tournament_outlook(
    conn: sqlite3.Connection,
    competition: int,
    as_of: str | None = None,
    n: int | None = None,
    season: int | None = None,
) -> dict | None:
    """UEFA turnuvasinin son sezonu: lig asamasi + eleme. as_of: bu andan sonraki her sey simule edilir."""
    from pathlib import Path

    import yaml

    from matchsim.model.lambdas import pair_matrix
    from matchsim.sim import tournament

    as_of = as_of or datetime.now(UTC).isoformat(timespec="seconds")
    year = (
        season
        or conn.execute(
            "SELECT max(season) FROM matches WHERE competition = ? AND round LIKE 'League Stage%'",
            (competition,),
        ).fetchone()[0]
    )
    if year is None:
        return None
    rows = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals, kickoff_utc FROM matches"
        " WHERE competition = ? AND season = ? AND round LIKE 'League Stage%'",
        (competition, year),
    ).fetchall()
    snap = conn.execute(
        "SELECT team_id, points, goals_for, goals_against, wins, played, captured_utc FROM standings_base"
        " WHERE competition = ? AND season = ?",
        (competition, year),
    ).fetchall()
    base, base_games = {}, 0
    if snap and snap[0][6][:10] <= as_of[:10]:  # elle girilen tablo (gun bazinda)
        base = {r[0]: tuple(r[1:5]) for r in snap}
        base_games = sum(r[5] for r in snap) // 2
        rows = [r for r in rows if r[4] >= snap[0][6]]
    all_teams = sorted({r[0] for r in rows} | {r[1] for r in rows} | set(base))
    rules = yaml.safe_load(
        Path(config.ROOT / "config" / "seasons" / "uefa_2026.yaml").read_text(encoding="utf-8")
    )
    lp = rules["league_phase"]
    needed = int(lp["teams"])
    trimmed = 0
    if len(all_teams) < needed:  # sonucu olmayan turnuva (ör. AL ucretsiz kaynaklarda): tablo eksik
        return {"too_few_teams": len(all_teams), "needed": needed}
    if len(all_teams) > needed:
        counts: dict[int, int] = {t: 0 for t in all_teams}
        for r in rows:
            counts[r[0]] = counts.get(r[0], 0) + 1
            counts[r[1]] = counts.get(r[1], 0) + 1
        ranked = sorted(all_teams, key=lambda t: (t in base, counts.get(t, 0), -t), reverse=True)
        teams = sorted(ranked[:needed])
        keep_set = set(teams)
        trimmed = len(all_teams) - len(teams)
        rows = [r for r in rows if r[0] in keep_set and r[1] in keep_set]
        base = {t: v for t, v in base.items() if t in keep_set}
    else:
        teams = all_teams
    played = [tuple(r[:4]) for r in rows if r[2] is not None and r[4] < as_of]
    remaining = [(r[0], r[1]) for r in rows if r[2] is None or r[4] >= as_of]
    lam = pair_matrix(conn, teams, as_of)
    lam = {k: (v[0], v[1]) for k, v in lam.items()}
    cfg = config.settings()["simulation"]
    res = tournament.simulate(teams, played, remaining, lam, n or cfg["n_season"], cfg["seed"], rules, base)
    names = {t: info["name"] for t, info in teams_info_bulk(conn, teams).items()}
    now_table = standings(teams, played, base, {r[0]: r[5] for r in snap} if base else None)
    table = [
        {
            "team": names[t],
            **now_table[t],
            "points": int(res.current_points[i]),
            "xpts": float(res.expected_points[i]),
            **{k: float(v[i]) for k, v in res.probs.items()},
        }
        for i, t in enumerate(res.teams)
    ]
    table.sort(key=lambda r: r["rank"])
    return {
        "competition": competition,
        "season": year,
        "played": len(played) + base_games,
        "remaining": len(remaining),
        "manual_table": snap[0][6] if base else None,
        "missing_games": rules["league_phase"]["teams"]
        * lp.get("matches_per_team_by_competition", {}).get(competition, lp["matches_per_team"])
        // 2
        - len(played)
        - base_games
        - len(remaining),
        "as_of": as_of,
        "table": table,
        "complete_teams": len(teams) == rules["league_phase"]["teams"],
        "trimmed_teams": trimmed,
        "bracket_verified": rules.get("bracket_verified", False),
    }


STANDING_LINE = re.compile(
    r"^\s*(?:\d+[.)]?\s+)?(?P<name>.+?)\s+(?P<p>\d+)\s+(?P<w>\d+)\s+(?P<d>\d+)\s+(?P<l>\d+)"
    r"\s+(?P<gf>\d+)\s*[:\-]\s*(?P<ga>\d+)\s+(?P<pts>\d+)\s*$"
)


def parse_standings(text: str) -> tuple[list[dict], list[str]]:
    """'sira takim O G B M atilan:yenilen puan' satirlari. Donen: (satirlar, okunamayan/tutarsiz satirlar)."""
    rows, bad = [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = STANDING_LINE.match(line)
        if not m:
            bad.append(line.strip())
            continue
        r = {k: (v.strip() if k == "name" else int(v)) for k, v in m.groupdict().items()}
        if r["p"] != r["w"] + r["d"] + r["l"] or r["pts"] != 3 * r["w"] + r["d"]:
            bad.append(line.strip())  # oynanan = G+B+M ve puan = 3G+B olmali
            continue
        rows.append(r)
    return rows, bad


def save_standings(conn: sqlite3.Connection, competition: int, season: int, text: str, captured: str) -> dict:
    """Elle girilen puan durumunu kaydeder. Takim adi once bu turnuvanin takimlariyla eslenir.

    Eslesmeyen ad yeni takim olur (gecmisi olmadigi icin gucu kaba tahmindir) ve raporda listelenir.
    """
    from matchsim.ingest.free_sources import _resolve_team

    rows, bad = parse_standings(text)
    if bad:
        return {"saved": 0, "bad": bad, "new_teams": []}
    pool = [
        t
        for r in conn.execute(
            "SELECT home_team_id, away_team_id FROM matches WHERE competition = ? AND season = ?",
            (competition, season),
        )
        for t in r
    ]
    new = []
    conn.execute("DELETE FROM standings_base WHERE competition = ? AND season = ?", (competition, season))
    for r in rows:
        tid = _resolve_team(conn, r["name"], pool, source="standings") or _resolve_team(
            conn, r["name"], source="standings"
        )
        if tid is None:
            tid = conn.execute("INSERT INTO teams (name) VALUES (?)", (r["name"],)).lastrowid
            aliases.add(conn, tid, "standings", r["name"])
            new.append(r["name"])
        conn.execute(
            "INSERT INTO standings_base (competition, season, team_id, played, wins, draws, losses,"
            " goals_for, goals_against, points, captured_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (competition, season, tid, r["p"], r["w"], r["d"], r["l"], r["gf"], r["ga"], r["pts"], captured),
        )
    conn.commit()
    return {"saved": len(rows), "bad": [], "new_teams": new}


def prediction_log_health(conn: sqlite3.Connection, days: int = 14) -> dict:
    """Faz 3 kapisi: tahmin gunlugu son `days` gunde kesintisiz calisti mi?

    Gun basina: baslamis mac sayisi ve maclardan once kilitlenmis tahmini olanlar. Kapsam, tahmin isinin
    yaklasan maclar listesiyle ayni (toplayicinin bildigi maclar).
    """
    now = datetime.now(UTC)
    start = (now - timedelta(days=days)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT substr(m.kickoff_utc, 1, 10) AS day, count(*) AS n,"
        " sum(EXISTS (SELECT 1 FROM predictions p WHERE p.match_id = m.id AND p.locked = 1)) AS done"
        " FROM matches m WHERE m.kickoff_utc >= ? AND m.kickoff_utc <= ? AND m.source != 'intl'"
        " GROUP BY day ORDER BY day",
        (start, now.isoformat(timespec="seconds")),
    ).fetchall()
    first = conn.execute(
        "SELECT min(m.kickoff_utc) FROM predictions p JOIN matches m ON m.id = p.match_id WHERE p.locked = 1"
    ).fetchone()[0]
    total, done = sum(r["n"] for r in rows), sum(r["done"] for r in rows)
    span = (now - datetime.fromisoformat(first)).days if first else 0
    gaps = [r["day"] for r in rows if r["n"] and not r["done"]]
    return {
        "days": [(r["day"], r["n"], r["done"]) for r in rows],
        "coverage": done / total if total else 0.0,
        "span_days": span,
        "gap_days": gaps,
        "passed": span >= days and total > 0 and done / total >= 0.9 and not gaps,
    }
