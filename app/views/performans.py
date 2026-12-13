import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import service
from matchsim.db import repo
from matchsim.eval import backtest

conn = repo.connect()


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
    st.altair_chart((diag.encode(x="x", y="y") + pts).properties(height=380), width="stretch")


st.title("📈 Model ne kadar doğru?")
st.caption(
    "Kayan pencere testi: her maç yalnızca o tarihten önceki veriyle tahmin edilir; sonra gerçek sonuçla "
    "karşılaştırılır. Ölçü **RPS** (sıralı olasılık skoru): düşük olan daha iyi. Kapanış oranları, bahis "
    "piyasasının maç başlamadan hemen önceki fiyatlarıdır (Pinnacle, marjı Shin yöntemiyle arındırılmış)."
)

st.subheader("Tahmin günlüğü")
st.caption(
    "Program açıkken yaklaşan maçların tahmini her saat güncellenir ve maç başladığı anda kilitlenir; "
    "kilitli tahmin bir daha değiştirilemez. Sonuçlar geldikçe gerçek başarı burada birikir."
)
log = service.prediction_log(conn)
done = [r for r in log if "rps" in r]
c1, c2, c3 = st.columns(3)
c1.metric("Kilitli tahmin", len(log))
c2.metric("Sonuçlanan", len(done))
if done:
    c3.metric("Ortalama RPS", f"{sum(r['rps'] for r in done) / len(done):.4f}")
    both = [r for r in done if "market_rps" in r]
    if both:
        st.caption(
            f"Kapanış oranı olan {len(both)} maçta: model {sum(r['rps'] for r in both) / len(both):.4f}, "
            f"piyasa {sum(r['market_rps'] for r in both) / len(both):.4f}"
        )
    table = pd.DataFrame(
        [
            {
                "Maç": f"{r['home']} – {r['away']}",
                "Lig": r["league"],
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
        column_config={"1": pcol, "X": pcol, "2": pcol, "RPS": st.column_config.NumberColumn(format="%.3f")},
    )
    import numpy as np

    from matchsim.eval import metrics

    st.markdown("**Kümülatif RPS** (maç maç ortalama; düşük daha iyi)")
    if len(done) < 2:
        st.caption("Grafik ikinci sonuçlanan maçtan sonra çizilir.")
    cum = pd.DataFrame({"Maç": range(1, len(done) + 1), "Model": np.cumsum([r["rps"] for r in done])})
    cum["Model"] /= cum["Maç"]
    if both:
        mk = [r.get("market_rps") for r in done]
        run, k, vals = 0.0, 0, []
        for v in mk:
            if v is not None:
                run, k = run + v, k + 1
            vals.append(run / k if k else None)
        cum["Piyasa (kapanış)"] = vals
    if len(done) >= 2:  # tek noktali cizgi bos gorunur
        st.line_chart(cum.set_index("Maç"))
    c1, c2 = st.columns(2)
    for col, key, title in ((c1, "data_tier", "Veri kademesine göre"), (c2, "kind", "Maç tipine göre")):
        groups = {}
        for r in done:
            groups.setdefault(r.get(key) or "?", []).append(r)
        col.markdown(f"**{title}**")
        col.dataframe(
            pd.DataFrame(
                [
                    {
                        "Grup": g,
                        "Maç": len(v),
                        "RPS": sum(x["rps"] for x in v) / len(v),
                        "Piyasa RPS": (
                            sum(x["market_rps"] for x in v if "market_rps" in x)
                            / max(1, sum("market_rps" in x for x in v))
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
    from matchsim.eval import calibration

    cal = calibration.status()
    if cal and cal.get("active"):
        how = "aşırı emin tahminler yumuşatılıyor" if cal["a"] < 1 else "çekingen tahminler keskinleşiyor"
        st.success(
            f"Otomatik kalibrasyon açık: {cal['n']} kilitli tahminden düzeltme katsayısı {cal['a']:.2f} "
            f"({how}). "
            f"Görülmemiş maçlarda RPS {cal['rps_test_raw']:.4f} → {cal['rps_test_cal']:.4f}."
        )
    else:
        st.caption(
            f"Otomatik kalibrasyon: {calibration.MIN_N} kilitli tahmin birikince her gece denenir; yalnızca "
            f"görülmemiş maçlarda isabeti artırırsa açılır (şu an {len(done)} maç"
            + (f"; son deneme: {cal['reason']}" if cal and cal.get("reason") else "")
            + ")."
        )
elif log:
    st.info("Kilitlenen maçların sonuçları geldikçe başarı burada görünecek.")
else:
    st.info("Henüz kilitli tahmin yok. Program açık kaldıkça yaklaşan maçların tahminleri kaydedilir.")

retro = service.retrospective_log(conn)
if retro:
    st.subheader("Geriye dönük simülasyonlar (dondurulmuş tahminlerden ayrı)")
    st.caption(
        "Maç başladıktan sonra çalıştırılan ve yalnızca o maçın başlama saatinden önceki veriyi kullanan "
        "sızıntısız simülasyonlar. Gerçek zamanlı tahmin günlüğüne karıştırılmaz."
    )
    rc1, rc2 = st.columns(2)
    rc1.metric("Geriye dönük maç", len(retro))
    rc2.metric("Ortalama RPS", f"{sum(r['rps'] for r in retro) / len(retro):.4f}")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Maç": f"{r['home']} – {r['away']}",
                    "Lig": r["league"],
                    "Kademe": r["data_tier"],
                    "1": r["p_home"],
                    "X": r["p_draw"],
                    "2": r["p_away"],
                    "Skor": f"{r['home_goals']}-{r['away_goals']}",
                    "RPS": r["rps"],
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
            "RPS": st.column_config.NumberColumn(format="%.3f"),
        },
    )

st.subheader("Geçmiş sezon testi")
leagues = conn.execute(
    "SELECT l.id, l.name, l.country FROM leagues l WHERE coalesce(l.country, 'World') != 'World'"
    " ORDER BY l.id != 203, l.name"
).fetchall()
label = {r["id"]: f"{r['name']} · {r['country']}" for r in leagues}
if not leagues:
    st.info(
        "Henüz lig verisi yok. Program açılışta ücretsiz kaynaklardan sonuçları indirir (ilk açılışta birkaç "
        "dakika sürer); hemen başlatmak için Ayarlar → Veri kaynakları → 'Ücretsiz kaynaklardan "
        "verileri şimdi güncelle'."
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
            "RPS": r[k]["rps"],
            "Log-loss": r[k]["log_loss"],
            "İsabet": r[k]["isabet"],
            "Brier Ü/A 2.5": r[k].get("brier_ou25"),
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
            f"**Kapanış oranlarıyla kıyas** ({m['n']} maç): bu model RPS {m['hybrid']:.4f}, piyasa "
            f"{m['market']:.4f} (Shin; power yöntemiyle {m['market_power']:.4f}) → piyasa {abs(gap):.4f} "
            f"{'daha iyi' if gap > 0 else 'daha kötü'}. İsabet: model {ui.pct(m['hybrid_isabet'])}, piyasa "
            f'{ui.pct(m["market_isabet"])}. Model piyasayı geçmediği sürece "değerli seçenek" '
            "işareti kapalı kalır."
        )
    sk = r.get("skor")
    if sk:
        st.markdown(
            f"**Kesin skor:** model en olası skora ortalama {ui.pct(sk['en_olasi_skor_olasiligi'])} verdi; "
            f"bu skor maçların {ui.pct(sk['en_olasi_skor_tuttu'])}'inde çıktı ({sk['n']} maç). "
            "İki sayı birbirine yakınsa skor olasılıkları gerçekçidir."
        )
    st.subheader("Kalibrasyon")
    st.caption("'%60 dediklerimizin %60'ı oldu mu?' Noktalar köşegene ne kadar yakınsa o kadar iyi.")
    calibration_chart(r["calibration"])
