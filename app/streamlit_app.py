import streamlit as st

st.set_page_config(page_title="Maç Simülasyonu", page_icon="⚽", layout="wide")

nav = st.navigation(
    [
        st.Page("views/maclar.py", title="Maçlar", icon="⚽", default=True),
        st.Page("views/sezon.py", title="Sezon", icon="🏆"),
        st.Page("views/turnuva.py", title="Avrupa kupaları", icon="🌍"),
        st.Page("views/performans.py", title="Performans", icon="📈"),
        st.Page("views/veri_durumu.py", title="Veri durumu", icon="📊"),
        st.Page("views/ayarlar.py", title="Ayarlar", icon="⚙️"),
    ]
)
with st.sidebar:
    st.caption("🌗 Gece/gündüz: sağ üst ⋮ → Settings → tema")
    st.caption("Bu bir bahis tavsiyesi değildir.")
nav.run()
