"""Ortak arayuz parcalari: stil, Turkce bicimlendiriciler, logo, saha cizimi, oksuz metrik karti."""

import html
import math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from matchsim import config, media
from matchsim.db import repo

TZ = ZoneInfo(config.settings()["timezone"])
DISCLAIMER = "Bu bir bahis tavsiyesi değildir."
TIER_TEXT = {"A": "Kademe A", "B": "Kademe B", "C": "Kademe C", "M": "Kademe M"}
TIER_HELP = {
    "A": "kadro + oyuncu istatistiği + xG",
    "B": "kadro + temel oyuncu istatistiği",
    "C": "yalnızca sonuçlar / Elo",
    "M": "yeterli veri yok",
}

POS_SHORT = {"GK": "KL", "DF": "DF", "MF": "OS", "FW": "FV"}
POS_LONG = {"GK": "Kaleci", "DF": "Defans", "MF": "Orta saha", "FW": "Forvet"}

COUNTRY_TR = {
    "Turkey": "Türkiye",
    "England": "İngiltere",
    "Spain": "İspanya",
    "Germany": "Almanya",
    "Italy": "İtalya",
    "France": "Fransa",
    "Netherlands": "Hollanda",
    "Portugal": "Portekiz",
    "Belgium": "Belçika",
    "Scotland": "İskoçya",
    "Greece": "Yunanistan",
    "Austria": "Avusturya",
    "Switzerland": "İsviçre",
    "Brazil": "Brezilya",
    "Argentina": "Arjantin",
    "USA": "ABD",
    "Denmark": "Danimarka",
    "Norway": "Norveç",
    "Sweden": "İsveç",
    "Poland": "Polonya",
    "Czech Republic": "Çekya",
    "Romania": "Romanya",
    "Croatia": "Hırvatistan",
    "Serbia": "Sırbistan",
    "Ukraine": "Ukrayna",
    "Russia": "Rusya",
    "Finland": "Finlandiya",
    "Ireland": "İrlanda",
    "Japan": "Japonya",
    "China": "Çin",
    "Mexico": "Meksika",
    "Hungary": "Macaristan",
    "Slovakia": "Slovakya",
    "Slovenia": "Slovenya",
    "Bulgaria": "Bulgaristan",
    "Israel": "İsrail",
    "Cyprus": "Kıbrıs",
    "Andorra": "Andorra",
    "Lithuania": "Litvanya",
    "Latvia": "Letonya",
    "Estonia": "Estonya",
    "Iceland": "İzlanda",
    "Wales": "Galler",
    "Northern Ireland": "Kuzey İrlanda",
    "Bosnia and Herzegovina": "Bosna-Hersek",
    "North Macedonia": "Kuzey Makedonya",
    "Albania": "Arnavutluk",
    "Georgia": "Gürcistan",
    "Azerbaijan": "Azerbaycan",
    "Armenia": "Ermenistan",
    "Kazakhstan": "Kazakistan",
    "Saudi Arabia": "Suudi Arabistan",
    "World": "Uluslararası",
}

COMP_TR = {
    1: "Dünya Kupası",
    2: "Şampiyonlar Ligi",
    3: "Avrupa Ligi",
    4: "Avrupa Şampiyonası",
    5: "UEFA Uluslar Ligi",
    6: "Afrika Uluslar Kupası",
    7: "Asya Kupası",
    9: "Copa América",
    10: "Hazırlık Maçı",
    22: "CONCACAF Altın Kupa",
    32: "Dünya Kupası Elemeleri (Avrupa)",
    35: "Asya Kupası Elemeleri",
    36: "Afrika Uluslar Kupası Elemeleri",
    536: "CONCACAF Uluslar Ligi",
    848: "Konferans Ligi",
    960: "Avrupa Şampiyonası Elemeleri",
    9000: "Diğer Milli Turnuvalar",
    9001: "Dünya Kupası Elemeleri",
}

SOCCERDATA_LEAGUE_TR = {
    "TUR-Süper Lig": "Süper Lig",
    "TUR-1. Lig": "TFF 1. Lig",
    "ENG-Premier League": "Premier League",
    "ENG-Championship": "Championship",
    "ESP-La Liga": "La Liga",
    "ESP-La Liga 2": "La Liga 2",
    "ITA-Serie A": "Serie A",
    "ITA-Serie B": "Serie B",
    "GER-Bundesliga": "Bundesliga",
    "GER-2. Bundesliga": "2. Bundesliga",
    "FRA-Ligue 1": "Ligue 1",
    "FRA-Ligue 2": "Ligue 2",
    "RUS-Premier League": "Rusya Premier Ligi",
    "NED-Eredivisie": "Eredivisie",
    "POR-Primeira Liga": "Primeira Liga",
    "BEL-Pro League": "Belçika Pro Lig",
    "SCO-Premiership": "İskoçya Premiership",
    "GRE-Super League": "Yunanistan Süper Ligi",
    "BRA-Serie A": "Brasileirão",
    "USA-Major League Soccer": "MLS",
    "ARG-Liga Profesional": "Arjantin Primera",
    "INT-Champions League": "Şampiyonlar Ligi",
    "INT-Europa League": "Avrupa Ligi",
    "INT-Conference League": "Konferans Ligi",
    "INT-World Cup": "Dünya Kupası",
    "INT-Nations League": "UEFA Uluslar Ligi",
}


def pos_label(pos: str | None, long: bool = False) -> str:
    if not pos:
        return "—"
    key = str(pos).strip().upper()
    return (POS_LONG if long else POS_SHORT).get(key, key)


def country_tr(country: str | None) -> str:
    if not country:
        return "—"
    return COUNTRY_TR.get(str(country), str(country))


def comp_label(comp_id: int | None, name: str | None = None) -> str:
    if name and not str(name).strip().isdigit():
        return str(name)
    if comp_id is not None and int(comp_id) in COMP_TR:
        return COMP_TR[int(comp_id)]
    if name and str(name).strip().isdigit() and int(str(name).strip()) in COMP_TR:
        return COMP_TR[int(str(name).strip())]
    return str(name or (f"Turnuva {comp_id}" if comp_id is not None else "—"))


def soccerdata_league_label(key: str, fallback: str | None = None) -> str:
    if key in SOCCERDATA_LEAGUE_TR:
        return SOCCERDATA_LEAGUE_TR[key]
    if fallback:
        return fallback
    return key.split("-", 1)[1] if "-" in key else key


@st.cache_resource
def _conn_for(db_path: str):
    return repo.connect(Path(db_path))


def conn():
    return _conn_for(str(config.DB_PATH))


conn.clear = _conn_for.clear  # type: ignore[attr-defined]


def dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except AttributeError:
        return False


def css():
    d = dark()
    card, border, muted, fg = (
        ("#121e30", "#29394e", "#adbed4", "#edf4ff") if d else ("#ffffff", "#dce4ec", "#576881", "#142037")
    )
    st.html(f"""<style>
    .ms-card {{background:{card};border:1px solid {border};border-radius:14px;padding:14px 16px;
              margin-bottom:6px}}
    .ms-stat-card {{background:{card};border:1px solid {border};border-radius:12px;padding:12px 14px;
                   margin-bottom:8px;min-height:86px;display:flex;flex-direction:column;
                   justify-content:space-between}}
    .ms-stat-label {{color:{muted};font-size:0.82rem;font-weight:500;white-space:nowrap;
                    overflow:hidden;text-overflow:ellipsis}}
    .ms-stat-val {{color:{fg};font-size:1.55rem;font-weight:700;line-height:1.2;margin:2px 0}}
    .ms-stat-sub {{color:{muted};font-size:0.78rem}}
    .ms-muted {{color:{muted};font-size:0.82rem}}
    .ms-table {{width:100%;border-collapse:collapse;font-size:0.86rem;margin:6px 0}}
    .ms-table th {{text-align:left;color:{muted};font-weight:600;padding:6px 8px;
                  border-bottom:1px solid {border};font-size:0.8rem}}
    .ms-table td {{padding:6px 8px;border-bottom:1px solid {border};color:{fg}}}
    .ms-table tr:last-child td {{border-bottom:none}}
    .ms-team {{display:flex;align-items:center;gap:10px;font-weight:600;font-size:1.02rem}}
    .ms-team img {{width:30px;height:30px;object-fit:contain;flex-shrink:0}}
    .ms-big img {{width:64px;height:64px;object-fit:contain}}
    .ms-big {{text-align:center;font-weight:700;font-size:1.25rem}}
    .ms-badge {{display:inline-block;padding:2px 9px;border-radius:999px;font-size:0.75rem;
               font-weight:600;margin:2px 4px 2px 0;border:1px solid {border}}}
    .ms-sim-pill {{display:inline-block;padding:2px 8px;border-radius:999px;font-size:0.74rem;
                  font-weight:600;background:rgba(31,138,91,.14);color:#1f8a5b;
                  border:1px solid rgba(31,138,91,.35);margin-top:6px}}
    .ms-A {{background:#1f8a5b;color:#fff;border:none}} .ms-B {{background:#3c7dd9;color:#fff;border:none}}
    .ms-C {{background:#d99a2b;color:#fff;border:none}} .ms-M {{background:#b5473a;color:#fff;border:none}}
    .ms-bar {{display:flex;height:34px;border-radius:10px;overflow:hidden;font-weight:700;color:#fff;
             font-size:0.9rem}}
    .ms-bar div {{display:flex;align-items:center;justify-content:center;min-width:2.5rem}}
    .ms-1 {{background:#1f8a5b}} .ms-X {{background:#7b8a83}} .ms-2 {{background:#3c7dd9}}
    .pitch {{position:relative;width:100%;max-width:980px;margin:0 auto;aspect-ratio:16/10;
           border-radius:16px;overflow:hidden;
            background:repeating-linear-gradient(90deg,#2f7d4a 0 6.25%,#2a7343 6.25% 12.5%);
            box-shadow:inset 0 0 0 3px rgba(255,255,255,.55)}}
    .pitch .ln {{position:absolute;border:2px solid rgba(255,255,255,.55)}}
    .pl {{position:absolute;transform:translate(-50%,-50%);text-align:center;width:90px}}
    .pl.pl-left {{transform:translate(-18%,-50%)}}
    .pl.pl-right {{transform:translate(-82%,-50%)}}
    .pl img {{width:40px;height:40px;border-radius:50%;object-fit:cover;background:#cfd8d3;
             border:3px solid var(--ring)}}
    .pl .no {{position:absolute;top:-4px;left:50%;margin-left:12px;background:var(--ring);color:#fff;
             font-size:10px;font-weight:700;border-radius:8px;padding:0 5px}}
    .pl .nm {{color:#fff;font-size:11px;font-weight:600;text-shadow:0 1px 2px #000;white-space:nowrap;
             overflow:hidden;text-overflow:ellipsis;max-width:88px;margin:0 auto}}
    [data-testid="stFragment"] {{opacity:1 !important;transition:none !important}}
    .stApp [data-stale="true"] {{opacity:1 !important;transition:none !important}}
    [data-testid="stAppViewContainer"] {{transition:none !important}}
    </style>""")
    st.html(Path(__file__).with_name("style.css").read_text(encoding="utf-8"))


def stat_card(label: str, value: str, sub: str = "") -> str:
    """Oksuz metrik karti: st.metric delta okunun yarattigi yaniltici gorunumu onler."""
    sub_html = f'<div class="ms-stat-sub">{html.escape(sub)}</div>' if sub else ""
    return (
        '<div class="ms-stat-card">'
        f'<div class="ms-stat-label" title="{html.escape(label)}">{html.escape(label)}</div>'
        f'<div class="ms-stat-val">{html.escape(str(value))}</div>'
        f"{sub_html}</div>"
    )


def pct(p: float | None, digits: int = 1) -> str:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "—"
    return f"%{100 * float(p):.{digits}f}".replace(".", ",")


fmt_pct = pct


def pct_locative(p: float | None, digits: int = 1) -> str:
    """Turkce bulunma eki uyumlu yuzde: '%13,4'ünde', '%12,0'ında', '%15,5'inde'."""
    s = pct(p, digits)
    if s == "—":
        return s
    last_digit = next((ch for ch in reversed(s) if ch.isdigit()), "0")
    suffix = {
        "0": "'ında",
        "1": "'inde",
        "2": "'sinde",
        "3": "'ünde",
        "4": "'ünde",
        "5": "'inde",
        "6": "'sında",
        "7": "'sinde",
        "8": "'inde",
        "9": "'unda",
    }[last_digit]
    return f"{s}{suffix}"


def odds(p: float | None) -> str:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "—"
    return f"{1 / float(p):.2f}".replace(".", ",") if float(p) > 0.001 else "—"


fmt_odds = odds


def fmt_num(x: float | None, digits: int = 2) -> str:
    if x is None or pd.isna(x):
        return "—"
    try:
        val = float(x)
    except (TypeError, ValueError):
        return "—"
    if math.isnan(val):
        return "—"
    return f"{val:.{digits}f}".replace(".", ",")


def fmt_int(n: int | float | None) -> str:
    if n is None or (isinstance(n, float) and math.isnan(n)):
        return "—"
    return f"{int(round(n)):,}".replace(",", ".")


def local_time(iso: str | None) -> str:
    if not iso:
        return "—"
    return datetime.fromisoformat(iso).astimezone(TZ).strftime("%d.%m.%Y %H:%M")


fmt_dt_tr = local_time


def prefetch_teams(teams, max_wait: float = 1.5) -> None:
    """Gorunur takimlarin eksik armalarini (api_football, football-data.org, CDN) onbellege alir."""
    api_ids = []
    crest_ids = []
    url_items = []
    for t in teams:
        if not isinstance(t, dict):
            continue
        if media.has_cached("teams", t.get("api_id")) or media.has_cached("crests", t.get("crest_id")):
            continue
        if media.has_cached("teams_url", t.get("id")):
            continue
        if t.get("logo_url") and t.get("id") is not None:
            url_items.append((int(t["id"]), str(t["logo_url"])))
        elif t.get("api_id") is not None:
            api_ids.append(t["api_id"])
            if t.get("crest_id") is not None:
                crest_ids.append(t["crest_id"])
        elif t.get("crest_id") is not None:
            crest_ids.append(t["crest_id"])
    if url_items:
        media.prefetch_urls("teams_url", url_items, background=True, max_wait=max_wait)
    if api_ids:
        media.prefetch("teams", api_ids, background=True, max_wait=max_wait)
    if crest_ids:
        media.prefetch("crests", crest_ids, background=True, max_wait=max_wait)


def logo(team: dict, cls: str = "") -> str:
    name = team.get("name")
    if media.has_cached("teams", team.get("api_id")):
        uri = media.data_uri("teams", team.get("api_id"), allow_network=False, label=name)
        return f'<img class="{cls}" src="{uri}" alt="">'
    if media.has_cached("crests", team.get("crest_id")):
        uri = media.data_uri("crests", team.get("crest_id"), allow_network=False, label=name)
        return f'<img class="{cls}" src="{uri}" alt="">'
    if media.has_cached("teams_url", team.get("id")) and team.get("logo_url"):
        uri = media.url_data_uri(
            "teams_url", team.get("id"), team.get("logo_url"), allow_network=False, label=name
        )
        return f'<img class="{cls}" src="{uri}" alt="">'
    if team.get("api_id") is None and team.get("crest_id"):
        uri = media.data_uri("crests", team["crest_id"], allow_network=False, label=name)
        return f'<img class="{cls}" src="{uri}" alt="">'
    uri = media.data_uri("teams", team.get("api_id"), allow_network=False, label=name)
    return f'<img class="{cls}" src="{uri}" alt="">'


def team_html(team: dict) -> str:
    return f'<div class="ms-team">{logo(team)}<span>{html.escape(team["name"])}</span></div>'


def badge(tier: str, why: str = "") -> str:
    title = html.escape(f"{TIER_HELP[tier]} — {why}")
    return f'<span class="ms-badge ms-{tier}" title="{title}">{TIER_TEXT[tier]}</span>'


def prob_bar(p1: float, px: float, p2: float) -> str:
    seg = lambda c, p: f'<div class="ms-{c}" style="width:{100 * p:.1f}%">{pct(p, 0)}</div>'  # noqa: E731
    return f'<div class="ms-bar">{seg("1", p1)}{seg("X", px)}{seg("2", p2)}</div>'


# --- saha -------------------------------------------------------------------------------------
GROUP_ROW = {"GK": 1, "DF": 2, "MF": 3, "FW": 4}


def _positions(players: list[dict]) -> list[tuple[dict, float, float]]:
    """grid 'satir:sutun' -> (x, y) yuzdesi; ev sahibi x: %8..%43, deplasman 100-x: %57..%92."""
    rows: dict[int, list] = {}
    for p in players:
        if p.get("grid") and ":" in p["grid"]:
            r, c = (int(v) for v in p["grid"].split(":"))
        else:  # konumu olmayan eski veri: mevkiden sira
            r, c = (
                GROUP_ROW.get(p.get("position") or "MF", 3),
                len(rows.get(GROUP_ROW.get(p.get("position") or "MF", 3), [])) + 1,
            )
        rows.setdefault(r, []).append((c, p))
    ordered_rows = sorted(rows)
    n_rows = len(ordered_rows)
    out = []
    for row_idx, r in enumerate(ordered_rows):
        items = sorted(rows[r], key=lambda t: t[0])
        base_x = 8.0 + row_idx * (35.0 / max(n_rows - 1, 1))
        for k, (_, p) in enumerate(items):
            # Kalabalik hatlarda (4+ oyuncu) etiket cakismasini onleyen hafif yatay kademe
            stagger = (-1.6 if k % 2 == 0 else 1.6) if len(items) >= 4 and row_idx > 0 else 0.0
            x = max(8.0, min(43.5, base_x + stagger))
            y = (k + 1) / (len(items) + 1) * 100.0
            out.append((p, x, y))
    return out


def pitch(home_xi: list[dict], away_xi: list[dict]) -> str:
    lines = (
        '<div class="ln" style="left:50%;top:0;bottom:0;border-width:0 0 0 2px"></div>'
        '<div class="ln" style="left:50%;top:50%;width:18%;aspect-ratio:1;border-radius:50%;'
        'transform:translate(-50%,-50%)"></div>'
        '<div class="ln" style="left:0;top:22%;height:56%;width:14%;border-left:none"></div>'
        '<div class="ln" style="right:0;top:22%;height:56%;width:14%;border-right:none"></div>'
        '<div class="ln" style="left:0;top:37%;height:26%;width:5%;border-left:none"></div>'
        '<div class="ln" style="right:0;top:37%;height:26%;width:5%;border-right:none"></div>'
    )
    all_pls = home_xi + away_xi
    media.prefetch(
        "players",
        [p.get("api_id") for p in all_pls if not media.has_cached("players_url", p.get("player_id"))],
        background=True,
        max_wait=1.5,
    )
    url_pls = [
        (int(p["player_id"]), str(p["photo_url"]))
        for p in all_pls
        if p.get("player_id") is not None
        and p.get("photo_url")
        and not media.has_cached("players", p.get("api_id"))
    ]
    if url_pls:
        media.prefetch_urls("players_url", url_pls, background=True, max_wait=1.5)
    out = []
    for players, side, ring in ((home_xi, "home", "#1f8a5b"), (away_xi, "away", "#3c7dd9")):
        for p, x, y in _positions(players):
            if side == "away":
                x, y = 100.0 - x, 100.0 - y
            edge_cls = " pl-left" if x <= 10.0 else (" pl-right" if x >= 90.0 else "")
            no = f'<span class="no">{p["number"]}</span>' if p.get("number") else ""
            if media.has_cached("players", p.get("api_id")):
                uri = media.data_uri("players", p.get("api_id"), allow_network=False)
            elif p.get("photo_url") and media.has_cached("players_url", p.get("player_id")):
                uri = media.url_data_uri(
                    "players_url", p.get("player_id"), p.get("photo_url"), allow_network=False
                )
            else:
                uri = media.data_uri("players", p.get("api_id"), allow_network=False)
            out.append(
                f'<div class="pl{edge_cls}" style="left:{x:.1f}%;top:{y:.1f}%;--ring:{ring}">'
                f'<img src="{uri}" alt="">{no}'
                f'<div class="nm">{html.escape(p["name"])}</div></div>'
            )
    return f'<div class="pitch">{lines}{"".join(out)}</div>'


# --- sonuc paneli -----------------------------------------------------------------------------
MARKET_ROWS = [
    ("Maç sonucu 1", lambda k: k["1x2"]["1"]),
    ("Maç sonucu X", lambda k: k["1x2"]["X"]),
    ("Maç sonucu 2", lambda k: k["1x2"]["2"]),
    ("Çifte şans 1X", lambda k: k["double_chance"]["1X"]),
    ("Çifte şans 12", lambda k: k["double_chance"]["12"]),
    ("Çifte şans X2", lambda k: k["double_chance"]["X2"]),
    *[(f"{t}.5 Üst", lambda k, t=t: k["over_under"][f"{t}.5"]["ust"]) for t in range(5)],
    *[(f"{t}.5 Alt", lambda k, t=t: k["over_under"][f"{t}.5"]["alt"]) for t in range(5)],
    ("KG Var", lambda k: k["btts"]["var"]),
    ("KG Yok", lambda k: k["btts"]["yok"]),
]


def layers(k: dict) -> dict[str, list[tuple[str, float]]]:
    """Dort grup; %45-55 arasi 'yazi tura': %50'lik bir secenegi 'dusuk olasilik' saymak yaniltir."""
    th = config.settings()["probability_tiers"]
    bal = float(th["balanced"])
    low, high = min(bal, 1.0 - bal), max(bal, 1.0 - bal)
    hi = max(float(th["high"]), high + 0.05)
    hi_, high_, low_ = (round(x * 100) for x in (hi, high, low))
    names = [
        f"Yüksek olasılık (≥ %{hi_})",
        f"Dengeli (%{high_}–{hi_})",
        f"Yazı tura (%{low_}–{high_})",
        f"Düşük olasılık (< %{low_})",
    ]
    out = {n: [] for n in names}
    for name, f in MARKET_ROWS:
        p = f(k)
        i = 0 if p >= hi else 1 if p >= high else 2 if p >= low else 3
        out[names[i]].append((name, p))
    return out


def heatmap(matrix: list[list[float]], home: str, away: str):
    m = np.array(matrix)[:6, :6]
    df = pd.DataFrame([(i, j, m[i, j]) for i in range(6) for j in range(6)], columns=["ev", "dep", "p"])
    df["etiket"] = df["p"].map(lambda p: pct(p))
    base = alt.Chart(df).encode(
        x=alt.X("dep:O", title=f"{away} golü", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("ev:O", title=f"{home} golü", sort="descending"),
    )
    rect = base.mark_rect(cornerRadius=3).encode(
        color=alt.Color("p:Q", scale=alt.Scale(scheme="greens"), legend=None),
        tooltip=[
            alt.Tooltip("ev:O", title=home),
            alt.Tooltip("dep:O", title=away),
            alt.Tooltip("etiket:N", title="Olasılık"),
        ],
    )
    text = base.mark_text(fontSize=11).encode(
        text="etiket:N", color=alt.condition("datum.p > 0.06", alt.value("white"), alt.value("#333"))
    )
    return (rect + text).properties(height=300, usermeta={"embedOptions": {"actions": False}})


def match_filter(key: str, opts: dict, default_leagues=(), title: str | None = None) -> dict:
    """Ortak filtre: ulke, kulup/milli, lig/turnuva, takim. opts: explore.options / fixture_options.

    Secimler birbirini daraltir (ulke -> lig -> takim). {'countries', 'kind', 'leagues', 'teams'}.
    """
    with st.container(border=True):
        if title:
            st.markdown(f"**{title}**")
        kind = (
            st.segmented_control(
                "Takım türü",
                ["all", "club", "national"],
                default="all",
                format_func={"all": "Tümü", "club": "Kulüp", "national": "Milli"}.get,
                key=f"{key}_k",
            )
            or "all"
        )
        c1, c2 = st.columns(2)
        countries = c1.multiselect(
            "Ülke",
            opts["countries"],
            format_func=country_tr,
            placeholder="Bütün ülkeler",
            key=f"{key}_c",
        )
        lg = [
            x
            for x in opts["leagues"]
            if not countries or x["country"] in countries or x["country"] in (None, "World")
        ]
        names = {
            x["id"]: comp_label(x["id"], x.get("name"))
            + (f" ({country_tr(x['country'])})" if x.get("country") else "")
            for x in lg
        }
        leagues = c2.multiselect(
            "Lig / turnuva",
            list(names),
            default=[x for x in default_leagues if x in names],
            format_func=names.get,
            placeholder="Bütün ligler",
            key=f"{key}_l",
        )
        tm = [
            t
            for t in opts["teams"]
            if (not countries or t["country"] in countries)
            and (kind == "all" or bool(t["national"]) == (kind == "national"))
            and (not leagues or bool(t["comps"] & set(leagues)))
        ]
        t_names = {
            t["id"]: t["name"] + (f" · {country_tr(t['country'])}" if t.get("country") else "") for t in tm
        }
        teams = st.multiselect(
            "Takım",
            list(t_names),
            format_func=t_names.get,
            placeholder="Bütün takımlar",
            key=f"{key}_t",
        )
    return {"countries": countries, "kind": kind, "leagues": leagues, "teams": teams}


def heading(title, section):
    st.html(
        f'<div class="fs-title"><small>FutbolSim &nbsp; / &nbsp; {html.escape(section)}</small>'
        f"<h1>{html.escape(title)}</h1></div>"
    )
