from datetime import UTC, date, datetime

import pandas as pd
import streamlit as st
import ui

from matchsim import service
from matchsim.db import repo

conn = repo.connect()
ui.css()
st.title("🌍 Avrupa kupaları")
st.caption(
    "36 takımlı lig aşaması, play-off, son 16 ve sonrası; kura da her simülasyonda yeniden çekilir. "
    + ui.DISCLAIMER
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
        "Avrupa kupası fikstürü henüz yok. Ücretsiz kaynaklardan gelir (football-data.org, The Odds API "
        "ve beyondELO anahtarlarıyla); Ayarlar → Veri kaynakları → 'Verileri şimdi güncelle'."
    )
    st.stop()
c1, c2 = st.columns([3, 2])
comp = c1.selectbox("Turnuva", have, format_func=service.UEFA_NAMES.get)
if conn.execute("SELECT 1 FROM matches WHERE competition = ? AND source = 'beyondelo'", (comp,)).fetchone():
    st.caption(  # CC BY 4.0 atif kosulu
        "Sonuçların bir kısmı: [beyondELO](https://beyondelo.com), "
        "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); skorlar değiştirilmeden kullanıldı."
    )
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
    return service.precomputed(conn, "tournament", comp_id, as_of) or service.tournament_outlook(
        conn, comp_id, as_of
    )


r = None
if (
    st.button("Simüle et", type="primary")
    or st.session_state.get("tour") == (comp, day)
    or service.precomputed(conn, "tournament", comp, f"{day.isoformat()}T00:00:00+00:00") is not None
):
    st.session_state["tour"] = (comp, day)
    r = outlook(comp, f"{day.isoformat()}T00:00:00+00:00")
    if r and r.get("too_few_teams") is not None:
        missing_n = int(r["needed"]) - int(r["too_few_teams"])
        st.warning(
            f"**{service.UEFA_NAMES.get(comp, comp)}** lig aşaması için {r['needed']} takım gerekir; "
            f"şu an {r['too_few_teams']} takım bulunuyor ({missing_n} takım eksik). "
            "Veri güncellemesi çalıştırarak eksik kulüpleri tamamlayabilir veya güncel puan durumunu "
            "aşağıdaki 'Puan durumunu yapıştır' bölümünden girebilirsiniz."
        )
        r = None
if r:
    st.markdown(
        f"**{year}-{year + 1}** · lig aşamasında {r['played']} maç oynandı, {r['remaining']} maç kaldı"
    )
    if r.get("trimmed_teams"):
        st.info(
            f"Turnuvada en çok resmi lig aşaması maçı bulunan 36 takım seçildi "
            f"({r['trimmed_teams']} ek/hatalı kayıt simülasyon dışında bırakıldı)."
        )
    if r["manual_table"]:
        st.caption(
            f"Puan durumu elle girildi ({r['manual_table'][:10]}); sonraki maçlar programın verisinden."
        )
    if r["missing_games"] > 0:
        st.warning(
            f"Lig aşamasının {r['missing_games']} maçının fikstürü henüz yok; bu maçlar simüle edilmedi. "
            "Bu yüzden ilk 8 / ilk 24 olasılıkları olduğundan daha ayrık görünebilir. Fikstür açıklanınca "
            "program kendisi alır."
        )
    elif not r["complete_teams"]:
        st.warning("Lig aşaması fikstürü eksik; sonuçlar yaklaşık.")
    if not r["bracket_verified"]:
        st.caption(
            "Eleme ağacının UEFA ekindeki çizimi okunamadı; ağaç 2024/25'te oynanan eşleşmelerden çıkarıldı."
        )
    if r["played"] == 0:
        st.warning(
            "Bu turnuvanın oynanmış maç sonuçları ücretsiz kaynaklarda yok: puanlar sıfırdan başlıyor, "
            "sonuçlar yanıltıcı olur. Güncel puan durumunu aşağıdaki 'Puan durumunu yapıştır' bölümünden "
            "girin."
        )
    labels = {
        "rank": "#",
        "team": "Takım",
        "played": "O",
        "w": "G",
        "d": "B",
        "l": "M",
        "gd": "AV",
        "points": "P",
        "xpts": "B. Puan",
        "top8": "İlk 8",
        "top24": "İlk 24",
        "r16": "Son 16",
        "qf": "ÇF",
        "sf": "YF",
        "final": "Final",
        "winner": "Kupa",
    }
    df = pd.DataFrame(r["table"])[list(labels)].rename(columns=labels)
    compact_int = st.column_config.NumberColumn(width="small")
    pcol = st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1, width="small")
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        height=36 * 37,
        column_config={
            "#": compact_int,
            "O": compact_int,
            "G": compact_int,
            "B": compact_int,
            "M": compact_int,
            "AV": compact_int,
            "P": compact_int,
            "B. Puan": st.column_config.NumberColumn("B. Puan", format="%.1f", width="small"),
            **{
                v: pcol
                for k, v in labels.items()
                if k in ("top8", "top24", "r16", "qf", "sf", "final", "winner")
            },
        },
    )


with st.expander("📋 Puan durumunu yapıştır (otomatik sonucu olmayan turnuvalar)"):
    st.caption(
        "Bir siteden puan tablosunu kopyalayıp yapıştır. Her satır: sıra, takım, O, G, B, M, atılan:yenilen, "
        "puan (ör. `7 USG 6 3 3 0 14:6 12`). Tablodaki maçlar sayılır, sonraki maçlar programın verisinden "
        "simüle edilir."
    )
    text = st.text_area("Puan durumu", height=240, key=f"standings_{comp}", label_visibility="collapsed")
    if st.button("Kaydet"):
        rows, bad = service.parse_standings(text)
        if not text.strip():
            st.warning("Önce puan durumunu kutuya yapıştırın.")
        elif bad:
            st.error(
                "Okunamayan ya da tutarsız satırlar (O = G+B+M ve puan = 3G+B olmalı):\n\n" + "\n\n".join(bad)
            )
        else:
            rep = service.save_standings(
                conn, comp, year, text, datetime.now(UTC).isoformat(timespec="seconds")
            )
            st.success(f"{rep['saved']} takım kaydedildi.")
            if rep["new_teams"]:
                st.info("Bu takımların geçmiş maçı yok, güçleri kaba tahmin: " + ", ".join(rep["new_teams"]))
            outlook.clear()
