"""Kadro editoru mantigi (Bolum 8): dizilis yuvalari, 11 kontrolu, metinden 11 eslestirme.

Arayuzden bagimsizdir; Streamlit sayfasi yalnizca bunlari cagirir.
"""

import difflib
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime, timedelta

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


def squad(
    conn: sqlite3.Connection,
    team_id: int,
    *,
    active_days: int = 120,
    include_former: bool = False,
    before_utc: str | None = None,
) -> list[dict]:
    """Takimin oyuncu listesi.

    include_former=False iken yalnizca son `active_days` (varsayilan 120) gunde bu takimda kadroya
    girmis veya sure almis (ve baska takima transfer olup daha yeni maca cikmamis) aktif oyuncular
    dondurulur. Tarihsel kayıtlar yalnızca açıkça istendiğinde listelenir.
    """
    p_cols = {c[1] for c in conn.execute("PRAGMA table_info(players)")}
    photo_sel = ", p.photo_url" if "photo_url" in p_cols else ""
    if include_former or active_days <= 0:
        all_rows = conn.execute(
            f"SELECT p.id AS player_id, p.api_id, p.name, p.position{photo_sel}"
            " FROM players p WHERE p.team_id = ? ORDER BY p.position, p.name",
            (team_id,),
        ).fetchall()
        return [dict(r) for r in all_rows]

    ref = datetime.fromisoformat(before_utc) if before_utc else datetime.now(UTC)
    since = (ref - timedelta(days=active_days)).isoformat(timespec="seconds")
    until = ref.isoformat(timespec="seconds")
    # Once yalnizca bu takimin son active_days gundeki maclari uzerinden aday oyunculari bul (indeksli, <5 ms)
    active_rows = conn.execute(
        f"""
        WITH recent_pids AS (
            SELECT l.player_id, max(m.kickoff_utc) AS last_team_ko
            FROM lineups l
            JOIN matches m ON m.id = l.match_id
            WHERE l.team_id = :team AND :team IN (m.home_team_id,m.away_team_id)
            AND m.kickoff_utc >= :since AND m.kickoff_utc < :until
            GROUP BY l.player_id
            UNION
            SELECT s.player_id, max(m.kickoff_utc) AS last_team_ko
            FROM player_match_stats s
            JOIN matches m ON m.id = s.match_id
            WHERE s.team_id = :team AND :team IN (m.home_team_id,m.away_team_id)
            AND m.kickoff_utc >= :since AND m.kickoff_utc < :until AND s.minutes>0
            GROUP BY s.player_id
        ),
        cand AS (
            SELECT player_id, max(last_team_ko) AS last_team_ko
            FROM recent_pids
            GROUP BY player_id
        )
        SELECT p.id AS player_id,p.api_id,p.name,p.position{photo_sel},p.sportmonks_id,
            c.last_team_ko,
            (SELECT l.number FROM lineups l JOIN matches m ON m.id=l.match_id
             WHERE l.player_id=p.id AND l.team_id=:team AND m.kickoff_utc>=:since
             AND m.kickoff_utc<:until AND l.number>0 ORDER BY m.kickoff_utc DESC LIMIT 1) AS number
        FROM cand c
        JOIN players p ON p.id=c.player_id
        JOIN teams t ON t.id=:team
        WHERE p.position IS NOT NULL
        AND NOT EXISTS (
            SELECT 1 FROM lineups l JOIN matches m ON m.id=l.match_id JOIN teams other ON other.id=l.team_id
            WHERE l.player_id=c.player_id AND l.team_id IN (m.home_team_id,m.away_team_id)
             AND l.team_id!=:team
            AND other.national=t.national
            AND m.kickoff_utc>c.last_team_ko AND m.kickoff_utc<:until
        )
        AND NOT EXISTS (
            SELECT 1 FROM player_match_stats s JOIN matches m ON m.id=s.match_id
            JOIN teams other ON other.id=s.team_id
            WHERE s.player_id=c.player_id AND s.team_id IN (m.home_team_id,m.away_team_id)
             AND s.team_id!=:team
            AND other.national=t.national
            AND s.minutes>0 AND m.kickoff_utc>c.last_team_ko AND m.kickoff_utc<:until
        )
        ORDER BY c.last_team_ko DESC,p.id
        """,
        {"team": team_id, "since": since, "until": until},
    ).fetchall()
    active = []
    for row in active_rows:
        item = dict(row)
        if not any(same_player(item, other) for other in active):
            active.append(item)
    return sorted(active, key=lambda x: (x["position"], x["name"]))


def same_player(a, b):
    """Görünümde kısaltılmış kaynak adını ayıkla. Kalıcı kimlikleri değiştirme."""
    if a["player_id"] == b["player_id"]:
        return True
    for field in ("sportmonks_id", "api_id"):
        if a.get(field) and b.get(field):
            return a[field] == b[field]
    if not a.get("number") or a["number"] != b.get("number") or a["position"] != b["position"]:
        return False
    first, second = sorted((_norm(p["name"]).split() for p in (a, b)), key=lambda x: len(" ".join(x)))
    if first == second:
        return True
    if len(first) != 2 or len(first[0]) != 1 or len(first[1]) < 4 or len(second) < 2:
        return False
    return first[1] in second and any(w != first[1] and w.startswith(first[0]) for w in second)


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
