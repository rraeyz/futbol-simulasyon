"""Mac baglam karti (Katman 3) ve paylasilabilir analiz karti (SVG / Markdown) bilesenleri."""

import streamlit as st
import ui

from matchsim import export
from matchsim.features import context


def context_box(conn, res: dict) -> dict:
    """Dinlenme gunu, Avrupa maci sonrasi, seyahat mesafesi, rakim ve Open-Meteo hava durumu karti."""
    sim_id = res.get("id")
    fetch_key = f"wx_fetch_{sim_id}"
    fetch_wx = bool(st.session_state.get(fetch_key, False))
    ctx = context.match_context(
        conn, res["home"]["id"], res["away"]["id"], res["kickoff_utc"], fetch_weather=fetch_wx
    )
    with st.expander("🌦️ Maç bağlamı (dinlenme, Avrupa fikstürü, seyahat ve hava durumu)"):
        c1, c2, c3, c4 = st.columns(4)
        rh = f"{ctx['rest_home']} gün" if ctx["rest_home"] is not None else "—"
        ra = f"{ctx['rest_away']} gün" if ctx["rest_away"] is not None else "—"
        c1.html(ui.stat_card("Dinlenme günü", f"{rh} / {ra}", "Ev / Deplasman"))
        eu_txt = (
            "İki takım"
            if ctx["post_europe_home"] and ctx["post_europe_away"]
            else res["home"]["name"]
            if ctx["post_europe_home"]
            else res["away"]["name"]
            if ctx["post_europe_away"]
            else "Yok"
        )
        c2.html(ui.stat_card("Son 4 günde Avrupa", eu_txt, "ŞL / AL / KL"))
        km_txt = f"{ctx['travel_km']:.0f} km" if ctx["travel_km"] is not None else "—"
        alt_txt = f"rakım {ctx['altitude_m']} m" if ctx["altitude_m"] is not None else "stadyum bilinmiyor"
        c3.html(ui.stat_card("Deplasman mesafesi", km_txt, alt_txt))
        wx = ctx.get("weather") or {}
        if wx.get("temp_c") is not None:
            w_val = f"{wx['temp_c']:.1f} °C".replace(".", ",")
            w_sub = f"rüzgar {wx.get('wind_kmh', 0):.0f} km/s · yağış {wx.get('precip_mm', 0):.1f} mm"
        else:
            w_val = wx.get("city") or "—"
            w_sub = wx.get("note") or "Open-Meteo'dan çekilmedi"
        c4.html(ui.stat_card("Maç saati hava", w_val, w_sub))
        if not fetch_wx and ctx.get("city"):
            if st.button("Open-Meteo hava durumunu getir", key=f"btn_wx_{sim_id}"):
                st.session_state[fetch_key] = True
                st.rerun()
        st.caption(
            "Bağlam faktörleri açıklayıcı bilgi olarak gösterilir; yalnızca kayan pencere ablasyonunda "
            "görülmemiş maçlarda RPS'i iyileştirirse model katsayısı olarak açılır."
        )
    return ctx


def export_box(res: dict, ranges_dict: dict | None = None, ctx: dict | None = None) -> None:
    """Paylasilabilir SVG analiz karti ve Markdown rapor indirme kutusu."""
    with st.expander("📤 Paylaşılabilir analiz kartı ve rapor"):
        local = ui.local_time(res["kickoff_utc"])
        svg = export.match_card_svg(res, ranges_dict, local)
        md = export.match_markdown(res, ranges_dict, ctx, local)
        st.html(f'<div style="max-width:720px">{svg}</div>')
        slug = f"{res['home']['name']}-{res['away']['name']}".replace(" ", "_")
        c1, c2 = st.columns(2)
        c1.download_button(
            "Analiz kartını indir (SVG)",
            svg,
            file_name=f"analiz-{slug}.svg",
            mime="image/svg+xml",
            key=f"dl_svg_{res.get('id')}",
            width="stretch",
        )
        c2.download_button(
            "Analiz özetini indir (Markdown)",
            md,
            file_name=f"analiz-{slug}.md",
            mime="text/markdown",
            key=f"dl_md_{res.get('id')}",
            width="stretch",
        )
