import altair as alt
import pandas as pd
import streamlit as st

from matchsim import service
from matchsim.db import repo

conn = repo.connect()
st.title("🏆 Sezon simülasyonu")
st.caption(
    "Ligin kalan bütün maçları bugünkü modelle 10.000 kez oynatılır; puan eşitliği ligin kurallarıyla "
    "çözülür. Takım güçlerindeki belirsizlik de her sezonda yeniden çekilir. Bu bir bahis tavsiyesi değildir."
)

leagues = conn.execute(
    "SELECT l.id, l.name, l.country FROM leagues l WHERE coalesce(l.country, 'World') != 'World'"
    " AND EXISTS (SELECT 1 FROM matches m WHERE m.competition = l.id AND m.season = l.season"
    " AND m.home_goals IS NOT NULL) ORDER BY l.id != 203, l.name"
).fetchall()
label = {r["id"]: f"{r['name']} · {r['country']}" for r in leagues}
league = st.selectbox("Lig", list(label), format_func=label.get)
LABELS = {
    "champion": "Şampiyon",
    "top2": "İlk 2",
    "top4": "İlk 4",
    "europe": "Avrupa (ilk 4)",
    "relegation": "Küme düşme",
}


@st.cache_data(ttl=3600, show_spinner="10.000 sezon oynatılıyor…")
def outlook(league_id: int) -> dict:
    return service.season_outlook(conn, league_id)


if st.button("Simüle et", type="primary") or st.session_state.get("season_league") == league:
    st.session_state["season_league"] = league
    r = outlook(league)
    st.markdown(
        f"**{r['season']}-{r['season'] + 1} sezonu** · {r['played']} maç oynandı, {r['remaining']} maç kaldı"
    )
    if r["generic_rules"]:
        st.caption(
            "Bu ligin puan eşitliği kuralları ayrıca yazılmadı; genel averaj ve atılan gol kullanıldı."
        )
    df = pd.DataFrame(r["table"])
    show = df.rename(columns={"team": "Takım", "points": "Puan", "xpts": "Beklenen puan", **LABELS})
    st.dataframe(
        show,
        hide_index=True,
        width="stretch",
        column_config={
            "Beklenen puan": st.column_config.NumberColumn(format="%.1f"),
            **{
                LABELS[k]: st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)
                for k in r["places"]
            },
        },
    )
    st.subheader("Sıra dağılımı")
    teams = [row["team"] for row in r["table"]]
    heat = pd.DataFrame(
        [
            {"Takım": t, "Sıra": j + 1, "Olasılık": p}
            for t, probs in zip(teams, r["positions"], strict=True)
            for j, p in enumerate(probs)
        ]
    )
    chart = (
        alt.Chart(heat)
        .mark_rect()
        .encode(
            x=alt.X("Sıra:O", axis=alt.Axis(labelAngle=0)),
            y=alt.Y("Takım:N", sort=teams, title=None),
            color=alt.Color("Olasılık:Q", scale=alt.Scale(scheme="greens"), legend=None),
            tooltip=["Takım", "Sıra", alt.Tooltip("Olasılık:Q", format=".1%")],
        )
        .properties(height=28 * len(teams))
    )
    st.altair_chart(chart, width="stretch")
