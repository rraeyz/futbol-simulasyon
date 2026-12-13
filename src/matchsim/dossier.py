"""Analiz dosyasi: mac onu yazisinin (dil modeli ya da sablon) dayandigi olgular.

Olasiliklari tekrar etmek yerine yorum yapilabilsin diye takimlarin durumu toplanir: form ve egilim,
gol/xG ortalamalari (sans mi kalite mi), dinlenme, lig sirasi, kullanilan 11, eksikler ve onemleri,
kilit oyuncular, modelin katki dokumu ve piyasayla fark. Hepsi yalniz mactan onceki veriden (sizinti yok).
Sayilar yuvarlanmis halde verilir; yazidaki her sayi bu dosyayla karsilastirilir (preview.check).
"""

import sqlite3
from datetime import datetime, timedelta

from matchsim.features import player_value
from matchsim.features.typical_xi import _unavailable

FORM_N = 6
TREND_N = 10


def _date(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d.%m.%Y")


def _r(x: float | None, d: int = 2) -> float | None:
    return None if x is None else round(float(x), d)


def _games(conn, team_id: int, before: str, n: int, where: str = "1") -> list:
    return conn.execute(
        "SELECT m.kickoff_utc, m.home_team_id, m.away_team_id, m.home_goals, m.away_goals, m.home_xg,"
        " m.away_xg, l.name, t1.name, t2.name FROM matches m LEFT JOIN leagues l ON l.id = m.competition"
        " JOIN teams t1 ON t1.id = m.home_team_id JOIN teams t2 ON t2.id = m.away_team_id"
        f" WHERE ? IN (m.home_team_id, m.away_team_id) AND m.home_goals IS NOT NULL AND m.kickoff_utc < ?"
        f" AND {where} ORDER BY m.kickoff_utc DESC LIMIT ?",
        (team_id, before, n),
    ).fetchall()


def _side(r, team_id):
    home = r[1] == team_id
    gf, ga = (r[3], r[4]) if home else (r[4], r[3])
    xf, xa = (r[5], r[6]) if home else (r[6], r[5])
    return home, gf, ga, xf, xa


def form(conn, team_id: int, before: str) -> dict:
    games = _games(conn, team_id, before, TREND_N)
    last = []
    for r in games[:FORM_N]:
        home, gf, ga, *_ = _side(r, team_id)
        last.append(
            {
                "tarih": _date(r[0]),
                "rakip": r[9] if home else r[8],
                "yer": "ev" if home else "deplasman",
                "skor": f"{gf}-{ga}",
                "sonuc": "G" if gf > ga else "B" if gf == ga else "M",
                "turnuva": r[7],
            }
        )
    if not games:
        return {"son_maclar": [], "not": "Bu takımın veritabanında bitmiş maçı yok."}
    rows = [_side(r, team_id) for r in games]
    n = len(rows)
    xg = [(xf, xa) for _, _, _, xf, xa in rows if xf is not None and xa is not None]
    out = {
        "son_maclar": last,
        f"son_{n}_mac": {
            "galibiyet": sum(gf > ga for _, gf, ga, *_ in rows),
            "beraberlik": sum(gf == ga for _, gf, ga, *_ in rows),
            "maglubiyet": sum(gf < ga for _, gf, ga, *_ in rows),
            "attigi_gol_ort": _r(sum(gf for _, gf, *_ in rows) / n),
            "yedigi_gol_ort": _r(sum(ga for _, _, ga, *_ in rows) / n),
            "gol_yemedigi_mac": sum(ga == 0 for _, _, ga, *_ in rows),
            "gol_atamadigi_mac": sum(gf == 0 for _, gf, *_ in rows),
        },
    }
    if len(xg) >= 3:  # gercek gol ile xG farki: yalnizca xG'si olan ayni maclardan (Avrupa/lig karismaz)
        xg_rows = [
            (r[7], gf, ga, xf, xa)
            for r, (_, gf, ga, xf, xa) in zip(games, rows, strict=True)
            if xf is not None and xa is not None
        ]
        gfx = [gf for _, gf, _, _, _ in xg_rows]
        gax = [ga for _, _, ga, _, _ in xg_rows]
        x_for = [xf for _, _, _, xf, _ in xg_rows]
        x_ag = [xa for _, _, _, _, xa in xg_rows]
        n_x = len(xg_rows)
        out["xg"] = {
            "mac": n_x,
            "turnuvalar": sorted({t for t, *_ in xg_rows if t}),
            "ayni_maclarda_attigi_gol_ort": _r(sum(gfx) / n_x),
            "ayni_maclarda_yedigi_gol_ort": _r(sum(gax) / n_x),
            "xg_ort": _r(sum(x_for) / n_x),
            "rakip_xg_ort": _r(sum(x_ag) / n_x),
            "gol_eksi_xg": _r(sum(gfx) - sum(x_for), 1),
            "yenilen_eksi_rakip_xg": _r(sum(gax) - sum(x_ag), 1),
        }
    comp_set = {r[7] for r in games if r[7]}
    if len(comp_set) > 1:
        # Avrupa + yerel lig karisiyorsa ayri turnuva dagilimini acikca belirt
        by_t: dict[str, list] = {}
        for r, (_, gf, ga, *_) in zip(games, rows, strict=True):
            by_t.setdefault(r[7] or "Diğer", []).append((gf, ga))
        out["turnuva_dagilimi"] = {
            tname: {
                "mac": len(vals),
                "attigi_gol_ort": _r(sum(a for a, _ in vals) / len(vals)),
                "yedigi_gol_ort": _r(sum(b for _, b in vals) / len(vals)),
            }
            for tname, vals in by_t.items()
        }
    out["dinlenme_gun"] = (datetime.fromisoformat(before) - datetime.fromisoformat(games[0][0])).days
    return out


def venue_record(conn, team_id: int, before: str, home: bool) -> dict | None:
    col = "m.home_team_id" if home else "m.away_team_id"
    rows = [_side(r, team_id) for r in _games(conn, team_id, before, TREND_N, f"{col} = {int(team_id)}")]
    if len(rows) < 3:
        return None
    return {
        "mac": len(rows),
        "galibiyet": sum(gf > ga for _, gf, ga, *_ in rows),
        "beraberlik": sum(gf == ga for _, gf, ga, *_ in rows),
        "maglubiyet": sum(gf < ga for _, gf, ga, *_ in rows),
    }


def table_position(conn, team_id: int, before: str) -> dict | None:
    """Takimin yerel liginde bu sezonki sirasi (mactan onceki sonuclarla)."""
    from matchsim.model.lambdas import domestic_league
    from matchsim.service import standings

    league = domestic_league(conn, team_id, before)
    if league is None:
        return None
    season = conn.execute(
        "SELECT season FROM matches WHERE competition = ? AND kickoff_utc < ? AND ? IN (home_team_id,"
        " away_team_id) ORDER BY kickoff_utc DESC LIMIT 1",
        (league, before, team_id),
    ).fetchone()[0]
    played = conn.execute(
        "SELECT home_team_id, away_team_id, home_goals, away_goals FROM matches WHERE competition = ?"
        " AND season = ? AND home_goals IS NOT NULL AND kickoff_utc < ?",
        (league, season, before),
    ).fetchall()
    teams = {t for r in played for t in r[:2]}
    if team_id not in teams or len(teams) < 6:
        return None
    st = standings(sorted(teams), [tuple(r) for r in played])[team_id]
    name = conn.execute("SELECT name FROM leagues WHERE id = ?", (league,)).fetchone()
    return {
        "lig": name[0] if name else None,
        "sira": st["rank"],
        "takim_sayisi": len(teams),
        "oynanan": st["played"],
        "puan": 3 * st["w"] + st["d"],
        "averaj": st["gd"],
    }


def player_stats(conn, team_id: int, before: str) -> dict[int, dict]:
    """Son bir yilda bu takimda: dakika, ilk 11, gol, asist, ortalama puan (API-Football olcegi)."""
    since = (datetime.fromisoformat(before) - timedelta(days=365)).isoformat()
    a, b = player_value.ws_to_api(conn, before)
    rows = conn.execute(
        "SELECT s.player_id, p.name, coalesce(s.position, p.position), sum(s.minutes),"
        " sum(coalesce(s.substitute, 0) = 0 AND s.minutes > 0), sum(coalesce(s.goals, 0)),"
        " sum(coalesce(s.assists, 0)), avg(coalesce(s.rating, ? + ? * s.rating_ws))"
        " FROM player_match_stats s JOIN matches m ON m.id = s.match_id JOIN players p ON p.id = s.player_id"
        " WHERE coalesce(s.team_id, p.team_id) = ? AND m.kickoff_utc < ? AND m.kickoff_utc >= ?"
        " AND s.minutes > 0 GROUP BY s.player_id",
        (a, b, team_id, before, since),
    ).fetchall()
    return {
        r[0]: {
            "ad": r[1],
            "mevki": r[2],
            "dakika": r[3],
            "ilk11": r[4],
            "gol": r[5],
            "asist": r[6],
            "puan": _r(r[7], 1),
        }
        for r in rows
    }


def key_players(stats: dict[int, dict], xi_ids: set[int]) -> list[dict]:
    regular = [s | {"id": p} for p, s in stats.items() if s["dakika"] >= 450]
    by_goals = sorted(regular, key=lambda s: -(s["gol"] + s["asist"]))[:3]
    by_rating = sorted((s for s in regular if s["puan"]), key=lambda s: -s["puan"])[:3]
    out, seen = [], set()
    for s in by_goals + by_rating:
        if s["id"] in seen:
            continue
        seen.add(s["id"])
        out.append({k: v for k, v in s.items() if k != "id"} | {"bugunku_11de": s["id"] in xi_ids})
    return out


def team(conn, res: dict, side: str) -> dict:
    t = res[side]
    tid, before = t["id"], res["kickoff_utc"]
    lu = res.get("lineup") or {}
    xi = [p for p, _ in (lu.get("xi") or {}).get(side, [])]
    stats = player_stats(conn, tid, before)
    names = dict(
        conn.execute(f"SELECT id, name FROM players WHERE id IN ({','.join(str(int(p)) for p in xi) or 0})")
    )
    out_list = _unavailable(conn, res.get("match_id"), tid, before)
    missing = []
    for pid, reason in out_list.items():
        s = stats.get(pid, {})
        name = s.get("ad") or conn.execute("SELECT name FROM players WHERE id = ?", (pid,)).fetchone()[0]
        missing.append(
            {
                "ad": name,
                "neden": reason,
                "son_1_yil_ilk11": s.get("ilk11", 0),
                "gol": s.get("gol", 0),
                "asist": s.get("asist", 0),
            }
        )
    since_unav = (datetime.fromisoformat(before) - timedelta(days=14)).isoformat()
    has_unav_data = bool(
        conn.execute(
            "SELECT 1 FROM unavailable WHERE match_id = ? OR (team_id = ? AND fetched_at_utc >= ?) LIMIT 1",
            (res.get("match_id") or -1, tid, since_unav),
        ).fetchone()
    )
    eksik_durumu = (
        "bildirildi"
        if missing
        else ("bildirilen_eksik_yok" if has_unav_data else "sakatlik_verisi_cekilmedi_bilinmiyor")
    )
    return {
        "takim": t["name"],
        "veri_kademesi": (res.get("tiers") or {}).get(side, [None])[0],
        "form": form(conn, tid, before),
        "ev_deplasman_kaydi": venue_record(conn, tid, before, side == "home"),
        "lig_sirasi": table_position(conn, tid, before),
        "kadro_kaynagi": (lu.get("sources") or {}).get(side),
        "ilk_11": [names.get(p) for p in xi if names.get(p)],
        "eksikler": missing,
        "eksik_durumu": eksik_durumu,
        "kilit_oyuncular": key_players(stats, set(xi)),
    }


def build(conn: sqlite3.Connection, res: dict) -> dict:
    from matchsim.features import context
    from matchsim.service import market_probs

    d = {
        "ev_sahibi": team(conn, res, "home"),
        "deplasman": team(conn, res, "away"),
        "baglam_modele_dahil": bool(context.saved_status().get("enabled")),
    }
    m = market_probs(conn, res.get("match_id"))
    if m:
        k = res["markets"]["1x2"]
        d["piyasa"] = {
            "kaynak": m["bookmaker"],
            "piyasa_1x2": {"1": _r(m["1x2"][0], 2), "X": _r(m["1x2"][1], 2), "2": _r(m["1x2"][2], 2)},
            "model_1x2": {"1": _r(k["1"], 2), "X": _r(k["X"], 2), "2": _r(k["2"], 2)},
        }
    return d


def strings(d) -> set[str]:
    """Dosyadaki adlar (takim, oyuncu, turnuva): icindeki sayilar denetlenmez (orn. '1. FC Koln')."""
    out = set()
    if isinstance(d, dict):
        for v in d.values():
            out |= strings(v)
    elif isinstance(d, list | tuple):
        for v in d:
            out |= strings(v)
    elif isinstance(d, str) and any(c.isdigit() for c in d) and not d[:2].isdigit():
        out.add(d)
    return out


def dates(d) -> set[str]:
    out = set()
    if isinstance(d, dict):
        for k, v in d.items():
            if k == "tarih":
                out.add(v)
            else:
                out |= dates(v)
    elif isinstance(d, list):
        for v in d:
            out |= dates(v)
    return out
