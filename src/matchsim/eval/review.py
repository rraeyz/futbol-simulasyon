"""Mac sonrasi karsilastirma: tahmin ile gercek sonuc yan yana (tek mac icin).

Toplu performans (kalibrasyon, kumulatif RPS) Performans sayfasinda; burada tek macin ozeti uretilir:
1-X-2'de gercek sonuca verilen olasilik ve RPS, Alt/Ust 2.5 ve KG isabeti, gercek skorun modeldeki
olasiligi ve sirasi, beklenen gol ile atilan gol farki.
"""

from matchsim.eval import metrics

OUTCOME = ("1", "X", "2")
OUTCOME_TEXT = {"1": "ev sahibi kazandı", "X": "beraberlik", "2": "deplasman kazandı"}


def _num(x: float, digits: int, sign: str = "") -> str:
    return f"{x:{sign}.{digits}f}".replace(".", ",")


def _pct(p: float) -> str:
    return f"%{p * 100:.0f}"


def review(
    p1x2: dict,
    hg: int,
    ag: int,
    p_over25: float | None = None,
    p_btts: float | None = None,
    exp_goals: tuple[float, float] | None = None,
    matrix: list | None = None,
    top_scores: list | None = None,
) -> dict:
    """p1x2: {'1','X','2'}; matrix (tam skor matrisi) ya da top_scores [(ev, dep, olasilik)]."""
    o = 0 if hg > ag else 1 if hg == ag else 2
    probs = [p1x2["1"], p1x2["X"], p1x2["2"]]
    fav = max(range(3), key=lambda i: probs[i])
    out = {
        "score": (hg, ag),
        "outcome": OUTCOME[o],
        "p_outcome": probs[o],
        "favorite": OUTCOME[fav],
        "favorite_hit": fav == o,
        "rps": metrics.rps(probs, o),
        "rps_naive": metrics.rps([1 / 3] * 3, o),
    }
    over = hg + ag > 2
    if p_over25 is not None:
        out["over25"] = {
            "actual": over,
            "p": p_over25 if over else 1 - p_over25,
            "hit": (p_over25 > 0.5) == over,
        }
    btts = hg > 0 and ag > 0
    if p_btts is not None:
        out["btts"] = {"actual": btts, "p": p_btts if btts else 1 - p_btts, "hit": (p_btts > 0.5) == btts}
    scores = []
    if matrix is not None:
        scores = [(i, j, p) for i, row in enumerate(matrix) for j, p in enumerate(row)]
    elif top_scores:
        scores = [tuple(s) for s in top_scores]
    if scores:
        ranked = sorted(scores, key=lambda s: -s[2])
        rank = next((k + 1 for k, s in enumerate(ranked) if (s[0], s[1]) == (hg, ag)), None)
        prob = next((s[2] for s in scores if (s[0], s[1]) == (hg, ag)), None)
        out["exact"] = {"rank": rank, "p": prob, "top": tuple(ranked[0][:2])}
    if exp_goals:
        out["goals_diff"] = (hg - exp_goals[0], ag - exp_goals[1])
    out["lines"] = _lines(out)
    return out


def _lines(r: dict) -> list[str]:
    """Kisa, sayilari bagli Turkce ozet (sablon; dil modeli yok)."""
    o = r["outcome"]
    first = (
        f"Model favoriyi doğru bildi: {OUTCOME_TEXT[o]} ({_pct(r['p_outcome'])})."
        if r["favorite_hit"]
        else f"Sonuç modelin favorisi değildi: {OUTCOME_TEXT[o]} ({_pct(r['p_outcome'])} verilmişti)."
    )
    out = [first]
    rps_val = float(r["rps"])
    grade = (
        "mükemmel"
        if rps_val <= 0.10
        else "iyi"
        if rps_val <= 0.18
        else "orta"
        if rps_val <= 0.25
        else "zayıf"
    )
    out.append(f"RPS {_num(rps_val, 3)} ({grade}; genel referans 0,222, küçük daha iyi).")
    if "over25" in r:
        x = r["over25"]
        side = "Üst" if x["actual"] else "Alt"
        out.append(
            f"2.5 {side} geldi; model buna {_pct(x['p'])} vermişti ({'isabet' if x['hit'] else 'ıska'})."
        )
    if "btts" in r:
        x = r["btts"]
        side = "Var" if x["actual"] else "Yok"
        out.append(
            f"KG {side} geldi; model buna {_pct(x['p'])} vermişti ({'isabet' if x['hit'] else 'ıska'})."
        )
    if r.get("exact") and r["exact"]["rank"]:
        e = r["exact"]
        hg, ag = r["score"]
        out.append(f"{hg}-{ag} skoru modelin {e['rank']}. en olası skoruydu ({_pct(e['p'])}).")
    if "goals_diff" in r:
        dh, da = r["goals_diff"]
        out.append(f"Atılan gol beklenenden: ev {_num(dh, 1, '+')}, deplasman {_num(da, 1, '+')}.")
    return out
