import streamlit as st

from matchsim import config, keystore
from matchsim.db import repo
from matchsim.ingest import connection
from matchsim.ingest.providers.api_football import ApiFootball

conn = repo.connect()
st.title("Ayarlar")
st.caption("Anahtarlar yalnızca bu bilgisayardaki `.env` dosyasına yazılır; hiçbir yere gönderilmez.")

st.subheader("Veri kaynakları")
for name, label in keystore.KEYS.items():
    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 4, 1], vertical_alignment="bottom")
        c1.markdown(f"**{label}**  \n`{keystore.mask(config.env(name))}`")
        with c2.form(f"form_{name}", border=False, enter_to_submit=True):
            f1, f2 = st.columns([4, 1], vertical_alignment="bottom")
            new = f1.text_input(
                "Yeni anahtar", type="password", label_visibility="collapsed", placeholder="Yeni anahtar"
            )
            if f2.form_submit_button("Kaydet"):
                if new.strip():
                    keystore.save(name, new)
                    st.toast(f"{label} kaydedildi")
                    st.rerun()
                st.warning("Anahtar boş.")
        if c3.button("Test", key=f"test_{name}"):
            status, msg = connection.check(conn, name)
            show = {"bagli": st.success, "anahtar yok": st.info, "hata": st.error}.get(status, st.warning)
            show(f"{status}: {msg}")

st.subheader("Kota")
api = ApiFootball(conn)
limit = api.quota()["daily_limit"]
used = api.used_today()
st.progress(min(used / limit, 1.0), text=f"API-Football bugün {used}/{limit} istek (UTC günü)")
new_limit = st.number_input("API-Football günlük sınır (ücretli planda artırın)", 1, 100000, int(limit))
if new_limit != limit and st.button("Sınırı kaydet"):
    keystore.save("API_FOOTBALL_DAILY_LIMIT", str(new_limit))
    st.rerun()
