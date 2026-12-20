"""Performans ekranı için ölçüm ve karar özeti."""

import pandas as pd
import streamlit as st
import ui

from matchsim.eval import self_learn


def panel(conn, report, done):
    st.subheader("Öğrenme günlüğü")
    st.caption(
        "Gol ve xG ağırlığı ile üstünlük ölçeği önce geçmiş maçlarda seçilir. "
        "Daha sonraki aynı maçlarda etkin ve varsayılan ayarlarla karşılaştırılır."
    )
    if st.button("Ayarları değiştirmeden test et", icon=":material/science:", key="trial_params"):
        with st.spinner("Dört ligde geçmiş maçlar hesaplanıyor…"):
            st.session_state["param_trial"] = self_learn.fit_model_params(conn, save=False)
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
