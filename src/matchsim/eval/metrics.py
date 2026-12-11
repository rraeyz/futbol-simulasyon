"""Olasilik skorlari. outcome: 0 = ev, 1 = beraberlik, 2 = deplasman."""

import numpy as np


def rps(p, outcome: int) -> float:
    """Ranked Probability Score (1-X-2 sirali sonuc); dusuk iyi."""
    cum_p = np.cumsum(p)[:2]
    cum_o = np.cumsum(np.eye(3)[outcome])[:2]
    return float(((cum_p - cum_o) ** 2).sum() / 2)


def log_loss(p, outcome: int) -> float:
    return float(-np.log(max(p[outcome], 1e-12)))


def brier(p_event: float, happened: bool) -> float:
    return float((p_event - happened) ** 2)


def calibration(probs, hits, bins: int = 10) -> list[tuple[float, float, int]]:
    """(ortalama tahmin, gerceklesme orani, mac sayisi) dilimleri: '%60 dediklerimizin %60'i oldu mu?'"""
    probs, hits = np.asarray(probs), np.asarray(hits, float)
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (probs >= lo) & (probs < hi if hi < 1 else probs <= hi)
        if m.any():
            out.append((float(probs[m].mean()), float(hits[m].mean()), int(m.sum())))
    return out
