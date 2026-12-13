"""Ilk kurulum (onboarding) sihirbazi: bos veritabaniyla ilk acilista 3 adimli hizli baslangic."""

import streamlit as st

from matchsim import config
from matchsim.ingest import scheduler

STARTER_LEAGUES = {
    203: "Süper Lig",
    2: "Şampiyonlar Ligi",
    3: "Avrupa Ligi",
    39: "Premier League",
    140: "La Liga",
    135: "Serie A",
    78: "Bundesliga",
    61: "Ligue 1",
}


def render_onboarding() -> None:
    """Veritabani bosken ana ekranda 3 adimli etkilesimli baslangic rehberi gosterir."""
    cfg = config.settings()
    fav_cfg = cfg.get("favorites") or {}
    job = scheduler.free_job_status()

    with st.container(border=True):
        st.subheader("🚀 Hızlı Başlangıç (3 Adım)")
        st.info(
            "Veritabanı şu an boş. Aşağıdaki 3 adımla ücretsiz ve anahtarsız kaynaklardan maç, puan ve "
            "kadro verilerini birkaç dakikada indirebilirsiniz."
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**1. Takip edeceğin ligleri seç**")
            cur_fav = [lid for lid in (fav_cfg.get("leagues") or [203, 2, 3]) if lid in STARTER_LEAGUES]
            picked = st.multiselect(
                "Favori ligler",
                list(STARTER_LEAGUES),
                default=cur_fav or [203, 2, 3],
                format_func=STARTER_LEAGUES.get,
                key="onboard_favs",
            )
            if picked != (fav_cfg.get("leagues") or []):
                if st.button("Favorileri kaydet", key="onboard_save_fav", width="stretch"):
                    config.save_local("favorites.leagues", picked)
                    st.toast("Favori ligler kaydedildi")
                    st.rerun()
        with c2:
            st.markdown("**2. Ücretsiz verileri indir**")
            st.caption("33 kulüp ligi, milli maçlar, ESPN kadroları ve Understat xG verisi çekilir.")
            if st.button(
                "Ücretsiz verileri şimdi indir",
                type="primary",
                disabled=job["running"],
                key="onboard_start_dl",
                width="stretch",
            ):
                scheduler.start_free_job()
                st.rerun()
            if job["running"]:
                st.info("İndirme sürüyor; tamamlandığında yaklaşan maçlar otomatik görünecek.")
        with c3:
            st.markdown("**3. İlk maçını simüle et**")
            st.caption(
                "Veriler gelince yukarıdaki serbest eşleşme kutusundan iki takım seçin ya da yaklaşan "
                "maç kartına tıklayın."
            )
            if st.button("Ayarlar → Veri kaynakları", key="onboard_go_settings", width="stretch"):
                st.switch_page("views/ayarlar.py")
