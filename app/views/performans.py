import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
import ui

from matchsim import export, service
from matchsim.eval import (
    backtest,
    calibration,
    experiment,
    lineup_calibration,
    metrics,
    self_learn,
    walkforward,
)
from matchsim.features import context

conn = ui.conn()
ui.css()


def calibration_chart(points):
    """'%60 dediklerimizin %60'i oldu mu?' noktalari ve kosegen."""
    cal = pd.DataFrame(points, columns=["Tahmin", "Gerçekleşen", "Sayı"])
    diag = alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(strokeDash=[4, 4], color="gray")
    pts = (
        alt.Chart(cal)
        .mark_circle(color="#15803d")
        .encode(
            x=alt.X("Tahmin:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%")),
            y=alt.Y("Gerçekleşen:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%")),
            size=alt.Size("Sayı:Q", legend=None),
            tooltip=[
                alt.Tooltip("Tahmin:Q", format=".1%"),
                alt.Tooltip("Gerçekleşen:Q", format=".1%"),
                "Sayı",
            ],
        )
    )
    st.altair_chart(
        (diag.encode(x="x", y="y") + pts).properties(
            height=360, usermeta={"embedOptions": {"actions": False}}
        ),
        width="stretch",
    )


ui.heading("Model ne kadar doğru?", "Sistem")
with st.container(border=True):
    st.markdown(
        "**Bu sayfa ne işe yarar? Sizin bir şey yapmanız gerekir mi?**  \n"
        "Hayır — program açık kaldıkça yaklaşan maçların tahminlerini otomatik kilitler, maç bitince "
        "gerçek skorla kıyaslar ve günde bir kez (bilgisayar gece kapalı olsa bile bir sonraki açılışta) "
        "kendi öğrenme/kalibrasyon katmanlarını otomatik günceller. "
        "Buradaki düğmeler yalnızca geceyi beklemeden anında yeniden ölçüm yapmak isterseniz vardır.  \n"
        "**RPS nedir?** Olasılık hata puanıdır (küçük olan daha iyi; 0,222 rastgele/eşit tahmin, "
        "0,18–0,20 profesyonel bahis piyasası düzeyidir). " + ui.DISCLAIMER
    )

log = service.prediction_log(conn)
done = [
    r
    for r in log
    if "rps" in r and r.get("status") not in ("PEN", "AET") and r["created_at_utc"] < r["kickoff_utc"]
]
if done:
    with st.expander("Özeti filtrele · Model, veri kaynağı ve kadro"):
        c1, c2, c3 = st.columns(3)
        version = c1.selectbox("Model sürümü", ["Tümü", *sorted({r["model_version"] for r in done})])
        source = c2.selectbox("Piyasa verisi", ["Tümü", "Bağımsız", "Hibrit"])
        squad = c3.selectbox("Resmî kadro", ["Tümü", "İki takım", "Tek takım", "Yok"])
        done = [
            r
            for r in done
            if (version == "Tümü" or r["model_version"] == version)
            and (source == "Tümü" or r["hybrid"] == (source == "Hibrit"))
            and (squad == "Tümü" or r["official"] == {"İki takım": 2, "Tek takım": 1, "Yok": 0}[squad])
        ]
    st.caption("Özet, başlama saatinden önceki tahminleri kapsar. Uzatma ve penaltı sonuçları hariçtir.")
cal = calibration.status()
lc = lineup_calibration.status(conn)
ctx_ab = context.ablation(conn)
saved_ctx = context.saved_status()
learned = self_learn.load_learned()
sl_rep = self_learn.last_report()
err_now = (sl_rep or {}).get("error_analysis") or self_learn.error_analysis(conn)

diag_rows = [
    (r["lambda_home"], r["lambda_away"], r.get("rho") or 0.0, r["home_goals"], r["away_goals"])
    for r in done
    if r.get("lambda_home") is not None and r.get("lambda_away") is not None
]
diag = calibration.market_diagnostics(diag_rows)

tab_summary, tab_learn, tab_history = st.tabs(
    ["📊 Başarı Özeti", "🧠 Otomatik Öğrenme ve Katmanlar", "🔬 Geçmiş Testler ve Arşiv"]
)

# --- Sekme 1: Basari Ozeti ---------------------------------------------------------------------
with tab_summary:
    c1, c2, c3 = st.columns(3)
    c1.html(ui.stat_card("Kilitli tahmin", ui.fmt_int(len(log)), "maç öncesi dondurulmuş"))
    c2.html(ui.stat_card("Örneklem", ui.fmt_int(len(done)), "seçili maçlar"))
    c3.html(
        ui.stat_card(
            "Ortalama RPS",
            ui.fmt_num(sum(r["rps"] for r in done) / len(done), 4) if done else "—",
            "küçük daha iyi (< 0,20 güçlü)",
        )
    )

    if done:
        hits = sum(
            np.argmax([r["p_home"], r["p_draw"], r["p_away"]])
            == (0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2)
            for r in done
        )
        c1, c2, c3 = st.columns(3)
        c1.html(ui.stat_card("1-X-2 isabeti", ui.pct(hits / len(done)), f"{hits} / {len(done)}"))
        c2.html(ui.stat_card("İki resmî kadro", sum(r["official"] == 2 for r in done), "tahmine kaydedilen"))
        c3.html(ui.stat_card("Hibrit", sum(r["hybrid"] for r in done), "piyasa destekli tahmin"))
        with st.expander("Model deneyi · Beraberlik ve olasılık kalibrasyonu"):
            st.write(
                "Aday model, 1-X-2 olasılıklarının keskinliğini ve beraberlik ağırlığını geçmişten öğrenir. "
                "Her test günü için önceki gün dışarıda bırakılır. Canlı model değişmez."
            )
            if st.button("Zamana göre test et"):
                report = experiment.evaluate(done)
                if not report:
                    st.info("En az 100 normal süre sonucu ve bir günlük aradan sonra test maçı gerekiyor.")
                else:
                    st.caption(f"{report['first']} – {report['last']} · {report['days']} test günü")
                    st.dataframe(
                        pd.DataFrame([report["base"], report["trial"]], index=["Kayıtlı", "Aday"]),
                        column_config={"İsabet": st.column_config.NumberColumn(format="percent")},
                    )
                    if report["interval"]:
                        lo, hi = report["interval"]
                        st.caption(f"RPS farkı · Gün bazında %95 bootstrap aralığı [{lo:.5f}, {hi:.5f}]")
                    else:
                        st.info("10 test gününden az veri var. Farkın kalıcı olduğu söylenemez.")
        both = [r for r in done if "market_rps" in r]
        if both:
            st.caption(
                f"Kapanış oranı olan {ui.fmt_int(len(both))} maçta: model "
                f"{ui.fmt_num(sum(r['rps'] for r in both) / len(both), 4)}, piyasa "
                f"{ui.fmt_num(sum(r['market_rps'] for r in both) / len(both), 4)}"
            )
        table = pd.DataFrame(
            [
                {
                    "Maç": f"{r['home']} – {r['away']}",
                    "Turnuva": ui.comp_label(r.get("competition"), r.get("league")),
                    "1": r["p_home"],
                    "X": r["p_draw"],
                    "2": r["p_away"],
                    "Skor": f"{r['home_goals']}-{r['away_goals']}",
                    "RPS": r["rps"],
                }
                for r in reversed(done[-200:])
            ]
        )
        pcol = st.column_config.NumberColumn(format="percent")
        st.dataframe(
            table,
            hide_index=True,
            width="stretch",
            column_config={
                "1": pcol,
                "X": pcol,
                "2": pcol,
                "RPS": st.column_config.NumberColumn(format="%.4f"),
            },
        )
        st.markdown("**Kümülatif RPS** (maç maç ortalama; çizgi aşağı indikçe daha iyi)")
        if len(done) < 2:
            st.caption("Grafik ikinci sonuçlanan maçtan sonra çizilir.")
        else:
            comparison = both or done
            cum = pd.DataFrame(
                {"Maç": range(1, len(comparison) + 1), "Model": np.cumsum([r["rps"] for r in comparison])}
            )
            cum["Model"] /= cum["Maç"]
            if both:
                st.caption(
                    f"İki seri aynı {len(both)} maçı içerir. Hibrit sayısı {sum(r['hybrid'] for r in both)}."
                )
                cum["Piyasa (kapanış)"] = np.cumsum([r["market_rps"] for r in both]) / cum["Maç"]
            st.line_chart(cum.set_index("Maç"))

        g1, g2 = st.columns(2)
        for col, key, title in ((g1, "data_tier", "Veri kademesine göre"), (g2, "kind", "Maç tipine göre")):
            groups: dict[str, list] = {}
            for r in done:
                groups.setdefault(r.get(key) or "—", []).append(r)
            col.markdown(f"**{title}**")
            col.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Grup": g,
                            "Maç": len(v),
                            "RPS": round(sum(x["rps"] for x in v) / len(v), 4),
                            "Ortak maç": sum("market_rps" in x for x in v),
                            "Model (ortak)": np.mean([x["rps"] for x in v if "market_rps" in x])
                            if any("market_rps" in x for x in v)
                            else None,
                            "Piyasa RPS": (
                                round(
                                    sum(x["market_rps"] for x in v if "market_rps" in x)
                                    / max(1, sum("market_rps" in x for x in v)),
                                    4,
                                )
                                if any("market_rps" in x for x in v)
                                else None
                            ),
                        }
                        for g, v in sorted(groups.items())
                    ]
                ),
                hide_index=True,
                width="stretch",
                column_config={
                    "RPS": st.column_config.NumberColumn(format="%.4f"),
                    "Piyasa RPS": st.column_config.NumberColumn(format="%.4f"),
                },
            )
        by_comp: dict[str, list] = {}
        for r in done:
            by_comp.setdefault(ui.comp_label(r.get("competition"), r.get("league")), []).append(r)
        if len(by_comp) > 1:
            st.markdown("**Turnuvaya göre kilitli tahminler**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Turnuva": cname,
                            "Maç": len(v),
                            "RPS": round(sum(x["rps"] for x in v) / len(v), 4),
                        }
                        for cname, v in sorted(by_comp.items(), key=lambda kv: -len(kv[1]))
                    ]
                ),
                hide_index=True,
                width="stretch",
                column_config={"RPS": st.column_config.NumberColumn(format="%.4f")},
            )
        st.markdown("**Kalibrasyon ('%60 dediğimiz maçlar gerçekten %60 mı tuttu?')**")
        probs, hits = [], []
        for r in done:
            o = 0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2
            for i, pk in enumerate(("p_home", "p_draw", "p_away")):
                probs.append(r[pk])
                hits.append(i == o)
        calibration_chart(metrics.calibration(probs, hits))
        if len(done) < 100:
            st.caption(f"{len(done)} maç az: noktalar 100+ maçta anlamlı olur.")

        if diag["n"]:
            st.markdown("**Pazar kalibrasyonu (2.5 Üst ve Çifte Şans 12)**")
            d1, d2, d3 = st.columns(3)
            d1.html(
                ui.stat_card(
                    "2,5 Üst Brier",
                    ui.fmt_num(diag["brier_ou25"], 4),
                    f"tahmin {ui.pct(diag['ou25_pred'])} · gerçek {ui.pct(diag['ou25_actual'])}",
                )
            )
            d2.html(
                ui.stat_card(
                    "Çifte Şans 12 Brier",
                    ui.fmt_num(diag["brier_dc12"], 4),
                    f"tahmin {ui.pct(diag['dc12_pred'])} · gerçek {ui.pct(diag['dc12_actual'])}",
                )
            )
            d3.html(ui.stat_card("Değerlendirilen maç", ui.fmt_int(diag["n"]), "kilitli tahmin"))
            if diag["buckets"]:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Olasılık dilimi": b["dilim"],
                                "Adet": b["adet"],
                                "Model ort.": b["tahmin"],
                                "Gerçekleşen": b["gercek"],
                                "Sapma (puan)": round(b["sapma"] * 100, 1),
                                "Durum": "⚠️ Aşırı emin" if b["asiri_emin"] else "✅ Dengeli",
                            }
                            for b in diag["buckets"]
                        ]
                    ),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Model ort.": st.column_config.NumberColumn(format="percent"),
                        "Gerçekleşen": st.column_config.NumberColumn(format="percent"),
                        "Sapma (puan)": st.column_config.NumberColumn(format="%+.1f"),
                    },
                )
    elif log:
        st.info("Kilitlenen maçların sonuçları geldikçe başarı burada görünecek.")
    else:
        st.info("Henüz kilitli tahmin yok. Program açık kaldıkça yaklaşan maçların tahminleri kaydedilir.")

    st.divider()
    st.subheader("Saf model · Piyasa · Hibrit karşılaştırması")
    st.caption(
        "Sızıntısız ileriye dönük (walk-forward) görülmemiş test bölümü. Genel 1-X-2 favori isabeti "
        "bahis piyasası dahil herkes için doğal olarak %50–55 bandındadır; 10'da 7+ başarı hedefi "
        "yüksek güvenli (≥%70 ve ≥%80) seçim dilimlerinde ölçülür. " + ui.DISCLAIMER
    )
    wf = walkforward.last_report()
    if wf and (wf.get("test") or {}).get("n", 0) > 0:
        wf_test = wf["test"]
        rng = wf.get("date_range") or []
        rng_txt = f"{rng[0]} – {rng[1]}" if len(rng) == 2 else "—"
        st.caption(
            f"Son ölçüm: {wf.get('date_utc', '—')[:16].replace('T', ' ')} UTC · "
            f"Toplam {ui.fmt_int(wf.get('n_total', 0))} maç (görülmemiş test: "
            f"{ui.fmt_int(wf_test.get('n', 0))} maç · {rng_txt})"
        )
        wf_rows = []
        for key, label in (("model", "Saf model"), ("market", "Piyasa"), ("hybrid", "Hibrit")):
            v = wf_test.get(key) or {}
            if not v.get("n"):
                continue
            g = v.get("goals") or {}
            c70 = v.get("conf_70") or {}
            c80 = v.get("conf_80") or {}
            dr = v.get("draw") or {}
            wf_rows.append(
                {
                    "Kaynak": label,
                    "Favori isabeti": ui.pct(v["fav_acc"]),
                    "≥%70 başarı": (
                        f"{ui.pct(c70['hit_rate'])} (n={ui.fmt_int(c70['n'])})"
                        if c70.get("hit_rate") is not None
                        else "—"
                    ),
                    "≥%80 başarı": (
                        f"{ui.pct(c80['hit_rate'])} (n={ui.fmt_int(c80['n'])})"
                        if c80.get("hit_rate") is not None
                        else "—"
                    ),
                    "1X2 RPS": ui.fmt_num(v["rps"], 5),
                    "Gol MAE": ui.fmt_num(g["mae"], 3) if g.get("mae") is not None else "—",
                    "2.5 Üst isabet": ui.pct(g["ou25_acc"]) if g.get("ou25_acc") is not None else "—",
                    "2.5 Brier": ui.fmt_num(g["ou25_brier"], 4) if g.get("ou25_brier") is not None else "—",
                    "Beraberlik (tahmin/gerçek)": (
                        f"{ui.pct(dr['pred_rate'])} / {ui.pct(dr['actual_rate'])} ({dr['diff_pp']:+.1f}p)"
                        if dr.get("pred_rate") is not None
                        else "—"
                    ),
                }
            )
        if wf_rows:
            st.dataframe(pd.DataFrame(wf_rows), hide_index=True, width="stretch")
    else:
        st.info("Henüz walk-forward karşılaştırma raporu yok. Aşağıdaki düğmeyle hemen oluşturabilirsiniz.")

    if st.button("🔄 Karşılaştırmayı yenile (≈1500 maç)", key="btn_refresh_wf"):
        with st.spinner("Saf model, piyasa ve hibrit walk-forward karşılaştırması hesaplanıyor…"):
            walkforward.run(conn, limit=1500, save=True)
        st.rerun()

# --- Sekme 2: Otomatik Ogrenme ve Katmanlar ----------------------------------------------------
with tab_learn:
    st.caption(
        "Aşağıdaki 4 katmanın tamamı her gece otomatik olarak sızıntısız görülmemiş-test kapısıyla "
        "denetlenir. Bir katman yalnızca görülmemiş maçlarda hatayı (RPS) gerçekten azaltıyorsa açılır; "
        "ham maç skorları veya xG verileri asla değiştirilmez."
    )
    olcum_lu = lc.get("olcum") or {}
    rps_lu_t = olcum_lu.get("rps_temel_rating") or olcum_lu.get("rps_temel")
    rps_lu_k = olcum_lu.get("rps_kadro_rating") or olcum_lu.get("rps_kadro")
    olcum_ctx = saved_ctx.get("olcum") or {}
    status_rows = [
        {
            "Katman": "1. Sıcaklık kalibrasyonu",
            "Çalışma": "Otomatik (gece)",
            "Durum": (
                f"✅ Açık (a={ui.fmt_num(cal['a'], 2)})"
                if cal and cal.get("active")
                else f"⏳ Veri birikiyor ({len(done)}/{calibration.MIN_N})"
            ),
            "Ne yapar?": "Modelin aşırı emin veya çekingen olasılıklarını gerçek sonuçlara göre yumuşatır.",
        },
        {
            "Katman": "2. Kadro gücü katmanı",
            "Çalışma": "Otomatik (güncelleme + gece)",
            "Durum": (
                f"✅ Aktif ({lc['method']})"
                + (f" · RPS {ui.fmt_num(rps_lu_t, 4)}→{ui.fmt_num(rps_lu_k, 4)}" if rps_lu_t else "")
                if lc["enabled"]
                else f"⚪ Kapalı ({len(lc['ready_leagues'])} lig hazır)"
            ),
            "Ne yapar?": (
                "Sahaya çıkan ilk 11'in oyuncu puanı ve hücum/xG katkısını gol beklentisine yansıtır."
            ),
        },
        {
            "Katman": "3. Bağlam katmanı (dinlenme/Avrupa)",
            "Çalışma": "Otomatik (gece)",
            "Durum": (
                "✅ Aktif"
                if saved_ctx.get("enabled")
                else "⚪ Açıklayıcı (RPS iyileştirmedi)"
                if olcum_ctx
                else "⏳ Henüz ölçülmedi"
            ),
            "Ne yapar?": "Dinlenme günü farkı ve hafta içi Avrupa maçının yorgunluk etkisini ölçer.",
        },
        {
            "Katman": "4. Öz-öğrenme parametreleri",
            "Çalışma": "Otomatik (gece)",
            "Durum": (
                f"✅ Öğrenildi (goal_w={ui.fmt_num(self_learn.active_goal_w(), 2)}, "
                f"sup={ui.fmt_num(self_learn.active_sup_scale(), 2)})"
                if learned.get("enabled")
                else f"✅ Varsayılan en iyi (goal_w={ui.fmt_num(self_learn.active_goal_w(), 2)}, "
                f"sup={ui.fmt_num(self_learn.active_sup_scale(), 2)})"
            ),
            "Ne yapar?": "Gol/xG ağırlığını ve üstünlük ölçeğini geçmiş hatalara göre optimize eder.",
        },
    ]
    st.dataframe(pd.DataFrame(status_rows), hide_index=True, width="stretch")

    if st.button(
        "🧠 Öz-öğrenmeyi şimdi çalıştır (tüm katmanları güncelle)",
        key="btn_run_self_learn",
        type="primary",
    ):
        with st.spinner("Sızıntısız öz-öğrenme (kalibrasyon + kadro + bağlam + parametreler) çalışıyor…"):
            rep_sl = self_learn.run_all(conn)
        mp = rep_sl.get("model_params") or {}
        if mp.get("enabled"):
            st.success(
                f"Yeni parametreler öğrenildi: goal_w={mp['goal_w']}, sup_scale={mp['sup_scale']} "
                f"(görülmemiş test RPS {mp['rps_test_default']:.4f} → {mp['rps_test_learned']:.4f})."
            )
        else:
            st.info("Tüm katmanlar güncellendi; mevcut varsayılan parametreler görülmemiş testte korundu.")
        st.rerun()

    st.markdown("**Hata analizinden çıkarılan güncel dersler**")
    for lesson in err_now.get("lessons") or []:
        st.info(lesson)
    if err_now.get("worst"):
        with st.expander("En yüksek hatalı kilitli tahminler (ilk 5)"):
            st.dataframe(pd.DataFrame(err_now["worst"]), hide_index=True, width="stretch")

    with st.expander("🔬 İleri düzey: Kalibrasyon ilerlemesi, Kadro ve Bağlam ablasyon ayrıntıları"):
        cal_ratio = min(1.0, len(done) / max(1, calibration.MIN_N))
        st.markdown(
            f"**Otomatik kalibrasyon ilerlemesi:** {ui.fmt_int(len(done))} / {calibration.MIN_N} "
            "sonuçlanan kilitli tahmin"
        )
        st.progress(cal_ratio)
        if lc["leagues"]:
            st.markdown("**Kadro katmanı lig hazırlık durumu**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Turnuva": ui.comp_label(lg["competition"], lg["name"]),
                            "Çift kadrolu maç": lg["matches"],
                            "Durum": (
                                "Ablasyona hazır"
                                if lg["ready"]
                                else f"{lc['min_matches'] - lg['matches']} maç kaldı"
                            ),
                        }
                        for lg in lc["leagues"][:10]
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
        b_col1, b_col2 = st.columns(2)
        if lc["ready_leagues"] and b_col1.button("Kadro ablasyonunu şimdi ölç", key="run_lineup_ablation"):
            with st.spinner("Kadro katmanı ablasyonu ölçülüyor…"):
                res_ab = lineup_calibration.auto(conn)
            st.toast("Kadro katmanı güncellendi" if res_ab.get("enabled") else "Kadro katmanı kapalı kaldı")
            st.rerun()
        if b_col2.button("Bağlam ablasyonunu şimdi ölç", key="run_ctx_ablation"):
            with st.spinner("Geçmiş maçlarda bağlam ablasyonu ölçülüyor…"):
                context.walk_forward_ablation(conn, save=True)
            st.toast("Bağlam ablasyonu tamamlandı")
            st.rerun()

# --- Sekme 3: Gecmis Testler ve Arsiv ----------------------------------------------------------
with tab_history:
    st.download_button(
        "📄 Açık Performans Karnesini indir (Markdown)",
        export.performance_markdown(done, diag, cal, lc, ctx_ab),
        file_name="performans-karnesi.md",
        mime="text/markdown",
    )

    retro = service.retrospective_log(conn)
    if retro:
        st.subheader("Geriye dönük simülasyonlar (dondurulmuş tahminlerden ayrı)")
        st.caption(
            "Maç başladıktan sonra çalıştırılan ve yalnızca o maçın başlama saatinden önceki veriyi kullanan "
            "sızıntısız simülasyonlar. Gerçek zamanlı tahmin günlüğüne karıştırılmaz."
        )
        rc1, rc2 = st.columns(2)
        rc1.html(ui.stat_card("Geriye dönük maç", ui.fmt_int(len(retro))))
        rc2.html(ui.stat_card("Ortalama RPS", ui.fmt_num(sum(r["rps"] for r in retro) / len(retro), 4)))
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Maç": f"{r['home']} – {r['away']}",
                        "Lig": r["league"] or "—",
                        "Kademe": r["data_tier"],
                        "1": r["p_home"],
                        "X": r["p_draw"],
                        "2": r["p_away"],
                        "Skor": f"{r['home_goals']}-{r['away_goals']}",
                        "RPS": round(r["rps"], 4),
                    }
                    for r in reversed(retro[-200:])
                ]
            ),
            hide_index=True,
            width="stretch",
            column_config={
                "1": st.column_config.NumberColumn(format="percent"),
                "X": st.column_config.NumberColumn(format="percent"),
                "2": st.column_config.NumberColumn(format="percent"),
                "RPS": st.column_config.NumberColumn(format="%.4f"),
            },
        )

    st.subheader("Geçmiş sezon testi")
    leagues = conn.execute(
        "SELECT l.id, l.name, l.country FROM leagues l WHERE coalesce(l.country, 'World') != 'World'"
        " ORDER BY l.id != 203, l.name"
    ).fetchall()
    label = {r["id"]: f"{ui.comp_label(r['id'], r['name'])} · {ui.country_tr(r['country'])}" for r in leagues}
    if not leagues:
        st.info(
            "Henüz lig verisi yok. Program açılışta ücretsiz kaynaklardan sonuçları indirir; "
            "hemen başlatmak için Ayarlar → Veri kaynakları → 'Verileri şimdi güncelle'."
        )
    else:
        c1, c2 = st.columns([3, 2])
        league = c1.selectbox("Lig", list(label), format_func=label.get)
        season = c2.selectbox("Test sezonu", [2025, 2024, 2023], format_func=lambda y: f"{y}-{y + 1}")

        @st.cache_data(ttl=24 * 3600, show_spinner="Sezonun bütün maçları yeniden tahmin ediliyor…")
        def run(league_id: int, year: int) -> dict:
            return backtest.run(conn, league_id, f"{year}-07-01", f"{year + 1}-07-01")

        if st.button("Testi çalıştır", type="primary") or st.session_state.get("perf") == (league, season):
            st.session_state["perf"] = (league, season)
            r = run(league, season)
            if not r["hybrid"]["n"]:
                st.warning("Bu lig ve sezon için yeterli geçmiş veri yok.")
            else:
                names = {
                    "home_avg": "Ev sahibi ortalaması",
                    "elo": "Basit Elo",
                    "dixon_coles": "Sadece Dixon-Coles",
                    "hybrid": "Bu model (karma)",
                }
                rows = [
                    {
                        "Model": names[k],
                        "RPS": round(float(r[k]["rps"]), 4),
                        "Log-loss": round(float(r[k]["log_loss"]), 4),
                        "İsabet": round(float(r[k]["isabet"]), 4),
                        "Brier Ü/A 2.5": (
                            round(float(r[k]["brier_ou25"]), 4)
                            if r[k].get("brier_ou25") is not None
                            else None
                        ),
                        "Maç": r[k]["n"],
                    }
                    for k in names
                ]
                st.dataframe(
                    pd.DataFrame(rows),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "RPS": st.column_config.NumberColumn(format="%.4f"),
                        "Log-loss": st.column_config.NumberColumn(format="%.4f"),
                        "İsabet": st.column_config.NumberColumn(format="percent"),
                        "Brier Ü/A 2.5": st.column_config.NumberColumn(format="%.4f"),
                    },
                )
                m = r.get("piyasa_kiyasi")
                if m:
                    gap = m["hybrid"] - m["market"]
                    st.markdown(
                        f"**Kapanış oranlarıyla kıyas** ({ui.fmt_int(m['n'])} maç): bu model RPS "
                        f"{ui.fmt_num(m['hybrid'], 4)}, piyasa {ui.fmt_num(m['market'], 4)} "
                        f"→ piyasa {ui.fmt_num(abs(gap), 4)} {'daha iyi' if gap > 0 else 'daha kötü'}."
                    )
                st.subheader("Kalibrasyon")
                calibration_chart(r["calibration"])
