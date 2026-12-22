import sys
from zoneinfo import available_timezones

import streamlit as st
import ui

from matchsim import config, keystore, preview, updater
from matchsim.ingest import (
    connection,
    espn,
    free_sources,
    keypool,
    router,
    scheduler,
    soccerdata_adapter,
    sportmonks,
)

conn = ui.conn()
cfg = config.settings()
ui.heading("Ayarlar", "Sistem")

_AYAR_SECTIONS = ["Veri kaynakları", "Simülasyon", "Veri toplama", "Analiz yazısı", "Görünüm"]
active_tab = (
    st.segmented_control(
        "Ayarlar bölümü",
        _AYAR_SECTIONS,
        default=_AYAR_SECTIONS[0],
        label_visibility="collapsed",
        key="ayarlar_active_section",
    )
    or _AYAR_SECTIONS[0]
)


@st.cache_data(ttl=3600, show_spinner=False)
def _all_timezones() -> list[str]:
    return sorted(z for z in available_timezones() if "/" in z)


@st.cache_data(ttl=3600, show_spinner="Model listesi alınıyor…")
def model_list(provider: str) -> list:
    try:
        return preview.models(provider, config.env(preview.CALLERS[provider][1]))
    except Exception:  # ag/anahtar hatasi: elle yazilir
        return []


@st.cache_data(ttl=120, show_spinner=False)
def _data_dir_size_mb(root_str: str) -> float:
    from pathlib import Path

    root = Path(root_str)
    if not root.exists():
        return 0.0
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) / 1e6


@st.cache_data(ttl=300, show_spinner=False)
def _sd_installed() -> bool:
    return soccerdata_adapter.installed()


@st.cache_data(ttl=300, show_spinner=False)
def _sd_browsers() -> tuple[tuple[str | None, str], list[dict]]:
    return soccerdata_adapter.find_browser(), soccerdata_adapter.available_browsers()


@st.cache_data(ttl=300, show_spinner=False)
def _sd_league_info() -> dict:
    return soccerdata_adapter.league_info()


def _save_toggle(path: str, state_key: str) -> None:
    """Toggle degisimini ek st.rerun() olmadan tek geciste kaydeder (takilmayi onler)."""
    config.save_local(path, bool(st.session_state[state_key]))
    st.session_state["_pending_toast"] = "Kaydedildi"


def _setting_toggle(label: str, path: str, state_key: str, initial: bool, help: str | None = None) -> bool:
    """value/key cakisip geri zıplamasin diye state_key uzerinden yonetilen toggle."""
    st.session_state.setdefault(state_key, bool(initial))
    return st.toggle(
        label,
        key=state_key,
        on_change=_save_toggle,
        args=(path, state_key),
        help=help,
    )


def saved(path: str, value) -> None:
    config.save_local(path, value)
    st.toast("Kaydedildi")
    st.rerun()


# --- Veri kaynaklari ----------------------------------------------------------------------------
if active_tab == "Veri kaynakları":
    st.caption(
        "Program her veri türü için sıradaki **kullanılabilir** kaynağı kullanır: anahtarı girilmiş, "
        "bağlayıcısı hazır ve bugünkü kotası dolmamış olan. Kota dolar ya da kaynak hata verirse "
        "kendiliğinden bir sonrakine geçer. Anahtarlar yalnızca bu bilgisayarda saklanır."
    )
    statuses = {name: router.status(conn, name) for name in router.SOURCES}
    rows = []
    for name, src in router.SOURCES.items():
        ok, why = statuses[name]
        n_keys = len(keystore.pool(src.key_env)) if src.key_env else 0
        key = (
            "gerekmez"
            if not src.key_env
            else f"{n_keys} anahtar"
            if n_keys > 1
            else keystore.mask(config.env(src.key_env))
        )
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
        st.markdown("**VPN / Ağ modu ve temel kaynak anahtarları**")
        st.caption(
            "football-data.co.uk bazı bağlantılarda VPN isterken, API-Football ve ESPN VPN/Proxy açıkken "
            "403 veya hesap askıya alma hatası verebilir. Tek tıkla mod değiştirerek iki grubu ayrı "
            "çalıştırabilirsiniz."
        )

        def _apply_vpn_mode(fdu: bool, af: bool, espn_flag: bool, toast_msg: str) -> None:
            config.save_local("free_sources.football_data_uk.enabled", fdu)
            config.save_local("api_football.enabled", af)
            config.save_local("espn.enabled", espn_flag)
            st.session_state["cfg_fdu_enabled"] = fdu
            st.session_state["cfg_af_enabled"] = af
            st.session_state["cfg_espn_enabled"] = espn_flag
            st.session_state["_pending_toast"] = toast_msg

        if st.session_state.get("_pending_toast"):
            st.toast(st.session_state.pop("_pending_toast"))

        vp1, vp2 = st.columns(2)
        vp1.button(
            "🛡️ VPN Kapalı Modu (API-Football + ESPN açık)",
            key="btn_vpn_off_mode",
            width="stretch",
            on_click=_apply_vpn_mode,
            args=(False, True, True, "VPN Kapalı Modu etkinleştirildi"),
        )
        vp2.button(
            "🌐 VPN Açık Modu (football-data.co.uk açık, API-Football + ESPN kapalı)",
            key="btn_vpn_on_mode",
            width="stretch",
            on_click=_apply_vpn_mode,
            args=(True, False, False, "VPN Açık Modu etkinleştirildi"),
        )
        _setting_toggle(
            "football-data.co.uk kaynağını kullan (kulüp ligi skorları, şut ve kapanış oranları)",
            "free_sources.football_data_uk.enabled",
            "cfg_fdu_enabled",
            free_sources.football_data_uk_enabled(),
            help=(
                "Türkiye'de VPN gerektiriyorsa VPN kapalıyken bunu kapatıp yalnızca VPN açıkken "
                "açabilirsiniz."
            ),
        )
        _setting_toggle(
            "API-Football kaynağını kullan (güncel skor, fikstür, resmi 11 — VPN açıkken kapatın)",
            "api_football.enabled",
            "cfg_af_enabled",
            router.api_football_enabled(),
            help="API-Football VPN/Proxy tespit ettiğinde hesabı askıya alabilir. VPN açıkken bu anahtarı "
            "kapatırsanız programa kayıtlı API anahtarından tek bir istek bile gönderilmez.",
        )

    with st.container(border=True):
        st.markdown("**Anahtarlar**")
        keyed = {n: s for n, s in router.SOURCES.items() if s.key_env}
        name = st.selectbox(
            "Kaynak",
            list(keyed),
            format_func=lambda n: keyed[n].label,
            key="api_key_source_pick",
        )
        src = keyed[name]
        st.caption(
            src.note
            + (f" · Kayıt: {src.signup}" if src.signup else "")
            + " · Birden fazla anahtar girilebilir: üstteki önce kullanılır; geçersiz, askıda ya da kotası "
            "dolan anahtar (401/403/429) o gün atlanır ve sıradakine geçilir."
        )
        if not src.ready:
            st.info(
                f"{src.label} bağlayıcısı henüz pasif (iskelet aşamasında). Bu kaynaktan otomatik veri "
                "çekilmez ve anahtar eklemenize gerek yoktur."
            )
        q = cfg["quota"].get(src.quota_source or "", {})
        limit = q.get("daily_limit")
        if q.get("limit_env") and config.env(q["limit_env"]):
            limit = int(config.env(q["limit_env"]))
        keys = keystore.pool(src.key_env)
        if keys:
            st.dataframe(keypool.rows(conn, name, src.key_env, limit), hide_index=True, width="stretch")
        for i, k in enumerate(keys):
            c0, c1, c2, c3, c4 = st.columns([3, 1, 1, 2, 1], vertical_alignment="center")
            c0.write(f"{i + 1}. {keystore.mask(k)}")
            if c1.button("↑", key=f"up_{name}_{i}", disabled=i == 0, help="Yukarı taşı"):
                keys[i - 1], keys[i] = keys[i], keys[i - 1]
                keystore.save_pool(src.key_env, keys)
                st.rerun()
            if c2.button("↓", key=f"down_{name}_{i}", disabled=i == len(keys) - 1, help="Aşağı taşı"):
                keys[i + 1], keys[i] = keys[i], keys[i + 1]
                keystore.save_pool(src.key_env, keys)
                st.rerun()
            if c3.button("Bağlantıyı test et", key=f"test_{name}_{i}", disabled=not src.ready):
                status, msg = connection.check(conn, src.key_env, k)
                if status == "bagli":
                    keypool.mark(conn, name, k, "", block=False)
                elif status == "hata":
                    keypool.mark(conn, name, k, msg)
                {"bagli": st.success, "hata": st.error}.get(status, st.info)(f"{i + 1}. anahtar: {msg}")
            if c4.button("Sil", key=f"del_{name}_{i}"):
                keystore.save_pool(src.key_env, keys[:i] + keys[i + 1 :])
                st.rerun()
        if src.ready:
            with st.form(f"key_{name}", border=False, clear_on_submit=True):
                c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
                new = c1.text_input("Yeni anahtar ekle", type="password", key=f"new_key_{name}")
                if c2.form_submit_button("Ekle", type="primary", width="stretch"):
                    if not new.strip():
                        st.warning("Anahtar boş.")
                    elif new.strip() in keys:
                        st.warning("Bu anahtar zaten listede.")
                    else:
                        keystore.save_pool(src.key_env, keys + [new])
                        st.toast(f"{src.label} anahtarı eklendi")
                        st.rerun()
        if name == "api_football":
            limit = int(config.env("API_FOOTBALL_DAILY_LIMIT") or cfg["quota"]["api_football"]["daily_limit"])
            new_limit = st.number_input(
                "Anahtar başına günlük istek sınırı (ücretli planda artırın)",
                1,
                1_000_000,
                limit,
                key="af_daily_limit_input",
            )
            if new_limit != limit:
                keystore.save("API_FOOTBALL_DAILY_LIMIT", str(new_limit))
                st.rerun()

    sm_on = _setting_toggle(
        f"Sportmonks kaynağını kullan ({len(sportmonks.LEAGUES)} lig: skor, gerçek maç/oyuncu xG, resmi 11)",
        "sportmonks.enabled",
        "cfg_sportmonks_enabled",
        sportmonks.enabled(),
        help="Sportmonks API anahtarı kayıtlıysa seçili liglerin skor, gerçek xG, resmi 11 ve oyuncu "
        "istatistiklerini çeker. Deneme süreniz bitince tek tıkla kapatabilirsiniz.",
    )
    if sm_on:
        sm_cfg = cfg.get("sportmonks") or {}
        with st.container(border=True):
            st.markdown("**Sportmonks kapsamı**")
            sm_choices = list(sportmonks.LEAGUES)
            sm_default = [int(x) for x in sm_cfg.get("leagues", sm_choices) if int(x) in sportmonks.LEAGUES]

            def _set_sm_leagues(ids: list[int]) -> None:
                config.save_local("sportmonks.leagues", ids)
                st.session_state["sm_leagues"] = list(ids)
                st.session_state["_pending_toast"] = f"Sportmonks kapsamı güncellendi ({len(ids)} lig)"

            sp1, sp2, sp3, sp4 = st.columns(4)
            sp1.button(
                f"Tümü ({len(sm_choices)})",
                key="sm_pall",
                width="stretch",
                on_click=_set_sm_leagues,
                args=(sm_choices,),
            )
            sp2.button(
                "Süper Lig + Büyük 5 + UEFA",
                key="sm_ptop",
                width="stretch",
                on_click=_set_sm_leagues,
                args=(sportmonks.TOP_SM_IDS,),
            )
            sp3.button(
                f"Büyük kupalar ({len(sportmonks.CUPS_SM_IDS)})",
                key="sm_pcups",
                width="stretch",
                on_click=_set_sm_leagues,
                args=(sportmonks.CUPS_SM_IDS,),
            )
            sp4.button(
                f"Milli + Eksik Avrupa ({len(sportmonks.INTL_SM_IDS) + len(sportmonks.MISSING_EURO_SM_IDS)})",
                key="sm_peuro",
                width="stretch",
                on_click=_set_sm_leagues,
                args=(sportmonks.INTL_SM_IDS + sportmonks.MISSING_EURO_SM_IDS,),
            )
            with st.expander(
                f"Seçili ligleri düzenle ({len(sm_default)}/{len(sm_choices)} lig)",
                expanded=False,
            ):
                sm_picked = st.multiselect(
                    "Sportmonks ligleri",
                    sm_choices,
                    default=sm_default or sm_choices,
                    format_func=lambda lid: sportmonks.LEAGUES[lid][2],
                    key="sm_leagues",
                )
                if sm_picked != sm_default:
                    saved("sportmonks.leagues", sm_picked)
            sm_wins = list(sportmonks.WINDOW_OPTIONS)
            cur_sm_win = sm_cfg.get("window", sm_wins[1])
            picked_sm_win = st.selectbox(
                "Sportmonks zaman aralığı",
                sm_wins,
                index=sm_wins.index(cur_sm_win) if cur_sm_win in sm_wins else 1,
                key="sm_window",
            )
            if picked_sm_win != cur_sm_win:
                saved("sportmonks.window", picked_sm_win)

    espn_on = _setting_toggle(
        f"ESPN kaynağını kullan ({len(espn.LEAGUES)} lig ve kupa: ilk 11 ve oyuncu istatistiği)",
        "espn.enabled",
        "cfg_espn_enabled",
        espn.enabled(),
        help="Günlük güncellemede bitmiş maçların eksik ilk 11'i ve oyuncu istatistiği ESPN'den doldurulur "
        "(anahtar ve tarayıcı gerekmez). API-Football, WhoScored ve FBref verisine dokunulmaz; onlar "
        "sonradan gelirse ESPN satırlarının yerini alır. İlk çalışma sezon başından beri bütün günleri "
        "indirdiği için uzun sürebilir; sonra yalnızca son günler çekilir.",
    )
    espn_cfg = cfg.get("espn") or {}
    if espn_on:
        with st.container(border=True):
            st.markdown("**ESPN kapsamı**")
            league_choices = list(espn.LEAGUES)
            default_leagues = espn_cfg.get("leagues", league_choices)

            def _set_espn_leagues(codes: list[str]) -> None:
                config.save_local("espn.leagues", codes)
                st.session_state["espn_leagues"] = list(codes)
                st.session_state["_pending_toast"] = f"ESPN kapsamı güncellendi ({len(codes)} lig)"

            ep1, ep2, ep3, ep4 = st.columns(4)
            ep1.button(
                "İlk 6 lig",
                key="espn_p6",
                width="stretch",
                on_click=_set_espn_leagues,
                args=(["tur.1", "eng.1", "esp.1", "ita.1", "ger.1", "fra.1"],),
            )
            ep2.button(
                "İlk 8 (+Avrupa)",
                key="espn_p8",
                width="stretch",
                on_click=_set_espn_leagues,
                args=(
                    ["tur.1", "eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "uefa.champions", "uefa.europa"],
                ),
            )
            ep3.button(
                "İlk 12 lig",
                key="espn_p12",
                width="stretch",
                on_click=_set_espn_leagues,
                args=(
                    [
                        "tur.1",
                        "tur.2",
                        "eng.1",
                        "esp.1",
                        "ita.1",
                        "ger.1",
                        "fra.1",
                        "ned.1",
                        "por.1",
                        "bel.1",
                        "uefa.champions",
                        "uefa.europa",
                    ],
                ),
            )
            ep4.button(
                f"Tümü ({len(league_choices)})",
                key="espn_pall",
                width="stretch",
                on_click=_set_espn_leagues,
                args=(league_choices,),
            )
            with st.expander(
                f"Seçili ESPN liglerini düzenle ({len(default_leagues)}/{len(league_choices)} lig)",
                expanded=False,
            ):
                selected_leagues = st.multiselect(
                    "ESPN ligleri ve Avrupa kupaları",
                    league_choices,
                    default=[x for x in default_leagues if x in league_choices],
                    format_func=lambda code: espn.LEAGUE_LABELS.get(code, code),
                    key="espn_leagues",
                )
                if selected_leagues != default_leagues:
                    saved("espn.leagues", selected_leagues)
            windows = list(espn.WINDOW_OPTIONS)
            current_window = espn_cfg.get("window", windows[1])
            window = st.selectbox(
                "ESPN zaman aralığı",
                windows,
                index=windows.index(current_window) if current_window in windows else 1,
                key="espn_window",
            )
            if window != current_window:
                saved("espn.window", window)
            if window == "Özel gün aralığı":
                past_days = st.number_input("Geçmiş gün", 0, 3650, int(espn_cfg.get("past_days", 30)))
                future_days = st.number_input("Gelecek gün", 0, 365, int(espn_cfg.get("future_days", 14)))
                if past_days != espn_cfg.get("past_days", 30):
                    saved("espn.past_days", int(past_days))
                if future_days != espn_cfg.get("future_days", 14):
                    saved("espn.future_days", int(future_days))
            detail = st.selectbox(
                "ESPN ayrıntısı",
                ["Kadro + oyuncu istatistiği", "Yalnız fikstür/skor"],
                index=0 if espn_cfg.get("details", "lineup_stats") == "lineup_stats" else 1,
                key="espn_details",
            )
            detail_value = "lineup_stats" if detail == "Kadro + oyuncu istatistiği" else "fixtures"
            if detail_value != espn_cfg.get("details", "lineup_stats"):
                saved("espn.details", detail_value)
            batch = st.number_input(
                "ESPN tek seferlik maç sınırı",
                min_value=0,
                max_value=None,
                value=max(0, int(espn_cfg.get("batch_limit", 20))),
                step=10,
                key="espn_batch_limit",
                help=(
                    "Bir veri güncellemesi başlattığınızda yerel diskte önbelleği bulunmayan en fazla kaç "
                    "yeni maçın ayrıntılı kadro/istatistiğinin indirileceğini belirler (0 = sınırsız). "
                    "Daha önce indirilmiş maçlar bu sınıra sayılmaz; biten maçların skorları ise her zaman "
                    "güncellenir."
                ),
            )
            if batch == 0 or batch > 200:
                st.warning(
                    "Yüksek veya sınırsız ESPN maç sınırı çok sayıda ağ isteği oluşturabilir ve geçici "
                    "hız sınırına (429/403) takılabilir; işlem sırasında 'Güncellemeyi durdur' ile "
                    "istediğiniz an kesebilirsiniz."
                )
            if batch != espn_cfg.get("batch_limit", 20):
                saved("espn.batch_limit", int(batch))
    sd_on = _setting_toggle(
        "soccerdata kaynağını kullan (Understat xG)",
        "soccerdata.enabled",
        "cfg_sd_enabled",
        soccerdata_adapter.enabled(),
        help="Günlük güncellemede büyük 5 ligin boş xG alanları Understat'tan doldurulur. Kütüphane "
        "kurulu değilse ya da site yanıt vermezse program diğer kaynaklarla devam eder.",
    )
    sd_toggles: dict[str, bool] = {}
    for key, label, help_ in (
        (
            "whoscored",
            "WhoScored kaynağını kullan (ilk 11, oyuncu puanı, sakat/cezalı listesi)",
            "Günlük güncellemede bitmiş maçların eksik ilk 11'i, oyuncu puanı, dakika, gol ve şutu "
            "WhoScored'dan alınır; önümüzdeki 4 günün maçlarının sakat ve cezalı listesi her gün yenilenir "
            "(tahmini 11 buna göre kurulur). Bilgisayarda Chrome ya da Brave gerekir. İlk çalışma sezonun "
            "bütün maçlarını çektiği için uzun sürebilir.",
        ),
        (
            "fbref",
            "FBref kaynağını kullan (ilk 11, istatistik ve oyuncu xG'si)",
            "Günlük güncellemede bitmiş maçların eksik ilk 11'i, dakika, gol, asist, şut, kart ve varsa "
            "oyuncu xG'si FBref'ten alınır. Bilgisayarda Chrome ya da Brave gerekir. İlk çalışma uzun "
            "sürebilir.",
        ),
        ("sofascore", "Sofascore kaynağını kullan (eksik maç skorları)", "Bitmiş maçların eksik skorları."),
    ):
        tkey = f"cfg_sd_{key}"
        sd_toggles[key] = _setting_toggle(
            label,
            f"soccerdata.{key}",
            tkey,
            soccerdata_adapter.on(key),
            help=help_,
        )
    sd_cfg = cfg.get("soccerdata") or {}
    if any((sd_on, sd_toggles["whoscored"], sd_toggles["fbref"], sd_toggles["sofascore"])):
        with st.container(border=True):
            st.markdown("**soccerdata kapsamı (Understat, WhoScored, FBref, Sofascore)**")
            sd_windows = list(soccerdata_adapter.WINDOW_OPTIONS)
            cur_sd_win = sd_cfg.get("window", "Tüm aktif sezon")
            picked_sd_win = st.selectbox(
                "soccerdata zaman aralığı",
                sd_windows,
                index=sd_windows.index(cur_sd_win) if cur_sd_win in sd_windows else 3,
                key="sd_window",
                help="WhoScored, FBref, Understat ve Sofascore yalnızca seçili tarih aralığındaki "
                "maçları tarar; en güncel maçlar önceliklendirilir.",
            )
            if picked_sd_win != cur_sd_win:
                saved("soccerdata.window", picked_sd_win)
            if picked_sd_win == "Özel gün aralığı":
                sd_past = st.number_input(
                    "Geçmiş gün (soccerdata)",
                    1,
                    3650,
                    int(sd_cfg.get("past_days", 30)),
                    key="sd_past_days",
                )
                if sd_past != sd_cfg.get("past_days", 30):
                    saved("soccerdata.past_days", int(sd_past))
            if sd_on:
                us_keys = list(soccerdata_adapter.UNDERSTAT_LEAGUES)
                us_default_ids = sd_cfg.get(
                    "understat_leagues", list(soccerdata_adapter.UNDERSTAT_LEAGUES.values())
                )
                st.caption(
                    "Not: Understat yalnızca Avrupa'nın 5 büyük ligini yayınlar (İngiltere, İspanya, "
                    "İtalya, Almanya, Fransa). Süper Lig xG ve şut verisi FBref, API-Football ve "
                    "şut vekilinden gelir."
                )
                us_picked = st.multiselect(
                    "Understat ligleri (xG — Avrupa 5 büyük lig)",
                    us_keys,
                    default=[k for k in us_keys if soccerdata_adapter.UNDERSTAT_LEAGUES[k] in us_default_ids],
                    format_func=lambda k: ui.soccerdata_league_label(k, None),
                    key="understat_leagues",
                )
                us_ids = [soccerdata_adapter.UNDERSTAT_LEAGUES[k] for k in us_picked]
                if us_ids != us_default_ids:
                    saved("soccerdata.understat_leagues", us_ids)
            if sd_toggles["sofascore"]:
                sf_info = _sd_league_info()
                sf_default = sd_cfg.get("sofascore_leagues", [203, 39, 140, 78, 135, 61, 2, 3])
                sf_picked = st.multiselect(
                    "Sofascore ligleri",
                    list(sf_info),
                    default=[k for k, inf in sf_info.items() if inf["id"] in sf_default],
                    format_func=lambda k: ui.soccerdata_league_label(k, sf_info[k].get("name")),
                    key="sofascore_leagues",
                )
                sf_ids = [sf_info[k]["id"] for k in sf_picked]
                if sf_ids != sf_default:
                    saved("soccerdata.sofascore_leagues", sf_ids)
    if sd_toggles["whoscored"] or sd_toggles["fbref"]:
        with st.container(border=True):
            st.markdown("**Tarayıcı (WhoScored ve FBref)**")
            (_, browser_msg), found_browsers = _sd_browsers()
            st.caption(browser_msg)
            st.caption(
                "Desteklenenler: Microsoft Edge, Google Chrome, Chromium, Brave, Vivaldi, Opera. "
                "Firefox desteklenmez (tarayıcı modu yalnız Chromium tabanlılarla çalışır)."
            )
            if found_browsers:
                st.dataframe(
                    [{"Tarayıcı": b["name"], "Yol": b["path"]} for b in found_browsers],
                    hide_index=True,
                    width="stretch",
                )
            browser_choices = ["", *[b["path"] for b in found_browsers]]
            cur_path = (sd_cfg.get("browser_path") or "").strip()
            if cur_path and cur_path not in browser_choices:
                browser_choices.append(cur_path)
            if len(browser_choices) > 1:
                picked_browser = st.selectbox(
                    "Bulunan tarayıcıyı seç",
                    browser_choices,
                    index=browser_choices.index(cur_path) if cur_path in browser_choices else 0,
                    format_func=lambda p: (
                        "Otomatik (önerilen)"
                        if not p
                        else next((f"{b['name']} ({b['path']})" for b in found_browsers if b["path"] == p), p)
                    ),
                    key="detected_browser_pick",
                )
                if picked_browser != cur_path:
                    saved("soccerdata.browser_path", picked_browser)
            league_info = _sd_league_info()
            default_browser = sd_cfg.get("browser_leagues", [203, 39, 140, 78, 135, 61, 2, 3])

            def _set_browser_leagues(ids: list[int]) -> None:
                config.save_local("soccerdata.browser_leagues", ids)
                st.session_state["browser_leagues"] = [
                    k for k, info in league_info.items() if info["id"] in ids
                ]
                st.session_state["_pending_toast"] = f"Tarayıcı ligleri güncellendi ({len(ids)} lig)"

            bp1, bp2, bp3, bp4 = st.columns(4)
            bp1.button(
                "Süper Lig + Büyük 5",
                key="br_p6",
                width="stretch",
                on_click=_set_browser_leagues,
                args=([203, 39, 140, 78, 135, 61],),
            )
            bp2.button(
                "İlk 8 (+ŞL/AL)",
                key="br_p8",
                width="stretch",
                on_click=_set_browser_leagues,
                args=([203, 39, 140, 78, 135, 61, 2, 3],),
            )
            bp3.button(
                "İlk 15 lig",
                key="br_p15",
                width="stretch",
                on_click=_set_browser_leagues,
                args=([203, 204, 39, 40, 140, 135, 78, 61, 88, 94, 144, 179, 2, 3, 848],),
            )
            bp4.button(
                f"Tümü ({len(league_info)})",
                key="br_pall",
                width="stretch",
                on_click=_set_browser_leagues,
                args=([info["id"] for info in league_info.values()],),
            )
            browser_leagues = st.multiselect(
                "Tarayıcıyla taranacak ligler",
                list(league_info),
                default=[key for key, info in league_info.items() if info["id"] in default_browser],
                format_func=lambda key: ui.soccerdata_league_label(key, league_info[key].get("name")),
                key="browser_leagues",
            )
            browser_ids = [league_info[key]["id"] for key in browser_leagues]
            if browser_ids != default_browser:
                saved("soccerdata.browser_leagues", browser_ids)
            browser_batch = st.number_input(
                "Tarayıcı tek seferlik maç sınırı",
                min_value=0,
                max_value=None,
                value=max(0, int(sd_cfg.get("browser_batch_limit", 20))),
                step=10,
                key="browser_batch_limit",
                help="WhoScored ve FBref tarayıcı taramasında tek seferde en fazla kaç yeni maç "
                "açılacağını belirler (0 = sınırsız).",
            )
            if browser_batch == 0 or browser_batch > 25:
                st.warning(
                    "Tarayıcı tabanlı kaynaklarda yüksek veya sınırsız değer uzun bekleme süresine "
                    "ya da geçici site doğrulamasına yol açabilir; 'Güncellemeyi durdur' ile istediğiniz "
                    "an kesip alınan verileri kaydedebilirsiniz."
                )
            if browser_batch != sd_cfg.get("browser_batch_limit", 20):
                saved("soccerdata.browser_batch_limit", int(browser_batch))
            ec1, ec2 = st.columns([3, 2], vertical_alignment="center")
            empty_cache_on = ec1.toggle(
                "Boş dönen maçları önbelleğe al ve sonraki taramalarda atla",
                bool(sd_cfg.get("scanned_empty_cache", True)),
                key="cfg_scanned_empty_cache",
            )
            if empty_cache_on != bool(sd_cfg.get("scanned_empty_cache", True)):
                saved("soccerdata.scanned_empty_cache", empty_cache_on)
            if ec2.button("Boş maç önbelleğini sıfırla", key="clear_scanned_empty", width="stretch"):
                count = conn.execute("DELETE FROM soccerdata_scans WHERE status = 'scanned_empty'").rowcount
                conn.commit()
                st.success(f"{count} boş maç işareti silindi.")
            with st.form("browser"):
                path_placeholder = (
                    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
                    if sys.platform == "win32"
                    else "/usr/bin/chromium veya /usr/bin/google-chrome"
                )
                path = st.text_input(
                    "Tarayıcı yolu (boş: Chrome, yoksa Brave kendiliğinden bulunur)",
                    sd_cfg.get("browser_path", ""),
                    placeholder=path_placeholder,
                )
                show = st.toggle(
                    "Tarayıcıyı görünür çalıştır",
                    bool(sd_cfg.get("show_browser")),
                    help="Kapalıyken tarayıcı arka planda (görünmez) çalışır. Site 'robot musunuz' "
                    "doğrulaması gösterirse görünmez tarayıcı onu geçemez ve hata Veri durumu'nda görünür; "
                    "açıkken kütüphane doğrulamayı kendisi tıklamayı dener.",
                )
                if st.form_submit_button("Kaydet"):
                    config.save_local("soccerdata.browser_path", path.strip())
                    saved("soccerdata.show_browser", show)
    if sd_on and not _sd_installed():
        st.info("soccerdata kütüphanesi yüklenemedi; programı güncellemek kurulumu tamamlar.")

    with st.expander("Veri türü başına kaynak sırası"):
        st.caption(
            "Soldaki önce denenir. Sırayı değiştirmek için düzenlemeyi açıp seçimleri istediğiniz "
            "sırayla ayarlayın."
        )
        if st.toggle("Kaynak sırasını düzenle", value=False, key="cfg_edit_routing"):
            for dtype, label in router.DATA_TYPES.items():
                chain = router.chain(conn, dtype)
                current = [n for n, _, _ in chain]
                pick = st.multiselect(
                    label,
                    router.DEFAULT_ORDER[dtype],
                    default=current,
                    format_func=lambda n: (
                        router.SOURCES[n].label + ("" if statuses.get(n, (False, ""))[0] else " (kapalı)")
                    ),
                    key=f"order_{dtype}",
                )
                if pick and pick != current and st.button("Sırayı kaydet", key=f"save_{dtype}"):
                    saved(f"routing.{dtype}", pick)
        else:
            routing_cfg = cfg.get("routing") or {}
            for dtype, label in router.DATA_TYPES.items():
                order = routing_cfg.get(dtype) or router.DEFAULT_ORDER[dtype]
                parts = [
                    router.SOURCES[n].label + ("" if statuses.get(n, (False, ""))[0] else " (kapalı)")
                    for n in order
                    if n in router.SOURCES
                ]
                st.caption(f"**{label}:** " + " → ".join(parts))

    _poll_sec = 3 if scheduler.free_job_status()["running"] else None

    @st.fragment(run_every=_poll_sec)
    def _free_update_panel() -> None:
        job = scheduler.free_job_status()
        opt1, opt2 = st.columns(2)
        force_full = opt1.checkbox(
            "Tam yeniden tara (kısa süre önce çekilen arşivleri de kontrol et)",
            value=False,
            key="chk_force_full_upd",
            disabled=job["running"],
        )
        show_logs = opt2.toggle(
            "📋 Güncelleme günlüklerini (log) göster",
            value=False,
            key="cfg_show_upd_logs",
        )
        start_col, stop_col = st.columns(2)
        if start_col.button(
            "Verileri şimdi güncelle", disabled=job["running"], type="primary", key="btn_start_free_upd"
        ):
            scheduler.start_free_job(force_full=force_full)
            st.rerun()
        if stop_col.button(
            "Güncellemeyi durdur",
            disabled=(not job["running"]) or bool(job.get("stopping")) or bool(job.get("external")),
            key="btn_stop_free_upd",
        ):
            scheduler.stop_free_job()
            st.rerun(scope="fragment")
        if job["running"]:
            if job.get("stopping"):
                st.warning(
                    "⏹️ Durdurma isteği alındı; aktif istek bitince duracak ve alınan kayıtlar SQLite'a "
                    "yazılacak…"
                )
            else:
                idx = int(job.get("step_index") or 0)
                tot = max(1, int(job.get("step_total") or 14))
                step = job.get("step") or "Hazırlanıyor…"
                prefix = "Arka plan güncellemesi" if job.get("external") else "Güncelleniyor"
                st.progress(min(1.0, idx / tot), text=f"{prefix} ({idx}/{tot}): {step}")
            if show_logs and job.get("logs"):
                st.code("\n".join(job["logs"][-40:]), language="text")
            return
        if _poll_sec is not None:
            st.rerun()
        if job["error"]:
            st.error(job["error"])
        if job["report"]:
            rep = job["report"]
            if rep.get("stopped"):
                st.warning(f"⏹️ {rep['stopped']}")
            errors, warnings = scheduler.problems(rep)
            for msg in errors:
                st.error(msg)
            for msg in warnings[:20]:
                st.caption(msg)
            unmatched = scheduler.unmatched_teams(rep)
            if unmatched and st.button(
                f"🔧 Eşleşmeyen takımları tek tıkla çöz ({len(unmatched)})",
                key="btn_goto_unmatched",
            ):
                st.switch_page("views/veri_durumu.py")
            failed = {e.split(":")[0] for e in errors}
            done_steps = [k for k in rep if k not in failed and k != "stopped"]
            if done_steps:
                st.success(f"Güncellendi: {', '.join(done_steps)}")
        if show_logs and job.get("logs"):
            st.code("\n".join(job["logs"][-60:]), language="text")

    _free_update_panel()

# --- Simulasyon ---------------------------------------------------------------------------------
elif active_tab == "Simülasyon":
    sim, tiers = cfg["simulation"], cfg["probability_tiers"]
    st.markdown(
        "**Kaç kez simüle edilir?** Özet, skor tablosu ve bütün pazarlar **analitik** hesaplanır: "
        "tekrar sayısına bağlı değildir, tam sonuçtur. Tekrar sayısı yalnızca *Dinamik simülasyon* "
        "sekmesindeki dakika dakika Monte Carlo içindir; 50.000 tekrarda bir olasılığın hata payı "
        "en fazla ±0,44 puandır (%95 güven)."
    )
    mb_cfg = sim.get("market_blend") or {}
    with st.container(border=True):
        st.markdown("**Tahmin motoru: Piyasa destekli hibrit kalibrasyon**")
        st.caption(
            "Açıkken (önerilen), maç öncesi Pinnacle/ortalama oranları olan maçlarda istatistiksel model "
            "ile piyasa olasılığı ters-lambda yöntemiyle birleştirilir (Kademe A/B ve eksik verili Kademe "
            "C/M/Avrupa için ayrı ağırlık). Kapatıldığında yalnızca saf istatistiksel model çalışır."
        )
        mb_on = st.toggle(
            "Piyasa destekli hibrit kalibrasyonu kullan (en yüksek doğruluk)",
            bool(mb_cfg.get("enabled", True)),
            key="cfg_market_blend_enabled",
        )
        if mb_on != bool(mb_cfg.get("enabled", True)):
            saved("simulation.market_blend.enabled", mb_on)
        w1, w2 = st.columns(2)
        cur_ab = int(round(float(mb_cfg.get("weight_ab", 0.65)) * 100))
        cur_cm = int(round(float(mb_cfg.get("weight_cm", 0.78)) * 100))
        new_ab = w1.slider(
            "Kademe A/B piyasa ağırlığı (%)",
            0,
            85,
            cur_ab,
            5,
            disabled=not mb_on,
            key="cfg_mb_ab",
            help="Bol verili lig içi maçlarda (varsayılan %65; testte saf model ve piyasadan iyi).",
        )
        new_cm = w2.slider(
            "Kademe C/M / Avrupa piyasa ağırlığı (%)",
            0,
            90,
            cur_cm,
            5,
            disabled=not mb_on,
            key="cfg_mb_cm",
            help="Eksik verili veya farklı lig eşleşmelerinde piyasa ağırlığı (varsayılan %78).",
        )
        if mb_on and (new_ab != cur_ab or new_cm != cur_cm):
            config.save_local("simulation.market_blend.weight_ab", round(new_ab / 100.0, 2))
            saved("simulation.market_blend.weight_cm", round(new_cm / 100.0, 2))

    with st.form("sim"):
        c1, c2 = st.columns(2)
        bal_val = min(0.72, max(0.50, float(tiers["balanced"])))
        high_val = min(0.95, max(bal_val + 0.05, float(tiers["high"])))
        high = c1.slider("'Yüksek olasılık' eşiği", 0.60, 0.95, high_val, 0.01)
        bal = c2.slider("'Dengeli' eşiği", 0.50, 0.72, bal_val, 0.01)
        with st.expander("⚙️ Gelişmiş ayarlar (Monte Carlo tekrar sayısı ve tohum)", expanded=False):
            st.caption(
                "Varsayılan 50.000 tekrar (±0,44 puan hassasiyet) analitik dışı dakika dakika dinamik "
                "simülasyon için idealdir; normal kullanımda değiştirmeniz gerekmez."
            )
            n = st.select_slider(
                "Monte Carlo tekrar sayısı", [10_000, 20_000, 50_000, 100_000, 200_000], sim["n_match"]
            )
            seed = st.number_input("Tohum (aynı tohum = aynı sonuç)", 0, 2**31 - 1, int(sim["seed"]))
        if st.form_submit_button("Kaydet", type="primary"):
            config.save_local("simulation.n_match", int(n))
            config.save_local("simulation.seed", int(seed))
            safe_bal = min(0.72, max(0.50, float(bal)))
            safe_high = max(float(high), safe_bal + 0.05)
            config.save_local("probability_tiers.high", safe_high)
            saved("probability_tiers.balanced", safe_bal)

# --- Veri toplama -------------------------------------------------------------------------------
elif active_tab == "Veri toplama":
    col = cfg["collector"]
    st.caption(
        "Program açıkken arka planda çalışır: her gün sonuçları ve fikstürü günceller; seçili turnuvalarda "
        "maçtan önce resmi 11 ve oranları kaydeder (API-Football anahtarı gerekir, maç başına 2 istek)."
    )
    with st.container(border=True):
        st.markdown("**Program açıkken otomatik veri güncellemesi**")
        st.caption(
            "Program açık kaldığı sürece yalnızca yukarıda açık bıraktığınız kaynaklardan belirlediğiniz "
            "saat aralığında otomatik veri güncellemesi başlatır. Daha önce indirilmiş maçlar tekrar "
            "çekilmez; yalnızca yeni veya eksik kayıtlar eklenir."
        )
        auto_upd = st.toggle(
            "Otomatik veri güncellemesini aç",
            bool(col.get("auto_update_enabled", True)),
            key="cfg_auto_update_enabled",
        )
        if auto_upd != bool(col.get("auto_update_enabled", True)):
            if "auto_squads_enabled" not in col:
                config.save_local("collector.auto_squads_enabled", bool(col.get("auto_update_enabled", True)))
            saved("collector.auto_update_enabled", auto_upd)
        squads = bool(col.get("auto_squads_enabled", col.get("auto_update_enabled", True)))
        enabled = st.toggle("Maç önü resmî 11 kontrolü · Sportmonks", squads, key="cfg_auto_squads")
        st.caption(
            "Her 15 dakikada, 75 dakika içinde başlayacak maçları kontrol eder. "
            "Genel veri güncellemesinden bağımsızdır. Sportmonks istek kotasını kullanır."
        )
        if enabled != squads:
            saved("collector.auto_squads_enabled", enabled)
        hour_opts = [1, 2, 3, 6, 12, 24]
        cur_hours = int(col.get("auto_update_hours", 6))
        if cur_hours not in hour_opts:
            hour_opts.append(cur_hours)
            hour_opts.sort()
        picked_hours = st.selectbox(
            "Otomatik güncelleme aralığı",
            hour_opts,
            index=hour_opts.index(cur_hours),
            format_func=lambda h: f"Her {h} saatte bir",
            disabled=not auto_upd,
            key="cfg_auto_update_hours",
        )
        if picked_hours != cur_hours:
            saved("collector.auto_update_hours", int(picked_hours))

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
    size = _data_dir_size_mb(str(config.DATA_DIR))
    st.caption(f"Veri klasörü: `{config.DATA_DIR}` · {size:.0f} MB")

# --- Analiz yazisi (Faz 5) ---------------------------------------------------------------------
elif active_tab == "Analiz yazısı":
    pv = cfg["preview"]
    st.caption(
        "Maç önü yazısı varsayılan olarak şablondan üretilir (ücretsiz). Bir dil modeli seçerseniz metni o "
        "yazar; olasılık hesabına karışmaz, yazdığı her sayı tahminle karşılaştırılır ve uyuşmazsa metin "
        "reddedilir. Harcama aşağıdaki aylık sınırı geçmez."
    )
    names = {
        "none": "Yok (şablon metin)",
        "anthropic": "Anthropic (Claude)",
        "openai": "OpenAI",
        "gemini": "Google Gemini",
        "openrouter": "OpenRouter",
    }
    month = conn.execute(
        "SELECT coalesce(sum(usd), 0) FROM llm_usage WHERE created_utc LIKE strftime('%Y-%m', 'now') || '%'"
    ).fetchone()[0]
    st.metric("Bu ayki harcama", f"{month:.2f} $ / {float(pv['monthly_limit_usd']):.2f} $".replace(".", ","))
    prov = st.selectbox("Sağlayıcı", list(names), list(names).index(pv["provider"]), format_func=names.get)
    limit = st.number_input("Aylık üst sınır ($)", 0.0, 100.0, float(pv["monthly_limit_usd"]), 0.5)
    if prov in preview.CALLERS:
        env = preview.CALLERS[prov][1]
        key = st.text_input("Anahtar", type="password", placeholder=keystore.mask(config.env(env)))
        listed = model_list(prov)
        current = pv["model"].get(prov, "")
        if listed:
            ids = [m for m, _ in listed]
            if prov == "openrouter":
                only_free = st.checkbox(
                    "Yalnızca ücretsiz modeller", preview.free(prov, current) or not current
                )
                ids = [m for m in ids if preview.free(prov, m)] if only_free else ids
            model = st.selectbox(
                f"Model ({len(ids)} model listelendi)",
                ids,
                ids.index(current) if current in ids else 0,
                accept_new_options=True,
            )
        else:
            model = st.text_input("Model", current)
            st.caption(
                "Model listesi alınamadı (anahtar girilmemiş ya da bağlantı hatası); model adını elle yazın."
            )
        model = (model or "").strip()
        known = dict(listed).get(model)
        if known is not None:  # OpenRouter: fiyat listeden gelir
            p_in, p_out = known
            st.caption(
                f"Fiyat (OpenRouter listesinden): girdi {p_in:.2f} $, çıktı {p_out:.2f} $ / 1M token".replace(
                    ".", ","
                )
            )
        else:
            price = pv["price_per_mtok"].get(prov, [0.0, 0.0])
            c1, c2 = st.columns(2)
            p_in = c1.number_input("Girdi fiyatı ($ / 1M token)", 0.0, 200.0, float(price[0]))
            p_out = c2.number_input("Çıktı fiyatı ($ / 1M token)", 0.0, 500.0, float(price[1]))
        if model and not (p_in and p_out) and not preview.free(prov, model):
            st.warning(
                "Bu model için fiyat girilmedi; harcama sınırlanamayacağı için dil modeli kullanılmaz."
            )
    if prov in preview.CALLERS and st.button(
        "Bağlantıyı test et", key="preview_test", disabled=not config.env(env)
    ):
        status, msg = connection.check(conn, env)
        {"bagli": st.success, "hata": st.error}.get(status, st.info)(msg)
    if st.button("Kaydet", type="primary", key="preview_save"):
        if prov in preview.CALLERS:
            if key.strip():
                keystore.save(env, key)
                model_list.clear()
            config.save_local(f"preview.model.{prov}", model)
            config.save_local(f"preview.price_per_mtok.{prov}", [p_in, p_out])
        config.save_local("preview.monthly_limit_usd", limit)
        saved("preview.provider", prov)
    if prov == "gemini":
        st.caption(
            "Gemini anahtarı Google AI Studio'dan ücretsiz alınır (aistudio.google.com). Ücretsiz katmanda "
            "fiyat 0 bırakılabilir; Google bu katmanda gönderilen içeriği ürünlerini geliştirmek için "
            "kullanabilir (gönderilen yalnızca tahmin özeti). Projede faturalandırma açıksa fiyatı girin."
        )
    if prov == "openrouter":
        st.caption(
            "OpenRouter anahtarı openrouter.ai'den alınır; adı ':free' ile biten modeller ücretsizdir "
            "(kredi satın alınmamış hesapta günde 50 istek). Modeli çalıştıran firmanın veri kuralları "
            "modelden modele değişir; gönderilen yalnızca tahmin özetidir."
        )

# --- Gorunum ------------------------------------------------------------------------------------
elif active_tab == "Görünüm":
    st.markdown("**Gece / gündüz görünümü:** sağ üstteki ⋮ menüsü → *Ayarlar* → *Tema*.")
    zones = _all_timezones()
    tz = st.selectbox("Saat dilimi", zones, zones.index(cfg["timezone"]) if cfg["timezone"] in zones else 0)
    if tz != cfg["timezone"]:
        saved("timezone", tz)
    close = st.toggle(
        "Tarayıcı sekmesi kapanınca programı kapat",
        cfg.get("app", {}).get("close_with_tab", False),
        help="Kapalıysa (önerilen) program arka planda çalışıp veri toplamaya (maç önü oranlar, resmi 11, "
        "tahmin günlüğü) devam eder; bu kayıtlar modelin doğruluğunu ölçmek için gerekir. Kapatmak için sol "
        "menüdeki 'Programı kapat'. Açıksa son sekme kapandıktan yaklaşık 1 dakika sonra program kapanır.",
    )
    if close != cfg.get("app", {}).get("close_with_tab", False):
        saved("app.close_with_tab", close)

    st.divider()
    st.markdown("**Başlayan ve biten maçlar**")
    app_cfg = cfg.get("app") or {}
    show_started = st.toggle(
        "Maçlar ekranında 'Başlayan ve biten maçlar' bölümünü göster",
        bool(app_cfg.get("show_started_matches", True)),
        key="cfg_show_started",
    )
    if show_started != bool(app_cfg.get("show_started_matches", True)):
        saved("app.show_started_matches", show_started)
    started_hours = st.slider(
        "Kaç saat geriye bakılsın",
        6,
        168,
        int(app_cfg.get("started_hours", 48)),
        6,
        key="cfg_started_hours",
    )
    if started_hours != int(app_cfg.get("started_hours", 48)):
        saved("app.started_hours", int(started_hours))
    only_pred_default = st.toggle(
        "'Yalnızca tahmini olanlar' varsayılan olarak açık olsun",
        bool(app_cfg.get("started_only_predicted", True)),
        key="cfg_started_only_pred",
    )
    if only_pred_default != bool(app_cfg.get("started_only_predicted", True)):
        saved("app.started_only_predicted", only_pred_default)

    st.divider()
    st.markdown("**Favori ligler ve takımlar**")
    fav_cfg = cfg.get("favorites") or {}
    all_leagues = dict(conn.execute("SELECT id, name FROM leagues ORDER BY name").fetchall())
    fav_leagues = st.multiselect(
        "Favori ligler (Maçlar ekranında en üstte gösterilir)",
        list(all_leagues),
        default=[lid for lid in (fav_cfg.get("leagues") or []) if lid in all_leagues],
        format_func=all_leagues.get,
        key="cfg_fav_leagues",
    )
    if fav_leagues != (fav_cfg.get("leagues") or []):
        saved("favorites.leagues", fav_leagues)
    cur_fav_teams = [int(t) for t in (fav_cfg.get("teams") or [])]
    team_q = st.text_input(
        "Favori takım ara (tüm takımlarda aramak için yazın)",
        placeholder="Örn. Fenerbahçe, Galatasaray, Real Madrid…",
        key="cfg_fav_team_search",
    ).strip()
    if team_q:
        rows_t = conn.execute(
            "SELECT id, name FROM teams WHERE lower(name) LIKE ? ORDER BY name COLLATE NOCASE LIMIT 150",
            (f"%{team_q.lower()}%",),
        ).fetchall()
    else:
        rows_t = conn.execute(
            """WITH recent AS (
                   SELECT home_team_id AS id FROM matches WHERE kickoff_utc >= datetime('now', '-120 days')
                   UNION
                   SELECT away_team_id AS id FROM matches WHERE kickoff_utc >= datetime('now', '-120 days')
               )
               SELECT t.id, t.name FROM teams t
               JOIN recent r ON r.id = t.id
               ORDER BY t.name COLLATE NOCASE LIMIT 250"""
        ).fetchall()
    team_opts = dict(rows_t)
    if cur_fav_teams:
        ph = ",".join("?" * len(cur_fav_teams))
        for tid, tname in conn.execute(
            f"SELECT id, name FROM teams WHERE id IN ({ph})", cur_fav_teams
        ).fetchall():
            team_opts[tid] = tname
    fav_teams = st.multiselect(
        "Favori takımlar (Maçlar ekranında en üstte gösterilir)",
        list(team_opts),
        default=[tid for tid in cur_fav_teams if tid in team_opts],
        format_func=team_opts.get,
        key="cfg_fav_teams",
    )
    if fav_teams != cur_fav_teams:
        saved("favorites.teams", fav_teams)
    if updater.installed():
        auto = st.toggle(
            "Bilgisayar açılınca programı arka planda başlat",
            updater.autostart_enabled(),
            help="Açıksa oturum açınca program tarayıcı açmadan başlar ve veri toplar (maç önü oranlar, "
            "resmi 11, tahmin günlüğü). Arayüzü açmak için kısayola tıklamanız yeterli.",
        )
        if auto != updater.autostart_enabled():
            updater.set_autostart(auto)
            st.toast("Açılışta başlatma açıldı." if auto else "Açılışta başlatma kapatıldı.")
