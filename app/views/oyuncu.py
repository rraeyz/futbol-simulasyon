"""Oyuncu sayfasi: sezon grafigi, mac dokumu ve takim icindeki yeri."""

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import config, explore
from matchsim.db import repo
from matchsim.features import player_value

conn = repo.connect()
ui.css()

st.title("🏃 Oyuncu profili")
a, b = player_value.ws_to_api(conn)
players = conn.execute(
    "SELECT p.id, p.name, p.position, t.id AS team_id, t.name AS team, sum(s.minutes) AS minutes,"
    " sum(coalesce(s.goals, 0) + coalesce(s.assists, 0)) AS ga,"
    " max(CASE WHEN s.rating IS NOT NULL OR s.rating_ws IS NOT NULL THEN 1 ELSE 0 END) AS has_rating"
    " FROM players p JOIN player_match_stats s ON s.player_id = p.id"
    " LEFT JOIN teams t ON t.id = coalesce(s.team_id, p.team_id)"
    " WHERE s.minutes > 0 GROUP BY p.id ORDER BY minutes DESC LIMIT 2000"
).fetchall()
if not players:
    st.info(
        "Henüz oyuncu istatistiği yok. Oyuncu verileri kadro kaynaklarından (API-Football, ESPN, "
        "WhoScored, FBref) geldikçe burada görünür."
    )
    st.stop()

fav_teams = set((config.settings().get("favorites") or {}).get("teams") or [])
player_ids = [r["id"] for r in players]


def _default_player_index() -> int | None:
    # Yalnizca kullanicinin favori takimi varsa o takimdan en cok sure alan oyuncuyu ac
    for i, r in enumerate(players):
        if r["team_id"] in fav_teams and (r["has_rating"] or r["ga"] > 0):
            return i
    return None


labels = {
    r["id"]: (
        f"{r['name']} · {r['team'] or '—'} "
        f"({ui.pos_label(r['position'])}, {ui.fmt_int(r['minutes'])} dk)"
    )
    for r in players
}
pid = st.selectbox(
    "Oyuncu seçin",
    player_ids,
    index=_default_player_index(),
    format_func=labels.get,
    placeholder="Oyuncu adı veya takım yazarak arayın…",
    key="player_page_pick",
)
if pid is None:
    st.info(
        "İncelemek istediğiniz oyuncuyu yukarıdan arayıp seçin. Takım profilinde bir takımı "
        "⭐ Favorilere eklerseniz o takımın oyuncusu varsayılan olarak gelir."
    )
    st.stop()
picked = next(r for r in players if r["id"] == pid)

rows = explore.player_matches(conn, pid, explore.Filter())
if not rows:
    st.info("Bu oyuncu için maç kaydı bulunamadı.")
    st.stop()

df = pd.DataFrame(rows).sort_values("kickoff_utc")
total_min = int(df["minutes"].fillna(0).sum())
total_goals = int(df["goals"].fillna(0).sum())
total_assists = int(df["assists"].fillna(0).sum())
avg_rating = float(df["rating"].dropna().mean()) if df["rating"].notna().any() else None
total_xg = float(df["xg"].dropna().sum()) if df["xg"].notna().any() else None

c1, c2, c3, c4, c5 = st.columns(5)
c1.html(ui.stat_card("Maç", ui.fmt_int(len(df))))
c2.html(ui.stat_card("Dakika", ui.fmt_int(total_min)))
c3.html(ui.stat_card("Gol / Asist", f"{total_goals} / {total_assists}"))
c4.html(ui.stat_card("Ortalama puan", ui.fmt_num(avg_rating, 2)))
c5.html(
    ui.stat_card(
        "Toplam xG",
        ui.fmt_num(total_xg, 2),
        "" if total_xg is not None else "FBref açıkken dolar",
    )
)

st.subheader("Sezon grafiği")
df["Tarih"] = pd.to_datetime(df["kickoff_utc"]).dt.strftime("%d.%m.%Y")
df["TarihISO"] = pd.to_datetime(df["kickoff_utc"]).dt.strftime("%Y-%m-%d")
df["Gol+Asist"] = df["goals"].fillna(0) + df["assists"].fillna(0)
if df["rating"].notna().any():
    chart = (
        alt.Chart(df.dropna(subset=["rating"]))
        .mark_line(point=True, color="#1f8a5b")
        .encode(
            x=alt.X("TarihISO:T", title="Maç tarihi"),
            y=alt.Y("rating:Q", title="Maç puanı", scale=alt.Scale(zero=False), axis=alt.Axis(format=".2f")),
            tooltip=[
                "Tarih",
                "home",
                "away",
                "minutes",
                "goals",
                "assists",
                alt.Tooltip("rating:Q", format=".2f"),
            ],
        )
        .properties(height=280, usermeta={"embedOptions": {"actions": False}})
    )
    st.altair_chart(chart, width="stretch")
elif float(df["Gol+Asist"].sum()) > 0:
    chart = (
        alt.Chart(df)
        .mark_bar(color="#1f8a5b")
        .encode(
            x=alt.X("Tarih:N", title="Maç tarihi"),
            y=alt.Y("Gol+Asist:Q", title="Gol + Asist", axis=alt.Axis(format=".0f")),
            tooltip=["Tarih", "home", "away", "minutes", "goals", "assists"],
        )
        .properties(height=280, usermeta={"embedOptions": {"actions": False}})
    )
    st.altair_chart(chart, width="stretch")
else:
    st.info(
        "Bu oyuncu için kayıtlı maç puanı veya gol/asist katkısı bulunmuyor; yalnızca süre dökümü "
        "aşağıdaki maç tablosunda listelenmektedir."
    )

if picked["team_id"] is not None:
    st.subheader(f"Takım içindeki yeri ({picked['team'] or '—'})")
    mates = conn.execute(
        "SELECT p.id, p.name, coalesce(max(s.position), p.position) AS pos,"
        " sum(s.minutes) AS minutes, sum(coalesce(s.goals, 0)) AS goals,"
        " sum(coalesce(s.assists, 0)) AS assists,"
        " avg(coalesce(s.rating, ? + ? * s.rating_ws)) AS rating"
        " FROM player_match_stats s JOIN players p ON p.id = s.player_id"
        " WHERE coalesce(s.team_id, p.team_id) = ? AND s.minutes > 0"
        " GROUP BY p.id ORDER BY minutes DESC",
        (a, b, picked["team_id"]),
    ).fetchall()
    mdf = pd.DataFrame([dict(r) for r in mates])
    if not mdf.empty:
        mdf["G+A/90"] = ((mdf["goals"] + mdf["assists"]) * 90 / mdf["minutes"]).round(2)
        mdf["pos"] = mdf["pos"].map(ui.pos_label)
        mdf["rating"] = pd.to_numeric(mdf["rating"], errors="coerce").round(2)
        min_rank = int((mdf["minutes"] > total_min).sum()) + 1
        ga90_val = (total_goals + total_assists) * 90 / max(1, total_min)
        ga_rank = int((mdf["G+A/90"] > ga90_val).sum()) + 1
        st.caption(
            f"Takımda süre sıralaması: **{min_rank}. / {len(mdf)}** · "
            f"G+A/90 sıralaması: **{ga_rank}. / {len(mdf)}**"
        )
        st.dataframe(
            mdf.rename(
                columns={
                    "name": "Oyuncu",
                    "pos": "Mevki",
                    "minutes": "Dakika",
                    "goals": "Gol",
                    "assists": "Asist",
                    "rating": "Puan",
                }
            ).drop(columns=["id"]),
            hide_index=True,
            width="stretch",
            column_config={
                "G+A/90": st.column_config.NumberColumn(format="%.2f"),
                "Puan": st.column_config.NumberColumn(format="%.2f"),
            },
        )

st.subheader("Maç dökümü")
match_view = df[
    [
        "Tarih",
        "league",
        "home",
        "away",
        "minutes",
        "goals",
        "assists",
        "shots",
        "shots_on_target",
        "xg",
        "rating",
        "source",
    ]
].copy()
match_view["league"] = match_view["league"].fillna("—")
match_view["source"] = match_view["source"].fillna("—")
for col in ("xg", "rating"):
    match_view[col] = pd.to_numeric(match_view[col], errors="coerce")
st.dataframe(
    match_view.rename(
        columns={
            "league": "Turnuva",
            "home": "Ev",
            "away": "Deplasman",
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
        "xG": st.column_config.NumberColumn(format="%.2f"),
        "Puan": st.column_config.NumberColumn(format="%.2f"),
    },
)
