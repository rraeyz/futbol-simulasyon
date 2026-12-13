"""Kesfet: oyuncu, takim ve lig tablolari; ulke, kulup/milli, lig, takim ve tarih filtresi ortak."""

from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui

from matchsim import explore, service
from matchsim.db import repo

conn = repo.connect()
ui.css()
POS = ui.POS_LONG

st.title("🔎 Keşfet")
st.caption(
    "Lig, takım ve ülke seçip fikstürü gör, istediğin maçı simüle et; oyuncuları, takımları ve ligleri "
    "incele. Oyuncu puanı API-Football ölçeğinde."
)

today = datetime.now(UTC).date()
opts = explore.fixture_options(
    conn, (today - timedelta(days=730)).isoformat(), (today + timedelta(days=120)).isoformat()
)
if not opts["teams"]:
    st.info("Henüz maç yok. Program açıkken veriler her gün kendiliğinden güncellenir.")
    st.stop()

sel_f = ui.match_filter("kf", opts)
countries, kind, leagues, teams = sel_f["countries"], sel_f["kind"], sel_f["leagues"], sel_f["teams"]
span = st.date_input(
    "Tarih aralığı (oyuncu, takım ve lig tabloları)",
    (today - timedelta(days=365), today),
    max_value=today,
    format="DD.MM.YYYY",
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

tab_f, tab_p, tab_t, tab_l = st.tabs(["Fikstür", "Oyuncular", "Takımlar", "Ligler"])


def simulate(m: dict) -> None:
    with st.spinner("Hesaplanıyor…"):
        res = service.run_fixture(conn, m)
    st.session_state["sim"] = res["id"]
    st.switch_page("views/maclar.py")


def fixture_list(fx: explore.Filter, key: str) -> None:
    """Fikstur: yaklasan ya da oynanmis maclar, tarihe gore; her mac tek tikla simule edilir."""
    c1, c2 = st.columns([3, 2])
    when = (
        c1.segmented_control(
            "Maçlar",
            ["upcoming", "played", "all"],
            default="upcoming",
            format_func={"upcoming": "Yaklaşan", "played": "Oynanmış", "all": "Tümü"}.get,
            key=f"{key}_w",
        )
        or "upcoming"
    )
    shown = st.session_state.get(f"{key}_n", 40)
    games = explore.fixtures(conn, fx, when, limit=shown + 1)
    c2.caption(
        "Oynanmış maç da simüle edilebilir: yalnızca o maçtan önceki veri kullanılır, "
        "sonuçla karşılaştırılır."
    )
    if not games:
        st.info(
            "Bu filtreyle maç yok. Bir lig ya da takım seç; yaklaşan maçlar fikstür güncellendikçe gelir."
        )
        return
    day = None
    for m in games[:shown]:
        local = ui.local_time(m["kickoff_utc"])
        if local[:10] != day:
            day = local[:10]
            st.markdown(f"**{day}**")
        with st.container(border=True):
            a, b, c, d = st.columns([2, 6, 4, 2], vertical_alignment="center")
            lg_lbl = ui.comp_label(m.get("competition"), m.get("league"))
            a.caption(f"{local[11:]}\n\n{lg_lbl}" + (f" · {m['round']}" if m["round"] else ""))
            played = m["home_goals"] is not None
            score = f"**{m['home_goals']} – {m['away_goals']}**" if played else "–"
            live_flag = not played and m["kickoff_utc"] < datetime.now(UTC).isoformat()
            b.markdown(f"{m['home']}  {score}  {m['away']}" + (" · *Başladı*" if live_flag else ""))
            if m["p_home"] is not None:
                c.html(ui.prob_bar(m["p_home"], m["p_draw"], m["p_away"]))
            if d.button("Simüle et", key=f"{key}_s_{m['id']}", width="stretch"):
                simulate(m)
    if len(games) > shown and st.button("Daha fazla göster", key=f"{key}_more"):
        st.session_state[f"{key}_n"] = shown + 40
        st.rerun()


with tab_f:
    fixture_list(
        explore.Filter(countries=countries, kind=kind, leagues=leagues, teams=teams),
        "fx",
    )

with tab_p:
    # Filtreleri 2 genis seride bolerek Mevki seceneklerinin (Kaleci/Defans/Orta saha/Forvet)
    # dar sutunda kirpilmasini onle
    r1_1, r1_2, r1_3 = st.columns([4, 2, 3])
    name = r1_1.text_input("Oyuncu adı", placeholder="Ad yaz…")
    min_min = r1_2.number_input("En az dakika", 0, 5000, 270, step=90)
    sort = r1_3.selectbox(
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
    pos = st.pills("Mevki", list(POS), format_func=POS.get, selection_mode="multi", key="kf_pos")
    rows = explore.players(conn, f, list(pos or []), int(min_min), name.strip())
    if not rows:
        if name.strip() and int(min_min) > 0:
            relaxed = explore.players(conn, f, list(pos or []), 0, name.strip())
            if relaxed:
                st.info(
                    f"'{name.strip()}' için '{int(min_min)} dk' sınırı altında "
                    f"**{len(relaxed)}** oyuncu bulundu. Görmek için yukarıdaki **En az dakika** "
                    "değerini **0** yapın (daha fazla maç verisi için Ayarlar'dan veri çekebilirsiniz)."
                )
            else:
                st.info(
                    "Bu filtreyle oyuncu yok. Oyuncu istatistiği kadro kaynaklarından "
                    "(API-Football, ESPN, WhoScored, FBref) gelir; filtreyi genişlet ya da kaynakları "
                    "Ayarlar'dan aç."
                )
        else:
            st.info(
                "Bu filtreyle oyuncu yok. Oyuncu istatistiği kadro kaynaklarından (API-Football, ESPN, "
                "WhoScored, FBref) gelir; filtreyi genişlet ya da kaynakları Ayarlar'dan aç."
            )
    else:
        df = pd.DataFrame(rows).sort_values(sort, ascending=False, na_position="last").reset_index(drop=True)
        drop_cols = [c for c in ("id", "xg_source_kind") if c in df.columns]
        view = df.drop(columns=drop_cols).rename(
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
                "xg_est": "~xG (vekil)",
                "xg90": "xG/90",
                "rating": "Puan",
                "cards": "Kart",
            }
        )
        view["Takım"] = view["Takım"].fillna("—")
        view["Mevki"] = view["Mevki"].map(lambda v: ui.pos_label(v, long=True))
        for num_col in ("G+A/90", "xG", "~xG (vekil)", "xG/90", "Puan"):
            if num_col in view.columns:
                view[num_col] = view[num_col].map(ui.fmt_num)
        for int_col in ("Maç", "İlk 11", "Dakika", "Gol", "Asist", "Şut", "İsabetli", "Kart"):
            view[int_col] = pd.to_numeric(view[int_col], errors="coerce").fillna(0).astype(int)
        st.caption(f"{ui.fmt_int(len(df))} oyuncu. Bir satıra tıklayınca maç maç dökümü açılır.")
        sel = st.dataframe(
            view,
            hide_index=True,
            width="stretch",
            height=520,
            on_select="rerun",
            selection_mode="single-row",
            key="players_table",
            column_config={
                "G+A/90": st.column_config.TextColumn("G+A/90"),
                "xG": st.column_config.TextColumn(
                    "xG", help="Gerçek oyuncu xG'si (Understat / FBref); yoksa — gösterilir"
                ),
                "~xG (vekil)": st.column_config.TextColumn(
                    "~xG (vekil)", help="Gerçek xG yoksa şut/isabetli şuttan tahmini vekil"
                ),
                "xG/90": st.column_config.TextColumn("xG/90"),
                "Puan": st.column_config.TextColumn("Puan"),
            },
        )
        picked = sel.selection.rows if sel else []
        if picked:
            p = df.iloc[picked[0]]
            st.subheader(f"{p['name']} · {p['team'] or '—'}")
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.html(ui.stat_card("Maç / İlk 11", f"{int(p['games'])} / {int(p['starts'])}"))
            m2.html(ui.stat_card("Gol / Asist", f"{int(p['goals'])} / {int(p['assists'])}"))
            m3.html(ui.stat_card("G+A / 90", ui.fmt_num(p["ga90"], 2)))
            m4.html(ui.stat_card("xG", ui.fmt_num(None if pd.isna(p["xg"]) else float(p["xg"]), 2)))
            m5.html(
                ui.stat_card(
                    "Ortalama puan", ui.fmt_num(None if pd.isna(p["rating"]) else float(p["rating"]), 2)
                )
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
                games["league"] = games["league"].fillna("—")
                games["source"] = games["source"].fillna("—")
                games["xg"] = games["xg"].map(ui.fmt_num)
                games["rating"] = games["rating"].map(ui.fmt_num)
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
                    column_config={
                        "xG": st.column_config.TextColumn("xG"),
                        "Puan": st.column_config.TextColumn("Puan"),
                    },
                )

with tab_t:
    rows = explore.teams(conn, f)
    if not rows:
        st.info("Bu filtreyle maç yok.")
    else:
        df = pd.DataFrame(rows).drop(columns=["id"])
        df["country"] = df["country"].map(ui.country_tr)
        for c in ("xgf", "xga"):
            if c in df.columns:
                df[c] = df[c].map(ui.fmt_num)
        st.caption(
            f"{ui.fmt_int(len(df))} takım. xG sütunları maç başına; kadro % = ilk 11'i bilinen maçların payı."
        )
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
            column_config={
                "Puan/maç": st.column_config.NumberColumn(format="%.2f"),
                "AG/maç": st.column_config.NumberColumn(format="%.2f"),
                "YG/maç": st.column_config.NumberColumn(format="%.2f"),
                "xG": st.column_config.TextColumn("xG"),
                "Rakip xG": st.column_config.TextColumn("Rakip xG"),
                "Kadro %": st.column_config.NumberColumn(format="%d%%"),
            },
        )

with tab_l:
    rows = explore.leagues(conn, f)
    if not rows:
        st.info("Bu filtreyle maç yok.")
    else:
        st.caption(
            "Ev / beraberlik / deplasman yüzdeleri ve veri kapsamı (xG ve ilk 11 bilinen maç payı). "
            "Bir lige tıklayınca fikstürü açılır."
        )
        ldf = pd.DataFrame(rows)
        ldf["name"] = [ui.comp_label(r["competition"], r["name"]) for r in rows]
        ldf["country"] = ldf["country"].map(ui.country_tr)
        lsel = st.dataframe(
            ldf.drop(columns=["competition"]).rename(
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
            on_select="rerun",
            selection_mode="single-row",
            key="leagues_table",
            column_config={
                "Gol/maç": st.column_config.NumberColumn(format="%.2f"),
                "Ev %": st.column_config.NumberColumn(format="%d%%"),
                "Beraberlik %": st.column_config.NumberColumn(format="%d%%"),
                "Deplasman %": st.column_config.NumberColumn(format="%d%%"),
                "xG kapsamı %": st.column_config.NumberColumn(format="%d%%"),
                "Kadro kapsamı %": st.column_config.NumberColumn(format="%d%%"),
            },
        )
        if lsel and lsel.selection.rows:
            lg = rows[lsel.selection.rows[0]]
            st.subheader(f"{ui.comp_label(lg['competition'], lg['name'])} fikstürü")
            fixture_list(explore.Filter(leagues=[lg["competition"]], teams=teams), "lfx")
