"""Ortak arayuz parcalari: stil, yuzde bicimi, logo, saha cizimi, sonuc paneli."""

import html
from datetime import datetime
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


@st.cache_resource
def conn():
    return repo.connect()


def dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except AttributeError:
        return False


def css():
    d = dark()
    card, border, muted = ("#18211c", "#2a3a31", "#9fb3a8") if d else ("#ffffff", "#dfe7e2", "#5f7268")
    st.html(f"""<style>
    .ms-card {{background:{card};border:1px solid {border};border-radius:14px;padding:14px 16px;
              margin-bottom:6px}}
    .ms-muted {{color:{muted};font-size:0.82rem}}
    .ms-team {{display:flex;align-items:center;gap:10px;font-weight:600;font-size:1.02rem}}
    .ms-team img {{width:30px;height:30px;object-fit:contain}}
    .ms-big img {{width:64px;height:64px;object-fit:contain}}
    .ms-big {{text-align:center;font-weight:700;font-size:1.25rem}}
    .ms-badge {{display:inline-block;padding:2px 9px;border-radius:999px;font-size:0.75rem;
               font-weight:600;margin:2px 4px 2px 0;border:1px solid {border}}}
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
    .pl {{position:absolute;transform:translate(-50%,-50%);text-align:center;width:84px}}
    .pl img {{width:42px;height:42px;border-radius:50%;object-fit:cover;background:#cfd8d3;
             border:3px solid var(--ring)}}
    .pl .no {{position:absolute;top:-4px;left:50%;margin-left:12px;background:var(--ring);color:#fff;
             font-size:10px;font-weight:700;border-radius:8px;padding:0 5px}}
    .pl .nm {{color:#fff;font-size:11px;font-weight:600;text-shadow:0 1px 2px #000;white-space:nowrap;
             overflow:hidden;text-overflow:ellipsis}}
    </style>""")


def pct(p: float, digits: int = 1) -> str:
    return f"%{100 * p:.{digits}f}".replace(".", ",")


def odds(p: float) -> str:
    return f"{1 / p:.2f}".replace(".", ",") if p > 0.001 else "—"


def local_time(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(TZ).strftime("%d.%m.%Y %H:%M")


def logo(team: dict, cls: str = "") -> str:
    if team.get("api_id") is None and team.get("crest_id"):
        return f'<img class="{cls}" src="{media.data_uri("crests", team["crest_id"])}" alt="">'
    return f'<img class="{cls}" src="{media.data_uri("teams", team.get("api_id"))}" alt="">'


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
    """grid 'satir:sutun' -> (x, y) yuzdesi; x = kaleden ileri (0-50), y = yan (0-100)."""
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
    n_rows = max(rows) if rows else 1
    out = []
    for r, items in rows.items():
        items.sort(key=lambda t: t[0])
        for k, (_, p) in enumerate(items):
            x = 5 + (r - 1) * (40 / max(n_rows - 1, 1))
            y = (k + 1) / (len(items) + 1) * 100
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
    media.prefetch("players", [p.get("api_id") for p in home_xi + away_xi])
    out = []
    for players, side, ring in ((home_xi, "home", "#1f8a5b"), (away_xi, "away", "#3c7dd9")):
        for p, x, y in _positions(players):
            if side == "away":
                x, y = 100 - x, 100 - y
            no = f'<span class="no">{p["number"]}</span>' if p.get("number") else ""
            out.append(
                f'<div class="pl" style="left:{x:.1f}%;top:{y:.1f}%;--ring:{ring}">'
                f'<img src="{media.data_uri("players", p.get("api_id"))}" alt="">{no}'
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
    hi, bal, low = th["high"], th["balanced"], 1 - th["balanced"]
    hi_, bal_, low_ = (round(x * 100) for x in (hi, bal, min(low, bal)))
    names = [
        f"Yüksek olasılık (≥ %{hi_})",
        f"Dengeli (%{bal_}–{hi_})",
        f"Yazı tura (%{low_}–{bal_})",
        f"Düşük olasılık (< %{low_})",
    ]
    out = {n: [] for n in names}
    for name, f in MARKET_ROWS:
        p = f(k)
        i = 0 if p >= hi else 1 if p >= bal else 2 if p >= low else 3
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
    return (rect + text).properties(height=300)


def match_filter(key: str, opts: dict, default_leagues=(), title: str | None = None) -> dict:
    """Ortak filtre: ulke, kulup/milli, lig/turnuva, takim. opts: explore.options / fixture_options.

    Secimler birbirini daraltir (ulke -> lig -> takim). {'countries', 'kind', 'leagues', 'teams'}.
    """
    with st.container(border=True):
        if title:
            st.markdown(f"**{title}**")
        c1, c2, c3 = st.columns([3, 2, 3])
        countries = c1.multiselect("Ülke", opts["countries"], placeholder="Bütün ülkeler", key=f"{key}_c")
        kind = (
            c2.segmented_control(
                "Takım türü",
                ["all", "club", "national"],
                default="all",
                format_func={"all": "Hepsi", "club": "Kulüp", "national": "Milli"}.get,
                key=f"{key}_k",
            )
            or "all"
        )
        lg = [
            x
            for x in opts["leagues"]
            if not countries or x["country"] in countries or x["country"] in (None, "World")
        ]
        names = {x["id"]: x["name"] + (f" ({x['country']})" if x.get("country") else "") for x in lg}
        leagues = c3.multiselect(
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
            and (not leagues or t["comps"] & set(leagues))
        ]
        tnames = {t["id"]: t["name"] for t in tm}
        teams = st.multiselect(
            "Takım", list(tnames), format_func=tnames.get, placeholder="Bütün takımlar", key=f"{key}_t"
        )
    return {"countries": countries, "kind": kind, "leagues": leagues, "teams": teams}
