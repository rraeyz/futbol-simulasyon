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


def records(conn: sqlite3.Connection, league: int, start: str, end: str) -> list[dict]:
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
            values = values or player_value.player_values(conn, cutoff)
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
    conn: sqlite3.Connection, league: int, tune: tuple[str, str], test: tuple[str, str], write: bool = True
) -> dict:
    train, held = records(conn, league, *tune), records(conn, league, *test)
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
