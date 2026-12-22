"""Performans ekranı için ölçüm ve karar özeti."""

import pandas as pd
import streamlit as st
import ui

from matchsim.eval import journal, self_learn


def panel(conn, report, done):
    from matchsim.eval import monitor

    st.subheader("Öğrenme günlüğü")
    with st.expander("Lig ve pazar sapmaları", icon=":material/insights:"):
        rows = monitor.diagnostics(conn)
        if rows:
            df = pd.DataFrame(rows)
            minimum = st.slider("En az maç", 1, 50, 10, key="bias_min")
            df = df[df["Maç"] >= minimum].sort_values("Sapma (puan)", key=abs, ascending=False)
            st.caption(
                "Pozitif sapma, tahminin gerçekleşme oranından yüksek olduğunu gösterir. "
                "Yalnızca maç öncesi kilitli tahminler kullanılır. Düşük Brier daha iyidir."
            )
            if not df.empty:
                st.dataframe(
                    df,
                    width="stretch",
                    hide_index=True,
                    column_config={
                        k: st.column_config.ProgressColumn(k, min_value=0, max_value=1, format="%.3f")
                        for k in ("Tahmin", "Gerçek", "Brier")
                    },
                )
            else:
                st.caption("Eşiğe ulaşmış lig yok.")
        else:
            st.info("Henüz sonuçlanmış kilitli tahmin yok.")
    shadow = (report or {}).get("challenger")
    if shadow:
        with st.expander("1X2 karşılaştırması · Canlı tahminleri etkilemez"):
            st.caption(
                f"{shadow['n']} maç · Aday, hibrit olasılıklara %25 piyasa payı ekler. "
                "Skor ve kupon hesapları korunur. Tekrarlanan dönemler bağımsız değildir."
            )
            st.dataframe(pd.DataFrame(shadow["rows"]), width="stretch", hide_index=True)
            st.caption(shadow["check"]["reason"])
    st.caption(
        "Gol ve xG ağırlığı ile üstünlük ölçeği önce geçmiş maçlarda seçilir. "
        "Daha sonraki aynı maçlarda etkin ve varsayılan ayarlarla karşılaştırılır."
    )
    if st.button("Ayarları değiştirmeden test et", icon=":material/science:", key="trial_params"):
        with st.spinner("Dört ligde geçmiş maçlar hesaplanıyor…"):
            run = self_learn.measure(conn)
            if run.get("busy"):
                st.info("Başka bir öğrenme işlemi sürüyor.")
            else:
                st.session_state["param_trial"] = run
    trial = st.session_state.get("param_trial")
    result = trial or (report or {}).get("model_params") or {}
    if result.get("date_utc"):
        st.caption(
            ("Deneme · Ayarlar değişmedi" if trial else "Son çalışma")
            + " · "
            + ui.local_time(result["date_utc"])
        )
    if result.get("check"):
        st.write(
            f"**{result['n_validation']} doğrulama · {result['n_test']} test maçı** · "
            f"{result['start']} – {result['end']} · {result['check']['days']} maç günü"
        )
        cols = st.columns(3)
        for col, key, label in zip(
            cols, ("default", "current", "learned"), ("Varsayılan", "Test öncesi", "Aday"), strict=True
        ):
            col.html(ui.stat_card(label, ui.fmt_num(result["rps_test_" + key], 5), "RPS · düşük daha iyi"))
        st.write(
            f"Aday gol ağırlığı **{result['candidate_goal_w']:.2f}** · "
            f"Üstünlük ölçeği **{result['candidate_sup_scale']:.2f}**"
        )
        for key, label in (("check", "test öncesi"), ("control", "varsayılan")):
            interval = result[key].get("interval")
            if interval:
                st.caption(
                    f"Aday − {label} · %95 günlük bootstrap aralığı [{interval[0]:+.5f}, {interval[1]:+.5f}]"
                )
        st.caption(
            "Değişiklik için en az 120 maç ve 15 gün, 0,0001 üzerinde RPS düşüşü ve "
            "sıfırın altında kalan fark aralığı aranır. Aynı maçlarla tekrarlanan testler bağımsız değildir."
        )
    if result.get("reason"):
        st.info(result["reason"])
    if trial and st.button("Son çalışma raporuna dön"):
        del st.session_state["param_trial"]
        st.rerun()
    with st.expander("Ölçüm geçmişi ve ayarları geri alma"):
        runs = journal.history()
        if runs:
            rows = []
            for item in runs:
                r = item["result"]
                rows.append(
                    {
                        "Tarih": ui.local_time(item["created"]),
                        "Sürüm": item["version"],
                        "İşlem": item["mode"],
                        "Ligler": ", ".join(map(str, r.get("leagues", []))),
                        "Test": r.get("n_test"),
                        "Etkin RPS": r.get("rps_test_current"),
                        "Aday RPS": r.get("rps_test_learned"),
                        "Karar": r.get("reason"),
                    }
                )
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            action = next((x for x in runs if x["mode"] in ("Etkinleştirme", "Geri alma")), None)
            if action and action["mode"] == "Etkinleştirme":
                st.caption("Yalnızca gol ağırlığı ve üstünlük ölçeği önceki değerlerine döner.")
                if st.button("Son parametre değişikliğini geri al", key=f"undo_{action['id']}"):
                    if self_learn.undo_parameters(action["id"]):
                        st.session_state.pop("param_trial", None)
                        st.rerun()
                    st.warning("İşlem sürüyor veya ayarlar başka bir işlemde değişmiş.")
        else:
            st.caption("İlk ölçümden sonra son 50 çalışma burada görünür.")
    with st.expander("Resmî kadro öncesi ve sonrası · Aynı maçlar"):
        pairs = self_learn.lineup_pairs(conn, done)
        st.caption(
            "Özet filtreleri uygulanır. Aynı sürüm ve piyasa modunda sıfır ve iki resmî kadrolu "
            "son tahminler karşılaştırılır. Diğer maç önü güncellemeleri de farkı etkileyebilir."
        )
        if pairs:
            df = pd.DataFrame(pairs)
            st.write(f"{len(df)} maç · Ortalama RPS **{df['Önce'].mean():.5f} → {df['Sonra'].mean():.5f}**")
            st.dataframe(df, hide_index=True, width="stretch")
        else:
            st.info("Henüz iki aşamada da tahmini bulunan tamamlanmış maç yok.")


def league_panel(conn):
    from matchsim.eval import league_lab

    with st.expander("Lig laboratuvarı · Dixon-Coles, form ve Elo", icon=":material/experiment:"):
        st.caption(
            "Her hafta yalnızca eski maçlarla yeniden hesaplanır. Son üçte birlik dönem test için ayrılır. "
            "Sonuçlar canlı modele aktarılmaz."
        )
        choices = {
            row[0]: row[1] or str(row[0])
            for row in conn.execute(
                "SELECT m.competition,l.name FROM matches m LEFT JOIN leagues l ON l.id=m.competition"
                " WHERE m.status='FT' AND m.competition IS NOT NULL AND m.home_goals IS NOT NULL"
                " GROUP BY m.competition HAVING count(*)>=200 ORDER BY m.competition=203 DESC,l.name"
            )
        }
        if not choices:
            st.info("Bir ligde en az 200 normal süre sonucu gerekli.")
            return
        cid = st.selectbox("İncelenecek lig", list(choices), format_func=choices.get, key="lab_league")
        if st.button("36 modeli karşılaştır", key="run_lab"):
            with st.spinner("Haftalık takım güçleri hesaplanıyor…"):
                st.session_state["league_report"] = (cid, league_lab.evaluate(conn, cid, 480, tune_rho=True))
        selected, report = st.session_state.get("league_report", (None, None))
        if selected != cid:
            return
        if not report:
            st.info("Karşılaştırılabilecek ortak maç sayısı yetersiz.")
            return
        st.write(
            f"**{report['choice']}** · Elo payı {ui.pct(report['elo'])} · "
            f"Düşük skor düzeltmesi {ui.pct(report['rho_share'])} · "
            f"{report['validation']} doğrulama ve {report['n']} test maçı"
        )
        st.caption(
            f"{report['first']} – {report['last']} · Güncel gol ve üstünlük katsayıları sabit tutuldu. "
            "Deney, takım modelini inceler. Piyasa, kadro ve bağlam katmanları hariçtir."
        )
        c1, c2, c3 = st.columns(3)
        c1.html(ui.stat_card("Temel RPS", ui.fmt_num(report["baseline"], 5)))
        c2.html(ui.stat_card("Aday RPS", ui.fmt_num(report["candidate"], 5)))
        lo, hi = report["interval"]
        c3.html(ui.stat_card("Aday isabeti", ui.pct(report["hit_rate"]), f"{ui.pct(lo)} – {ui.pct(hi)}"))
        st.caption(
            "İsabet aralığı Jeffreys önseliyle %95 Bayesçi güvenilir aralıktır. "
            "Maç isabetlerinin bağımsız olduğu varsayılır."
        )
        st.info(report["check"]["reason"])
        st.markdown("**Bileşenlerin etkisi**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Deney": name, "RPS": v, "Adaya göre fark": v - report["candidate"]}
                    for name, v in report["components"].items()
                ]
            ),
            width="stretch",
            hide_index=True,
        )
        st.caption(
            "Temel günlük sönüm 0,002. Uzun dönem 0,001, kısa dönem 0,004 kullanır. "
            "İki dönem modeli yakın formun %30’unu uzun dönem gücüyle harmanlar."
        )
        st.dataframe(
            pd.DataFrame(report["grid"])
            .rename(
                columns={
                    "model": "Form",
                    "elo": "Elo payı",
                    "rho_share": "Düşük skor payı",
                    "rps": "Doğrulama RPS",
                }
            )
            .sort_values("Doğrulama RPS"),
            hide_index=True,
            width="stretch",
        )
