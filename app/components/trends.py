"""Kilitli tahminlerde model ve piyasa sonuçlarının karşılaştırması."""

import altair as alt
import pandas as pd
import streamlit as st
import ui


def summary(log, done, hits):
    cards = [
        ("1-X-2 isabeti", ui.pct(hits / len(done)) if done else "—", f"{hits} / {len(done)} maç"),
        (
            "Ortalama RPS",
            ui.fmt_num(sum(r["rps"] for r in done) / len(done), 4) if done else "—",
            "Düşük değer daha iyi",
        ),
        ("İki resmî kadro", sum(r["official"] == 2 for r in done), "Seçili maçlarda"),
        ("Hibrit", sum(r["hybrid"] for r in done), "Piyasa destekli"),
    ]
    content = "".join(
        f"<div><span>{name}</span><b>{value}</b><small>{hint}</small></div>" for name, value, hint in cards
    )
    st.html(f'<div class="fs-summary">{content}</div>')
    st.caption(f"{len(log)} kilitli tahminden {len(done)} sonuçlanmış maç seçildi.")


def trajectory(done):
    paired = [r for r in done if "market_rps" in r]
    if len(done) < 2:
        st.caption("İkinci maç sonuçlandığında performans grafiği açılır.")
        return
    with st.container(border=True):
        st.markdown("**Kümülatif RPS ve hareketli ortalama**")
        left, right = st.columns([3, 2], vertical_alignment="center")
        options = ["Kümülatif"] + [f"Son {n} maç" for n in (10, 30, 50) if n <= len(done)]
        period = (
            left.segmented_control(
                "Ortalama",
                options,
                default=options[0],
                label_visibility="collapsed",
                key="trend_period",
                format_func=lambda label: label.removesuffix(" maç"),
            )
            or options[0]
        )
        window = int(period.split()[1]) if period != options[0] else None
        available = len(paired) >= (window or 2)
        if not available:
            st.session_state["trend_market"] = False
        compare = (
            right.toggle("Piyasa ile karşılaştır", key="trend_market", disabled=not available) and available
        )
        rows = paired if compare else done
        points = []
        for field, label in [("rps", "Model"), ("market_rps", "Piyasa")] if compare else [("rps", "Model")]:
            series = pd.Series([r[field] for r in rows])
            values = series.rolling(window).mean() if window else series.expanding().mean()
            visible = values.dropna()
            # Uzun geçmişlerde bile aralık hesabına bütün maçlar katılır.
            if len(visible) > 2400:
                visible = visible.iloc[[round(i * (len(visible) - 1) / 2399) for i in range(2400)]]
            for i, value in visible.items():
                row = rows[i]
                points.append(
                    {
                        "Maç": i + 1,
                        "RPS": float(value),
                        "Kaynak": label,
                        "Tarih": ui.local_time(row["kickoff_utc"]),
                        "Eşleşme": f"{row['home']} – {row['away']}",
                    }
                )
        chart = alt.Chart(pd.DataFrame(points)).encode(
            x=alt.X("Maç:Q", title="Kronolojik maç sırası", axis=alt.Axis(tickMinStep=1)),
            y=alt.Y("RPS:Q", scale=alt.Scale(zero=False), axis=alt.Axis(format=".3f")),
            color=alt.Color(
                "Kaynak:N",
                scale=alt.Scale(
                    domain=["Model", "Piyasa"] if compare else ["Model"],
                    range=["#10af87", "#5088f5"] if compare else ["#10af87"],
                ),
                legend=alt.Legend(orient="top", title=None) if compare else None,
            ),
            tooltip=["Tarih:N", "Eşleşme:N", "Kaynak:N", alt.Tooltip("RPS:Q", format=".4f"), "Maç:Q"],
        )
        st.altair_chart(
            chart.mark_line(strokeWidth=2.5, point=len(points) < 40).properties(height=235), width="stretch"
        )
        if len(rows) - (window or 1) + 1 > 2400:
            st.caption("Tüm maçlar hesaplandı. Grafikte 2.400 zaman noktası gösteriliyor.")
        if compare:
            st.caption(f"Her iki çizgi de kapanış oranı bulunan aynı {len(rows)} maçı kapsıyor.")
        elif not available:
            st.caption("Bu aralıkta piyasa karşılaştırması için yeterli kapanış oranı yok.")
