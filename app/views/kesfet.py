"""Kesfet: oyuncu, takim ve lig tablolari; ulke, kulup/milli, lig, takim ve tarih filtresi ortak."""

from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui

from matchsim import explore
from matchsim.db import repo

conn = repo.connect()
POS = {"GK": "Kaleci", "DF": "Defans", "MF": "Orta saha", "FW": "Forvet"}

st.title("🔎 Keşfet")
st.caption(
    "Oyuncuları, takımları ve ligleri filtreleyip incele. Veriler bitmiş maçlardan; "
    "puan API-Football ölçeğinde."
)

opts = explore.options(conn)
if not opts["teams"]:
    st.info("Henüz bitmiş maç yok. Program açıkken veriler her gün kendiliğinden güncellenir.")
    st.stop()

with st.container(border=True):
    c1, c2, c3 = st.columns([3, 2, 3])
    kind = (
        c2.segmented_control(
            "Takım türü",
            ["all", "club", "national"],
            default="all",
            format_func={"all": "Hepsi", "club": "Kulüp", "national": "Milli"}.get,
        )
        or "all"
    )
    countries = c1.multiselect("Ülke", opts["countries"], placeholder="Bütün ülkeler")
    lg = [
        x
        for x in opts["leagues"]
        if not countries or x["country"] in countries or x["country"] in (None, "World")
    ]
    lnames = {x["id"]: f"{x['name']} ({x['country'] or 'Uluslararası'})" for x in lg}
    leagues = c3.multiselect(
        "Lig / turnuva", list(lnames), format_func=lnames.get, placeholder="Bütün ligler"
    )
    c4, c5 = st.columns([5, 3])
    tm = [
        t
        for t in opts["teams"]
        if (not countries or t["country"] in countries)
        and (kind == "all" or bool(t["national"]) == (kind == "national"))
        and (not leagues or t["comps"] & set(leagues))
    ]
    tnames = {t["id"]: t["name"] for t in tm}
    teams = c4.multiselect("Takım", list(tnames), format_func=tnames.get, placeholder="Bütün takımlar")
    today = datetime.now(UTC).date()
    span = c5.date_input(
        "Tarih aralığı", (today - timedelta(days=365), today), max_value=today, format="DD.MM.YYYY"
    )

start, end = span if isinstance(span, tuple) and len(span) == 2 else (span[0], today)
f = explore.Filter(
    countries=countries,
    kind=kind,
    leagues=leagues,
    teams=teams,
    since=start.isoformat(),
    until=(end + timedelta(days=1)).isoformat(),
)

tab_p, tab_t, tab_l = st.tabs(["Oyuncular", "Takımlar", "Ligler"])

with tab_p:
    c1, c2, c3, c4 = st.columns([3, 4, 2, 2])
    name = c1.text_input("Oyuncu adı", placeholder="Ad yaz…")
    pos = c2.pills("Mevki", list(POS), format_func=POS.get, selection_mode="multi")
    min_min = c3.number_input("En az dakika", 0, 5000, 270, step=90)
    sort = c4.selectbox(
        "Sırala",
        ["goals", "assists", "ga90", "xg", "rating", "minutes"],
        format_func={
            "goals": "Gol",
            "assists": "Asist",
            "ga90": "Gol+asist / 90",
            "xg": "xG",
            "rating": "Puan",
            "minutes": "Dakika",
        }.get,
    )
    rows = explore.players(conn, f, list(pos or []), int(min_min), name.strip())
    if not rows:
        st.info(
            "Bu filtreyle oyuncu yok. Oyuncu istatistiği kadro kaynaklarından (API-Football, ESPN, "
            "WhoScored, FBref) gelir; filtreyi genişlet ya da kaynakları Ayarlar'dan aç."
        )
    else:
        df = pd.DataFrame(rows).sort_values(sort, ascending=False, na_position="last")
        view = df.rename(
            columns={
                "name": "Oyuncu",
                "team": "Takım",
                "pos": "Mevki",
                "games": "Maç",
                "starts": "İlk 11",
                "minutes": "Dakika",
                "goals": "Gol",
                "assists": "Asist",
                "ga90": "G+A/90",
                "shots": "Şut",
                "sot": "İsabetli",
                "xg": "xG",
                "xg90": "xG/90",
                "rating": "Puan",
                "cards": "Kart",
            }
        )
        view["Mevki"] = view["Mevki"].map(POS).fillna("")
        st.caption(f"{len(df)} oyuncu. Bir satıra tıklayınca maç maç dökümü açılır.")
        sel = st.dataframe(
            view.drop(columns=["id"]).astype(object).where(view.drop(columns=["id"]).notna(), "–"),
            hide_index=True,
            width="stretch",
            height=520,
            on_select="rerun",
            selection_mode="single-row",
            key="players_table",
        )
        picked = sel.selection.rows if sel else []
        if picked:
            p = df.iloc[picked[0]]
            st.subheader(f"{p['name']} · {p['team'] or ''}")
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Maç / ilk 11", f"{p['games']} / {p['starts']}")
            m2.metric("Gol / asist", f"{p['goals']} / {p['assists']}")
            m3.metric("G+A / 90", f"{p['ga90']:.2f}".replace(".", ","))
            m4.metric("xG", "–" if pd.isna(p["xg"]) else f"{p['xg']:.2f}".replace(".", ","))
            m5.metric(
                "Ortalama puan", "–" if pd.isna(p["rating"]) else f"{p['rating']:.2f}".replace(".", ",")
            )
            games = pd.DataFrame(explore.player_matches(conn, int(p["id"]), f))
            if len(games):
                games["Tarih"] = games["kickoff_utc"].map(ui.local_time)
                games["Maç"] = (
                    games["home"]
                    + " "
                    + games["home_goals"].astype(str)
                    + "–"
                    + games["away_goals"].astype(str)
                    + " "
                    + games["away"]
                )
                st.dataframe(
                    games[
                        [
                            "Tarih",
                            "league",
                            "Maç",
                            "minutes",
                            "goals",
                            "assists",
                            "shots",
                            "shots_on_target",
                            "xg",
                            "rating",
                            "source",
                        ]
                    ].rename(
                        columns={
                            "league": "Turnuva",
                            "minutes": "Dakika",
                            "goals": "Gol",
                            "assists": "Asist",
                            "shots": "Şut",
                            "shots_on_target": "İsabetli",
                            "xg": "xG",
                            "rating": "Puan",
                            "source": "Kaynak",
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                )

with tab_t:
    rows = explore.teams(conn, f)
    if not rows:
        st.info("Bu filtreyle maç yok.")
    else:
        df = pd.DataFrame(rows).drop(columns=["id"])
        st.caption(f"{len(df)} takım. xG sütunları maç başına; kadro % = ilk 11'i bilinen maçların payı.")
        st.dataframe(
            df.rename(
                columns={
                    "name": "Takım",
                    "country": "Ülke",
                    "games": "Maç",
                    "w": "G",
                    "d": "B",
                    "l": "M",
                    "gf": "AG",
                    "ga": "YG",
                    "ppg": "Puan/maç",
                    "gf90": "AG/maç",
                    "ga90": "YG/maç",
                    "xgf": "xG",
                    "xga": "Rakip xG",
                    "lineup_pct": "Kadro %",
                }
            ),
            hide_index=True,
            width="stretch",
        )

with tab_l:
    rows = explore.leagues(conn, f)
    if not rows:
        st.info("Bu filtreyle maç yok.")
    else:
        st.caption("Ev / beraberlik / deplasman yüzdeleri ve veri kapsamı (xG ve ilk 11 bilinen maç payı).")
        st.dataframe(
            pd.DataFrame(rows)
            .drop(columns=["competition"])
            .rename(
                columns={
                    "name": "Lig",
                    "country": "Ülke",
                    "games": "Maç",
                    "teams": "Takım",
                    "goals": "Gol/maç",
                    "home_w": "Ev %",
                    "draw": "Beraberlik %",
                    "away_w": "Deplasman %",
                    "xg_cov": "xG kapsamı %",
                    "lineup_cov": "Kadro kapsamı %",
                    "last": "Son maç",
                }
            ),
            hide_index=True,
            width="stretch",
        )
