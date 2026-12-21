"""Canli mac takibi: lig/durum/takim filtreli ESPN skor tablosu, tam ekran detay, pazarlar ve kupon."""

import html
import time
from datetime import UTC, datetime

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import config, live
from matchsim.ingest import espn

conn = ui.conn()
ui.css()


def _live_markets_table(res: dict) -> list[tuple[str, float]]:
    p1, px, p2 = res["1x2"]["1"], res["1x2"]["X"], res["1x2"]["2"]
    dc = res.get("double_chance") or {"1X": p1 + px, "12": p1 + p2, "X2": px + p2}
    ou = res["over_under"]
    btts = res["btts"]
    return [
        (f"MS 1 ({res['home']['name']})", p1),
        ("MS X (Beraberlik)", px),
        (f"MS 2 ({res['away']['name']})", p2),
        ("Çifte Şans 1X", dc["1X"]),
        ("Çifte Şans 12", dc["12"]),
        ("Çifte Şans X2", dc["X2"]),
        ("1.5 Üst", ou["1.5"]["ust"]),
        ("1.5 Alt", ou["1.5"]["alt"]),
        ("2.5 Üst", ou["2.5"]["ust"]),
        ("2.5 Alt", ou["2.5"]["alt"]),
        ("3.5 Üst", ou["3.5"]["ust"]),
        ("3.5 Alt", ou["3.5"]["alt"]),
        ("KG Var", btts["var"]),
        ("KG Yok", btts["yok"]),
    ]


def _render_live_coupon(res: dict, coupon_key: str) -> None:
    opts = _live_markets_table(res)
    labels = [name for name, _ in opts]
    probs = dict(opts)
    with st.expander("🎫 Canlı kupona ekle (sol menüdeki kuponla birleşir)"):
        st.caption(
            "Seçtiğiniz pazarın olasılığı ve adil oranı sol menüdeki Kupon özetine eklenir. " + ui.DISCLAIMER
        )
        c1, c2 = st.columns([4, 2], vertical_alignment="bottom")
        pick = c1.selectbox(
            "Pazar seçin",
            labels,
            format_func=lambda n: f"{n} · {ui.pct(probs[n])} (adil oran {ui.odds(probs[n])})",
            key=f"live_cp_pick_{coupon_key}",
        )
        if c2.button("Kupona ekle", type="primary", key=f"live_cp_add_{coupon_key}", width="stretch"):
            coupon = st.session_state.setdefault("coupon", {})
            clk = res.get("clock_label") or f"{res['minute']}'"
            coupon[f"live:{coupon_key}"] = {
                "label": f"🔴 {res['home']['name']} – {res['away']['name']} ({clk})",
                "picks": [pick],
                "p": float(probs[pick]),
            }
            st.toast(f"Kupona eklendi: {pick}")
            st.rerun()


def _render_live_result(res: dict, key_suffix: str = "main") -> None:
    p1, px, p2 = res["1x2"]["1"], res["1x2"]["X"], res["1x2"]["2"]
    dc = res.get("double_chance") or {"1X": p1 + px, "12": p1 + p2, "X2": px + p2}
    st.html(ui.prob_bar(p1, px, p2))
    m1, m2, m3, m4 = st.columns(4)
    m1.html(ui.stat_card(res["home"]["name"], ui.pct(p1), f"adil oran {ui.odds(p1)}"))
    m2.html(ui.stat_card("Beraberlik", ui.pct(px), f"adil oran {ui.odds(px)}"))
    m3.html(ui.stat_card(res["away"]["name"], ui.pct(p2), f"adil oran {ui.odds(p2)}"))
    m4.html(
        ui.stat_card(
            "2.5 Üst / KG Var",
            f"{ui.pct(res['over_under']['2.5']['ust'])} / {ui.pct(res['btts']['var'])}",
            f"1X {ui.pct(dc['1X'])} · X2 {ui.pct(dc['X2'])}",
        )
    )
    eh, ea = res["exp_goals"]
    clk = res.get("clock_label") or f"{res['minute']}'"
    st.caption(
        f"Dakika {clk} · Skor {res['home_goals']}-{res['away_goals']} · "
        f"Beklenen maç sonu skoru: {ui.fmt_num(eh, 2)} – {ui.fmt_num(ea, 2)} · "
        f"{ui.fmt_int(res['n'])} simülasyon · {ui.DISCLAIMER}"
    )

    c_left, c_mid, c_right = st.columns([2, 2, 2])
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
    with c_mid:
        st.markdown("**Alt / Üst ve Adil Oranlar**")
        ou_df = pd.DataFrame(
            [
                {
                    "Çizgi": k,
                    "Alt": f"{ui.pct(v['alt'])} ({ui.odds(v['alt'])})",
                    "Üst": f"{ui.pct(v['ust'])} ({ui.odds(v['ust'])})",
                }
                for k, v in res["over_under"].items()
            ]
        )
        st.dataframe(ou_df, hide_index=True, width="stretch")
    with c_right:
        st.markdown("**Çifte Şans & Karşılıklı Gol**")
        extra_df = pd.DataFrame(
            [
                {"Pazar": "Çifte Şans 1X", "Olasılık": ui.pct(dc["1X"]), "Adil oran": ui.odds(dc["1X"])},
                {"Pazar": "Çifte Şans 12", "Olasılık": ui.pct(dc["12"]), "Adil oran": ui.odds(dc["12"])},
                {"Pazar": "Çifte Şans X2", "Olasılık": ui.pct(dc["X2"]), "Adil oran": ui.odds(dc["X2"])},
                {
                    "Pazar": "KG Var",
                    "Olasılık": ui.pct(res["btts"]["var"]),
                    "Adil oran": ui.odds(res["btts"]["var"]),
                },
                {
                    "Pazar": "KG Yok",
                    "Olasılık": ui.pct(res["btts"]["yok"]),
                    "Adil oran": ui.odds(res["btts"]["yok"]),
                },
            ]
        )
        st.dataframe(extra_df, hide_index=True, width="stretch")

    snaps = live.snapshots(conn, res["match_id"]) if res.get("match_id") else []
    if len(snaps) >= 2:
        st.markdown("**Maç boyunca olasılık değişimi**")
        view = st.segmented_control(
            "Gösterge",
            ["Maç sonucu", "Goller"],
            default="Maç sonucu",
            key=f"live_plot_{key_suffix}_{res['match_id']}",
        )
        names = (
            {"p_over25": "2,5 Üst", "p_btts": "KG Var"}
            if view == "Goller"
            else {"p_home": res["home"]["name"], "p_draw": "Beraberlik", "p_away": res["away"]["name"]}
        )
        sdf = pd.DataFrame(snaps).sort_values(["minute", "captured_at_utc"])
        sdf["Skor"] = sdf.home_goals.astype(str) + " – " + sdf.away_goals.astype(str)
        sdf["Kırmızı kart"] = sdf.home_red.astype(str) + " – " + sdf.away_red.astype(str)
        melted = sdf.melt(
            id_vars=["minute", "Skor", "Kırmızı kart"],
            value_vars=list(names),
            var_name="Sonuç",
            value_name="Olasılık",
        )
        melted["Sonuç"] = melted["Sonuç"].map(names)
        changes = [f"{name} {(sdf[k].iloc[-1] - sdf[k].iloc[0]) * 100:+.1f}" for k, name in names.items()]
        st.caption("İlk kayıttan beri değişim (puan)  ·  " + "  ·  ".join(changes))
        chart = (
            alt.Chart(melted)
            .mark_line(point=True)
            .encode(
                x=alt.X(
                    "minute:Q", title="Dakika", scale=alt.Scale(domain=[0, max(90, int(sdf["minute"].max()))])
                ),
                y=alt.Y("Olasılık:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
                color=alt.Color(
                    "Sonuç:N",
                    legend=alt.Legend(orient="top"),
                    scale=alt.Scale(
                        domain=list(names.values()), range=["#13b890", "#e6a438", "#538cff"][: len(names)]
                    ),
                ),
                tooltip=[
                    alt.Tooltip("minute:Q", title="Dakika"),
                    "Skor",
                    "Kırmızı kart",
                    "Sonuç",
                    alt.Tooltip("Olasılık:Q", format=".1%"),
                ],
            )
            .properties(
                height=240,
                padding={"top": 12, "bottom": 8, "left": 6, "right": 6},
                usermeta={"embedOptions": {"actions": False}},
            )
        )
        st.altair_chart(chart, width="stretch")

    _render_live_coupon(res, key_suffix)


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
    """Secili canli mac icin tam ekran detay gorunumu: skorboard, tum pazarlar, kupon, grafik ve senaryo."""
    ev = st.session_state["live_selected"]
    ev_key = str(ev.get("event_id") or f"{ev.get('home_team_id')}_{ev.get('away_team_id')}")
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

    _render_live_result(res, key_suffix=ev_key)

    with st.expander("⚡ Maç içi senaryo: şu an gol veya kırmızı kart olursa ne değişir?"):
        st.caption(
            "Tek tıkla 'ya şimdi gol/kırmızı kart olursa?' etkisini mevcut olasılıklarla yan yana "
            "karşılaştırın ya da aşağıdan özel bir skor/dakika deneyin."
        )
        ko = ev.get("kickoff_utc") or datetime.now(UTC).isoformat(timespec="seconds")

        def _run_scenario(label: str, m_: int, hg_: int, ag_: int, hr_: int, ar_: int) -> None:
            st.session_state["live_whatif"] = {
                "label": label,
                "res": live.simulate_live_match(
                    conn,
                    ev["home_team_id"],
                    ev["away_team_id"],
                    ko,
                    int(m_),
                    int(hg_),
                    int(ag_),
                    int(hr_),
                    int(ar_),
                    save_snapshot=False,
                    state="in",
                ),
            }

        q1, q2, q3, q4 = st.columns(4)
        cur_m = int(res["minute"])
        cur_hg, cur_ag = int(res["home_goals"]), int(res["away_goals"])
        cur_hr, cur_ar = int(res["home_red"]), int(res["away_red"])
        if q1.button(f"⚽ {res['home']['name']} gol atarsa", key=f"qs_hg_{ev_key}", width="stretch"):
            _run_scenario(f"{res['home']['name']} gol atarsa", cur_m, cur_hg + 1, cur_ag, cur_hr, cur_ar)
        if q2.button(f"⚽ {res['away']['name']} gol atarsa", key=f"qs_ag_{ev_key}", width="stretch"):
            _run_scenario(f"{res['away']['name']} gol atarsa", cur_m, cur_hg, cur_ag + 1, cur_hr, cur_ar)
        if q3.button(f"🟥 {res['home']['name']} kırmızı", key=f"qs_hr_{ev_key}", width="stretch"):
            _run_scenario(
                f"{res['home']['name']} kırmızı kart", cur_m, cur_hg, cur_ag, min(4, cur_hr + 1), cur_ar
            )
        if q4.button(f"🟥 {res['away']['name']} kırmızı", key=f"qs_ar_{ev_key}", width="stretch"):
            _run_scenario(
                f"{res['away']['name']} kırmızı kart", cur_m, cur_hg, cur_ag, cur_hr, min(4, cur_ar + 1)
            )

        w1, w2, w3, w4, w5 = st.columns(5)
        w_min = w1.number_input("Dakika", 0, 90, cur_m, key=f"wi_min_{ev_key}")
        w_hg = w2.number_input("Ev golü", 0, 15, cur_hg, key=f"wi_hg_{ev_key}")
        w_ag = w3.number_input("Dep. golü", 0, 15, cur_ag, key=f"wi_ag_{ev_key}")
        w_hr = w4.number_input("Ev kırmızı", 0, 4, cur_hr, key=f"wi_hr_{ev_key}")
        w_ar = w5.number_input("Dep. kırmızı", 0, 4, cur_ar, key=f"wi_ar_{ev_key}")
        if st.button("Özel senaryoyu hesapla", type="primary", key=f"wi_run_{ev_key}"):
            _run_scenario(f"Özel ({int(w_min)}' · {int(w_hg)}-{int(w_ag)})", w_min, w_hg, w_ag, w_hr, w_ar)

        wi_pack = st.session_state.get("live_whatif")
        if wi_pack and isinstance(wi_pack, dict) and wi_pack.get("res"):
            wi = wi_pack["res"]
            lbl = wi_pack.get("label") or "Senaryo"
            diff_rows = []
            for name, cur_p, new_p in (
                (f"MS 1 ({res['home']['name']})", res["1x2"]["1"], wi["1x2"]["1"]),
                ("MS X (Beraberlik)", res["1x2"]["X"], wi["1x2"]["X"]),
                (f"MS 2 ({res['away']['name']})", res["1x2"]["2"], wi["1x2"]["2"]),
                ("2.5 Üst", res["over_under"]["2.5"]["ust"], wi["over_under"]["2.5"]["ust"]),
                ("KG Var", res["btts"]["var"], wi["btts"]["var"]),
            ):
                dp = (new_p - cur_p) * 100.0
                diff_rows.append(
                    {
                        "Pazar": name,
                        "Şu an": ui.pct(cur_p),
                        "Senaryo": ui.pct(new_p),
                        "Fark": f"{'+' if dp >= 0 else ''}{dp:.1f} puan".replace(".", ","),
                        "Senaryo adil oran": ui.odds(new_p),
                    }
                )
            st.markdown(f"**{lbl} ({wi['minute']}' · {wi['home_goals']}-{wi['away_goals']}):**")
            st.dataframe(pd.DataFrame(diff_rows), hide_index=True, width="stretch")


ui.heading("Canlı maç takibi", "Maç merkezi")
st.caption(
    "Maç sırasındaki dakika, uzatma süresi, skor ve kırmızı kartlara göre kalan süre dakika bazlı "
    "Monte Carlo ile simüle edilir; canlı taramadan gelen biten skorlar veritabanına da işlenir. "
    + ui.DISCLAIMER
)

if st.session_state.get("live_selected"):
    _live_detail_screen()
else:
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
            help="Belirli ligler seçerseniz ESPN'den yalnızca o ligler çekilir; boş bırakırsanız "
            "Ayarlar'daki tüm ESPN ligleri taranır.",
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
                last_ts == 0.0
                or (time.monotonic() - last_ts) >= interval
                or last_scope != tuple(target_leagues)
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
                    "(yalnızca seçili ligler taranır; biten skorlar veritabanına da kaydedilir)."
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
                _render_live_result(st.session_state["live_manual_res"], key_suffix="manual")
