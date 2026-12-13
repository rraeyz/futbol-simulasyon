import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import export, service
from matchsim.db import repo

conn = repo.connect()
ui.css()
st.title("🏆 Sezon simülasyonu")
st.caption(
    "Ligin kalan bütün maçları bugünkü modelle 10.000 kez oynatılır; puan eşitliği ligin kurallarıyla "
    "çözülür. Takım güçlerindeki belirsizlik de her sezonda yeniden çekilir. " + ui.DISCLAIMER
)

leagues = conn.execute(
    "SELECT l.id, l.name, l.country FROM leagues l WHERE coalesce(l.country, 'World') != 'World'"
    " AND EXISTS (SELECT 1 FROM matches m WHERE m.competition = l.id AND m.season = l.season"
    " AND m.home_goals IS NOT NULL) ORDER BY l.id != 203, l.name"
).fetchall()
label = {r["id"]: f"{ui.comp_label(r['id'], r['name'])} · {ui.country_tr(r['country'])}" for r in leagues}
if not leagues:
    st.info(
        "Henüz lig verisi yok. Program açılışta ücretsiz kaynaklardan sonuçları indirir (ilk açılışta birkaç "
        "dakika sürer); hemen başlatmak için Ayarlar → Veri kaynakları → 'Verileri şimdi güncelle'."
    )
    st.stop()
league = st.selectbox("Lig", list(label), format_func=label.get)
STANDING = {
    "rank": "#",
    "team": "Takım",
    "played": "O",
    "w": "G",
    "d": "B",
    "l": "M",
    "gd": "AV",
    "points": "P",
    "xpts": "B. Puan",
}
LABELS = {
    "champion": "Şamp.",
    "top2": "İlk 2",
    "top4": "İlk 4",
    "europe": "Avrupa",
    "relegation": "Düşme",
}


@st.cache_data(ttl=3600, show_spinner="10.000 sezon oynatılıyor…")
def outlook(league_id: int, pins: tuple = ()) -> dict:
    ready = None if pins else service.precomputed(conn, "season", league_id)
    return ready or service.season_outlook(conn, league_id, pinned={(h, a): (x, y) for h, a, x, y in pins})


def pin_editor(r: dict) -> None:
    """Senaryo: kullanici kalan bir maci istedigi skorla sabitler."""
    pins = st.session_state.setdefault("pins", {}).setdefault(league, [])
    with st.expander(f"🎯 Senaryo: maç sabitle ({len(pins)} sabit)"):
        teams = r["teams"]
        ids = sorted(teams, key=lambda t: teams[t])
        c1, c2, c3, c4, c5 = st.columns([4, 1, 1, 4, 2], vertical_alignment="bottom")
        h = c1.selectbox("Ev sahibi", ids, format_func=teams.get, key="pin_h")
        x = c2.number_input("Gol", 0, 15, 1, key="pin_x")
        y = c3.number_input("Gol ", 0, 15, 0, key="pin_y")
        a = c4.selectbox("Deplasman", [t for t in ids if t != h], format_func=teams.get, key="pin_a")
        if c5.button("Sabitle", width="stretch"):
            pins[:] = [p for p in pins if (p[0], p[1]) != (h, a)] + [(h, a, int(x), int(y))]
            st.rerun()
        for i, (ph, pa, px, py) in enumerate(pins):
            d1, d2 = st.columns([8, 1])
            d1.write(f"{teams[ph]} {px}-{py} {teams[pa]}")
            if d2.button("Kaldır", key=f"unpin_{i}"):
                pins.pop(i)
                st.rerun()
        st.caption("Sabitlenen maç oynanmışsa yok sayılır. Sabit varken sonuçlar 'senaryo'dur.")


if (
    st.button("Simüle et", type="primary")
    or st.session_state.get("season_league") == league
    or service.precomputed(conn, "season", league) is not None  # gece hesaplandi: dugmesiz gosterilir
):
    st.session_state["season_league"] = league
    r = outlook(league, tuple(st.session_state.get("pins", {}).get(league, [])))
    st.markdown(
        f"**{r['season']}-{r['season'] + 1} sezonu** · {r['played']} maç oynandı, {r['remaining']} maç kaldı"
    )
    if r["pinned"]:
        st.warning(f"Senaryo: {r['pinned']} maç elle sabitlendi; sonuçlar gerçek tahmin değildir.")
    pin_editor(r)
    if r["generic_rules"]:
        st.caption(
            "Bu ligin puan eşitliği kuralları ayrıca yazılmadı; genel averaj ve atılan gol kullanıldı."
        )
    df = pd.DataFrame(r["table"]).sort_values("rank")
    st.caption(
        "Tablo bugünkü puan durumuna göre dizili; B. Puan (beklenen puan) ve olasılıklar sezon sonu içindir. "
        "Başlığa tıklayarak yeniden sıralayabilirsiniz."
    )
    show = df[list(STANDING) + r["places"]].rename(columns={**STANDING, **LABELS})
    compact_int = st.column_config.NumberColumn(width="small")
    st.dataframe(
        show,
        hide_index=True,
        width="stretch",
        column_config={
            "#": compact_int,
            "O": compact_int,
            "G": compact_int,
            "B": compact_int,
            "M": compact_int,
            "AV": compact_int,
            "P": compact_int,
            "B. Puan": st.column_config.NumberColumn("B. Puan", format="%.1f", width="small"),
            **{
                LABELS[k]: st.column_config.ProgressColumn(
                    LABELS[k], format="percent", min_value=0, max_value=1, width="small"
                )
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
        .properties(height=28 * len(teams), usermeta={"embedOptions": {"actions": False}})
    )
    st.altair_chart(chart, width="stretch")
    dl1, dl2 = st.columns(2)
    md_season = export.season_markdown(r, label[league])
    dl1.download_button(
        "Sezon raporunu indir (Markdown)",
        md_season,
        file_name=f"sezon-{league}-{r['season']}.md",
        mime="text/markdown",
        width="stretch",
    )
    dl2.download_button(
        "Tabloyu indir (CSV)",
        show.to_csv(index=False),
        file_name=f"sezon-{league}-{r['season']}.csv",
        mime="text/csv",
        width="stretch",
    )
