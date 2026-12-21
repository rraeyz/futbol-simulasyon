"""Olasılıklar ve senaryolar. Veritabanına veya ekrana yazmaz."""

import numpy as np

from matchsim import config
from matchsim.eval import calibration
from matchsim.model.lambdas import Prediction
from matchsim.sim import analytic, montecarlo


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


def prediction_matrix(p: Prediction):
    sd_h, sd_a = analytic.tier_lambda_sd(p.tiers, p.method)
    matrix = analytic.score_matrix_uncertain(p.lambda_home, p.lambda_away, p.rho, sd_h, sd_a)
    return calibration.apply(matrix), sd_h, sd_a


def analyse(p: Prediction, match_type: str) -> dict:
    """Analitik sonuc (aninda): kademe belirsizligi entegre skor matrisi, tum pazarlar, IY/MS, eleme."""
    m, sd_h, sd_a = prediction_matrix(p)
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
