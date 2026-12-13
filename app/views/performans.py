import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
import ui

from matchsim import export, service
from matchsim.db import repo
from matchsim.eval import backtest, calibration, lineup_calibration, metrics, self_learn
from matchsim.features import context

conn = repo.connect()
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
            height=380, usermeta={"embedOptions": {"actions": False}}
        ),
        width="stretch",
    )


st.title("📈 Model ne kadar doğru?")
st.caption(
    "Kayan pencere testi: her maç yalnızca o tarihten önceki veriyle tahmin edilir; sonra gerçek sonuçla "
    "karşılaştırılır. Ölçü **RPS** (sıralı olasılık skoru): düşük olan daha iyi. Kapanış oranları, bahis "
    "piyasasının maç başlamadan hemen önceki fiyatlarıdır (Pinnacle, marjı Shin yöntemiyle arındırılmış). "
    + ui.DISCLAIMER
)

st.subheader("Tahmin günlüğü ve otomatik kalibrasyon")
st.caption(
    "Program açıkken yaklaşan maçların tahmini her saat güncellenir ve maç başladığı anda kilitlenir; "
    "kilitli tahmin bir daha değiştirilemez. Sonuçlar geldikçe gerçek başarı burada birikir."
)
log = service.prediction_log(conn)
done = [r for r in log if "rps" in r]
c1, c2, c3 = st.columns(3)
c1.html(ui.stat_card("Kilitli tahmin", ui.fmt_int(len(log))))
c2.html(ui.stat_card("Sonuçlanan", ui.fmt_int(len(done))))
c3.html(
    ui.stat_card(
        "Ortalama RPS",
        ui.fmt_num(sum(r["rps"] for r in done) / len(done), 4) if done else "—",
    )
)

# 300 kilitli tahmin kalibrasyon ilerleme cubugu (YAPILACAKLAR 7.2)
cal = calibration.status()
cal_ratio = min(1.0, len(done) / max(1, calibration.MIN_N))
with st.container(border=True):
    st.markdown(
        f"**Otomatik kalibrasyon ilerlemesi:** {ui.fmt_int(len(done))} / {calibration.MIN_N} "
        "sonuçlanan kilitli tahmin"
    )
    st.progress(cal_ratio)
    if cal and cal.get("active"):
        how = "aşırı emin tahminler yumuşatılıyor" if cal["a"] < 1 else "çekingen tahminler keskinleşiyor"
        st.success(
            f"Otomatik kalibrasyon açık: {cal['n']} kilitli tahminden sıcaklık katsayısı "
            f"{ui.fmt_num(cal['a'], 2)} ({how}, toplam gol dağılımı korunur). "
            f"Görülmemiş maçlarda RPS {ui.fmt_num(cal['rps_test_raw'], 4)} → "
            f"{ui.fmt_num(cal['rps_test_cal'], 4)}."
        )
    else:
        reason = f" · son deneme: {cal['reason']}" if cal and cal.get("reason") else ""
        st.caption(
            f"{calibration.MIN_N} sonuçlanan kilitli tahmin birikince her gece denenir; yalnızca "
            f"görülmemiş maçlarda hem 1-X-2 RPS hem 2.5 Alt/Üst Brier skoru korunduğunda açılır{reason}."
        )

if done:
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
        column_config={"1": pcol, "X": pcol, "2": pcol, "RPS": st.column_config.NumberColumn(format="%.4f")},
    )
    st.markdown("**Kümülatif RPS** (maç maç ortalama; düşük daha iyi)")
    if len(done) < 2:
        st.caption("Grafik ikinci sonuçlanan maçtan sonra çizilir.")
    cum = pd.DataFrame({"Maç": range(1, len(done) + 1), "Model": np.cumsum([r["rps"] for r in done])})
    cum["Model"] /= cum["Maç"]
    if both:
        mk = [r.get("market_rps") for r in done]
        run_s, k_cnt, vals = 0.0, 0, []
        for v in mk:
            if v is not None:
                run_s, k_cnt = run_s + v, k_cnt + 1
            vals.append(run_s / k_cnt if k_cnt else None)
        cum["Piyasa (kapanış)"] = vals
    if len(done) >= 2:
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
    # Turnuva bazli performans ozeti (ham competition ID'leri Turkce adlara cevrilir)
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
    st.markdown("**Kalibrasyon (kilitli tahminler)**")
    probs, hits = [], []
    for r in done:
        o = 0 if r["home_goals"] > r["away_goals"] else 1 if r["home_goals"] == r["away_goals"] else 2
        for i, pk in enumerate(("p_home", "p_draw", "p_away")):
            probs.append(r[pk])
            hits.append(i == o)
    calibration_chart(metrics.calibration(probs, hits))
    if len(done) < 100:
        st.caption(f"{len(done)} maç az: noktalar 100+ maçta anlamlı olur.")
elif log:
    st.info("Kilitlenen maçların sonuçları geldikçe başarı burada görünecek.")
else:
    st.info("Henüz kilitli tahmin yok. Program açık kaldıkça yaklaşan maçların tahminleri kaydedilir.")

# Kadro katmani ablasyon raporu (YAPILACAKLAR 7.1)
st.subheader("Kadro katmanı ablasyon raporu")
lc = lineup_calibration.status(conn)
with st.container(border=True):
    a1, a2, a3 = st.columns(3)
    a1.html(
        ui.stat_card(
            "Kadro katmanı durumu",
            "Aktif" if lc["enabled"] else "Kapalı",
            f"yöntem: {lc['method']}",
        )
    )
    a2.html(
        ui.stat_card(
            "Eşiği aşan ligler",
            ui.fmt_int(len(lc["ready_leagues"])),
            f"en az {lc['min_matches']} çift kadrolu maç",
        )
    )
    olcum = lc.get("olcum") or {}
    rps_t = olcum.get("rps_temel_rating") or olcum.get("rps_temel")
    rps_k = olcum.get("rps_kadro_rating") or olcum.get("rps_kadro")
    a3.html(
        ui.stat_card(
            "Son ablasyon RPS",
            f"{ui.fmt_num(rps_t, 4)} → {ui.fmt_num(rps_k, 4)}" if rps_t is not None else "Henüz ölçülmedi",
            "temel → kadrolu",
        )
    )
    if lc["leagues"]:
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
    if lc["ready_leagues"]:
        if st.button("Ablasyonu şimdi ölç", key="run_lineup_ablation"):
            with st.spinner("Kadro katmanı ablasyonu ölçülüyor…"):
                res_ab = lineup_calibration.auto(conn)
            if res_ab.get("enabled"):
                st.success(f"Kadro katmanı açıldı (yöntem: {res_ab.get('method')}).")
            else:
                st.info(
                    "Ölçüm tamamlandı; kadro katmanı görülmemiş test maçlarında RPS'i iyileştirmediği "
                    "için kapalı kaldı."
                )
            st.rerun()

st.subheader("🧠 Öz-öğrenme (hatalarından otomatik kalibrasyon ve parametre ayarı)")
with st.container(border=True):
    st.caption(
        "Model ham maç skorlarını veya xG verilerini bozmaz; bunun yerine geçmiş maçlar ve kilitli "
        "tahmin hataları üzerinden yalnızca görülmemiş test diliminde RPS'i iyileştiren katmanları "
        "(sıcaklık kalibrasyonu, kadro, bağlam, gol/xG ağırlığı ve üstünlük ölçeği) otomatik günceller. "
        "Gece ön-hesaplamada kendiliğinden çalışır."
    )
    learned = self_learn.load_learned()
    sl_rep = self_learn.last_report()
    err_now = (sl_rep or {}).get("error_analysis") or self_learn.error_analysis(conn)
    s1, s2, s3 = st.columns(3)
    s1.html(
        ui.stat_card(
            "Gol / xG ağırlığı (goal_w)",
            ui.fmt_num(self_learn.active_goal_w(), 2),
            "öğrenilen" if learned.get("enabled") else "varsayılan",
        )
    )
    s2.html(
        ui.stat_card(
            "Üstünlük ölçeği (sup_scale)",
            ui.fmt_num(self_learn.active_sup_scale(), 2),
            (
                f"test RPS {ui.fmt_num(learned.get('rps_test_default'), 4)} → "
                f"{ui.fmt_num(learned.get('rps_test_learned'), 4)}"
                if learned.get("enabled")
                else "varsayılan en iyi"
            ),
        )
    )
    s3.html(
        ui.stat_card(
            "Hata analiz edilen kilitli maç",
            ui.fmt_int(err_now.get("n") or 0),
            (
                f"ort. RPS {ui.fmt_num(err_now.get('avg_rps'), 4)}"
                if err_now.get("avg_rps") is not None
                else "henüz sonuçlanmadı"
            ),
        )
    )
    for lesson in err_now.get("lessons") or []:
        st.info(lesson)
    if err_now.get("worst"):
        with st.expander("En yüksek hatalı kilitli tahminler (ilk 5)"):
            st.dataframe(pd.DataFrame(err_now["worst"]), hide_index=True, width="stretch")
    if st.button("🧠 Öz-öğrenmeyi şimdi çalıştır", key="btn_run_self_learn", type="primary"):
        with st.spinner("Sızıntısız öz-öğrenme (kalibrasyon + kadro + bağlam + parametreler) çalışıyor…"):
            rep_sl = self_learn.run_all(conn)
        mp = rep_sl.get("model_params") or {}
        if mp.get("enabled"):
            st.success(
                f"Yeni parametreler öğrenildi: goal_w={mp['goal_w']}, sup_scale={mp['sup_scale']} "
                f"(görülmemiş test RPS {mp['rps_test_default']:.4f} → {mp['rps_test_learned']:.4f})."
            )
        else:
            st.info(
                "Öz-öğrenme tamamlandı; mevcut varsayılan parametreler görülmemiş testte korundu "
                f"({mp.get('reason') or 'iyileşme eşiği altında'})."
            )
        st.rerun()

# Pazar bazli kalibrasyon denetimi (2.5 Alt/Ust, Cifte Sans 12, yuksek guven dilimleri) ve baglam ablasyonu
diag_rows = [
    (
        r["lambda_home"],
        r["lambda_away"],
        r.get("rho") or 0.0,
        r["home_goals"],
        r["away_goals"],
    )
    for r in done
    if r.get("lambda_home") is not None and r.get("lambda_away") is not None
]
diag = calibration.market_diagnostics(diag_rows)
ctx_ab = context.ablation(conn)

st.subheader("Pazar kalibrasyonu ve bağlam ablasyonu")
if diag["n"]:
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
else:
    st.caption(
        "Kilitli sonuçlanan tahmin biriktikçe 2,5 Üst, Çifte Şans 12 ve yüksek güven dilimleri ölçülür."
    )

with st.container(border=True):
    st.markdown("**Katman 3 — Bağlam faktörleri ablasyonu (dinlenme günü + Avrupa fikstürü)**")
    saved_ctx = context.saved_status()
    olcum_ctx = saved_ctx.get("olcum") or {}
    if olcum_ctx:
        st.caption(
            f"Son kayan pencere ölçümü ({olcum_ctx.get('n_ayar', 0)} ayar / "
            f"{olcum_ctx.get('n_test', 0)} test): "
            f"RPS {ui.fmt_num(olcum_ctx.get('rps_temel'), 5)} → "
            f"{ui.fmt_num(olcum_ctx.get('rps_baglam'), 5)} · "
            f"Durum: **{'Aktif' if saved_ctx.get('enabled') else 'Kapalı (açıklayıcı)'}**. "
            f"{olcum_ctx.get('not', '')}"
        )
    if not ctx_ab["ready"]:
        st.caption(f"Kilitli tahmin günlüğü: {ctx_ab['n']} / {ctx_ab['min_matches']} maç.")
    elif ctx_ab["improved"]:
        st.success(
            f"Kilitli tahminlerde RPS {ui.fmt_num(ctx_ab['rps_test_raw'], 4)} → "
            f"{ui.fmt_num(ctx_ab['rps_test_ctx'], 4)} iyileşti "
            f"(dinlenme={ctx_ab['beta_rest']:+.3f}, Avrupa={ctx_ab['beta_europe']:+.3f})."
        )
    else:
        st.caption(
            f"Kilitli tahminlerde {ctx_ab['n']} maç ölçüldü (RPS {ui.fmt_num(ctx_ab['rps_test_raw'], 4)} → "
            f"{ui.fmt_num(ctx_ab['rps_test_ctx'], 4)}). {ctx_ab['reason']}"
        )
    if st.button("Geçmiş veride bağlam ablasyonunu ölç", key="run_ctx_ablation"):
        with st.spinner("Geçmiş maçlarda kayan pencere bağlam ablasyonu ölçülüyor…"):
            wf_res = context.walk_forward_ablation(conn, save=True)
        if not wf_res["ready"]:
            st.info(wf_res["reason"])
        elif wf_res["improved"]:
            st.success(
                f"Bağlam katmanı açıldı (RPS {ui.fmt_num(wf_res['rps_test_raw'], 5)} → "
                f"{ui.fmt_num(wf_res['rps_test_ctx'], 5)})."
            )
        else:
            st.info(
                f"Ölçüm tamamlandı ({wf_res['n']} maç, RPS {ui.fmt_num(wf_res['rps_test_raw'], 5)} → "
                f"{ui.fmt_num(wf_res['rps_test_ctx'], 5)}); görülmemiş maçlarda iyileşmediği için "
                "açıklayıcı bırakıldı."
            )
        st.rerun()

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
        "Henüz lig verisi yok. Program açılışta ücretsiz kaynaklardan sonuçları indirir (ilk açılışta birkaç "
        "dakika sürer); hemen başlatmak için Ayarlar → Veri kaynakları → 'Verileri şimdi güncelle'."
    )
    st.stop()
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
        st.stop()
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
                round(float(r[k]["brier_ou25"]), 4) if r[k].get("brier_ou25") is not None else None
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
    st.caption(
        "İsabet: en olası gösterilen sonucun (1, X ya da 2) gerçekten çıktığı maçların oranı. Futbolda en "
        "iyi tahmin bile maçların ancak yarısı civarını tutturur; asıl ölçüt olasılıkların doğruluğu (RPS). "
        "Brier Ü/A 2.5: 2.5 Alt/Üst olasılıklarının hatası (düşük daha iyi; ev sahibi ortalamasında yok)."
    )
    m = r.get("piyasa_kiyasi")
    if m:
        gap = m["hybrid"] - m["market"]
        st.markdown(
            f"**Kapanış oranlarıyla kıyas** ({ui.fmt_int(m['n'])} maç): bu model RPS "
            f"{ui.fmt_num(m['hybrid'], 4)}, piyasa {ui.fmt_num(m['market'], 4)} "
            f"(Shin; power yöntemiyle {ui.fmt_num(m['market_power'], 4)}) → piyasa "
            f"{ui.fmt_num(abs(gap), 4)} {'daha iyi' if gap > 0 else 'daha kötü'}. "
            f"İsabet: model {ui.pct(m['hybrid_isabet'])}, piyasa {ui.pct(m['market_isabet'])}. "
            'Model piyasayı geçmediği sürece "değerli seçenek" işareti kapalı kalır.'
        )
    sk = r.get("skor")
    if sk:
        st.markdown(
            f"**Tam skor dağılımı:** model en olası skora ortalama {ui.pct(sk['en_olasi_skor_olasiligi'])} "
            f"verdi; bu skor maçların {ui.pct_locative(sk['en_olasi_skor_tuttu'])} çıktı "
            f"({ui.fmt_int(sk['n'])} maç). İki sayı birbirine yakınsa skor olasılıkları gerçekçidir."
        )
    st.subheader("Kalibrasyon")
    st.caption("'%60 dediklerimizin %60'ı oldu mu?' Noktalar köşegene ne kadar yakınsa o kadar iyi.")
    calibration_chart(r["calibration"])
