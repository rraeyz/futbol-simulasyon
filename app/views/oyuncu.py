"""Oyuncu sayfasi: sezon grafigi, mac dokumu ve takim icindeki yeri."""

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import explore
from matchsim.db import repo
from matchsim.features import player_value

conn = repo.connect()
ui.css()

st.title("🏃 Oyuncu profili")
a, b = player_value.ws_to_api(conn)
players = conn.execute(
    "SELECT p.id, p.name, p.position, t.id AS team_id, t.name AS team, sum(s.minutes) AS minutes"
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

labels = {
    r["id"]: f"{r['name']} · {r['team'] or '—'} ({r['position'] or '?'}, {r['minutes']} dk)"
    for r in players
}
pid = st.selectbox("Oyuncu seçin", list(labels), format_func=labels.get, key="player_page_pick")
picked = next(r for r in players if r["id"] == pid)

rows = explore.player_matches(conn, pid, explore.Filter())
if not rows:
    st.info("Bu oyuncu için maç kaydı bulunamadı.")
    st.stop()

df = pd.DataFrame(rows).sort_values("kickoff_utc")
total_min = int(df["minutes"].fillna(0).sum())
total_goals = int(df["goals"].fillna(0).sum())
total_assists = int(df["assists"].fillna(0).sum())
avg_rating = df["rating"].dropna().mean() if df["rating"].notna().any() else None
total_xg = df["xg"].dropna().sum() if df["xg"].notna().any() else None

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Maç", len(df))
c2.metric("Dakika", total_min)
c3.metric("Gol / Asist", f"{total_goals} / {total_assists}")
c4.metric("Ortalama puan", "–" if avg_rating is None else f"{avg_rating:.2f}".replace(".", ","))
c5.metric("Toplam xG", "–" if total_xg is None else f"{total_xg:.2f}".replace(".", ","))

st.subheader("Sezon grafiği")
df["Tarih"] = pd.to_datetime(df["kickoff_utc"]).dt.strftime("%Y-%m-%d")
df["Gol+Asist"] = df["goals"].fillna(0) + df["assists"].fillna(0)
if df["rating"].notna().any():
    chart = (
        alt.Chart(df.dropna(subset=["rating"]))
        .mark_line(point=True, color="#1f8a5b")
        .encode(
            x=alt.X("Tarih:T", title="Maç tarihi"),
            y=alt.Y("rating:Q", title="Maç puanı", scale=alt.Scale(zero=False)),
            tooltip=["Tarih", "home", "away", "minutes", "goals", "assists", "rating"],
        )
        .properties(height=280)
    )
    st.altair_chart(chart, width="stretch")
else:
    chart = (
        alt.Chart(df)
        .mark_bar(color="#1f8a5b")
        .encode(
            x=alt.X("Tarih:N", title="Maç tarihi"),
            y=alt.Y("Gol+Asist:Q", title="Gol + Asist"),
            tooltip=["Tarih", "home", "away", "minutes", "goals", "assists"],
        )
        .properties(height=280)
    )
    st.altair_chart(chart, width="stretch")

if picked["team_id"] is not None:
    st.subheader(f"Takım içindeki yeri ({picked['team'] or ''})")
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
        )

st.subheader("Maç dökümü")
st.dataframe(
    df[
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
    ].rename(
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
)
