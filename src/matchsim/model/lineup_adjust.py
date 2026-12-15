"""Kadro duzeltmesi (Delta kadro): bugunku 11'in endeksi - referans 11'in endeksi -> lambda carpani.

log lambda_ev  += b_r * dR_ev + b_a * dA_ev - b_rd * dR_dep - b_gk * dG_dep
log lambda_dep += b_r * dR_dep + b_a * dA_dep - b_rd * dR_ev - b_gk * dG_ev

Katsayilar gecmis maclardan ogrenilir (eval/lineup_calibration.py) ve config/lineup_coefficients.yaml
dosyasina yazilir; dosya yoksa ya da katman testte skoru iyilestirmediyse hepsi 0'dir (etki yok).
"""

from pathlib import Path

import numpy as np
import yaml

from matchsim import config
from matchsim.features import player_value

FEATURES = ("r_att", "a_att", "r_def", "gk")
MAX_LOG = 0.20  # log-lambda duzeltme siniri (~%22 ust/alt sinir; az veride asiri sicramayi onler)
EST_XI_SCALE = 0.5  # Tahmini 11 belirsizligi nedeniyle delta daraltma katsayisi
COEF_PATH = Path(config.ROOT / "config" / "lineup_coefficients.yaml")


def auto_path() -> Path:
    """Gece kendiliginden yapilan ablasyonun sonucu (kullanici verisiyle; programla gelen dosyadan once)."""
    return config.DATA_DIR / "kadro_katmani.yaml"


def _active() -> dict:
    for path in (auto_path(), COEF_PATH):
        if path.exists():
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {}


def coefficients() -> dict:
    data = _active()
    if data.get("enabled"):
        return {k: float(data["beta"].get(k, 0.0)) for k in FEATURES}
    return dict.fromkeys(FEATURES, 0.0)


def values(conn, before_utc: str, team_ids=None):
    """Oyuncu degerleri: ablasyonun sectigi yontem (mac puani ya da RAPM)."""
    if _active().get("method") == "rapm":
        from matchsim.features import rapm

        return rapm.values(conn, before_utc, team_ids)
    return player_value.player_values(conn, before_utc, team_ids)


def delta(conn, values, team_id: int, xi_players, before_utc: str) -> np.ndarray | None:
    """[dR, dA, dG]; referans 11 hesaplanamazsa (kadro verisi yok) None."""
    ref = player_value.reference_index(conn, values, team_id, before_utc)
    if ref is None or len(xi_players) != 11:
        return None
    return player_value.index(values, xi_players) - ref


def features(d_own: np.ndarray, d_opp: np.ndarray) -> np.ndarray:
    """Bir takimin gol beklentisi icin ozellikler (FEATURES sirasiyla)."""
    return np.array([d_own[0], d_own[1], -d_opp[0], -d_opp[2]])


def adjust(
    lh: float,
    la: float,
    d_home,
    d_away,
    beta: dict | None = None,
    max_log: float = MAX_LOG,
) -> tuple[float, float, list]:
    """Duzeltilmis lambdalar ve gol cinsinden katki dokumu."""
    beta = beta or coefficients()
    if d_home is None or d_away is None or not any(beta.values()):
        return lh, la, []
    b = np.array([beta[k] for k in FEATURES])
    mh = float(np.exp(np.clip(features(d_home, d_away) @ b, -max_log, max_log)))
    ma = float(np.exp(np.clip(features(d_away, d_home) @ b, -max_log, max_log)))
    return lh * mh, la * ma, [("Kadro (ev)", lh * mh - lh), ("Kadro (deplasman)", la * ma - la)]


def late_xi(values, xi, bench, k: int = 3) -> list:
    """55-75. dakika: en iyi k yedek, kendi mevkisindeki en zayif ilk 11 oyuncusunun yerine (daha iyiyse)."""
    xi, n = list(xi), 0
    for b in sorted(bench, key=lambda b: -values.r(*b)):
        same = [x for x in xi if x[1] == b[1] and x[1] != "GK"]
        worst = min(same, key=lambda x: values.r(*x), default=None)
        if worst and values.r(*b) > values.r(*worst) and n < k:
            xi[xi.index(worst)], n = b, n + 1
    return xi


def sub_multipliers(
    values,
    xi: dict,
    bench: dict,
    beta: dict | None = None,
    max_log: float = MAX_LOG,
) -> tuple[float, float]:
    """Degisiklik sonrasi lambda carpanlari; toplam gol seviyesi korunur (her zamanki degisiklikler
    lambda'nin icinde), yalnizca kulubesi daha derin takim one gecer."""
    beta = beta or coefficients()
    if not any(beta.values()) or any(len(xi.get(s, [])) != 11 or not bench.get(s) for s in ("home", "away")):
        return 1.0, 1.0
    b = np.array([beta[k] for k in FEATURES])
    d = {
        s: player_value.index(values, late_xi(values, xi[s], bench[s])) - player_value.index(values, xi[s])
        for s in ("home", "away")
    }
    mh = float(np.exp(np.clip(features(d["home"], d["away"]) @ b, -max_log, max_log)))
    ma = float(np.exp(np.clip(features(d["away"], d["home"]) @ b, -max_log, max_log)))
    g = np.sqrt(mh * ma)
    return mh / g, ma / g


def explain_lineup(conn, values, team_id: int, xi_players: list[tuple[int, str]], before_utc: str) -> dict:
    """'Bu 11 olasiligi neden degistirdi?' Oyuncu oyuncu referans 11'e gore katki dokumu."""
    if not xi_players:
        return {"delta": None, "players": []}
    ref = player_value.reference_index(conn, values, team_id, before_utc)
    beta = coefficients()
    pos_avg = {}
    for pos in ("GK", "DF", "MF", "FW"):
        pos_avg[pos] = np.array(
            [
                values.r(-1, pos),
                values.a(-1, pos),
                values.r(-1, "GK") if pos == "GK" else 0.0,
            ]
        )
    names = {}
    pids = [int(pid) for pid, _ in xi_players if pid is not None]
    if pids:
        ph = ",".join("?" * len(pids))
        names = {
            r[0]: r[1]
            for r in conn.execute(f"SELECT id, name FROM players WHERE id IN ({ph})", pids).fetchall()
        }
    rows = []
    for pid, pos in xi_players:
        r_val = float(values.r(pid, pos))
        a_val = float(values.a(pid, pos))
        g_val = float(values.r(pid, "GK")) if pos == "GK" else 0.0
        base = pos_avg.get(pos, pos_avg["MF"])
        diff_r = r_val - float(base[0])
        diff_a = a_val - float(base[1])
        diff_g = g_val - float(base[2])
        impact = (
            beta["r_att"] * diff_r + beta["a_att"] * diff_a + beta["gk"] * diff_g
            if any(beta.values())
            else (diff_r + diff_a + diff_g)
        )
        rows.append(
            {
                "player_id": pid,
                "name": names.get(pid, f"#{pid}"),
                "position": pos,
                "rating": round(r_val, 3),
                "attack": round(a_val, 3),
                "gk": round(g_val, 3) if pos == "GK" else None,
                "diff_pos": round(diff_r + diff_a + diff_g, 3),
                "impact": round(float(impact), 4),
            }
        )
    rows.sort(key=lambda r: -abs(r["diff_pos"]))
    d_team = (
        player_value.index(values, xi_players) - ref
        if (ref is not None and len(xi_players) == 11)
        else None
    )
    return {
        "delta": d_team.tolist() if d_team is not None else None,
        "applied": bool(any(beta.values()) and d_team is not None),
        "players": rows,
    }
