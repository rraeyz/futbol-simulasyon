"""Kadro katmaninin katsayilarini gecmis maclardan ogrenir (Bolum 5 Katman 2, Bolum 7).

Akis: backtest.run her test macinin temel lambdalarini sizintisiz verir; o macta sahaya cikan
gercek ilk 11'lerden Delta kadro hesaplanir; log lambda = log temel + X @ beta (Poisson, L2 ridge).
Katsayilar ayar sezonunda ogrenilir, ayri test sezonunda RPS ile olculur. Katman yalnizca testte
RPS'i iyilestirirse config/lineup_coefficients.yaml dosyasina 'enabled: true' yazilir.
"""

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np
import yaml
from scipy.optimize import minimize

from matchsim.eval import backtest, metrics
from matchsim.features import player_value
from matchsim.model import lineup_adjust

L2 = 10.0


def fit(X: np.ndarray, offset: np.ndarray, y: np.ndarray, l2: float = L2) -> np.ndarray:
    """Poisson ridge: log mu = offset + X @ b."""

    def f(b):
        eta = offset + X @ b
        mu = np.exp(eta)
        return np.sum(mu - y * eta) + l2 * b @ b, X.T @ (mu - y) + 2 * l2 * b

    return minimize(f, np.zeros(X.shape[1]), jac=True, method="L-BFGS-B").x


def records(conn: sqlite3.Connection, league: int, start: str, end: str, values_fn=None) -> list[dict]:
    """Ilk 11'i iki takim icin de bilinen test maclari: temel lambda + Delta kadro."""
    per: list = []
    backtest.run(conn, league, start, end, per_match=per)
    weeks = defaultdict(list)
    for item in per:
        d = datetime.fromisoformat(item[3])
        weeks[(d - timedelta(days=d.weekday())).date().isoformat()].append(item)
    out = []
    for wk, items in sorted(weeks.items()):
        cutoff = f"{wk}T00:00:00+00:00"  # oyuncu degerleri backtest gibi haftanin basina kadarki veriyle
        values = None
        for mid, h, a, _ko, lh, la, rho, hg, ag in items:
            xh, xa = player_value.match_xi(conn, mid, h), player_value.match_xi(conn, mid, a)
            if xh is None or xa is None:
                continue
            values = values or (values_fn or player_value.player_values)(conn, cutoff)
            dh = lineup_adjust.delta(conn, values, h, xh, cutoff)
            da = lineup_adjust.delta(conn, values, a, xa, cutoff)
            if dh is None or da is None:
                continue
            out.append({"match": mid, "lh": lh, "la": la, "rho": rho, "hg": hg, "ag": ag, "dh": dh, "da": da})
    return out


def design(recs: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    X, off, y = [], [], []
    for r in recs:
        X += [lineup_adjust.features(r["dh"], r["da"]), lineup_adjust.features(r["da"], r["dh"])]
        off += [np.log(r["lh"]), np.log(r["la"])]
        y += [r["hg"], r["ag"]]
    return np.array(X), np.array(off), np.array(y, dtype=float)


def score(recs: list[dict], beta: dict | None) -> float:
    """Ortalama RPS; beta None ise temel model."""
    out = []
    for r in recs:
        lh, la = r["lh"], r["la"]
        if beta:
            lh, la, _ = lineup_adjust.adjust(lh, la, r["dh"], r["da"], beta)
        p, _ = backtest._probs(lh, la, r["rho"])
        o = 0 if r["hg"] > r["ag"] else 1 if r["hg"] == r["ag"] else 2
        out.append(metrics.rps(p, o))
    return float(np.mean(out)) if out else float("nan")


def calibrate(
    conn: sqlite3.Connection,
    league: int,
    tune: tuple[str, str],
    test: tuple[str, str],
    write: bool = True,
    values_fn=None,
) -> dict:
    train, held = records(conn, league, *tune, values_fn), records(conn, league, *test, values_fn)
    rep = {"n_ayar": len(train), "n_test": len(held), "enabled": False}
    if len(train) < 50 or len(held) < 30:
        rep["not"] = "Yeterli kadro verisi yok (ayar en az 50, test en az 30 maç gerekli)."
        return rep
    b = fit(*design(train))
    beta = dict(zip(lineup_adjust.FEATURES, (float(v) for v in b), strict=True))
    rep |= {"beta": beta, "rps_temel": score(held, None), "rps_kadro": score(held, beta)}
    rep["enabled"] = rep["rps_kadro"] < rep["rps_temel"]
    if write:
        body = {
            "enabled": rep["enabled"],
            "beta": {k: round(v, 5) for k, v in beta.items()},
            "olcum": {
                "lig": league,
                "ayar": list(tune),
                "test": list(test),
                "n_ayar": len(train),
                "n_test": len(held),
                "rps_temel": round(rep["rps_temel"], 5),
                "rps_kadro": round(rep["rps_kadro"], 5),
            },
        }
        lineup_adjust.COEF_PATH.write_text(
            "# matchsim calibrate-lineup ile olculdu; enabled yalnizca testte RPS iyilestiyse true.\n"
            + yaml.safe_dump(body, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    return rep


MIN_MATCHES = 80  # ayar 50 + test 30


def auto(conn: sqlite3.Connection) -> dict:
    """Gece: kadro verisi en cok olan ligde ablasyon; mac puani ve RAPM yontemleri ayri olculur.

    Maclar zamana gore ayrilir (ilk 2/3 ayar, son 1/3 test). Katman yalnizca testte temel modelden iyiyse
    acilir; iki yontem de iyiyse dusuk RPS'li olan secilir. Sonuc veri klasorune yazilir (programla gelen
    katsayi dosyasindan once okunur).
    """
    from matchsim.features import rapm

    rows = conn.execute(
        "SELECT m.competition, m.kickoff_utc FROM matches m WHERE m.home_goals IS NOT NULL AND"
        " (SELECT count(DISTINCT team_id) FROM lineups l WHERE l.match_id = m.id AND l.is_starter = 1) = 2"
        " ORDER BY m.kickoff_utc"
    ).fetchall()
    by_league = defaultdict(list)
    for comp, ko in rows:
        by_league[comp].append(ko)
    if not by_league:
        return {"not": "kadro verisi yok"}
    league, dates = max(by_league.items(), key=lambda kv: len(kv[1]))
    if len(dates) < MIN_MATCHES:
        return {"lig": league, "n": len(dates), "not": f"en az {MIN_MATCHES} kadrolu maç gerekli"}
    split = dates[len(dates) * 2 // 3][:10]
    end = (datetime.fromisoformat(dates[-1]) + timedelta(days=1)).date().isoformat()
    tune, test = (dates[0][:10], split), (split, end)
    reps = {
        "rating": calibrate(conn, league, tune, test, write=False),
        "rapm": calibrate(conn, league, tune, test, write=False, values_fn=rapm.values),
    }
    ok = {k: r for k, r in reps.items() if r.get("enabled")}
    method = min(ok, key=lambda k: ok[k]["rps_kadro"]) if ok else None
    best = reps[method] if method else reps["rating"]
    body = {
        "enabled": bool(method),
        "method": method or "rating",
        "beta": {k: round(v, 5) for k, v in best.get("beta", {}).items()},
        "olcum": {
            "lig": league,
            "ayar": list(tune),
            "test": list(test),
            **{
                f"{k}_{m}": round(r[k], 5) if isinstance(r.get(k), float) else r.get(k)
                for m, r in reps.items()
                for k in ("n_ayar", "n_test", "rps_temel", "rps_kadro")
            },
        },
    }
    path = lineup_adjust.auto_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# gece ablasyonu (lineup_calibration.auto); enabled yalnizca testte RPS iyilestiyse true.\n"
        + yaml.safe_dump(body, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return body


def status(conn: sqlite3.Connection, run_if_missing: bool = False) -> dict:
    """Lig bazli cift kadrolu mac birikimi ve son kadro ablasyon olcum ozeti."""
    rows = conn.execute(
        "SELECT m.competition, coalesce(l.name, cast(m.competition AS TEXT)) AS name, count(*) AS n"
        " FROM matches m LEFT JOIN leagues l ON l.id = m.competition"
        " WHERE m.home_goals IS NOT NULL AND"
        " (SELECT count(DISTINCT team_id) FROM lineups lu WHERE lu.match_id = m.id AND lu.is_starter = 1) = 2"
        " GROUP BY m.competition ORDER BY n DESC"
    ).fetchall()
    leagues = [
        {
            "competition": r["competition"],
            "name": r["name"],
            "matches": int(r["n"]),
            "ready": int(r["n"]) >= MIN_MATCHES,
        }
        for r in rows
    ]
    ready = [lg for lg in leagues if lg["ready"]]
    auto_file = lineup_adjust.auto_path()
    if run_if_missing and ready and not auto_file.exists():
        auto(conn)
    saved = None
    source_path = None
    for p in (auto_file, lineup_adjust.COEF_PATH):
        if p.exists():
            try:
                saved = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                source_path = str(p)
                break
            except Exception:
                continue
    return {
        "min_matches": MIN_MATCHES,
        "leagues": leagues,
        "ready_leagues": ready,
        "has_auto_file": auto_file.exists(),
        "enabled": bool(saved and saved.get("enabled")),
        "method": (saved or {}).get("method", "rating"),
        "olcum": (saved or {}).get("olcum") or {},
        "beta": (saved or {}).get("beta") or {},
        "source_path": source_path,
    }
