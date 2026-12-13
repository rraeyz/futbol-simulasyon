import html
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui

from matchsim import config, explore, service
from matchsim.features import lineup_editor as le
from matchsim.features.typical_xi import fetch_recent_lineup, lineup_for
from matchsim.ingest.providers.api_football import ApiFootball

conn = ui.conn()
ui.css()


def open_sim(sim_id: int):
    st.session_state["sim"] = sim_id
    st.query_params["sim"] = str(sim_id)


def close_sim():
    st.session_state.pop("sim", None)
    st.query_params.clear()


@st.cache_data(ttl=600)
def team_options() -> list[tuple[int, str]]:
    rows = conn.execute(
        "SELECT t.id, t.name, t.country, t.national FROM teams t WHERE t.id IN ("
        " SELECT home_team_id FROM matches UNION SELECT away_team_id FROM matches"
        ") ORDER BY t.national, t.name COLLATE NOCASE"
    ).fetchall()

    def label(r):
        if r["national"]:
            return f"{r['name']} · milli takım"
        return r["name"] + (f" · {ui.country_tr(r['country'])}" if r["country"] else "")

    return [(r["id"], label(r)) for r in rows]


# Lig filtresinde once gosterilenler: Super Lig, SL/AL/KL, buyuk 5 lig, milli turnuvalar.
PRIORITY = [203, 2, 3, 848, 39, 140, 135, 78, 61, 1, 4, 5, 960, 10]


@st.cache_data(ttl=900, show_spinner="Yaklaşan maçlar hesaplanıyor…")
def _candidates(days: int, band: tuple[float, float], ids: tuple[int, ...]) -> list[dict]:
    return service.coupon_candidates(conn, days, band[0], band[1], match_ids=set(ids))


# risk -> secim basina olasilik araligi (adil oran = 1 / olasilik)
RISK = {"Düşük": (0.75, 0.95), "Orta": (0.55, 0.75), "Yüksek": (0.40, 0.55), "Çok yüksek": (0.20, 0.40)}


def coupon_suggestion(fx):
    with st.expander("🎫 Otomatik kupon önerisi"):
        st.caption(
            "Yukarıdaki filtreye (ülke, kulüp/milli, lig, takım) uyan yaklaşan maçlardan, seçtiğin olasılık "
            "aralığındaki seçenekler: ya modelin en olası bulduğu ya da aralıktan rastgele (her basışta "
            "başka kupon). Her maçtan en fazla bir seçenek alınır. Bu bir olasılık hesabıdır, piyasa "
            "kıyası değildir."
        )
        c1, c2 = st.columns(2)
        days = c1.slider("Kaç gün içindeki maçlar", 1, 7, 3)
        picks = c2.slider("Seçim sayısı", 1, 8, 3)
        risk = st.segmented_control("Risk", list(RISK), default="Orta") or "Orta"
        band = st.slider(
            "Seçim başına olasılık aralığı",
            0.10,
            0.95,
            RISK[risk],
            0.01,
            format="%.2f",
            key=f"band_{risk}",
        )
        st.caption(
            f"Seçim başına adil oran {ui.odds(band[1])} – {ui.odds(band[0])}. Risk arttıkça oran yükselir, "
            "tutma olasılığı düşer."
        )
        mode = st.segmented_control("Seçim", ["Rastgele", "En olası"], default="Rastgele") or "Rastgele"
        label = "Yeni kupon oluştur" if st.session_state.get("coupon_suggestion") else "Kupon oluştur"
        if st.button(label, type="primary"):
            seed = None
            if mode == "Rastgele":
                seed = st.session_state["coupon_seed"] = st.session_state.get("coupon_seed", 0) + 1
            until = (datetime.now(UTC) + timedelta(days=days)).isoformat(timespec="seconds")
            ids = tuple(
                sorted(m["id"] for m in explore.fixtures(conn, replace(fx, until=until), "upcoming", 500))
            )
            cands = _candidates(days, band, ids)
            st.session_state["coupon_suggestion"] = service.pick_coupon(cands, picks, seed)
        res = st.session_state.get("coupon_suggestion")
        if not res:
            return
        if not res["picks"]:
            st.warning(
                "Bu ayarlarla uygun seçenek bulunamadı; olasılık aralığını genişletmeyi ya da gün sayısını "
                "artırmayı deneyin."
            )
            return
        for c in res["picks"]:
            st.html(
                f'<div class="ms-card" style="display:flex;justify-content:space-between;gap:1rem">'
                f"<div><b>{html.escape(c['home'])} – {html.escape(c['away'])}</b><br>"
                f'<span class="ms-muted">{html.escape(c["league"] or "")} · {ui.local_time(c["kickoff_utc"])}'
                f'</span></div><div style="text-align:right"><b>{html.escape(c["pick"])}</b><br>'
                f"{ui.pct(c['p'])} · adil oran {ui.odds(c['p'])}</div></div>"
            )
        st.markdown(
            f"**Hepsinin birlikte tutma olasılığı: {ui.pct(res['p'])}** · "
            f"adil kupon oranı {ui.odds(res['p'])}"
        )
        st.caption(
            f"{res['candidates']} maç tarandı. Örneğin %75'lik bir seçenek, 4 maçtan 1'inde tutmaz; "
            "seçim sayısı arttıkça birlikte tutma olasılığı hızla düşer. " + ui.DISCLAIMER
        )


def review_tag(rv: dict) -> str:
    hg, ag = rv["score"]
    mark = "✅" if rv["favorite_hit"] else "❌"
    return f"Sonuç {hg}-{ag} · {mark} favori · RPS {rv['rps']:.3f}".replace(".", ",")


def started_box(sel: dict):
    """Baslamis ve bitmis maclar: listeden kaybolmaz; maca kilitli tahmin ve sonucla karsilastirma.
    Ustteki filtrenin lig ve takim secimi burada da uygulanir."""
    app_cfg = config.settings().get("app") or {}
    if not app_cfg.get("show_started_matches", True):
        return
    hours = int(app_cfg.get("started_hours", 48))
    only_default = bool(app_cfg.get("started_only_predicted", True))
    games = [
        g
        for g in service.recent(conn, hours=hours)
        if (not sel["leagues"] or g["competition"] in sel["leagues"])
        and (not sel["teams"] or {g["home_team_id"], g["away_team_id"]} & set(sel["teams"]))
    ]
    if not games:
        return
    st.subheader("Başlayan ve biten maçlar")
    st.caption(
        f"Son {hours} saat (üstteki lig ve takım filtresiyle; Ayarlar → Görünüm'den değiştirilebilir). "
        "Maç bitince tahmin gerçek sonuçla karşılaştırılır; bu karşılaştırmalar birikince "
        "model kendini kalibre eder (Performans sayfası)."
    )
    only_pred = st.toggle("Yalnızca tahmini olanlar", value=only_default, key="started_pred")
    if only_pred:
        games = [g for g in games if g["pred"]]
    visible_started = games[:30]
    tmap_started = service.teams_info_bulk(
        conn, [t for g in visible_started for t in (g["home_team_id"], g["away_team_id"])]
    )
    cols = st.columns(3)
    for i, g in enumerate(visible_started):
        h = tmap_started.get(g["home_team_id"], {"id": g["home_team_id"], "name": ""})
        a = tmap_started.get(g["away_team_id"], {"id": g["away_team_id"], "name": ""})
        score = f"{g['home_goals']} – {g['away_goals']}" if g["home_goals"] is not None else "–"
        body = (
            f'<div class="ms-muted">{html.escape(ui.comp_label(g.get("competition"), g.get("league")))} · '
            f"{ui.local_time(g['kickoff_utc'])} · <b>{g['state']}</b></div>"
            f'{ui.team_html(h)}{ui.team_html(a)}<div style="font-size:1.4rem;text-align:center">{score}</div>'
        )
        if g["pred"]:
            k = g["pred"]["1x2"]
            body += ui.prob_bar(k["1"], k["X"], k["2"]) + f'<div class="ms-muted">{g["pred"]["source"]}</div>'
        if g["review"]:
            body += f'<div class="ms-muted">{review_tag(g["review"])}</div>'
        with cols[i % 3], st.container(border=True):
            st.html(body)
            if g["review"]:
                with st.popover("Karşılaştırma", width="stretch"):
                    for line in g["review"]["lines"]:
                        st.markdown(f"- {line}")
            if g["sim_id"] and st.button("Simülasyonu aç", key=f"st_{g['id']}", width="stretch"):
                open_sim(g["sim_id"])
                st.rerun()


# ---------------------------------------------------------------------------------------------
def home_screen():
    st.title("⚽ Maç simülasyonu")
    st.caption("Yaklaşan bir maçı seç ya da istediğin iki takımı eşleştir. " + ui.DISCLAIMER)

    with st.container(border=True):
        st.subheader("Serbest eşleşme")
        opts = team_options()
        labels = dict(opts)
        c1, c2, c3 = st.columns([5, 5, 3], vertical_alignment="bottom")
        home = c1.selectbox(
            "Ev sahibi",
            [o[0] for o in opts],
            index=None,
            format_func=labels.get,
            placeholder="Takım adı yaz…",
        )
        away = c2.selectbox(
            "Deplasman",
            [o[0] for o in opts],
            index=None,
            format_func=labels.get,
            placeholder="Takım adı yaz…",
        )
        mtype = c3.selectbox("Maç tipi", list(service.MATCH_TYPES), format_func=service.MATCH_TYPES.get)
        if st.button(
            "Simüle et", type="primary", disabled=not (home and away) or home == away, width="stretch"
        ):
            with st.spinner("Hesaplanıyor…"):
                res = service.run(conn, home, away, mtype)
            open_sim(res["id"])
            st.rerun()

    st.subheader("Yaklaşan maçlar")
    now = datetime.now(UTC)
    opts = explore.fixture_options(conn, now.isoformat(), (now + timedelta(days=15)).isoformat())
    present = {x["id"] for x in opts["leagues"]}
    sel = ui.match_filter("up", opts, default_leagues=[lid for lid in PRIORITY if lid in present][:3])
    days = st.slider("Kaç gün içindeki maçlar", 1, 14, 7, key="up_days")
    fx = explore.Filter(
        countries=sel["countries"],
        kind=sel["kind"],
        leagues=sel["leagues"],
        teams=sel["teams"],
        since=now.isoformat(timespec="seconds"),
        until=(now + timedelta(days=days)).isoformat(timespec="seconds"),
    )
    shown = st.session_state.get("up_n", 24)
    up = explore.fixtures(conn, fx, "upcoming", limit=500)
    fav_cfg = config.settings().get("favorites") or {}
    fav_teams = set(fav_cfg.get("teams") or [])
    fav_leagues = set(fav_cfg.get("leagues") or [])
    if fav_teams or fav_leagues:
        up = sorted(
            up,
            key=lambda m: (
                not (
                    m["competition"] in fav_leagues
                    or m["home_team_id"] in fav_teams
                    or m["away_team_id"] in fav_teams
                ),
                m["kickoff_utc"],
            ),
        )
    if not opts["teams"]:
        st.info(
            "Kayıtlı yaklaşan maç yok. Program açıkken fikstür her gün kendiliğinden güncellenir "
            "(ilk açılışta birkaç dakika sürebilir)."
        )
    elif not up:
        st.info("Bu filtreyle yaklaşan maç yok; filtreyi genişlet ya da gün sayısını artır.")
    else:
        st.caption(f"{len(up)} maç. Kupon önerisi de bu filtredeki maçlardan yapılır.")
    with st.expander("⚡ Toplu simülasyon: filtredeki tüm maçları simüle et"):
        st.caption(
            "Seçili filtreye (ülke, kulüp/milli, lig, takım) uyan maçlar tek düğmeyle parça parça "
            "simüle edilir. Başlamış/bitmiş maçlar yalnızca kendi başlama saatinden önceki veriyle "
            "(sızıntısız) hesaplanır ve 'geriye dönük' etiketi alır; aynı maç ve veri için önceki "
            "simülasyon güncellenir."
        )
        b_col1, b_col2 = st.columns([3, 2])
        batch_when = b_col1.segmented_control(
            "Kapsam",
            ["upcoming", "played", "all"],
            default="all",
            format_func={"upcoming": "Yaklaşan", "played": "Başlamış / bitmiş", "all": "Hepsi"}.get,
            key="batch_when",
        ) or "all"
        batch_days = b_col2.slider("Geçmiş/gelecek gün penceresi", 1, 30, days, key="batch_days")
        batch_fx = explore.Filter(
            countries=sel["countries"],
            kind=sel["kind"],
            leagues=sel["leagues"],
            teams=sel["teams"],
            since=(now - timedelta(days=batch_days)).isoformat(timespec="seconds")
            if batch_when != "upcoming"
            else now.isoformat(timespec="seconds"),
            until=(now + timedelta(days=batch_days)).isoformat(timespec="seconds"),
        )
        batch_rows = explore.fixtures(conn, batch_fx, batch_when, limit=200)
        st.caption(f"Bu kapsamda {len(batch_rows)} maç bulundu.")
        if st.button(
            f"Filtredeki {len(batch_rows)} maçı simüle et",
            disabled=not batch_rows,
            key="run_batch_btn",
        ):
            bar = st.progress(0.0, text="Toplu simülasyon başlatılıyor…")
            rep = service.run_batch(
                conn,
                batch_rows,
                progress=lambda frac: bar.progress(frac, text=f"Simüle ediliyor… {ui.pct(frac, 0)}"),
            )
            bar.empty()
            st.success(
                f"{rep['total']} maç işlendi: {rep['created']} yeni, {rep['updated']} güncellendi "
                f"({rep['retrospective']} geriye dönük)."
            )
    coupon_suggestion(fx)
    visible_up = up[:shown]
    tmap_up = service.teams_info_bulk(
        conn, [t for m in visible_up for t in (m["home_team_id"], m["away_team_id"])]
    )
    sim_by_match: dict[int, tuple[int, dict]] = {}
    if visible_up:
        mids = [int(m["id"]) for m in visible_up]
        ph = ",".join("?" * len(mids))
        for sr in conn.execute(
            f"SELECT id, match_id, result_json FROM simulations WHERE match_id IN ({ph}) ORDER BY id DESC",
            mids,
        ):
            if sr["match_id"] not in sim_by_match:
                try:
                    sim_by_match[sr["match_id"]] = (sr["id"], json.loads(sr["result_json"]))
                except ValueError:
                    pass
    cols = st.columns(3)
    for i, m in enumerate(visible_up):
        h = tmap_up.get(m["home_team_id"], {"id": m["home_team_id"], "name": m.get("home", "")})
        a = tmap_up.get(m["away_team_id"], {"id": m["away_team_id"], "name": m.get("away", "")})
        is_fav = (
            m["competition"] in fav_leagues
            or m["home_team_id"] in fav_teams
            or m["away_team_id"] in fav_teams
        )
        star = "⭐ " if is_fav else ""
        sim_hit = sim_by_match.get(m["id"])
        pill = ""
        if sim_hit:
            sk = sim_hit[1]["markets"]["1x2"]
            pill = (
                f'<div class="ms-sim-pill">Simüle edildi · '
                f"{ui.pct(sk['1'], 0)} - {ui.pct(sk['X'], 0)} - {ui.pct(sk['2'], 0)}</div>"
            )
        with cols[i % 3], st.container(border=True):
            st.html(
                f'<div class="ms-muted">{star}'
                f'{html.escape(ui.comp_label(m.get("competition"), m.get("league")))} · '
                f"{ui.local_time(m['kickoff_utc'])}</div>"
                f"{ui.team_html(h)}{ui.team_html(a)}{pill}"
            )
            if sim_hit:
                b1, b2 = st.columns(2)
                if b1.button("Aç", key=f"up_open_{m['id']}", type="primary", width="stretch"):
                    open_sim(sim_hit[0])
                    st.rerun()
                if b2.button("Yenile", key=f"up_{m['id']}", width="stretch"):
                    with st.spinner("Hesaplanıyor…"):
                        res = service.run_fixture(conn, m)
                    open_sim(res["id"])
                    st.rerun()
            elif st.button("Simüle et", key=f"up_{m['id']}", width="stretch"):
                with st.spinner("Hesaplanıyor…"):
                    res = service.run_fixture(conn, m)
                open_sim(res["id"])
                st.rerun()
    if len(up) > shown and st.button(f"Daha fazla göster ({len(up) - shown} maç daha)"):
        st.session_state["up_n"] = shown + 24
        st.rerun()

    started_box(sel)

    st.subheader("Son simülasyonlar")
    hist = service.history(conn)
    if not hist:
        st.caption("Henüz simülasyon yok. Sonuçlar burada saklanır; sen silene kadar durur.")
    for r in hist:
        k = r["markets"]["1x2"]
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([4, 5, 1, 1], vertical_alignment="center")
            c1.html(
                f"{ui.team_html(r['home'])}{ui.team_html(r['away'])}"
                f'<div class="ms-muted">{service.MATCH_TYPES[r["match_type"]]} · '
                f"{ui.local_time(r['created_at_utc'])}</div>"
            )
            c2.html(ui.prob_bar(k["1"], k["X"], k["2"]))
            rv = service.match_review(conn, r)
            if rv:
                c2.html(f'<div class="ms-muted">{review_tag(rv)}</div>')
            if c3.button("Aç", key=f"open_{r['id']}"):
                open_sim(r["id"])
                st.rerun()
            if c4.button("Sil", key=f"del_{r['id']}"):
                service.delete(conn, r["id"])
                st.rerun()


# ---------------------------------------------------------------------------------------------
def _hydrate_xi(
    saved_pairs: list, current_lu: dict, team_id: int
) -> list[dict]:
    """Simulasyonda dondurulmus (player_id, position) listesini saha cizimi icin oyuncu kartina cevirir."""
    if not saved_pairs:
        return current_lu.get("starters") or []
    by_id = {
        r["player_id"]: dict(r)
        for r in (current_lu.get("starters") or []) + (current_lu.get("subs") or [])
    }
    missing_ids = [int(x[0]) for x in saved_pairs if int(x[0]) not in by_id]
    if missing_ids:
        ph = ",".join("?" * len(missing_ids))
        for r in conn.execute(
            f"SELECT id, api_id, name, position FROM players WHERE id IN ({ph})", missing_ids
        ):
            by_id[r["id"]] = {
                "player_id": r["id"],
                "api_id": r["api_id"],
                "name": r["name"],
                "position": r["position"],
                "grid": None,
                "number": None,
            }
    out = []
    for pair in saved_pairs:
        pid, pos = int(pair[0]), pair[1]
        base = by_id.get(pid, {"player_id": pid, "api_id": None, "name": f"Oyuncu {pid}"})
        out.append({**base, "position": pos or base.get("position")})
    return out


def lineups(res: dict):
    before = res["kickoff_utc"]
    xi = {}
    saved_lu = res.get("lineup") or {}
    saved_xi = saved_lu.get("xi") or {}
    saved_sources = saved_lu.get("sources") or {}
    stale_lineup = False
    for side in ("home", "away"):
        team = res[side]
        lu = lineup_for(conn, team["id"], before, res.get("match_id"))
        tried = st.session_state.setdefault("lineup_tried", set())
        if lu["source"] is None and team["id"] not in tried:
            tried.add(team["id"])  # oturumda bir kez dene (1 istek, onbellekli)
            with st.spinner(f"{team['name']}: son maç kadrosu API-Football'dan çekiliyor…"):
                got = fetch_recent_lineup(conn, ApiFootball(conn), team["id"], before)
            if got:
                lu = lineup_for(conn, team["id"], before, res.get("match_id"))
        if saved_xi.get(side):
            cur_ids = [r["player_id"] for r in lu.get("starters") or []]
            sav_ids = [int(x[0]) for x in saved_xi[side]]
            if cur_ids and set(cur_ids) != set(sav_ids) and saved_sources.get(side) != "Seçilen 11":
                stale_lineup = True
            lu = {
                **lu,
                "starters": _hydrate_xi(saved_xi[side], lu, team["id"]),
                "source": saved_sources.get(side) or lu["source"],
            }
        xi[side] = lu
    if stale_lineup:
        r1, r2 = st.columns([5, 2], vertical_alignment="center")
        r1.info(
            "Veritabanında bu maç için daha güncel bir ilk 11 var; saha ve model şeffaflığı bu "
            "simülasyonun üretildiği 11'i tutarlı biçimde gösteriyor."
        )
        if r2.button("Güncel kadroyla yenile", key=f"refresh_lu_{res.get('id')}", width="stretch"):
            with st.spinner("Güncel kadroyla yeniden hesaplanıyor…"):
                fresh = service.run(
                    conn,
                    res["home"]["id"],
                    res["away"]["id"],
                    res["match_type"],
                    res["kickoff_utc"],
                    res.get("match_id"),
                )
            open_sim(fresh["id"])
            st.rerun()
    c1, c2 = st.columns(2)
    for col, side in ((c1, "home"), (c2, "away")):
        lu = xi[side]
        label = lu["source"] or "Kadro yok"
        form = f" · {lu['formation']}" if lu["formation"] else ""
        col.html(
            f'<div class="ms-muted"><b>{html.escape(res[side]["name"])}</b> — {label}{form}. '
            f"{html.escape(lu['note'])}</div>"
        )
    if not (xi["home"]["starters"] or xi["away"]["starters"]):
        st.info(
            "İki takım için de kadro verisi yok; tahmin takım güçlerinden yapıldı (Kademe C/M). "
            "Toplayıcı maçtan 45 dakika önce resmi 11'i kaydeder; API anahtarı varsa son maç kadrosu "
            "da otomatik çekilir."
        )
        return xi
    st.html(ui.pitch(xi["home"]["starters"], xi["away"]["starters"]))
    with st.expander("Yedekler"):
        c1, c2 = st.columns(2)
        for col, side in ((c1, "home"), (c2, "away")):
            subs = xi[side]["subs"]
            col.write(", ".join(f"{s['number'] or ''} {s['name']}".strip() for s in subs) or "—")
    return xi


def _default_slots(slots: list[dict], starters: list[dict], squad: dict[int, dict]) -> list[int | None]:
    """Mevcut 11'i yuvalara yerlestir: once ayni mevki, kalanlar bos yuvalara."""
    left = [r["player_id"] for r in starters if r["player_id"] in squad]
    out: list[int | None] = []
    for sl in slots:
        pid = next((p for p in left if squad[p]["position"] == sl["position"]), None)
        if pid is not None:
            left.remove(pid)
        out.append(pid)
    return [p if p is not None else (left.pop(0) if left else None) for p in out]


def _paste_box(key: str, team: dict, squad: list[dict], slots: list[dict]):
    text = st.text_area(
        "Metinden 11 yapıştır",
        key=f"paste_{key}",
        height=110,
        placeholder="Her satıra ya da virgülle ayrılmış 11 isim (forma numarası olabilir)",
    )
    if not (text.strip() and st.button("İsimleri eşleştir", key=f"match_{key}")):
        rows = st.session_state.get(f"matched_{key}")
    else:
        rows = st.session_state[f"matched_{key}"] = le.match_text(text, squad)
    if not rows:
        return
    label = {"ok": "✅ eşleşti", "belirsiz": "⚠️ belirsiz", "yok": "❌ bulunamadı"}
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Yazılan": r["input"],
                    "Kadrodaki oyuncu": r["player"]["name"] if r["player"] else "—",
                    "Durum": label[r["status"]],
                    "Olası": ", ".join(p["name"] for p in r["options"]) if r["status"] != "ok" else "",
                }
                for r in rows
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    ok = [r["player"] for r in rows if r["status"] == "ok"]
    if len(ok) < len(rows):
        st.caption("Belirsiz ve bulunamayan isimler tahminle doldurulmaz; onları açılır listeden seçin.")
    if ok and st.button(f"{len(ok)} eşleşmeyi onayla ve kadroya yerleştir", key=f"apply_{key}"):
        squad_by = {p["player_id"]: p for p in squad}
        picks = _default_slots(slots, [{"player_id": p["player_id"]} for p in ok], squad_by)
        st.session_state[f"pending_{key}"] = picks  # widget degerleri bir sonraki calismada yazilir
        st.session_state.pop(f"matched_{key}", None)
        st.rerun()


def lineup_editor(res: dict, xi: dict):
    """Dizilis + mevki acilir listeleri; analitik sonuc aninda, once/sonra (Bolum 8, Faz 3)."""
    with st.expander("✏️ Kadroyu düzenle (diziliş, oyuncu seçimi, metinden 11)"):
        chosen, ok_all = {}, True
        cols = st.columns(2)
        for col, side in zip(cols, ("home", "away"), strict=True):
            team, key = res[side], f"{res.get('id')}_{side}"
            with col:
                st.markdown(f"**{html.escape(team['name'])}**")
                squad = le.squad(conn, team["id"])
                if len(squad) < 11:
                    st.caption("Bu takımın oyuncu listesi yok; kadro düzenlenemez (tahmin takım gücünden).")
                    ok_all = False
                    continue
                squad_by = {p["player_id"]: p for p in squad}
                cur = xi.get(side, {}).get("formation")
                form = st.selectbox(
                    "Diziliş",
                    le.FORMATIONS,
                    index=le.FORMATIONS.index(cur) if cur in le.FORMATIONS else 0,
                    key=f"form_{key}",
                )
                slots = le.slots(form)
                defaults = _default_slots(slots, xi.get(side, {}).get("starters", []), squad_by)
                for i, pid in enumerate(st.session_state.pop(f"pending_{key}", None) or []):
                    st.session_state[f"slot_{key}_{i}"] = pid
                picks = []
                for i, sl in enumerate(slots):
                    k = f"slot_{key}_{i}"
                    if k not in st.session_state:
                        st.session_state[k] = defaults[i]
                    # once ayni mevkidekiler, sonra digerleri (devsirme mevki serbest)
                    opts = [None] + sorted(
                        squad_by,
                        key=lambda p, sl=sl: (squad_by[p]["position"] != sl["position"], squad_by[p]["name"]),
                    )
                    pid = st.selectbox(
                        le.ROW_NAMES[sl["position"]],
                        opts,
                        key=k,
                        format_func=lambda p, squad_by=squad_by: (
                            "— seç —" if p is None else f"{squad_by[p]['name']} ({squad_by[p]['position']})"
                        ),
                    )
                    picks.append(squad_by.get(pid) if pid is not None else None)
                _paste_box(key, team, squad, slots)
                errors, warnings = le.check(picks, _unavailable(res.get("match_id"), team["id"]))
                for e in errors:
                    st.error(e)
                for w in warnings:
                    st.warning(w)
                ok_all &= not errors
                chosen[side] = [
                    {**p, "grid": sl["grid"], "number": None} for p, sl in zip(picks, slots, strict=True) if p
                ]
        if not ok_all or len(chosen) < 2:
            return None
        st.html(ui.pitch(chosen["home"], chosen["away"]))
        xis = {s: [(p["player_id"], p["position"]) for p in chosen[s]] for s in chosen}
        new = service.run(
            conn,
            res["home"]["id"],
            res["away"]["id"],
            res["match_type"],
            res["kickoff_utc"],
            res.get("match_id"),
            save=False,
            xis=xis,
        )
        b, n = res["markets"]["1x2"], new["markets"]["1x2"]
        st.markdown(
            "**Seçilen 11 ile:** "
            + " · ".join(
                f"{lab} {ui.pct(b[k])} → **{ui.pct(n[k])}**"
                for k, lab in (("1", "1"), ("X", "X"), ("2", "2"))
            )
        )
        if not new["lineup"]["applied"]:
            st.caption(
                "Kadro katmanı henüz kalibre edilmediği için seçilen 11 olasılıkları değiştirmiyor; "
                "geçmiş maçların oyuncu verisi biriktikçe açılır (Model şeffaflığı sekmesine bakın)."
            )
        if st.button("Bu 11 ile kaydet", type="primary"):
            saved = service.run(
                conn,
                res["home"]["id"],
                res["away"]["id"],
                res["match_type"],
                res["kickoff_utc"],
                res.get("match_id"),
                xis=xis,
            )
            open_sim(saved["id"])
            st.rerun()


def _unavailable(match_id, team_id) -> dict[int, str]:
    if match_id is None:
        return {}
    rows = conn.execute(
        "SELECT player_id, reason FROM unavailable WHERE match_id = ? AND team_id = ?", (match_id, team_id)
    ).fetchall()
    return {r[0]: r[1] for r in rows}


@st.cache_data(max_entries=200)
def ranges(key: str) -> dict:
    return service.prob_ranges(json.loads(key))


def market_box(res: dict) -> None:
    """Piyasanin (bahis oranlarindan, marji arindirilmis) olasiligi modelin yaninda."""
    mk = service.market_probs(conn, res.get("match_id"))
    if not mk:
        return
    k = res["markets"]
    rows = [
        (lab, model, market)
        for lab, model, market in zip(
            ("1", "X", "2"), (k["1x2"]["1"], k["1x2"]["X"], k["1x2"]["2"]), mk["1x2"], strict=True
        )
    ]
    if "ou" in mk:
        rows.append(("2.5 Üst", k["over_under"]["2.5"]["ust"], mk["ou"][0]))
    src = "Pinnacle" if mk["bookmaker"] == "Pinnacle" else "bahisçi ortalaması"
    st.markdown(f"**Piyasa ile karşılaştırma** ({src}, {ui.local_time(mk['captured_utc'])})")
    import altair as alt

    c_tbl, c_cht = st.columns([3, 3])
    c_tbl.dataframe(
        pd.DataFrame(
            [
                {
                    "Seçenek": lab,
                    "Model": ui.pct(m),
                    "Piyasa": ui.pct(p),
                    "Fark (puan)": f"{(m - p) * 100:+.1f}".replace(".", ","),
                }
                for lab, m, p in rows
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    chart_df = pd.DataFrame(
        [
            {"Seçenek": lab, "Kaynak": "Model", "Olasılık": m}
            for lab, m, _ in rows
        ]
        + [
            {"Seçenek": lab, "Kaynak": "Piyasa", "Olasılık": p}
            for lab, _, p in rows
        ]
    )
    c_cht.altair_chart(
        alt.Chart(chart_df)
        .mark_bar()
        .encode(
            x=alt.X("Seçenek:N", sort=[r[0] for r in rows], axis=alt.Axis(labelAngle=0), title=None),
            xOffset="Kaynak:N",
            y=alt.Y("Olasılık:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]), title=None),
            color=alt.Color("Kaynak:N", scale=alt.Scale(range=["#1f8a5b", "#3c7dd9"])),
            tooltip=["Seçenek", "Kaynak", alt.Tooltip("Olasılık:Q", format=".1%")],
        )
        .properties(height=210),
        width="stretch",
    )
    st.caption(
        "Piyasa olasılığı bahis oranlarından, bahisçi payı Shin yöntemiyle çıkarılarak hesaplanır. Geçmiş "
        "ölçümlerde piyasa modelden biraz daha isabetli; büyük bir fark çoğu zaman modelin bilmediği bir "
        "bilgiye (sakatlık, rotasyon, transfer) işaret eder, fırsat anlamına gelmez. " + ui.DISCLAIMER
    )


def summary_tab(res: dict):
    k = res["markets"]
    x = k["1x2"]
    st.html(ui.prob_bar(x["1"], x["X"], x["2"]))
    c = st.columns(3)
    for col, key, name in zip(
        c, ("1", "X", "2"), (res["home"]["name"], "Beraberlik", res["away"]["name"]), strict=True
    ):
        col.html(ui.stat_card(name, ui.pct(x[key]), f"adil oran {ui.odds(x[key])}"))
    c = st.columns(3)
    c[0].html(
        ui.stat_card(
            "2.5 Üst",
            ui.pct(k["over_under"]["2.5"]["ust"]),
            f"adil oran {ui.odds(k['over_under']['2.5']['ust'])}",
        )
    )
    c[1].html(ui.stat_card("KG Var", ui.pct(k["btts"]["var"]), f"adil oran {ui.odds(k['btts']['var'])}"))
    eh, ea = k["exp_goals"]
    c[2].html(ui.stat_card("Beklenen skor", f"{eh:.2f} – {ea:.2f}".replace(".", ","), "beklenen gol"))
    rg = ranges(json.dumps({k: res[k] for k in ("lambda_home", "lambda_away", "rho", "seed", "tiers")}))
    labels = (("1", "1"), ("X", "X"), ("2", "2"), ("ust25", "2.5 Üst"), ("kg", "KG Var"))
    st.caption(
        "**Belirsizlik (%80 aralık):** "
        + " · ".join(f"{lab} {ui.pct(rg[key][0], 0)}–{ui.pct(rg[key][1], 0)[1:]}" for key, lab in labels)
        + ". Veri ne kadar azsa aralık o kadar geniş; tek sayı modelin en iyi tahminidir."
    )
    market_box(res)
    if res.get("knockout"):
        ko = res["knockout"]
        st.info(
            f"**Tur atlama:** {res['home']['name']} {ui.pct(ko['advance_home'])} · "
            f"{res['away']['name']} {ui.pct(1 - ko['advance_home'])} "
            f"(uzatmaya kalma {ui.pct(ko['extra_time'])}, penaltılar {ui.pct(ko['penalties'])})"
        )
    st.markdown("**En olası skorlar**")
    top = k["top_scores"][:5]
    cols = st.columns(len(top))
    for col, (i, j, p) in zip(cols, top, strict=True):
        col.html(ui.stat_card(f"{i}-{j}", ui.pct(p), f"adil oran {ui.odds(p)}"))
    st.caption(
        "Tek bir skorun olasılığı düşüktür: en olası skor bile genellikle 10 maçtan yalnızca 1'inde çıkar. "
        "Bütün skorlar *Derin analiz* sekmesinde."
    )
    st.markdown("**Olasılık katmanları**")
    lay = ui.layers(k)
    cols = st.columns(len(lay))
    for col, (name, items) in zip(cols, lay.items(), strict=True):
        with col.container(border=True):
            st.markdown(f"**{name}**")
            for m, p in sorted(items, key=lambda t: -t[1]):
                st.markdown(f"{m}: **{ui.pct(p)}** · {ui.odds(p)}")
    st.caption("%75 olasılık, 4 maçtan 1'inde kaybetmek demektir. " + ui.DISCLAIMER)


def deep_tab(res: dict):
    k = res["markets"]
    h, a = res["home"]["name"], res["away"]["name"]
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("**Skor olasılıkları**")
        st.altair_chart(ui.heatmap(res["matrix"], h, a), width="stretch")
    with c2:
        st.markdown("**En olası 10 skor**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Skor": f"{i}-{j}", "Olasılık": ui.pct(p), "Adil oran": ui.odds(p)}
                    for i, j, p in k["top_scores"]
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Gol dağılımı**")
        g = pd.DataFrame(
            {
                "Gol": [str(i) if i < 6 else "6+" for i in range(7)],
                h: list(k["home_goals"][:6]) + [sum(k["home_goals"][6:])],
                a: list(k["away_goals"][:6]) + [sum(k["away_goals"][6:])],
            }
        )
        st.bar_chart(g.set_index("Gol"), stack=False, height=240)
    with c2:
        st.markdown("**Alt / Üst**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Çizgi": f"{t}.5", "Alt": ui.pct(v["alt"]), "Üst": ui.pct(v["ust"])}
                    for t, v in enumerate(k["over_under"].values())
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        dc = k["double_chance"]
        st.markdown(f"**Çifte şans** · 1X {ui.pct(dc['1X'])} · 12 {ui.pct(dc['12'])} · X2 {ui.pct(dc['X2'])}")
    st.markdown("**İlk yarı / maç sonucu**")
    ht = res["ht_ft"]
    st.dataframe(
        pd.DataFrame(
            [[ui.pct(ht[f"{i}/{j}"]) for j in "1X2"] for i in "1X2"],
            index=["İY 1", "İY X", "İY 2"],
            columns=["MS 1", "MS X", "MS 2"],
        ),
        width="stretch",
    )
    st.caption("İlk yarı/maç sonucu yarıların bağımsız olduğu varsayımıyla hesaplanır. " + ui.DISCLAIMER)


def transparency_tab(res: dict):
    st.markdown(f"**Yöntem:** {res['method']} · model sürümü {res['model_version']} · tohum {res['seed']}")
    c1, c2 = st.columns(2)
    for col, side in ((c1, "home"), (c2, "away")):
        with col:
            lam = res[f"lambda_{side}"]
            st.markdown(f"**{res[side]['name']}** — beklenen gol **{lam:.2f}**".replace(".", ","))
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Katkı": n, "Gol": f"{v:+.2f}".replace(".", ",")}
                        for n, v in res["contributions"][side]
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
            t, why = res["tiers"][side]
            st.html(f"{ui.badge(t, why)} <span class='ms-muted'>{html.escape(why)}</span>")
    st.markdown(f"Düşük skor düzeltmesi (ρ): {res['rho']:+.3f}".replace(".", ","))
    lu = res.get("lineup")
    if lu:
        src = " · ".join(
            f"{res[s]['name']}: {lu['sources'][s] or 'kadro verisi yok'}" for s in ("home", "away")
        )
        st.markdown(f"**Kullanılan 11:** {src}")
        if not lu["applied"]:
            st.caption(
                "Kadro katmanı bu tahminde etkisiz: katsayılar geçmiş maçların oyuncu verisiyle ölçülür ve "
                "ancak ayrı bir test sezonunda skoru iyileştirirse açılır. Oyuncu verisi biriktikçe "
                "`matchsim calibrate-lineup` ile yeniden ölçülür."
            )
    exp = service.lineup_explanation(conn, res)
    if exp and any(exp[s].get("players") for s in ("home", "away")):
        with st.expander("🔍 Bu 11 olasılığı neden değiştirdi? (Oyuncu oyuncu katkı)"):
            e1, e2 = st.columns(2)
            for ecol, side in ((e1, "home"), (e2, "away")):
                ecol.markdown(f"**{html.escape(res[side]['name'])}**")
                pl_rows = exp[side].get("players") or []
                if not pl_rows:
                    ecol.caption("Kadro oyuncu verisi yok.")
                    continue
                ecol.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Oyuncu": r["name"],
                                "Mevki": ui.pos_label(r["position"]),
                                "Puan": r["rating"],
                                "Mevki farkı": r["diff_pos"],
                                "λ katkısı": r["impact"],
                            }
                            for r in pl_rows
                        ]
                    ),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Puan": st.column_config.NumberColumn(format="%.2f"),
                        "Mevki farkı": st.column_config.NumberColumn(format="%+.2f"),
                        "λ katkısı": st.column_config.NumberColumn(format="%+.3f"),
                    },
                )
    if res["notes"]:
        st.markdown("**Eksik veri ve nedenleri**")
        for n in res["notes"]:
            st.markdown(f"- {n}")


def dynamic_tab(res: dict):
    n = config.settings()["simulation"]["n_match"]
    st.write(
        f"Dakika dakika {ui.fmt_int(n)} maç oynatılır: skor durumu (geride olan takım baskı kurar). "
        "Kırmızı kart ve veri kademesine göre beklenen gol belirsizliği de simülasyona dahildir."
    )
    if st.button("Dinamik simülasyonu çalıştır", type="primary"):
        bar = st.progress(0.0, text="Simüle ediliyor…")
        service.monte_carlo(
            conn, res, progress=lambda f: bar.progress(f, text=f"Simüle ediliyor… {ui.pct(f, 0)}")
        )
        bar.empty()
    if res.get("mc"):
        mc, an = res["mc"]["markets"], res["markets"]
        rows = [("1", "1x2", "1"), ("X", "1x2", "X"), ("2", "1x2", "2")]
        df = pd.DataFrame(
            [
                {"Pazar": f"MS {lab}", "Analitik": ui.pct(an[g][key]), "Dinamik": ui.pct(mc[g][key])}
                for lab, g, key in rows
            ]
            + [
                {
                    "Pazar": "2.5 Üst",
                    "Analitik": ui.pct(an["over_under"]["2.5"]["ust"]),
                    "Dinamik": ui.pct(mc["over_under"]["2.5"]["ust"]),
                },
                {
                    "Pazar": "KG Var",
                    "Analitik": ui.pct(an["btts"]["var"]),
                    "Dinamik": ui.pct(mc["btts"]["var"]),
                },
            ]
        )
        n_mc = res["mc"]["n"]
        probs = [mc[g][key] for _, g, key in rows] + [mc["over_under"]["2.5"]["ust"], mc["btts"]["var"]]
        df["Hata payı (%95)"] = [
            f"±{1.96 * (p * (1 - p) / n_mc) ** 0.5 * 100:.1f} puan".replace(".", ",") for p in probs
        ]
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption(
            f"{n_mc:,} simülasyon. ".replace(",", ".")
            + "Hata payı yalnızca simülasyon sayısından gelen gürültüdür; modelin kendi belirsizliği "
            "Özet'teki aralıktadır. Analitik ile dinamik arasındaki fark skor durumu, kırmızı kart ve "
            "belirsizlik etkilerinden gelir. " + ui.DISCLAIMER
        )


COUPON_GROUPS = {
    "Maç sonucu": {
        "MS 1": lambda i, j: i > j,
        "MS X": lambda i, j: i == j,
        "MS 2": lambda i, j: i < j,
    },
    "Çifte şans": {
        "1X": lambda i, j: i >= j,
        "X2": lambda i, j: i <= j,
        "12": lambda i, j: i != j,
    },
    "Alt / Üst": {
        f"{line} {side}": (lambda i, j, t=t: i + j > t) if side == "Üst" else (lambda i, j, t=t: i + j < t)
        for t, line in ((0.5, "0.5"), (1.5, "1.5"), (2.5, "2.5"), (3.5, "3.5"), (4.5, "4.5"))
        for side in ("Alt", "Üst")
    },
    "Karşılıklı gol": {
        "KG Var": lambda i, j: (i > 0) & (j > 0),
        "KG Yok": lambda i, j: (i == 0) | (j == 0),
    },
}


def coupon_options(res: dict) -> dict[str, dict]:
    """Grup -> {secenek: skor matrisinde maske}; kesin skor icin en olasi skorlar."""
    import numpy as np

    m = np.array(res["matrix"])
    i, j = np.indices(m.shape)
    groups = {g: {k: f(i, j) for k, f in opts.items()} for g, opts in COUPON_GROUPS.items()}
    groups["Kesin skor"] = {f"Skor {a}-{b}": (i == a) & (j == b) for a, b, _ in res["markets"]["top_scores"]}
    return groups


def coupon_box(res: dict):
    """Ayni mactaki secenekler skor matrisinden ortak hesaplanir; farkli maclar carpilir (mac bazli tekil)."""
    import numpy as np

    m = np.array(res["matrix"])
    groups = coupon_options(res)
    masks = {k: v for g in groups.values() for k, v in g.items()}
    coupon = st.session_state.setdefault("coupon", {})
    mkey = service.coupon_match_key(res)
    # Eski sim_id anahtarli giris varsa kanonik mac anahtarina tasi (ayni mac kendisiyle carpilmasin)
    if res["id"] in coupon and mkey not in coupon:
        coupon[mkey] = coupon.pop(res["id"])
    saved = coupon.get(mkey, {}).get("picks", [])
    label = f"{res['home']['name']} – {res['away']['name']}"
    with st.expander("🎫 Kupon olasılığı hesapla", expanded=bool(coupon)):
        st.caption(
            f"Bu maçtan ({label}) seçenek ekleyin; her seçeneğin yanında modelin olasılığı yazar. "
            "MS 1 ev sahibi, MS 2 deplasman takımıdır. Aynı maça yeni seçim eklendiğinde önceki seçim "
            "güncellenir (kendisiyle çarpılmaz)."
        )
        picks = []
        for g, opts in groups.items():
            picks += st.pills(
                g,
                list(opts),
                format_func=lambda k: f"{k} · {ui.pct(float(m[masks[k]].sum()), 0)}",
                selection_mode="multi",
                default=[k for k in saved if k in opts],
                key=f"cp_{mkey}_{g}",
            )
        if picks:
            mask = np.logical_and.reduce([masks[k] for k in picks])
            coupon[mkey] = {
                "match_key": mkey,
                "match_id": res.get("match_id"),
                "sim_id": res.get("id"),
                "picks": picks,
                "p": float(m[mask].sum()),
                "label": label,
            }
        else:
            coupon.pop(mkey, None)
        if not coupon:
            return
        st.divider()
        st.markdown("**Kuponunuz**")
        total = 1.0
        for sid, v in list(coupon.items()):
            c1, c2, c3 = st.columns([6, 2, 1], vertical_alignment="center")
            v_lbl = v.get("label") or v.get("match") or "Maç"
            v_picks = ", ".join(v.get("picks") or ([v["pick"]] if v.get("pick") else []))
            c1.markdown(f"**{html.escape(v_lbl)}**  \n{v_picks}")
            c2.markdown(f"{ui.pct(v['p'])} · adil oran {ui.odds(v['p'])}")
            if c3.button("✕", key=f"cp_del_{sid}", help="Bu maçı kupondan çıkar"):
                coupon.pop(sid)
                for g in COUPON_GROUPS.keys() | {"Kesin skor"}:
                    st.session_state.pop(f"cp_{sid}_{g}", None)
                st.rerun()
            total *= v["p"]
        if any(v["p"] < 1e-9 for v in coupon.values()):
            st.warning("Bir maçtaki seçenekler birlikte gerçekleşemez (ör. MS 1 ve MS 2); olasılık sıfır.")
        c1, c2, c3 = st.columns(3)
        c1.html(ui.stat_card("Maç sayısı", ui.fmt_int(len(coupon)), "tekil maç"))
        c2.html(ui.stat_card("Hepsinin tutma olasılığı", ui.pct(total), "bağımsız bileşik"))
        c3.html(ui.stat_card("Adil kupon oranı", ui.odds(total), "marjsız karşılık"))
        st.caption(
            "Aynı maçtaki seçenekler skor dağılımından birlikte hesaplanır (bağımsız sayılıp çarpılmaz); "
            "farklı maçlar bağımsız kabul edilip çarpılır. Örnek: dört tane %75'lik seçeneğin hepsinin "
            "tutma olasılığı yaklaşık %32'dir. Başka maç eklemek için o maçı açın. " + ui.DISCLAIMER
        )
        if st.button("Kuponu temizle"):
            for sid in list(coupon):
                for g in COUPON_GROUPS.keys() | {"Kesin skor"}:
                    st.session_state.pop(f"cp_{sid}_{g}", None)
            coupon.clear()
            st.rerun()


def scenario_box(res: dict) -> dict:
    """Senaryo kaydiricilari: analitik sonuc aninda yeniden hesaplanir, once/sonra gosterilir."""
    with st.expander("🎚️ Senaryo: takım gücünü değiştir (eksik oyuncu, yorgunluk, motivasyon…)"):
        c1, c2 = st.columns(2)
        vals = {}
        for col, side in ((c1, "home"), (c2, "away")):
            col.markdown(f"**{html.escape(res[side]['name'])}**")
            vals[f"att_{side}"] = col.slider(
                "Hücum", -30, 30, 0, 5, format="%d%%", key=f"att_{side}_{res['id']}"
            )
            vals[f"def_{side}"] = col.slider(
                "Savunma", -30, 30, 0, 5, format="%d%%", key=f"def_{side}_{res['id']}"
            )
        if not any(vals.values()):
            st.caption("Kaydırıcılar sıfırdayken modelin kendi tahmini gösterilir.")
            return res
    new = service.scenario(res, *(vals[k] / 100 for k in ("att_home", "def_home", "att_away", "def_away")))
    b, n = res["markets"]["1x2"], new["markets"]["1x2"]
    st.warning(
        "**Senaryo** (modelin tahmini değil): "
        + " · ".join(
            f"{lab} {ui.pct(b[k])} → **{ui.pct(n[k])}**" for k, lab in (("1", "1"), ("X", "X"), ("2", "2"))
        )
    )
    return new


FORM_COLOR = {"G": "#15803d", "B": "#6b7280", "M": "#b91c1c"}


def form_row(res: dict):
    """Iki takimin son 5 maci: model bunlari zaman agirligiyla zaten kullanir; burada gorunur kilinir."""
    cols = st.columns(2)
    for col, side in zip(cols, ("home", "away"), strict=True):
        games = service.team_form(conn, res[side]["id"], res["kickoff_utc"])
        if not games:
            continue
        chips = "".join(
            f'<span title="{g["date"]} · {"ev" if g["home"] else "dep"} · {html.escape(g["opponent"])} '
            f'{g["gf"]}-{g["ga"]} · {html.escape(g["league"] or "")}" style="display:inline-block;width:22px;'
            f"height:22px;line-height:22px;margin:0 2px;border-radius:4px;color:#fff;text-align:center;"
            f'font-size:0.75rem;font-weight:700;background:{FORM_COLOR[g["result"]]}">{g["result"]}</span>'
            for g in reversed(games)
        )
        col.html(
            f'<div style="text-align:center"><span class="ms-muted">Son {len(games)} maç (soldan sağa '
            f"eskiden yeniye; üzerine gelince ayrıntı)</span><br>{chips}</div>"
        )


def match_screen(sim_id: int):
    res = service.load(conn, sim_id)
    if res is None:
        close_sim()
        st.rerun()
    if st.button("← Maçlara dön"):
        close_sim()
        st.rerun()
    h, a = res["home"], res["away"]
    c1, c2, c3 = st.columns([4, 2, 4], vertical_alignment="center")
    c1.html(
        f'<div class="ms-big">{ui.logo(h)}<div>{html.escape(h["name"])}</div>'
        f"{ui.badge(*res['tiers']['home'])}</div>"
    )
    eh, ea = res["markets"]["exp_goals"]
    c2.html(
        f'<div class="ms-big"><div class="ms-muted">{service.MATCH_TYPES[res["match_type"]]}</div>'
        f'<div style="font-size:2rem">{eh:.1f} – {ea:.1f}</div>'.replace(".", ",")
        + f'<div class="ms-muted">beklenen gol · {ui.local_time(res["kickoff_utc"])}</div></div>'
    )
    c3.html(
        f'<div class="ms-big">{ui.logo(a)}<div>{html.escape(a["name"])}</div>'
        f"{ui.badge(*res['tiers']['away'])}</div>"
    )
    rv = service.match_review(conn, res)
    if rv:
        with st.container(border=True):
            st.markdown(f"**Maç bitti: {rv['score'][0]} – {rv['score'][1]}.** Tahminle karşılaştırma:")
            for line in rv["lines"]:
                st.markdown(f"- {line}")
    form_row(res)
    if res["notes"]:
        st.warning("**Eksik veri:** " + " ".join(res["notes"]), icon="ℹ️")
    lineup_editor(res, lineups(res))
    res = scenario_box(res)
    tabs = st.tabs(["Özet", "Derin analiz", "Model şeffaflığı", "Dinamik simülasyon"])
    with tabs[0]:
        summary_tab(res)
    with tabs[1]:
        deep_tab(res)
    with tabs[2]:
        transparency_tab(res)
    with tabs[3]:
        dynamic_tab(res)
    preview_box(res)
    coupon_box(res)


def preview_box(res: dict):
    with st.expander("📝 Maç önü analizi"):
        pv = res.get("preview")
        if st.button("Yazıyı oluştur" if not pv else "Yeniden oluştur", key=f"pv_{res.get('id')}"):
            with st.spinner("Yazı hazırlanıyor…"):
                pv = service.write_preview(conn, res)["preview"]
        if not pv:
            st.caption(
                "Takımların formu, gol ve xG eğilimi, lig sırası, eksikler ve kilit oyuncular üzerinden "
                "yorum. "
                "Ayarlar'da dil modeli seçiliyse analizi o yazar; yazdığı her sayı veriyle karşılaştırılır, "
                "uyuşmazsa şablon metin kullanılır."
            )
            return
        st.markdown(pv["text"])
        st.caption(f"Kaynak: {pv['source']}" + (f" · {pv['note']}" if pv.get("note") else ""))
        st.download_button(
            "Yazıyı indir (Markdown)",
            pv["text"],
            file_name=f"mac-onu-{res['home']['name']}-{res['away']['name']}.md",
            mime="text/markdown",
            key=f"pv_dl_{res.get('id')}",
        )


sim = st.session_state.get("sim") or (
    int(st.query_params["sim"]) if st.query_params.get("sim", "").isdigit() else None
)
if sim:
    match_screen(sim)
else:
    home_screen()
