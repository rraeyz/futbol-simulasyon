"""Ayri Kuponlar sayfasi: akilli kupon uretme, kalici takip, otomatik sonuclandirma, oz-ogrenme ve AI."""

import html
import time
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui
from components import coupon as coupon_ui

from matchsim import coupons as coupon_mod
from matchsim import explore, preview, service
from matchsim.model.lambdas import DOMESTIC_CUP_IDS

conn = ui.conn()
ui.css()

# Sayfa acildiginda bitmis maclara ait bekleyen kuponlari en fazla 60 sn'de bir otomatik sonuclandir
_now_ts = time.monotonic()
_settled_now = {"settled_legs": 0, "settled_coupons": 0}
if _now_ts - float(st.session_state.get("_kp_last_settle_ts", 0.0)) > 60.0:
    _settled_now = coupon_mod.settle_coupons(conn)
    st.session_state["_kp_last_settle_ts"] = _now_ts

ui.heading("Kuponlar", "Maç merkezi")
st.caption(
    "Akıllı kombinasyon oluştur, kuponlarını kaydet, maçlar bittikçe tutma durumlarını otomatik takip et ve "
    "modelin geçmiş pazar güvenilirliğiyle kendini nasıl eğittiğini gör. " + ui.DISCLAIMER
)
if _settled_now["settled_legs"] > 0:
    st.toast(
        f"{_settled_now['settled_legs']} kupon ayağı ve {_settled_now['settled_coupons']} kupon güncellendi."
    )

_KP_SECTIONS = [
    "🎯 Kupon oluştur",
    "📋 Kayıtlı kuponlarım",
    "📊 Kupon performansı ve öz-öğrenme",
]
active_section = (
    st.segmented_control(
        "Bölüm",
        _KP_SECTIONS,
        default=_KP_SECTIONS[0],
        label_visibility="collapsed",
        key="kp_active_section",
    )
    or _KP_SECTIONS[0]
)

# --- 1) Kupon olustur ----------------------------------------------------------------------------
if active_section == _KP_SECTIONS[0]:
    now = datetime.now(UTC)
    opts = explore.fixture_options(conn, now.isoformat(), (now + timedelta(days=10)).isoformat())
    sel = ui.match_filter("kp", opts)

    c1, c2, c3 = st.columns(3)
    days = c1.slider("Kaç gün içindeki maçlar", 1, 7, 3, key="kp_days")
    picks = c2.slider("Maç sayısı", 1, 6, 3, key="kp_picks")
    max_same = c3.slider(
        "Aynı pazardan en fazla",
        1,
        3,
        1,
        key="kp_max_same",
        help="Aynı pazar türünün bir kuponda art arda yığılmasını engeller (varsayılan 1).",
    )
    league_limit = st.selectbox(
        "Aynı ligden en fazla",
        [None, 1, 2, 3],
        format_func=lambda v: "Sınırsız" if v is None else str(v),
        key="kp_league_cap",
    )
    kp_cats = st.pills(
        "Dahil edilecek pazarlar (Çifte şans ve 1.5 Üst / 3.5 Alt varsayılan olarak kapalıdır)",
        list(service.COUPON_MARKET_CATEGORIES),
        selection_mode="multi",
        default=list(service.DEFAULT_COUPON_CATEGORIES),
        key="kp_cats",
    )

    f1, f2 = st.columns(2)
    exclude_unc = f1.toggle(
        "Yüksek belirsizlikli maçları hariç tut (Kademe M, piyasa farkı ≥15 puan)",
        True,
        key="kp_excl_unc",
    )
    exclude_cups = f2.toggle(
        "Yerel kupa maçlarını hariç tut (sürpriz/rotasyon riski yüksek)",
        True,
        key="kp_excl_cups",
    )

    risk = (
        st.segmented_control(
            "Risk düzeyi (düşük risk = yüksek olasılık)",
            list(coupon_ui.RISK),
            default="Orta risk",
            key="kp_risk",
        )
        or "Orta risk"
    )
    band = st.slider(
        "Seçim başına olasılık aralığı",
        0.10,
        0.95,
        coupon_ui.RISK[risk],
        0.01,
        format="%.2f",
        key=f"kp_band_{risk}",
    )
    st.caption(
        f"Seçim başına adil oran {ui.odds(band[1])} – {ui.odds(band[0])}. "
        "Sıralama yalnızca ham olasılığa değil, geçmişte tutarlılığı ölçülmüş pazar ve veri kademesi "
        "ağırlıklarına (öz-öğrenme) göre yapılır."
    )

    m_col, n_col = st.columns([2, 3])
    mode = (
        m_col.segmented_control("Seçim yöntemi", ["En güvenilir", "Rastgele"], default="En güvenilir")
        or "En güvenilir"
    )
    cname = n_col.text_input("Kupon adı (isteğe bağlı)", placeholder="Örn. Hafta sonu dengeli 3'lü")

    filters = (
        sel,
        days,
        picks,
        max_same,
        league_limit,
        tuple(kp_cats),
        exclude_unc,
        exclude_cups,
        risk,
        band,
        mode,
    )
    if st.session_state.get("kp_filters") != filters:
        st.session_state.pop("kp_generated", None)
    if not kp_cats:
        st.info("En az bir pazar seç.")
    if st.button("🎯 Kupon oluştur", type="primary", key="kp_run", disabled=not kp_cats):
        st.session_state["kp_filters"] = filters
        seed = None
        if mode == "Rastgele":
            seed = st.session_state["kp_seed"] = st.session_state.get("kp_seed", 0) + 1
        until = (now + timedelta(days=days)).isoformat(timespec="seconds")
        fx = explore.Filter(
            countries=sel["countries"],
            kind=sel["kind"],
            leagues=sel["leagues"],
            teams=sel["teams"],
            since=now.isoformat(timespec="seconds"),
            until=until,
        )
        fixtures = explore.fixtures(conn, fx, "upcoming", 500)
        if exclude_cups:
            fixtures = [m for m in fixtures if m.get("competition") not in DOMESTIC_CUP_IDS]
        ids = tuple(sorted(m["id"] for m in fixtures))
        cands = coupon_ui._candidates(
            conn,
            days,
            band,
            ids,
            exclude_unc,
            tuple(kp_cats) if kp_cats else service.DEFAULT_COUPON_CATEGORIES,
        )
        st.session_state["kp_generated"] = service.pick_coupon(
            cands, picks, seed, max_same_market=max_same, max_same_league=league_limit
        )
        st.session_state.pop("kp_ai_review", None)
        st.session_state.pop("kp_saved_id", None)

    gen = st.session_state.get("kp_generated")
    if gen:
        if not gen["picks"]:
            st.warning(
                "Bu filtre ve risk düzeyiyle uygun maç bulunamadı; gün sayısını artırmayı, "
                "kupa/belirsizlik filtresini gevşetmeyi veya aralığı genişletmeyi deneyin."
            )
        else:
            legs = gen["picks"]
            if len(legs) < picks:
                st.warning(f"{picks} maç istedin. Pazar ve lig sınırlarıyla {len(legs)} maç seçilebildi.")
            cols = st.columns(3)
            cols[0].html(ui.stat_card("Maç", len(legs), f"{len({c['competition'] for c in legs})} lig"))
            cols[1].html(ui.stat_card("Hepsi", ui.pct(gen["p"]), "Bağımsızlık varsayımı"))
            cols[2].html(ui.stat_card("En az bir hata", ui.pct(1 - gen["p"]), "Model tahmini"))
            with st.expander("Bir maçı çıkarırsam ne değişir?"):
                st.caption("Kalan maçlar ilişkiliyse birleşik olasılık yanıltıcı olabilir.")
                if len(legs) == 1:
                    st.caption("Tek maç seçildi.")
                else:
                    for leg in sorted(legs, key=lambda x: x["p"]):
                        st.write(f"{leg['home']} – {leg['away']} hariç · **{ui.pct(gen['p'] / leg['p'])}**")
            for c in legs:
                tier = c.get("tier", "C")
                unc_tag = " · ⚠️ yüksek belirsizlik" if c.get("high_uncertainty") else ""
                hyb_tag = " · piyasa hibrit" if c.get("market_applied") else ""
                div_tag = (
                    f" · ⚠️ model–piyasa farkı ({c['market_gap_pp']:.0f} puan)"
                    if c.get("market_divergent") and c.get("market_gap_pp") is not None
                    else ""
                )
                st.html(
                    f'<div class="ms-card" style="display:flex;justify-content:space-between;gap:1rem">'
                    f"<div><b>{html.escape(c['home'])} – {html.escape(c['away'])}</b><br>"
                    f'<span class="ms-muted">{html.escape(c["league"] or "")} · '
                    f"{ui.local_time(c['kickoff_utc'])} · Kademe {html.escape(tier)}"
                    f"{hyb_tag}{unc_tag}{div_tag}"
                    f'</span></div><div style="text-align:right"><b>{html.escape(c["pick"])}</b><br>'
                    f"{ui.pct(c['p'])} · adil oran {ui.odds(c['p'])}</div></div>"
                )
            st.markdown(
                f"**Hepsinin birlikte gerçekleşme olasılığı: {ui.pct(gen['p'])}** · "
                f"adil bileşik oran {ui.odds(gen['p'])} · taranan aday maç: {gen['candidates']}"
            )
            a1, a2 = st.columns(2)
            expired = any(datetime.fromisoformat(c["kickoff_utc"]) <= datetime.now(UTC) for c in legs)
            saved = st.session_state.get("kp_saved_id")
            issue = coupon_mod.tracking_issue(conn, legs)
            if issue:
                st.warning(issue)
            elif expired:
                st.warning("Maçlardan biri başladı. Güncel fikstürden yeniden oluştur.")
            if saved:
                st.success(f"Kupon #{saved} kaydedildi.")
            if a1.button(
                "💾 Kuponu kaydet",
                type="primary",
                key="kp_save",
                width="stretch",
                disabled=bool(expired or saved or issue),
            ):
                ai_txt = (st.session_state.get("kp_ai_review") or {}).get("text")
                cid = coupon_mod.save_coupon(
                    conn,
                    gen["picks"],
                    name=cname,
                    risk_level=risk,
                    source="auto",
                    ai_review=ai_txt,
                )
                st.session_state["kp_saved_id"] = cid
                st.rerun()
            if a2.button("🤖 Yapay zeka ile incele", key="kp_ai_btn", width="stretch"):
                with st.spinner("Kupon analiz ediliyor…"):
                    rel = coupon_mod.market_reliability(conn)
                    st.session_state["kp_ai_review"] = preview.review_coupon(
                        conn, gen["picks"], gen["p"], reliability=rel.get("markets")
                    )
            ai_rev = st.session_state.get("kp_ai_review")
            if ai_rev:
                with st.container(border=True):
                    st.markdown(ai_rev["text"])
                    st.caption(
                        f"Kaynak: {ai_rev['source']}" + (f" · {ai_rev['note']}" if ai_rev.get("note") else "")
                    )

    # Kenar cubugunda (manuel) biriktirilmis kupon varsa buradan da kaydedilebilsin
    manual = st.session_state.get("coupon") or {}
    if manual:
        st.divider()
        st.subheader("Maç ekranından seçtiğin aktif kupon")
        m_legs = []
        for v in manual.values():
            lbl = v.get("label") or v.get("match") or "Maç"
            parts = lbl.split(" – ", 1)
            h_nm = parts[0]
            a_nm = parts[1] if len(parts) > 1 else ""
            pick_txt = ", ".join(v.get("picks") or ([v["pick"]] if v.get("pick") else []))
            m_legs.append(
                {
                    "match_id": v.get("match_id"),
                    "sim_id": v.get("sim_id"),
                    "home": h_nm,
                    "away": a_nm,
                    "pick": pick_txt,
                    "p": float(v["p"]),
                }
            )
            st.caption(f"• {lbl}: **{pick_txt}** · {ui.pct(v['p'])}")
        conflict = any(not 0 < v["p"] <= 1 for v in m_legs)
        issue = coupon_mod.tracking_issue(conn, m_legs)
        if issue:
            st.info(issue)
        if conflict:
            st.warning("Çelişen seçimleri maç sayfasından düzelt.")
        if st.button("💾 Manuel kuponu kaydet", key="kp_save_manual", disabled=bool(conflict or issue)):
            cid = coupon_mod.save_coupon(conn, m_legs, name="Manuel kupon", source="manual")
            st.session_state.pop("coupon", None)
            st.success(f"Manuel kupon #{cid} kaydedildi.")
            st.rerun()

# --- 2) Kayitli kuponlarim -----------------------------------------------------------------------
elif active_section == _KP_SECTIONS[1]:
    fc1, fc2 = st.columns([3, 1], vertical_alignment="bottom")
    st_filter = (
        fc1.segmented_control(
            "Durum filtresi",
            ["all", "pending", "won", "lost", "void"],
            default="all",
            format_func={
                "all": "Tümü",
                "pending": "⏳ Bekleyen",
                "won": "✅ Tutan",
                "lost": "❌ Yatan",
                "void": "İptal",
            }.get,
            key="kp_saved_filter",
        )
        or "all"
    )
    if fc2.button("🔄 Sonuçları güncelle", width="stretch", key="kp_settle_btn"):
        rep = coupon_mod.settle_coupons(conn)
        st.session_state["_kp_last_settle_ts"] = time.monotonic()
        st.toast(f"Güncellendi: {rep['settled_legs']} ayak, {rep['settled_coupons']} kupon.")
        st.rerun()

    limit_key = f"kp_saved_limit_{st_filter}"
    show_limit = int(st.session_state.get(limit_key, 10))
    saved_list = coupon_mod.list_coupons(conn, status=st_filter, limit=show_limit + 1)
    has_more = len(saved_list) > show_limit
    saved_list = saved_list[:show_limit]

    if not saved_list:
        st.info(
            "Henüz kayıtlı kupon yok. 'Kupon oluştur' sekmesinden veya Maçlar sayfasından kupon "
            "kaydettiğinizde burada maç sonuçlarıyla birlikte otomatik takip edilir."
        )
    else:
        status_badge = {"pending": "⏳ Bekliyor", "won": "✅ Tuttu", "lost": "❌ Yattı", "void": "İptal"}
        leg_icon = {"pending": "⏳", "won": "✅", "lost": "❌", "void": "⚪"}
        for cp in saved_list:
            st_lbl = status_badge.get(cp["status"], cp["status"])
            with st.container(border=True):
                h1, h2 = st.columns([4, 1], vertical_alignment="center")
                h1.markdown(
                    f"**#{cp['id']} · {html.escape(cp['name'] or 'Kupon')}** — {st_lbl}  \n"
                    f"<span class='ms-muted'>{ui.local_time(cp['created_at_utc'])}"
                    f"{' · ' + html.escape(cp['risk_level']) if cp.get('risk_level') else ''}"
                    f" · Bileşik: **{ui.pct(cp['combined_prob'])}**"
                    f" (adil oran {ui.odds(cp['combined_prob'])})</span>",
                    unsafe_allow_html=True,
                )
                if h2.button("🗑️ Sil", key=f"del_cp_{cp['id']}", width="stretch"):
                    coupon_mod.delete_coupon(conn, cp["id"])
                    st.rerun()

                trs = []
                for lg in cp["legs"]:
                    note = {
                        "PST": "Ertelendi",
                        "ABD": "Yarıda kaldı",
                        "SUSP": "Durduruldu",
                        "AET": "90 dk skoru bekleniyor",
                        "PEN": "90 dk skoru bekleniyor",
                    }.get(lg["fixture_status"], "—")
                    trs.append(
                        "<tr>"
                        f"<td>{leg_icon.get(lg['outcome'], '⏳')}</td>"
                        f"<td><b>{html.escape(lg['home_name'])} – {html.escape(lg['away_name'])}</b></td>"
                        f"<td>{html.escape(lg['league'] or '—')}</td>"
                        f"<td>{html.escape(lg['pick'])}</td>"
                        f"<td>{ui.pct(lg['prob'])}</td>"
                        f"<td>{html.escape(lg['data_tier'] or '—')}</td>"
                        f"<td>{html.escape(lg['actual_score'] or note)}</td>"
                        "</tr>"
                    )
                st.html(
                    "<table class='ms-table'>"
                    "<thead><tr>"
                    "<th>Durum</th><th>Maç</th><th>Lig</th><th>Seçim</th>"
                    "<th>Olasılık</th><th>Kademe</th><th>Skor</th>"
                    "</tr></thead>"
                    f"<tbody>{''.join(trs)}</tbody></table>"
                )

                if cp.get("ai_review"):
                    with st.expander("🤖 Yapay zeka değerlendirmesi"):
                        st.markdown(cp["ai_review"])
                else:
                    if st.button("🤖 Bu kuponu AI ile incele", key=f"ai_cp_{cp['id']}"):
                        with st.spinner("İnceleniyor…"):
                            rel = coupon_mod.market_reliability(conn)
                            rev = preview.review_coupon(
                                conn, cp["legs"], cp["combined_prob"], reliability=rel.get("markets")
                            )
                            coupon_mod.update_ai_review(conn, cp["id"], rev["text"])
                        st.rerun()
        if has_more:
            if st.button("Daha fazla kupon göster (+10)", key=f"more_{limit_key}", width="stretch"):
                st.session_state[limit_key] = show_limit + 10
                st.rerun()

# --- 3) Kupon performansi ve oz-ogrenme ----------------------------------------------------------
elif active_section == _KP_SECTIONS[2]:
    rel = coupon_mod.market_reliability(conn)
    cs = rel["coupons"]
    settled_total = cs["won"] + cs["lost"]
    win_rate = (cs["won"] / settled_total) if settled_total else None

    m1, m2, m3, m4 = st.columns(4)
    m1.html(ui.stat_card("Kayıtlı kupon", str(cs["total"]), f"{cs['pending']} bekliyor"))
    m2.html(
        ui.stat_card(
            "Sonuçlanan kupon",
            f"{cs['won']} / {settled_total}" if settled_total else "—",
            ui.pct(win_rate) if win_rate is not None else "henüz sonuçlanan yok",
        )
    )
    m3.html(
        ui.stat_card(
            "Öğrenme tabanı (maç)",
            ui.fmt_int(rel["finished_predictions"]),
            f"+ {rel['settled_legs']} kupon ayağı",
        )
    )
    m4.html(
        ui.stat_card(
            "Lig vs Kupa isabeti",
            ui.pct(rel["league_acc"]) if rel["league_acc"] is not None else "—",
            f"Kupa: {ui.pct(rel['cup_acc'])}" if rel["cup_acc"] is not None else "kupa verisi yok",
        )
    )

    with st.expander("Geçmiş test · Pazar ağırlığı seçimi değiştirdi mi?"):
        from matchsim.eval import coupon_test

        st.caption(
            "Her maçta en olası maç sonucu, 2,5 alt/üst ve karşılıklı gol seçimi karşılaştırılır. "
            "İlk 50 sonuçtan sonra yalnızca tahminin en az bir gün öncesindeki maçlar ağırlığı belirler. "
            "Bu deney tekil seçimleri ölçer. Kupon geçmişi ve kişisel filtreler dahil edilmez."
        )
        if st.button("Pazar ağırlığını test et", key="test_coupon_market"):
            report = coupon_test.evaluate(conn)
            if report:
                st.write(f"{report['n']} maçta {report['changed']} seçim değişti. Düşük Brier daha iyidir.")
                st.dataframe(
                    pd.DataFrame([report["raw"], report["weighted"]], index=["Ham", "Ağırlıklı"]),
                    width="stretch",
                )
            else:
                st.info("Yeterli sayıda tamamlanmış tahmin yok.")
    st.subheader("Pazar grubu bazlı öz-öğrenme güvenilirliği")
    st.caption(
        "Her maç ve pazarda son kupon seçimi (2×), yoksa kilitli tahmin (1×) sayılır. Düşük Brier iyidir. "
        "Her pazarın "
        "gerçekleşen tutma oranını beklenen olasılıkla kıyaslar. Aşırı iyimser kalan pazarların ağırlığı "
        "otomatik düşürülür (< 1,00), istikrarlı tutan pazarlar öne çıkarılır (> 1,00)."
    )
    mkt_rows = []
    for mg, info in sorted((rel.get("markets") or {}).items(), key=lambda kv: -kv[1]["weight"]):
        mkt_rows.append(
            {
                "Pazar grubu": mg,
                "Örnek sayısı": info["n"],
                "Brier": info["brier"],
                "Model tahmini": ui.pct(info["avg_pred"]),
                "Gerçekleşen": ui.pct(info["hit_rate"]),
                "Fark": f"{info['gap'] * 100:+.1f} puan".replace(".", ","),
                "Öz-öğrenme ağırlığı": f"{info['weight']:.2f}×".replace(".", ","),
            }
        )
    if mkt_rows:
        st.dataframe(pd.DataFrame(mkt_rows), hide_index=True, width="stretch")
    else:
        st.info("Henüz sonuçlanmış maç tahmini veya kupon ayağı yok.")

    st.subheader("Veri kademesi bazlı isabet")
    tier_rows = []
    for tk in ("A", "B", "C", "M"):
        info = (rel.get("tiers") or {}).get(tk)
        if info:
            tier_rows.append(
                {
                    "Kademe": f"Kademe {tk}",
                    "Örnek sayısı": info["n"],
                    "Brier": info["brier"],
                    "Model tahmini": ui.pct(info["avg_pred"]),
                    "Gerçekleşen": ui.pct(info["hit_rate"]),
                    "Öz-öğrenme ağırlığı": f"{info['weight']:.2f}×".replace(".", ","),
                }
            )
    if tier_rows:
        st.dataframe(pd.DataFrame(tier_rows), hide_index=True, width="stretch")
