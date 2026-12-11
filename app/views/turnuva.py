from datetime import UTC, date, datetime

import pandas as pd
import streamlit as st

from matchsim import service
from matchsim.db import repo

conn = repo.connect()
st.title("🌍 Avrupa kupaları")
st.caption(
    "36 takımlı lig aşaması, play-off, son 16 ve sonrası; kura da her simülasyonda yeniden çekilir. "
    "Bu bir bahis tavsiyesi değildir."
)
have = [
    c
    for c in service.UEFA_NAMES
    if conn.execute(
        "SELECT 1 FROM matches WHERE competition = ? AND round LIKE 'League Stage%'", (c,)
    ).fetchone()
]
if not have:
    st.info(
        "Avrupa kupası fikstürü yok. Ayarlar → Veri kaynakları'ndan API-Football anahtarı girilince gelir."
    )
    st.stop()
c1, c2 = st.columns([3, 2])
comp = c1.selectbox("Turnuva", have, format_func=service.UEFA_NAMES.get)
year = conn.execute(
    "SELECT max(season) FROM matches WHERE competition = ? AND round LIKE 'League Stage%'", (comp,)
).fetchone()[0]
today = datetime.now(UTC).date()
default_day = min(today, date(year + 1, 6, 30))
day = c2.date_input(
    "Hangi günden itibaren simüle edilsin?",
    default_day,
    min_value=date(year, 9, 1),
    max_value=default_day,
    help="Geçmiş bir gün seçilirse o günden sonrası bilinmiyormuş gibi simüle edilir (doğrulama için).",
)
if year < (today.year if today.month >= 7 else today.year - 1):
    st.warning(
        f"Bu sezonun fikstürü henüz yok; kayıtlı son sezon {year}-{year + 1} gösteriliyor. "
        "Güncel sezon için API-Football anahtarı gerekir (Ayarlar → Veri kaynakları)."
    )


@st.cache_data(ttl=3600, show_spinner="Turnuva 10.000 kez oynatılıyor…")
def outlook(comp_id: int, as_of: str) -> dict:
    return service.tournament_outlook(conn, comp_id, as_of)


if st.button("Simüle et", type="primary") or st.session_state.get("tour") == (comp, day):
    st.session_state["tour"] = (comp, day)
    r = outlook(comp, f"{day.isoformat()}T00:00:00+00:00")
    st.markdown(
        f"**{year}-{year + 1}** · lig aşamasında {r['played']} maç oynandı, {r['remaining']} maç kaldı"
    )
    if not r["complete_teams"]:
        st.warning("Lig aşaması fikstürü eksik; sonuçlar yaklaşık.")
    if not r["bracket_verified"]:
        st.caption(
            "Eleme ağacının UEFA ekindeki çizimi okunamadı; ağaç 2024/25'te oynanan eşleşmelerden çıkarıldı."
        )
    labels = {
        "team": "Takım",
        "points": "Puan",
        "xpts": "Beklenen puan",
        "top8": "İlk 8",
        "top24": "İlk 24",
        "r16": "Son 16",
        "qf": "Çeyrek final",
        "sf": "Yarı final",
        "final": "Final",
        "winner": "Kupa",
    }
    df = pd.DataFrame(r["table"])[list(labels)].rename(columns=labels)
    pcol = st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        height=36 * 37,
        column_config={
            "Beklenen puan": st.column_config.NumberColumn(format="%.1f"),
            **{v: pcol for k, v in labels.items() if k not in ("team", "points", "xpts")},
        },
    )
