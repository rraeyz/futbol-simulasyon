import streamlit as st

st.set_page_config(page_title="Maç Simülasyonu", page_icon="⚽", layout="wide")

nav = st.navigation(
    [
        st.Page("pages/veri_durumu.py", title="Veri durumu", icon="📊", default=True),
        st.Page("pages/ayarlar.py", title="Ayarlar", icon="⚙️"),
    ]
)
with st.sidebar:
    st.caption("🌗 Gece/gündüz: sağ üst ⋮ → Settings → tema")
    st.caption("Bu bir bahis tavsiyesi değildir.")
nav.run()
