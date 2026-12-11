from zoneinfo import available_timezones

import streamlit as st

from matchsim import config, keystore
from matchsim.db import repo
from matchsim.ingest import connection, router, scheduler

conn = repo.connect()
cfg = config.settings()
st.title("Ayarlar")

tab_src, tab_sim, tab_collect, tab_view = st.tabs(
    ["Veri kaynakları", "Simülasyon", "Veri toplama", "Görünüm"]
)


def saved(path: str, value) -> None:
    config.save_local(path, value)
    st.toast("Kaydedildi")
    st.rerun()


# --- Veri kaynaklari ----------------------------------------------------------------------------
with tab_src:
    st.caption(
        "Program her veri türü için sıradaki **kullanılabilir** kaynağı kullanır: anahtarı girilmiş, "
        "bağlayıcısı hazır ve bugünkü kotası dolmamış olan. Kota dolar ya da kaynak hata verirse "
        "kendiliğinden bir sonrakine geçer. Anahtarlar yalnızca bu bilgisayarda saklanır."
    )
    rows = []
    for name, src in router.SOURCES.items():
        ok, why = router.status(conn, name)
        key = keystore.mask(config.env(src.key_env)) if src.key_env else "gerekmez"
        rows.append(
            {
                "Kaynak": src.label,
                "Durum": ("✅ " if ok else "⚪ ") + why,
                "Anahtar": key,
                "Ne verir": src.note,
            }
        )
    st.dataframe(rows, hide_index=True, width="stretch")

    with st.container(border=True):
        st.markdown("**Anahtar ekle / değiştir**")
        keyed = {n: s for n, s in router.SOURCES.items() if s.key_env}
        name = st.selectbox("Kaynak", list(keyed), format_func=lambda n: keyed[n].label)
        src = keyed[name]
        st.caption(src.note + (f" · Kayıt: {src.signup}" if src.signup else ""))
        with st.form(f"key_{name}", border=False):
            c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
            new = c1.text_input(
                "Anahtar", type="password", placeholder=keystore.mask(config.env(src.key_env))
            )
            if c2.form_submit_button("Kaydet", type="primary", width="stretch"):
                if new.strip():
                    keystore.save(src.key_env, new)
                    st.toast(f"{src.label} anahtarı kaydedildi")
                    st.rerun()
                st.warning("Anahtar boş.")
        b1, b2, _ = st.columns([1, 1, 4])
        if b1.button("Bağlantıyı test et", disabled=not config.env(src.key_env)):
            status, msg = connection.check(conn, src.key_env)
            {"bagli": st.success, "hata": st.error}.get(status, st.info)(msg)
        if b2.button("Anahtarı sil", disabled=not config.env(src.key_env)):
            keystore.save(src.key_env, "")
            st.rerun()
        if name == "api_football":
            limit = int(config.env("API_FOOTBALL_DAILY_LIMIT") or cfg["quota"]["api_football"]["daily_limit"])
            new_limit = st.number_input("Günlük istek sınırı (ücretli planda artırın)", 1, 1_000_000, limit)
            if new_limit != limit:
                keystore.save("API_FOOTBALL_DAILY_LIMIT", str(new_limit))
                st.rerun()

    with st.expander("Veri türü başına kaynak sırası"):
        st.caption(
            "Soldaki önce denenir. Sırayı değiştirmek için seçimleri kaldırıp istediğiniz sırayla ekleyin."
        )
        for dtype, label in router.DATA_TYPES.items():
            chain = router.chain(conn, dtype)
            current = [n for n, _, _ in chain]
            pick = st.multiselect(
                label,
                router.DEFAULT_ORDER[dtype],
                default=current,
                format_func=lambda n: (
                    router.SOURCES[n].label + ("" if router.status(conn, n)[0] else " (kapalı)")
                ),
                key=f"order_{dtype}",
            )
            if pick and pick != current and st.button("Sırayı kaydet", key=f"save_{dtype}"):
                saved(f"routing.{dtype}", pick)

    if st.button("Ücretsiz kaynaklardan verileri şimdi güncelle"):
        with st.spinner("Lig sonuçları, milli maçlar ve fikstür güncelleniyor…"):
            rep = scheduler.free_job(conn)
        st.success(f"Güncellendi: {', '.join(rep)}")

# --- Simulasyon ---------------------------------------------------------------------------------
with tab_sim:
    sim, tiers = cfg["simulation"], cfg["probability_tiers"]
    st.markdown(
        "**Kaç kez simüle edilir?** Özet, skor tablosu ve bütün pazarlar **analitik** hesaplanır: "
        "tekrar sayısına bağlı değildir, tam sonuçtur. Tekrar sayısı yalnızca *Dinamik simülasyon* "
        "sekmesindeki dakika dakika Monte Carlo içindir; 50.000 tekrarda bir olasılığın hata payı "
        "en fazla ±0,44 puandır (%95 güven)."
    )
    with st.form("sim"):
        n = st.select_slider(
            "Monte Carlo tekrar sayısı", [10_000, 20_000, 50_000, 100_000, 200_000], sim["n_match"]
        )
        seed = st.number_input("Tohum (aynı tohum = aynı sonuç)", 0, 2**31 - 1, int(sim["seed"]))
        c1, c2 = st.columns(2)
        high = c1.slider("'Yüksek olasılık' eşiği", 0.60, 0.95, float(tiers["high"]), 0.01)
        bal = c2.slider("'Dengeli' eşiği", 0.40, 0.75, float(tiers["balanced"]), 0.01)
        if st.form_submit_button("Kaydet", type="primary"):
            config.save_local("simulation.n_match", int(n))
            config.save_local("simulation.seed", int(seed))
            config.save_local("probability_tiers.high", high)
            saved("probability_tiers.balanced", min(bal, high - 0.01))

# --- Veri toplama -------------------------------------------------------------------------------
with tab_collect:
    col = cfg["collector"]
    st.caption(
        "Program açıkken arka planda çalışır: her gün sonuçları ve fikstürü günceller; seçili turnuvalarda "
        "maçtan önce resmi 11 ve oranları kaydeder (API-Football anahtarı gerekir, maç başına 2 istek)."
    )
    leagues = dict(conn.execute("SELECT id, name FROM leagues ORDER BY name").fetchall())
    with st.form("collect"):
        comps = st.multiselect(
            "Maç öncesi kadro + oran kaydı yapılan turnuvalar",
            sorted(set(leagues) | set(col["competitions"])),
            default=col["competitions"],
            format_func=lambda i: leagues.get(i, str(i)),
        )
        mins = st.slider("Maçtan kaç dakika önce", 15, 120, int(col["minutes_before_kickoff"]), 5)
        if st.form_submit_button("Kaydet", type="primary"):
            config.save_local("collector.competitions", comps)
            saved("collector.minutes_before_kickoff", mins)
    size = sum(f.stat().st_size for f in config.DATA_DIR.rglob("*") if f.is_file()) / 1e6
    st.caption(f"Veri klasörü: `{config.DATA_DIR}` · {size:.0f} MB")

# --- Gorunum ------------------------------------------------------------------------------------
with tab_view:
    st.markdown("**Gece / gündüz görünümü:** sağ üstteki ⋮ menüsü → *Settings* → *Theme*.")
    zones = sorted(z for z in available_timezones() if "/" in z)
    tz = st.selectbox("Saat dilimi", zones, zones.index(cfg["timezone"]) if cfg["timezone"] in zones else 0)
    if tz != cfg["timezone"]:
        saved("timezone", tz)
