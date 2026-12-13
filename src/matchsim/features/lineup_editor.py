"""Kadro editoru mantigi (Bolum 8): dizilis yuvalari, 11 kontrolu, metinden 11 eslestirme.

Arayuzden bagimsizdir; Streamlit sayfasi yalnizca bunlari cagirir.
"""

import difflib
import re
import sqlite3
import unicodedata

from matchsim.db.aliases import TR_MAP

FORMATIONS = ("4-2-3-1", "4-3-3", "4-4-2", "4-1-4-1", "3-5-2", "3-4-3", "5-3-2", "4-5-1", "3-4-2-1", "5-4-1")
ROW_NAMES = {"GK": "Kaleci", "DF": "Defans", "MF": "Orta saha", "FW": "Forvet"}
ACCEPT, AMBIGUOUS_GAP = 0.80, 0.04


def slots(formation: str) -> list[dict]:
    """Yuvalar: [{'position', 'grid'}]; grid 'satir:sutun' (saha cizimiyle ayni bicim)."""
    rows = [int(n) for n in formation.split("-")]
    out = [{"position": "GK", "grid": "1:1"}]
    for i, n in enumerate(rows):
        pos = "DF" if i == 0 else "FW" if i == len(rows) - 1 else "MF"
        out += [{"position": pos, "grid": f"{i + 2}:{c + 1}"} for c in range(n)]
    return out


def squad(conn: sqlite3.Connection, team_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id AS player_id, api_id, name, position FROM players WHERE team_id = ?"
        " ORDER BY position, name",
        (team_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def check(
    chosen: list[dict | None], unavailable: dict[int, str] | None = None
) -> tuple[list[str], list[str]]:
    """(hatalar, uyarilar). Hata varsa simulasyon yapilmaz: tam 1 kaleci + 10 saha oyuncusu, tekrar yok."""
    errors, warnings = [], []
    picked = [p for p in chosen if p]
    if len(picked) != 11:
        errors.append(f"11 oyuncu seçilmeli ({len(picked)} seçili).")
    ids = [p["player_id"] for p in picked]
    dup = {p["name"] for p in picked if ids.count(p["player_id"]) > 1}
    if dup:
        errors.append("Aynı oyuncu iki kez seçilmiş: " + ", ".join(sorted(dup)) + ".")
    gk = sum(p.get("position") == "GK" for p in picked)
    if gk != 1:
        errors.append(f"Tam 1 kaleci olmalı ({gk} kaleci seçili).")
    out = [
        f"{p['name']} ({unavailable[p['player_id']] or 'eksik'})"
        for p in picked
        if p["player_id"] in (unavailable or {})
    ]
    if out:
        warnings.append("Eksik listesindeki oyuncu seçildi: " + ", ".join(out) + ".")
    return errors, warnings


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.translate(TR_MAP)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def _score(text: str, name: str) -> float:
    a, b = _norm(text).split(), _norm(name).split()
    if not a or not b:
        return 0.0
    r = lambda x, y: difflib.SequenceMatcher(None, x, y).ratio()  # noqa: E731
    full = r(" ".join(a), " ".join(b))
    last = r(a[-1], b[-1])  # "Icardi" ~ "M. Icardi"
    # On-ad kisaltmasi <-> tam ad eslesmesi: 'A. Bardakci' ~ 'Abdülkerim Bardakcı'
    initial_bonus = 0.0
    if len(a) >= 2 and len(b) >= 2 and len(a[-1]) >= 3 and a[-1] == b[-1]:
        if a[0][0] == b[0][0]:
            initial_bonus = 0.99
        else:
            # Ayni soyad ama farkli on-ad bas harfi (or. 'A. Ayew' vs 'J. Ayew') -> yanlis eslesmeyi onle
            last = min(last, 0.72)
    words = min(max(r(x, y) for y in b) for x in a)  # "Barış Alper" ~ "Barış Alper Yılmaz"
    return max(full, initial_bonus, 0.97 * last, 0.95 * words if words >= 0.85 else 0.0)


def match_text(text: str, players: list[dict]) -> list[dict]:
    """Yapistirilan isimleri yalnizca takimin kadrosuna karsi eslestirir; tahminle doldurmaz.

    Her satir: {'input', 'player' (ya da None), 'score', 'status': 'ok' / 'belirsiz' / 'yok', 'options'}
    """
    names = [n.strip(" .-\t") for n in re.split(r"[\n,;]+", text)]
    names = [re.sub(r"^\d+[\s.)-]*", "", n).strip() for n in names if n.strip(" .-\t")]  # forma no / sira
    out = []
    for n in names:
        ranked = sorted(((_score(n, p["name"]), p) for p in players), key=lambda t: -t[0])
        best = ranked[0] if ranked else (0.0, None)
        row = {
            "input": n,
            "player": None,
            "score": best[0],
            "options": [p for s, p in ranked[:3] if s >= 0.5],
        }
        if best[0] < ACCEPT:
            row["status"] = "yok"
        elif len(ranked) > 1 and ranked[1][0] >= best[0] - AMBIGUOUS_GAP:
            row["status"] = "belirsiz"
        else:
            row |= {"player": best[1], "status": "ok"}
        out.append(row)
    return out
