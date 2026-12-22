import streamlit as st
import ui

from matchsim import __version__, config, updater
from matchsim.ingest import scheduler

st.set_page_config(page_title="Maç Simülasyonu", page_icon="⚽", layout="wide")

ui.css()

st.logo(
    """<svg xmlns="http://www.w3.org/2000/svg" width="172" height="38" viewBox="0 0 172 38">
<rect width="172" height="38" rx="10" fill="#102c40"/>
<path fill="#55efc0" d="M12 9h23l-3 5H17v4h12l-3 5h-9v7h-5z"/>
<circle cx="31" cy="27" r="3" fill="#fff"/>
<text x="44" y="26" fill="#fff" font-family="sans-serif" font-size="21" font-weight="700">Futbol<tspan
 fill="#70efc9">Sim</tspan></text></svg>""",
    size="large",
)

nav = st.navigation(
    {
        "Maç merkezi": [
            st.Page("views/maclar.py", title="Maçlar", icon=":material/sports_soccer:", default=True),
            st.Page("views/canli.py", title="Canlı takip", icon=":material/sensors:"),
            st.Page("views/kuponlar.py", title="Kuponlar", icon=":material/confirmation_number:"),
        ],
        "Keşfet": [
            st.Page("views/kesfet.py", title="Ligler ve fikstür", icon=":material/explore:"),
            st.Page("views/takim.py", title="Takımlar", icon=":material/shield:"),
            st.Page("views/oyuncu.py", title="Oyuncular", icon=":material/person:"),
        ],
        "Organizasyonlar": [
            st.Page("views/sezon.py", title="Sezon", icon=":material/leaderboard:"),
            st.Page("views/turnuva.py", title="Avrupa kupaları", icon=":material/emoji_events:"),
        ],
        "Sistem": [
            st.Page("views/performans.py", title="Performans", icon=":material/monitoring:"),
            st.Page("views/veri_durumu.py", title="Veri durumu", icon=":material/database:"),
            st.Page("views/ayarlar.py", title="Ayarlar", icon=":material/settings:"),
        ],
    }
)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def latest_version() -> str | None:
    return updater.latest()


def update_box() -> None:
    remote = latest_version()
    if st.button("Güncellemeleri denetle", width="stretch"):
        latest_version.clear()
        remote = latest_version()
        if remote is None:
            st.error("Denetlenemedi: GitHub'a ulaşılamadı (internet bağlantısı?).")
        elif not updater.newer(remote):
            st.success(f"En güncel sürüm kurulu (v{__version__}).")
    if updater.newer(remote):
        st.info(f"Yeni sürüm var: v{remote}")
        if not updater.installed():
            st.caption("Geliştirici kopyası: güncelleme git ile yapılır.")
        elif st.button(f"v{remote} sürümüne güncelle", type="primary", width="stretch"):
            st.warning(
                "Güncelleniyor: program kapanıp yeni sürümle kendiliğinden yeniden açılacak (1–2 dakika). "
                "Bu sekmede 'Connection error' penceresi çıkması normaldir; sekmeyi kapatın, yeni sekme "
                "kendiliğinden açılır."
            )
            updater.start_update()


@st.cache_resource
def tab_watcher() -> bool:
    """Surec basina bir kez: sekme kapaninca program da kapanir (kurulu surumde)."""
    if updater.installed():
        updater.watch_tabs()
    return True


@st.cache_data(ttl=300, show_spinner=False)
def auto_update_tick() -> bool:
    """Program acikken ayarlanan aralik dolduysa otomatik guncelleme ve gunluk oz-ogrenmeyi baslatir."""
    scheduler.maybe_auto_learn()
    return scheduler.maybe_auto_update()


tab_watcher()
auto_update_tick()
with st.sidebar:
    st.caption(f"FutbolSim  /  v{__version__}")
    update_box()
    if st.button("Programı kapat", width="stretch", help="Arayüzü ve arka plandaki veri toplayıcıyı kapatır"):
        st.success("Program kapatılıyor. Bu sekmeyi kapatabilirsiniz; yeniden açmak için kısayola tıklayın.")
        updater.shutdown()
    if not config.settings().get("app", {}).get("close_with_tab", False):
        st.caption("Sekmeyi kapatınca program arka planda veri toplar; tamamen kapatmak için bu düğme.")
    last = scheduler.last_report()
    errors = scheduler.problems(last["report"])[0] if last else []
    if errors:  # sessiz hata olmasin: veri kaynagi sorunu her sayfada gorunur
        st.error(f"⚠️ Son veri güncellemesinde {len(errors)} sorun var. Ayrıntı: Veri durumu sayfası.")
        with st.expander("Sorunlar"):
            for e in errors[:20]:
                st.caption(e)
    st.caption("🌗 Gece/gündüz: sağ üst ⋮ → Ayarlar → Tema")
    st.caption("Bu bir bahis tavsiyesi değildir.")
    coupon_slot = st.empty()
nav.run()


def coupon_summary() -> None:
    """Birden fazla maclik kupon: maclar arasinda gezerken de gorunur (sayfa calistiktan sonra cizilir)."""
    coupon = st.session_state.get("coupon")
    if not coupon:
        return
    total = 1.0
    for v in coupon.values():
        total *= v["p"]
    weakest = min(coupon.values(), key=lambda v: v["p"])
    with coupon_slot.container(border=True):
        st.markdown(f"**🎫 Kupon** · {len(coupon)} maç")
        for v in coupon.values():
            lbl = v.get("label") or v.get("match") or "Maç"
            picks_txt = ", ".join(v.get("picks") or ([v["pick"]] if v.get("pick") else []))
            st.caption(f"{lbl}: {picks_txt} · {ui.pct(v['p'])}")
        st.markdown(f"Hepsi birlikte: **{ui.pct(total)}** · adil oran {ui.odds(total)}")
        if len(coupon) > 1:
            w_lbl = weakest.get("label") or weakest.get("match") or "Maç"
            st.caption(f"En zayıf halka: {w_lbl} ({ui.pct(weakest['p'])})")
        st.caption("Maç eklemek için maçı açıp 'Kupon olasılığı hesapla'dan seçin.")


coupon_summary()
