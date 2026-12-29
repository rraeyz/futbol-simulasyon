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

# Sayfa acildiginda bitmis maclara ait bekleyen kuponlari en fazla 60 sn'de bir otomatik sonuclandir
_now_ts = time.monotonic()
_settled_now = {"settled_legs": 0, "settled_coupons": 0}
if _now_ts - float(st.session_state.get("_kp_last_settle_ts", 0.0)) > 60.0:
    _settled_now = coupon_mod.settle_coupons(conn)
    st.session_state["_kp_last_settle_ts"] = _now_ts

ui.heading("Kuponlar", "Maç merkezi")
st.caption(ui.DISCLAIMER)
if _settled_now["settled_legs"] > 0:
    st.toast(
        f"{_settled_now['settled_legs']} kupon ayağı ve {_settled_now['settled_coupons']} kupon güncellendi."
    )

_KP_SECTIONS = [
    "Kupon oluştur",
    "Kayıtlı kuponlar",
    "Performans ve öğrenme",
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
    with st.expander("Lig, ülke ve takım seç", icon=":material/tune:"):
        sel = ui.match_filter("kp", opts)

    c1, c2, c3, c4 = st.columns(4)
    days = c1.slider("Gün sayısı", 1, 7, 3, key="kp_days")
    picks = c2.slider("Maç sayısı", 1, 6, 3, key="kp_picks")
    max_same = c3.slider(
        "Aynı pazardan en fazla",
        1,
        3,
        1,
        key="kp_max_same",
        help="Aynı pazar türünün bir kuponda art arda yığılmasını engeller (varsayılan 1).",
    )
    league_limit = c4.selectbox(
        "Aynı ligden en fazla",
        [None, 1, 2, 3],
        format_func=lambda v: "Sınırsız" if v is None else str(v),
        key="kp_league_cap",
    )
    kp_cats = st.pills(
        "Dahil edilecek pazarlar",
        list(service.COUPON_MARKET_CATEGORIES),
        selection_mode="multi",
        default=list(service.DEFAULT_COUPON_CATEGORIES),
        key="kp_cats",
    )

    f1, f2 = st.columns(2)
    exclude_unc = f1.toggle(
        "Belirsizliği yüksek maçları çıkar",
        True,
        key="kp_excl_unc",
        help="Kademe M veya piyasa farkı en az 15 puan olan maçları dışarıda bırakır.",
    )
    exclude_cups = f2.toggle(
        "Yerel kupa maçlarını çıkar",
        True,
        key="kp_excl_cups",
    )

    counts = coupon_mod.open_matches(conn)
    separate = st.toggle(
        "Açık kuponlardaki maçları dışla",
        key="kp_separate",
        help="Yalnızca açık kuponlardaki sonucu beklenen maçları eler.",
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
        separate,
        risk,
        band,
        mode,
    )
    if st.session_state.get("kp_filters") != filters:
        st.session_state.pop("kp_generated", None)
        st.session_state.pop("kp_batch", None)
        st.session_state.pop("kp_batch_saved", None)
    if not kp_cats:
        st.info("En az bir pazar seç.")

    def _collect_cands() -> list[dict]:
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
        ids = tuple(sorted(m["id"] for m in fixtures if not separate or m["id"] not in counts))
        return (
            coupon_ui._candidates(
                conn,
                days,
                band,
                ids,
                exclude_unc,
                tuple(kp_cats) if kp_cats else service.DEFAULT_COUPON_CATEGORIES,
            )
            if ids
            else []
        )

    b_single, b_batch_n, b_batch_btn = st.columns([2, 1, 2], vertical_alignment="bottom")
    run_single = b_single.button(
        "Kupon oluştur", type="primary", key="kp_run", disabled=not kp_cats, width="stretch"
    )
    batch_count = int(
        b_batch_n.number_input("Toplu adet", min_value=2, max_value=30, value=5, step=1, key="kp_batch_n")
    )
    run_batch = b_batch_btn.button(
        f"Toplu kupon oluştur ({batch_count} adet)",
        key="kp_batch_run",
        disabled=not kp_cats,
        width="stretch",
        icon=":material/library_add:",
    )
    batch_disjoint = st.checkbox(
        "Toplu oluşturmada kuponlar arası aynı maç tekrar etmesin (ayrık maçlar)",
        value=False,
        key="kp_batch_disjoint",
    )

    if run_single:
        st.session_state["kp_filters"] = filters
        seed = None
        if mode == "Rastgele":
            seed = st.session_state["kp_seed"] = st.session_state.get("kp_seed", 0) + 1
        cands = _collect_cands()
        st.session_state["kp_generated"] = service.pick_coupon(
            cands, picks, seed, max_same_market=max_same, max_same_league=league_limit
        )
        chosen_ids = {leg["match_id"] for leg in st.session_state["kp_generated"]["picks"]}
        st.session_state["kp_pool"] = [c for c in cands if c["match_id"] not in chosen_ids]
        st.session_state.pop("kp_other", None)
        st.session_state.pop("kp_ai_review", None)
        st.session_state.pop("kp_saved_id", None)
        st.session_state.pop("kp_excluded", None)
        st.session_state.pop("kp_batch", None)
        st.session_state.pop("kp_batch_saved", None)

    if run_batch:
        st.session_state["kp_filters"] = filters
        seed_start = st.session_state.get("kp_batch_seed", 1)
        cands = _collect_cands()
        batch_tickets = coupon_mod.generate_batch(
            cands,
            batch_count,
            picks,
            mode=mode,
            seed_start=seed_start,
            max_same_market=max_same,
            max_same_league=league_limit,
            disjoint=batch_disjoint,
        )
        st.session_state["kp_batch_seed"] = seed_start + max(batch_count * 4, 20)
        st.session_state["kp_batch"] = {
            "requested": batch_count,
            "candidates": len(cands),
            "tickets": batch_tickets,
        }
        st.session_state["kp_batch_saved"] = {}
        st.session_state.pop("kp_generated", None)
        st.session_state.pop("kp_other", None)
        st.session_state.pop("kp_ai_review", None)
        st.session_state.pop("kp_saved_id", None)
        st.session_state.pop("kp_excluded", None)

    batch_state = st.session_state.get("kp_batch")
    if batch_state is not None:
        tickets = batch_state.get("tickets") or []
        saved_map: dict[int, int] = st.session_state.setdefault("kp_batch_saved", {})
        if not tickets:
            st.warning(
                "Bu filtre ve risk düzeyiyle uygun kupon üretilemedi; gün sayısını artırmayı, "
                "kupa/belirsizlik filtresini gevşetmeyi veya aralığı genişletmeyi deneyin."
            )
        else:
            req_n = int(batch_state.get("requested") or len(tickets))
            if len(tickets) < req_n:
                st.info(
                    f"{req_n} kupon istendi; mevcut filtrelerle benzersiz {len(tickets)} kupon üretilebildi "
                    f"(taranan aday maç: {batch_state.get('candidates', 0)})."
                )
            else:
                st.caption(
                    f"**{len(tickets)} benzersiz kupon** hazırlandı · "
                    f"taranan aday maç: {batch_state.get('candidates', 0)}"
                )
            unsaved_idxs = [i for i in range(len(tickets)) if i not in saved_map]
            tb1, tb2 = st.columns([3, 1])
            if tb1.button(
                f"💾 Hepsini toplu kaydet ({len(unsaved_idxs)} kupon)"
                if unsaved_idxs
                else "✅ Tüm kuponlar kaydedildi",
                type="primary",
                key="kp_batch_save_all",
                width="stretch",
                disabled=not unsaved_idxs,
            ):
                to_save = [tickets[i] for i in unsaved_idxs]
                rep = coupon_mod.save_coupons_batch(
                    conn, to_save, base_name=cname, risk_level=risk, source="auto"
                )
                for pos, cid in rep["saved_by_index"].items():
                    saved_map[unsaved_idxs[pos]] = cid
                saved_ids = rep["saved_ids"]
                st.session_state["kp_batch_saved"] = saved_map
                if saved_ids:
                    st.toast(f"{len(saved_ids)} kupon toplu kaydedildi (#{saved_ids[0]}–#{saved_ids[-1]}).")
                if rep["skipped"]:
                    st.warning("Atlanan kuponlar: " + " | ".join(rep["skipped"][:5]))
                st.rerun()
            if tb2.button("Listeyi temizle", key="kp_batch_clear", width="stretch"):
                st.session_state.pop("kp_batch", None)
                st.session_state.pop("kp_batch_saved", None)
                st.rerun()

            for i, tk in enumerate(tickets):
                legs = tk["picks"]
                with st.container(border=True):
                    hc1, hc2 = st.columns([4, 1], vertical_alignment="center")
                    saved_cid = saved_map.get(i)
                    status_txt = f" · ✅ **#{saved_cid} kaydedildi**" if saved_cid else ""
                    hc1.markdown(
                        f"**Kupon {i + 1}** · {len(legs)} maç · "
                        f"Bileşik: **{ui.pct(tk['p'])}** (adil oran {ui.odds(tk['p'])}){status_txt}"
                    )
                    if not saved_cid:
                        t_issue = coupon_mod.tracking_issue(conn, legs)
                        if hc2.button(
                            "💾 Kaydet",
                            key=f"kp_bsave_{i}",
                            width="stretch",
                            disabled=bool(t_issue),
                            help=t_issue or "Yalnızca bu kuponu kaydet",
                        ):
                            nm = f"{cname.strip()} #{i + 1}" if cname.strip() else None
                            cid = coupon_mod.save_coupon(
                                conn, legs, name=nm, risk_level=risk, source="auto"
                            )
                            saved_map[i] = cid
                            st.session_state["kp_batch_saved"] = saved_map
                            st.toast(f"Kupon #{cid} kaydedildi.")
                            st.rerun()
                    trs = []
                    for c in legs:
                        trs.append(
                            "<tr>"
                            f"<td><b>{html.escape(c['home'])} – {html.escape(c['away'])}</b></td>"
                            f"<td>{html.escape(c.get('league') or '—')}</td>"
                            f"<td>{ui.local_time(c['kickoff_utc'])}</td>"
                            f"<td><b>{html.escape(c['pick'])}</b></td>"
                            f"<td>{ui.pct(c['p'])} ({ui.odds(c['p'])})</td>"
                            f"<td>Kademe {html.escape(c.get('tier') or 'C')}</td>"
                            "</tr>"
                        )
                    st.html(
                        "<table class='ms-table'>"
                        "<thead><tr>"
                        "<th>Maç</th><th>Lig</th><th>Saat</th><th>Seçim</th><th>Olasılık</th><th>Veri</th>"
                        "</tr></thead>"
                        f"<tbody>{''.join(trs)}</tbody></table>"
                    )

    gen = st.session_state.get("kp_generated")
    if gen:
        if not gen["picks"]:
            st.warning(
                "Bu filtre ve risk düzeyiyle uygun maç bulunamadı; gün sayısını artırmayı, "
                "kupa/belirsizlik filtresini gevşetmeyi veya aralığı genişletmeyi deneyin."
            )
        else:
            if not st.session_state.get("kp_saved_id") and (
                st.session_state.get("kp_pool") or st.session_state.get("kp_other")
            ):
                if not st.session_state.get("kp_other") and st.button(
                    "Farklı maçlarla alternatif hazırla", key="kp_another", icon=":material/compare_arrows:"
                ):
                    remaining = [
                        c
                        for c in st.session_state["kp_pool"]
                        if datetime.fromisoformat(c["kickoff_utc"]) > now
                        and (not separate or c["match_id"] not in counts)
                    ]
                    st.session_state["kp_other"] = service.pick_coupon(
                        remaining, picks, None, max_same_market=max_same, max_same_league=league_limit
                    )
                alt = st.session_state.get("kp_other")
                if alt and alt["picks"]:
                    coupon_ui.compare_drafts(gen, alt)
                elif alt:
                    st.info("Bu filtrelerle farklı maç kalmadı.")
            legs = gen["picks"]
            if len(legs) < picks:
                st.warning(f"{picks} maç istedin. Pazar ve lig sınırlarıyla {len(legs)} maç seçilebildi.")
            gen = coupon_ui.draft(gen)
            legs = gen["picks"]
            if not st.session_state.get("kp_saved_id"):
                coupon_ui.overlap(legs, counts)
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
                    f'<div class="ms-card fs-leg">'
                    f"<div><b>{html.escape(c['home'])} – {html.escape(c['away'])}</b><br>"
                    f'<span class="ms-muted">{html.escape(c["league"] or "")} · '
                    f"{ui.local_time(c['kickoff_utc'])} · Kademe {html.escape(tier)}"
                    f"{hyb_tag}{unc_tag}{div_tag}"
                    f'</span></div><div style="text-align:right"><b>{html.escape(c["pick"])}</b><br>'
                    f"{ui.pct(c['p'])} · adil oran {ui.odds(c['p'])}</div></div>"
                )
            st.markdown(
                f"**{len(legs)} seçim** · "
                f"adil bileşik oran {ui.odds(gen['p'])} · taranan aday maç: {gen['candidates']}"
            )
            a1, a2 = st.columns(2)
            expired = any(datetime.fromisoformat(c["kickoff_utc"]) <= datetime.now(UTC) for c in legs)
            saved = st.session_state.get("kp_saved_id")
            issue = coupon_mod.tracking_issue(conn, legs)
            if (
                separate
                and any(c["match_id"] in counts for c in legs)
                and not st.session_state.get("kp_saved_id")
            ):
                issue = "Seçimlerden biri açık bir kupona eklendi. Güncel listeyle yeniden oluştur."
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
    if notice := st.session_state.pop("kp_manual_notice", None):
        st.success(notice)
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
        coupon_ui.overlap(m_legs, counts)
        conflict = any(not 0 < v["p"] <= 1 for v in m_legs)
        issue = coupon_mod.tracking_issue(conn, m_legs)
        if issue:
            st.info(issue)
        if conflict:
            st.warning("Çelişen seçimleri maç sayfasından düzelt.")
        if st.button("💾 Manuel kuponu kaydet", key="kp_save_manual", disabled=bool(conflict or issue)):
            cid = coupon_mod.save_coupon(conn, m_legs, name="Manuel kupon", source="manual")
            st.session_state.pop("coupon", None)
            st.session_state["kp_manual_notice"] = f"Manuel kupon #{cid} kaydedildi."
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
                "pending": "Bekliyor",
                "won": "Tuttu",
                "lost": "Tutmadı",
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

    search, origin = st.columns([3, 2])
    query = search.text_input(
        "Kupon ara",
        placeholder="Takım, lig, seçim, kupon adı veya #numara",
        icon=":material/search:",
        key="kp_search",
    )
    source = origin.selectbox(
        "Oluşturma yöntemi",
        ["all", "auto", "manual"],
        format_func={"all": "Tümü", "auto": "Otomatik", "manual": "Manuel"}.get,
        key="kp_origin",
    )
    signature = (st_filter, query, source)
    limit_key = "kp_saved_limit"
    if st.session_state.get("kp_saved_signature") != signature:
        st.session_state["kp_saved_signature"] = signature
        st.session_state[limit_key] = 10
    show_limit = int(st.session_state.get(limit_key, 10))
    saved_list = coupon_mod.list_coupons(
        conn, status=st_filter, limit=show_limit + 1, query=query, source=source
    )
    has_more = len(saved_list) > show_limit
    saved_list = saved_list[:show_limit]

    if not saved_list:
        if query or source != "all" or st_filter != "all":
            st.info("Bu filtrelerle eşleşen kupon yok.")
        else:
            st.info("Kaydettiğin kuponlar maç sonuçlarıyla birlikte burada görünecek.")
    else:
        for cp in saved_list:
            with st.container(border=True):
                coupon_ui.saved_ticket(cp)
                with st.popover("Kuponu sil", icon=":material/delete:"):
                    st.write(
                        f"#{cp['id']} numaralı kupon ve tüm seçimleri silinecek. Bu işlem geri alınamaz."
                    )
                    if st.button("Silmeyi onayla", key=f"del_cp_{cp['id']}", type="primary"):
                        coupon_mod.delete_coupon(conn, cp["id"])
                        if st.session_state.get("kp_saved_id") == cp["id"]:
                            st.session_state.pop("kp_saved_id")
                        st.rerun()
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
    wf_p = rel.get("wf_prior") or {}
    wf_n = int(wf_p.get("n_matches") or 0)

    m1, m2, m3, m4 = st.columns(4)
    m1.html(ui.stat_card("Kayıtlı kupon", str(cs["total"]), f"{cs['pending']} bekliyor"))
    m2.html(
        ui.stat_card(
            "Tutan kupon",
            f"{cs['won']} / {settled_total}" if settled_total else "—",
            f"{ui.pct(win_rate)} · {cs['lost']} yattı" if win_rate is not None else "henüz sonuçlanan yok",
        )
    )
    learn_sub = (
        f"{rel['settled_legs']} tekil ayak · {ui.fmt_int(wf_n)} geçmiş test"
        if wf_n
        else f"+ {rel['settled_legs']} tekil kupon ayağı"
    )
    m3.html(
        ui.stat_card(
            "Öğrenme tabanı (maç)",
            ui.fmt_int(rel["finished_predictions"] + wf_n),
            learn_sub,
        )
    )
    m4.html(
        ui.stat_card(
            "Lig vs Kupa isabeti",
            ui.pct(rel["league_acc"]) if rel["league_acc"] is not None else "—",
            f"Kupa: {ui.pct(rel['cup_acc'])}" if rel["cup_acc"] is not None else "kupa verisi yok",
        )
    )

    with st.container(border=True):
        w1, w2 = st.columns([3, 1], vertical_alignment="center")
        if wf_p.get("active"):
            dr = wf_p.get("date_range") or []
            dr_txt = f" ({dr[0]} – {dr[1]})" if len(dr) == 2 else ""
            w1.markdown(
                f"**Geçmiş maçlardan kupon pazar eğitimi aktif:** "
                f"{ui.fmt_int(wf_n)} maç{dr_txt} · son güncelleme: {ui.local_time(wf_p.get('date_utc'))}"
            )
            w1.caption(
                "Sızıntısız walk-forward hibrit tahminleri düşük ağırlıklı taban (0,25×, en fazla 80 eşdeğer "
                "gözlem) sağlar; kilitli tahminler (1×) ve senin kupon ayakların (2×) baskın kalır."
            )
        else:
            w1.markdown("**Geçmiş maçlardan kupon pazar eğitimi henüz çalıştırılmadı**")
            w1.caption(
                "Son 1.500 oranlı geçmiş maçta sızıntısız walk-forward testi çalıştırıp MS, 2.5 Alt/Üst, KG "
                "ve Çifte Şans için istatistiksel taban ağırlıkları öğrenebilirsin (günlük öz-öğrenmede de "
                "otomatik güncellenir)."
            )
        if w2.button(
            "Geçmiş maçlarla eğit" if not wf_p.get("active") else "Yeniden eğit (1.500 maç)",
            key="kp_train_wf_prior",
            width="stretch",
        ):
            with st.spinner("Son 1.500 geçmiş maç sızıntısız walk-forward ile taranıyor…"):
                res_wf = coupon_mod.fit_walkforward_prior(conn, limit=1500, save=True)
            if res_wf.get("n_matches"):
                st.toast(f"Geçmiş pazar tabanı güncellendi: {res_wf['n_matches']} maç.")
                st.rerun()
            else:
                st.warning("Yeterli oranlı geçmiş maç bulunamadı.")

    coupon_ui.replay_panel(conn)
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
        "Hem tutan hem yatan tüm sonuçlanmış seçimler dahil edilir: her maç ve pazarda son kupon seçimi "
        "(2×), yoksa kilitli tahmin (1×) ve varsa geçmiş walk-forward tabanı (0,25×, tavanlı) birlikte "
        "ağırlıklanır. Düşük Brier iyidir. Aşırı iyimser pazarların ağırlığı düşürülür (< 1,00), "
        "istikrarlı tutan pazarlar öne çıkarılır (> 1,00)."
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
