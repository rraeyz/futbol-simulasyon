"""Kadro editoru bileseni: dizilis, mevki secimi, metinden 11 yapistirma ve tek tik hizli senaryolar."""

import html

import pandas as pd
import streamlit as st
import ui

from matchsim import service
from matchsim.features import lineup_editor as le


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


def _swap_positions(
    cur_pids: list[int | None],
    slots: list[dict],
    squad: list[dict],
    target_positions: tuple[str, ...],
    count: int = 1,
) -> list[int | None]:
    """Secili mevkilerdeki ilk `count` oyuncuyu kadrodaki 11 disi en uygun yedekle degistirir."""
    updated = list(cur_pids)
    used = {p for p in updated if p is not None}
    swapped = 0
    for idx, sl in enumerate(slots):
        if swapped >= count:
            break
        if sl["position"] not in target_positions:
            continue
        sub = next(
            (p["player_id"] for p in squad if p["player_id"] not in used and p["position"] == sl["position"]),
            None,
        )
        if sub is None:
            sub = next((p["player_id"] for p in squad if p["player_id"] not in used), None)
        if sub is not None:
            used.add(sub)
            updated[idx] = sub
            swapped += 1
    return updated


def _paste_box(key: str, team: dict, squad: list[dict], slots: list[dict]) -> None:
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
        st.session_state[f"pending_{key}"] = picks
        st.session_state.pop(f"matched_{key}", None)
        st.rerun()


def _select_slot(key, index, picks):
    marker = f"board_{key}"
    first = st.session_state.pop(marker, None)
    if first is None:
        st.session_state[marker] = index
    elif first != index:
        st.session_state[f"undo_{key}"] = picks.copy()
        updated = picks.copy()
        updated[first], updated[index] = updated[index], updated[first]
        st.session_state[f"pending_{key}"] = updated


def _board(key, slots, picks, squad):
    selected = st.session_state.get(f"board_{key}")
    lines = {}
    for i, slot in enumerate(slots):
        lines.setdefault(slot["grid"].split(":")[0], []).append(i)
    with st.container(key=f"pitchboard_{key}"):
        for row in reversed(lines.values()):
            cols = st.columns(len(row))
            for col, i in zip(cols, row, strict=True):
                name = squad.get(picks[i], {}).get("name") or ui.pos_label(slots[i]["position"])
                col.button(
                    (f"{squad[picks[i]]['number']} " if squad.get(picks[i], {}).get("number") else "")
                    + name.split()[-1],
                    key=f"pitch_{key}_{i}",
                    help=name,
                    width="stretch",
                    type="primary" if i == selected else "secondary",
                    on_click=_select_slot,
                    args=(key, i, picks),
                )
    if f"undo_{key}" in st.session_state and st.button("Son tahta hamlesini geri al", key=f"restore_{key}"):
        st.session_state[f"pending_{key}"] = st.session_state.pop(f"undo_{key}")
        st.session_state.pop(f"board_{key}", None)
        st.rerun()
    if selected is None:
        st.caption("Yer değiştirmek için sahada iki mevki seç. Yalnızca yer değişimi tahmini etkilemez.")
    else:
        name = squad.get(picks[selected], {}).get("name") or "Boş mevki"
        st.caption(f"{name} seçildi. Başka bir mevki seç veya iptal için tekrar dokun.")
        bench = [pid for pid in squad if pid not in picks]
        bench.sort(
            key=lambda pid: (squad[pid]["position"] != slots[selected]["position"], squad[pid]["name"])
        )
        if bench:
            sub = st.selectbox(
                "Yedekten oyuncu seç",
                bench,
                index=None,
                key=f"sub_{key}_{selected}",
                format_func=lambda pid: f"{squad[pid]['name']} · {ui.pos_label(squad[pid]['position'])}",
            )
            if st.button("Oyuncuyu değiştir", key=f"sub_in_{key}", disabled=sub is None):
                updated = picks.copy()
                updated[selected] = sub
                st.session_state[f"undo_{key}"] = picks.copy()
                st.session_state[f"pending_{key}"] = updated
                st.session_state.pop(f"board_{key}", None)
                st.rerun()


def lineup_editor(conn, res: dict, xi: dict, unavailable_fn, open_sim_fn):
    """Dizilis + mevki acilir listeleri + hizli senaryo dugmeleri + tek tik yeniden simulasyon."""
    with st.expander("✏️ Kadroyu düzenle (diziliş, hızlı senaryolar, metinden 11)"):
        chosen, ok_all = {}, True
        cols = st.columns(2)
        for col, side in zip(cols, ("home", "away"), strict=True):
            team, key = res[side], f"{res.get('id')}_{side}"
            with col:
                h_col, chk_col = st.columns([3, 2], vertical_alignment="center")
                h_col.markdown(f"**{html.escape(team['name'])}**")
                show_former = chk_col.checkbox(
                    "Eski oyuncuları göster",
                    value=False,
                    key=f"former_{key}",
                    help=(
                        "Varsayılan olarak son 120 günde bu takımda süre/kadro almış aktif oyuncular"
                        " listelenir."
                    ),
                )
                squad = le.squad(
                    conn,
                    team["id"],
                    active_days=120,
                    include_former=show_former,
                    before_utc=res.get("kickoff_utc"),
                )
                squad_by = {p["player_id"]: p for p in squad}
                # Yalnızca bu maçın resmî kadrosu, geçmiş maç kanıtı olmadan oyuncu ekleyebilir.
                official = xi.get(side, {}).get("source") == "Resmi 11"
                for st_p in xi.get(side, {}).get("starters", []):
                    pid = st_p.get("player_id")
                    if official and pid is not None and pid not in squad_by:
                        squad_by[pid] = {
                            "player_id": pid,
                            "api_id": st_p.get("api_id"),
                            "name": st_p.get("name") or str(pid),
                            "position": st_p.get("position"),
                        }
                        squad.append(squad_by[pid])
                if len(squad) < 11:
                    st.caption("Güncel 11 doğrulanamadı. Eski oyuncuları yalnızca senaryo için açabilirsin.")
                    ok_all = False
                    continue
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

                cur_state = [st.session_state.get(f"slot_{key}_{i}", defaults[i]) for i in range(len(slots))]
                _board(key, slots, cur_state, squad_by)
                q1, q2, q3, q4 = st.columns(4)
                if q1.button("Forvet yok", key=f"qfw_{key}", help="As forveti yedek forvetle değiştir"):
                    st.session_state[f"pending_{key}"] = _swap_positions(cur_state, slots, squad, ("FW",), 1)
                    st.rerun()
                if q2.button("Kaleci yok", key=f"qgk_{key}", help="As kaleciyi yedek kaleciyle değiştir"):
                    st.session_state[f"pending_{key}"] = _swap_positions(cur_state, slots, squad, ("GK",), 1)
                    st.rerun()
                if q3.button("Rotasyon", key=f"qrot_{key}", help="3 saha oyuncusunu yedeklerle değiştir"):
                    st.session_state[f"pending_{key}"] = _swap_positions(
                        cur_state, slots, squad, ("FW", "MF", "DF"), 3
                    )
                    st.rerun()
                if q4.button("Sıfırla", key=f"qrst_{key}", help="Varsayılan 11'e dön"):
                    st.session_state[f"pending_{key}"] = defaults
                    st.rerun()

                picks = []
                for i, sl in enumerate(slots):
                    k = f"slot_{key}_{i}"
                    if k not in st.session_state or (
                        st.session_state[k] is not None and st.session_state[k] not in squad_by
                    ):
                        st.session_state[k] = defaults[i]
                    opts = [None] + sorted(
                        squad_by,
                        key=lambda p, sl=sl: (squad_by[p]["position"] != sl["position"], squad_by[p]["name"]),
                    )
                    pid = st.selectbox(
                        le.ROW_NAMES[sl["position"]],
                        opts,
                        key=k,
                        format_func=lambda p, squad_by=squad_by: (
                            "— seç —"
                            if p is None
                            else f"{squad_by[p]['name']} ({ui.pos_label(squad_by[p]['position'])})"
                        ),
                    )
                    picks.append(squad_by.get(pid) if pid is not None else None)
                _paste_box(key, team, squad, slots)
                errors, warnings = le.check(picks, unavailable_fn(res.get("match_id"), team["id"]))
                for e in errors:
                    st.error(e)
                for w in warnings:
                    st.warning(w)
                ok_all &= not errors
                chosen[side] = [
                    {**p, "grid": sl["grid"], "number": None} for p, sl in zip(picks, slots, strict=True) if p
                ]
        if len(chosen) == 2 and {p["player_id"] for p in chosen["home"]} & {
            p["player_id"] for p in chosen["away"]
        }:
            st.error("Aynı oyuncu iki takımın kadrosunda birden yer alamaz.")
            ok_all = False
        if not ok_all or len(chosen) < 2:
            st.button(
                "🔄 Seçili 11 ile yeniden simüle et",
                type="primary",
                disabled=True,
                key=f"resim_dis_{res.get('id')}",
                help="Yukarıdaki kadro hatalarını (eksik/çift oyuncu veya kaleci sayısı) düzeltin.",
            )
            return None

        xis = {s: [(p["player_id"], p["position"]) for p in chosen[s]] for s in chosen}
        base_xis = {
            s: [(r["player_id"], r["position"]) for r in xi.get(s, {}).get("starters", [])]
            for s in ("home", "away")
        }
        changed = any(set(xis[s]) != set(base_xis[s]) for s in ("home", "away"))
        if changed:
            st.html(ui.pitch(chosen["home"], chosen["away"]))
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
            parts = []
            for k, lab in (("1", "MS 1"), ("X", "MS X"), ("2", "MS 2")):
                diff = (n[k] - b[k]) * 100
                delta = f" ({diff:+.1f} puan)".replace(".", ",") if abs(diff) >= 0.05 else ""
                parts.append(f"{lab} {ui.pct(b[k])} → **{ui.pct(n[k])}**{delta}")
            st.markdown("**Seçilen 11 etkisi:** " + " · ".join(parts))
            if not new["lineup"]["applied"]:
                st.caption(
                    "Kadro katmanı henüz kalibre edilmediği için seçilen 11 olasılıkları değiştirmiyor; "
                    "geçmiş maçların oyuncu verisi biriktikçe açılır (Model şeffaflığı sekmesine bakın)."
                )
        else:
            st.caption(
                "Kadroda değişiklik yaptığınızda yeni 11'in olasılıklara etkisi burada anında görünür."
            )

        if st.button(
            "🔄 Seçili 11 ile yeniden simüle et",
            type="primary",
            key=f"resim_{res.get('id')}",
        ):
            with st.spinner("Seçili 11 ile yeniden simüle ediliyor…"):
                saved = service.run(
                    conn,
                    res["home"]["id"],
                    res["away"]["id"],
                    res["match_type"],
                    res["kickoff_utc"],
                    res.get("match_id"),
                    xis=xis,
                )
            open_sim_fn(saved["id"])
            st.rerun()
