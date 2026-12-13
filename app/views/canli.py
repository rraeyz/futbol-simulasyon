"""Canli mac takibi: lig/durum/takim filtreli ESPN skor tablosu, tam ekran mac detayi ve manuel simulator."""

import html
import time
from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import config, live
from matchsim.db import repo
from matchsim.ingest import espn

conn = repo.connect()
ui.css()


def _render_live_result(res: dict) -> None:
    st.html(ui.prob_bar(res["1x2"]["1"], res["1x2"]["X"], res["1x2"]["2"]))
    m1, m2, m3, m4 = st.columns(4)
    p1, px, p2 = res["1x2"]["1"], res["1x2"]["X"], res["1x2"]["2"]
    m1.html(ui.stat_card(res["home"]["name"], ui.pct(p1), f"adil oran {ui.odds(p1)}"))
    m2.html(ui.stat_card("Beraberlik", ui.pct(px), f"adil oran {ui.odds(px)}"))
    m3.html(ui.stat_card(res["away"]["name"], ui.pct(p2), f"adil oran {ui.odds(p2)}"))
    m4.html(
        ui.stat_card(
            "2.5 Üst",
            ui.pct(res["over_under"]["2.5"]["ust"]),
            f"KG Var {ui.pct(res['btts']['var'])}",
        )
    )
    eh, ea = res["exp_goals"]
    clk = res.get("clock_label") or f"{res['minute']}'"
    st.caption(
        f"Dakika {clk} · Skor {res['home_goals']}-{res['away_goals']} · "
        f"Beklenen maç sonu skoru: {ui.fmt_num(eh, 2)} – {ui.fmt_num(ea, 2)} · "
        f"{ui.fmt_int(res['n'])} simülasyon · {ui.DISCLAIMER}"
    )

    c_left, c_right = st.columns([2, 3])
    with c_left:
        if res["top_scores"]:
            st.markdown("**En olası maç sonu skorları**")
            top_df = pd.DataFrame(
                [
                    {"Skor": f"{i}-{j}", "Olasılık": ui.pct(p), "Adil oran": ui.odds(p)}
                    for i, j, p in res["top_scores"][:8]
                ]
            )
            st.dataframe(top_df, hide_index=True, width="stretch")
    with c_right:
        snaps = live.snapshots(conn, res["match_id"]) if res.get("match_id") else []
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
                    color=alt.Color("Sonuç:N", legend=alt.Legend(orient="top")),
                    tooltip=["minute", "Sonuç", alt.Tooltip("Olasılık:Q", format=".1%")],
                )
                .properties(
                    height=270,
                    padding={"top": 12, "bottom": 8, "left": 6, "right": 6},
                    usermeta={"embedOptions": {"actions": False}},
                )
            )
            st.altair_chart(chart, width="stretch")
        else:
            st.markdown("**Alt / Üst çizgileri**")
            ou_df = pd.DataFrame(
                [
                    {"Çizgi": k, "Alt": ui.pct(v["alt"]), "Üst": ui.pct(v["ust"])}
                    for k, v in res["over_under"].items()
                ]
            )
            st.dataframe(ou_df, hide_index=True, width="stretch")


def _run_event_sim(ev: dict) -> dict:
    ko = ev.get("kickoff_utc") or datetime.now(UTC).isoformat(timespec="seconds")
    return live.simulate_live_match(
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
        state=ev["state"],
        added_minute=int(ev.get("added_minute") or 0),
        remaining_minutes=ev.get("remaining_minutes"),
    )


def _live_detail_screen() -> None:
    """Secili canli mac icin tam ekran detay gorunumu: skorboard, olasiliklar, grafik ve anlik senaryo."""
    ev = st.session_state["live_selected"]
    res = st.session_state.get("live_res")
    if res is None:
        res = st.session_state["live_res"] = _run_event_sim(ev)

    top_l, top_r = st.columns([2, 2])
    if top_l.button("← Canlı maç listesine dön", key="live_back_btn"):
        st.session_state.pop("live_selected", None)
        st.session_state.pop("live_res", None)
        st.session_state.pop("live_whatif", None)
        st.rerun()
    if top_r.button(
        f"🔄 Bu maçı yenile ({ev.get('league_label', 'ESPN')})", key="live_refresh_one", width="stretch"
    ):
        items, errs = live.fetch_espn_live(conn, leagues=[ev["league_code"]])
        for e in errs:
            st.warning(e)
        hit = next((x for x in items if x.get("event_id") == ev.get("event_id")), None)
        if hit and hit["home_team_id"] is not None and hit["away_team_id"] is not None:
            st.session_state["live_selected"] = hit
            st.session_state["live_res"] = _run_event_sim(hit)
            st.session_state.pop("live_whatif", None)
            st.rerun()

    state_lbl = {"in": "🔴 Canlı", "pre": "⏳ Başlamadı", "post": "✅ Bitti"}.get(ev["state"], ev["state"])
    clk = res.get("clock_label") or f"{res['minute']}'"
    red_txt = ""
    if res["home_red"] or res["away_red"]:
        red_txt = f" · 🟥 Kırmızı kart: {res['home_red']} – {res['away_red']}"
    with st.container(border=True):
        st.html(
            f'<div style="text-align:center;padding:0.4rem 0">'
            f'<div class="ms-muted">{html.escape(ev.get("league_label") or "")} · '
            f"{state_lbl} · {html.escape(clk)}{red_txt}</div>"
            f'<div style="font-size:1.75rem;font-weight:700;margin:0.3rem 0">'
            f"{html.escape(res['home']['name'])}  "
            f"{res['home_goals']} – {res['away_goals']}  "
            f"{html.escape(res['away']['name'])}</div>"
            f"</div>"
        )

    _render_live_result(res)

    with st.expander("⚡ Maç içi senaryo: ya şimdi gol veya kırmızı kart olursa?"):
        w1, w2, w3, w4, w5 = st.columns(5)
        w_min = w1.number_input("Dakika", 0, 90, int(res["minute"]), key="wi_min")
        w_hg = w2.number_input("Ev golü", 0, 15, int(res["home_goals"]), key="wi_hg")
        w_ag = w3.number_input("Dep. golü", 0, 15, int(res["away_goals"]), key="wi_ag")
        w_hr = w4.number_input("Ev kırmızı", 0, 4, int(res["home_red"]), key="wi_hr")
        w_ar = w5.number_input("Dep. kırmızı", 0, 4, int(res["away_red"]), key="wi_ar")
        if st.button("Senaryoyu hesapla", type="primary", key="wi_run"):
            ko = ev.get("kickoff_utc") or datetime.now(UTC).isoformat(timespec="seconds")
            st.session_state["live_whatif"] = live.simulate_live_match(
                conn,
                ev["home_team_id"],
                ev["away_team_id"],
                ko,
                int(w_min),
                int(w_hg),
                int(w_ag),
                int(w_hr),
                int(w_ar),
                save_snapshot=False,
                state="in",
            )
        wi = st.session_state.get("live_whatif")
        if wi:
            st.info(
                f"**Senaryo ({wi['minute']}' · {wi['home_goals']}-{wi['away_goals']}):** "
                f"MS 1 {ui.pct(wi['1x2']['1'])} · X {ui.pct(wi['1x2']['X'])} · "
                f"MS 2 {ui.pct(wi['1x2']['2'])} · 2.5 Üst {ui.pct(wi['over_under']['2.5']['ust'])}"
            )


st.title("🔴 Canlı maç takibi")
st.caption(
    "Maç sırasındaki dakika, uzatma süresi, skor ve kırmızı kartlara göre kalan süre dakika bazlı "
    "Monte Carlo ile simüle edilir; canlı oran gerekmez. " + ui.DISCLAIMER
)

if st.session_state.get("live_selected"):
    _live_detail_screen()
    st.stop()

tab_live, tab_manual = st.tabs(["🔴 Canlı skor tablosu (ESPN)", "🎛️ Manuel canlı durum simülatörü"])

with tab_live:
    espn_cfg = config.settings().get("espn") or {}
    all_codes = list(espn.LEAGUES)
    default_codes = [c for c in (espn_cfg.get("leagues") or all_codes) if c in espn.LEAGUES]

    f1, f2, f3 = st.columns([4, 3, 2])
    picked_leagues = f1.multiselect(
        "Lig filtresi (boş = seçili tüm ligler)",
        all_codes,
        default=[],
        format_func=lambda code: espn.LEAGUE_LABELS.get(code, code),
        placeholder=f"Tümü ({len(default_codes)} lig)",
        key="live_league_filter",
        help="Belirli ligler seçerseniz ESPN'den yalnızca o ligler çekilir; boş bırakırsanız Ayarlar'daki "
        "tüm ESPN ligleri taranır.",
    )
    target_leagues = picked_leagues or default_codes

    state_filter = (
        f2.segmented_control(
            "Durum",
            ["all", "in", "pre", "post"],
            default="all",
            format_func={"all": "Tümü", "in": "Canlı", "pre": "Başlayacak", "post": "Biten"}.get,
            key="live_state_filter",
        )
        or "all"
    )
    team_query = f3.text_input("Takım ara", placeholder="Ad yaz…", key="live_team_search").strip().lower()

    c_auto1, c_auto2 = st.columns([2, 3])
    auto_refresh = c_auto1.toggle("Otomatik yenile", value=False, key="live_auto")
    interval = c_auto2.selectbox(
        "Yenileme aralığı",
        [60, 120, 300],
        format_func=lambda s: f"{s // 60} dakikada bir",
        disabled=not auto_refresh,
        key="live_interval",
    )

    @st.fragment(run_every=interval if auto_refresh else None)
    def espn_board_panel() -> None:
        scan_clicked = st.button(
            f"Canlı maçları tara ({len(target_leagues)} lig)",
            type="primary",
            key="scan_live_btn",
        )
        last_ts = float(st.session_state.get("live_last_fetch") or 0.0)
        last_scope = st.session_state.get("live_last_scope")
        due_auto = auto_refresh and (
            last_ts == 0.0 or (time.monotonic() - last_ts) >= interval or last_scope != tuple(target_leagues)
        )
        if scan_clicked or due_auto:
            with st.spinner(f"ESPN'den {len(target_leagues)} lig taranıyor…"):
                items, errs = live.fetch_espn_live(conn, leagues=target_leagues)
            st.session_state["live_items"] = items
            st.session_state["live_errors"] = errs
            st.session_state["live_last_fetch"] = time.monotonic()
            st.session_state["live_last_scope"] = tuple(target_leagues)

        for e in st.session_state.get("live_errors") or []:
            st.warning(e)
        items = st.session_state.get("live_items")
        if items is None:
            st.info(
                "Bugünün canlı ve yakın maçlarını çekmek için 'Canlı maçları tara' düğmesine basın "
                "(yalnızca seçili ligler taranır)."
            )
            return

        filtered = [
            ev
            for ev in items
            if (not picked_leagues or ev.get("league_code") in picked_leagues)
            and (state_filter == "all" or ev.get("state") == state_filter)
            and (
                not team_query
                or team_query in ev["home_name"].lower()
                or team_query in ev["away_name"].lower()
                or team_query in (ev.get("league_label") or "").lower()
            )
        ]
        if not filtered:
            st.info("Bu filtreyle eşleşen ESPN canlı/yakın maç bulunamadı.")
            return

        st.caption(
            f"{len(filtered)} maç listelendi. Simülasyon detayına girmek için 'Canlı simüle et'e basın."
        )
        for i, ev in enumerate(filtered[:40]):
            state_lbl = {"in": "🔴 Canlı", "pre": "⏳ Başlamadı", "post": "✅ Bitti"}.get(
                ev["state"], ev["state"]
            )
            clk_lbl = ev.get("clock_label") or f"{ev['minute']}'"
            red = f" · 🟥 {ev['home_red']}-{ev['away_red']}" if (ev["home_red"] or ev["away_red"]) else ""
            with st.container(border=True):
                c1, c2, c3 = st.columns([5, 3, 2], vertical_alignment="center")
                c1.markdown(
                    f"**{ev['home_name']} {ev['home_goals']} – {ev['away_goals']} {ev['away_name']}**  \n"
                    f"{ev['league_label']} · {state_lbl} ({clk_lbl}){red}"
                )
                c2.caption(ev["status_text"])
                can_sim = ev["home_team_id"] is not None and ev["away_team_id"] is not None
                if c3.button(
                    "Canlı simüle et",
                    key=f"lv_espn_{ev.get('event_id') or i}",
                    disabled=not can_sim,
                    width="stretch",
                ):
                    with st.spinner("Canlı durum simüle ediliyor…"):
                        st.session_state["live_selected"] = ev
                        st.session_state["live_res"] = _run_event_sim(ev)
                        st.session_state.pop("live_whatif", None)
                    st.rerun()

    espn_board_panel()

with tab_manual:
    teams = conn.execute(
        "SELECT t.id, t.name FROM teams t WHERE t.id IN ("
        " SELECT home_team_id FROM matches UNION SELECT away_team_id FROM matches"
        ") ORDER BY t.name COLLATE NOCASE"
    ).fetchall()
    if len(teams) < 2:
        st.info("Manuel canlı simülasyon için veritabanında en az iki takım bulunmalıdır.")
    else:
        tmap = {r["id"]: r["name"] for r in teams}
        c1, c2, c3, c4 = st.columns([4, 4, 2, 2])
        home_id = c1.selectbox("Ev sahibi", list(tmap), format_func=tmap.get, key="lv_h")
        away_id = c2.selectbox(
            "Deplasman", [tid for tid in tmap if tid != home_id], format_func=tmap.get, key="lv_a"
        )
        minute = c3.number_input("Dakika", 0, 90, 45, key="lv_min")
        added_min = c4.number_input("Uzatma (+dk)", 0, 15, 0, key="lv_add")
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
                state="in",
                added_minute=int(added_min),
            )
        if st.session_state.get("live_manual_res"):
            _render_live_result(st.session_state["live_manual_res"])
