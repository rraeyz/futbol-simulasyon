"""Canli mac takibi: ESPN canli skor tablosu, dakika bazli Monte Carlo ve olasilik grafigi."""

from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import config, live
from matchsim.db import repo

conn = repo.connect()
ui.css()

st.title("🔴 Canlı maç takibi")
st.caption(
    "Maç sırasındaki dakika, skor ve kırmızı kartlara göre kalan süre dakika bazlı Monte Carlo ile "
    "simüle edilir; canlı oran gerekmez. " + ui.DISCLAIMER
)

c_auto1, c_auto2 = st.columns([2, 3])
auto_refresh = c_auto1.toggle("Otomatik yenile", value=False, key="live_auto")
interval = c_auto2.selectbox(
    "Yenileme aralığı",
    [60, 120, 300],
    format_func=lambda s: f"{s // 60} dakikada bir",
    disabled=not auto_refresh,
    key="live_interval",
)


def _render_live_result(res: dict) -> None:
    st.html(ui.prob_bar(res["1x2"]["1"], res["1x2"]["X"], res["1x2"]["2"]))
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(res["home"]["name"], ui.pct(res["1x2"]["1"]), f"adil oran {ui.odds(res['1x2']['1'])}")
    m2.metric("Beraberlik", ui.pct(res["1x2"]["X"]), f"adil oran {ui.odds(res['1x2']['X'])}")
    m3.metric(res["away"]["name"], ui.pct(res["1x2"]["2"]), f"adil oran {ui.odds(res['1x2']['2'])}")
    m4.metric("2.5 Üst / KG Var", ui.pct(res["over_under"]["2.5"]["ust"]), f"KG {ui.pct(res['btts']['var'])}")
    eh, ea = res["exp_goals"]
    st.caption(
        f"Dakika {res['minute']}' · Skor {res['home_goals']}-{res['away_goals']} · "
        f"Beklenen maç sonu skoru: {eh:.2f} – {ea:.2f} · {res['n']:,} simülasyon. "
        .replace(".", ",")
        + ui.DISCLAIMER
    )
    if res["top_scores"]:
        top_df = pd.DataFrame(
            [
                {"Skor": f"{i}-{j}", "Olasılık": ui.pct(p), "Adil oran": ui.odds(p)}
                for i, j, p in res["top_scores"][:6]
            ]
        )
        st.dataframe(top_df, hide_index=True, width="content")
    if res.get("match_id"):
        snaps = live.snapshots(conn, res["match_id"])
        if len(snaps) >= 2:
            st.markdown("**Maç boyunca olasılık değişimi**")
            sdf = pd.DataFrame(snaps)
            melted = sdf.melt(
                id_vars=["minute"],
                value_vars=["p_home", "p_draw", "p_away"],
                var_name="Sonuç",
                value_name="Olasılık",
            )
            melted["Sonuç"] = melted["Sonuç"].map(
                {"p_home": res["home"]["name"], "p_draw": "Beraberlik", "p_away": res["away"]["name"]}
            )
            chart = (
                alt.Chart(melted)
                .mark_line(point=True)
                .encode(
                    x=alt.X("minute:Q", title="Dakika", scale=alt.Scale(domain=[0, 90])),
                    y=alt.Y("Olasılık:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
                    color="Sonuç:N",
                    tooltip=["minute", "Sonuç", alt.Tooltip("Olasılık:Q", format=".1%")],
                )
                .properties(height=260)
            )
            st.altair_chart(chart, width="stretch")


@st.fragment(run_every=interval if auto_refresh else None)
def espn_board_panel() -> None:
    st.subheader("ESPN canlı skor tablosu")
    espn_cfg = config.settings().get("espn") or {}
    leagues = espn_cfg.get("leagues") or ["tur.1", "eng.1", "esp.1", "ita.1", "ger.1", "fra.1"]
    if st.button("Canlı maçları tara (ESPN)", type="primary", key="scan_live_btn") or auto_refresh:
        items, errs = live.fetch_espn_live(conn, leagues=leagues)
        st.session_state["live_items"] = items
        st.session_state["live_errors"] = errs
    for e in st.session_state.get("live_errors") or []:
        st.warning(e)
    items = st.session_state.get("live_items")
    if items is None:
        st.info("Bugünün canlı ve yakın maçlarını çekmek için 'Canlı maçları tara (ESPN)' düğmesine basın.")
        return
    if not items:
        st.info("Seçili liglerde bugün için ESPN canlı/yakın maç bulunamadı.")
        return
    for i, ev in enumerate(items[:30]):
        state_lbl = {"in": "🔴 Canlı", "pre": "⏳ Başlamadı", "post": "✅ Bitti"}.get(
            ev["state"], ev["state"]
        )
        red = ""
        if ev["home_red"] or ev["away_red"]:
            red = f" · 🟥 {ev['home_red']}-{ev['away_red']}"
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 3, 2], vertical_alignment="center")
            c1.markdown(
                f"**{ev['home_name']} {ev['home_goals']} – {ev['away_goals']} {ev['away_name']}**  \n"
                f"{ev['league_label']} · {state_lbl} ({ev['minute']}'){red}"
            )
            c2.caption(ev["status_text"])
            can_sim = ev["home_team_id"] is not None and ev["away_team_id"] is not None
            if c3.button("Canlı simüle et", key=f"lv_espn_{i}", disabled=not can_sim, width="stretch"):
                ko = ev["kickoff_utc"] or datetime.now(UTC).isoformat(timespec="seconds")
                st.session_state["live_res"] = live.simulate_live_match(
                    conn,
                    ev["home_team_id"],
                    ev["away_team_id"],
                    ko,
                    ev["minute"],
                    ev["home_goals"],
                    ev["away_goals"],
                    ev["home_red"],
                    ev["away_red"],
                    match_id=ev["match_id"],
                )
    if st.session_state.get("live_res"):
        _render_live_result(st.session_state["live_res"])


espn_board_panel()

st.divider()
st.subheader("Manuel canlı durum simülatörü")
teams = conn.execute(
    "SELECT t.id, t.name FROM teams t WHERE t.id IN ("
    " SELECT home_team_id FROM matches UNION SELECT away_team_id FROM matches"
    ") ORDER BY t.name COLLATE NOCASE"
).fetchall()
if len(teams) < 2:
    st.info("Manuel canlı simülasyon için veritabanında en az iki takım bulunmalıdır.")
    st.stop()
tmap = {r["id"]: r["name"] for r in teams}
c1, c2, c3 = st.columns([4, 4, 2])
home_id = c1.selectbox("Ev sahibi", list(tmap), format_func=tmap.get, key="lv_h")
away_id = c2.selectbox(
    "Deplasman", [tid for tid in tmap if tid != home_id], format_func=tmap.get, key="lv_a"
)
minute = c3.number_input("Dakika", 0, 90, 45, key="lv_min")
s1, s2, s3, s4 = st.columns(4)
hg = s1.number_input("Ev golü", 0, 15, 0, key="lv_hg")
ag = s2.number_input("Deplasman golü", 0, 15, 0, key="lv_ag")
hr = s3.number_input("Ev kırmızı kart", 0, 4, 0, key="lv_hr")
ar = s4.number_input("Dep. kırmızı kart", 0, 4, 0, key="lv_ar")
if st.button("Canlı durumu simüle et", type="primary", key="lv_manual_btn"):
    ko = datetime.now(UTC).isoformat(timespec="seconds")
    st.session_state["live_manual_res"] = live.simulate_live_match(
        conn,
        home_id,
        away_id,
        ko,
        int(minute),
        int(hg),
        int(ag),
        int(hr),
        int(ar),
        save_snapshot=False,
    )
if st.session_state.get("live_manual_res"):
    _render_live_result(st.session_state["live_manual_res"])
