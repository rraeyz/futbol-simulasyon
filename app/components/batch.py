"""Maç merkezinde toplu simülasyon seçimi ve ilerleme göstergesi."""

import sqlite3
from dataclasses import replace
from datetime import timedelta

import streamlit as st
import ui

from matchsim import explore, service

SCOPES = {
    "listed": "Listedeki maçlar",
    "upcoming": "Yaklaşan",
    "played": "Biten",
    "all": "Geçmiş ve gelecek",
}


def plan(conn, matches):
    """Bir fikstür bir kez işlenir. Otomatik tahmin, kayıtlı simülasyon sayılmaz."""
    eligible = {m["id"]: m for m in matches if m["status"] not in {"PST", "CANC", "ABD", "SUSP", "AWD", "WO"}}
    ids = list(eligible)
    saved = set()
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        marks = ",".join("?" * len(part))
        saved.update(
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT match_id FROM simulations WHERE match_id IN ({marks})", part
            )
        )
    return list(eligible.values()), [m for mid, m in eligible.items() if mid not in saved]


def panel(conn, listed, fx, now, days):
    result = st.session_state.pop("batch_result", None)
    if result:
        st.session_state["batch_refresh"] = False
        st.success(result)
    with st.expander("Toplu simülasyon", icon=":material/playlist_play:"):
        scope = (
            st.segmented_control(
                "Kapsam", list(SCOPES), format_func=SCOPES.get, default="listed", key="batch_when"
            )
            or "listed"
        )
        if scope == "listed":
            matches = listed
            st.caption("Hızlı seçim ve arama dahil, filtreye uyan tüm sayfalar işlenir.")
        else:
            span = st.slider("Gün sayısı", 1, 30, days, key="batch_days")
            start = now if scope == "upcoming" else now - timedelta(days=span)
            end = now if scope == "played" else now + timedelta(days=span)
            window = replace(
                fx, since=start.isoformat(timespec="seconds"), until=end.isoformat(timespec="seconds")
            )
            matches = explore.fixtures(conn, window, scope, limit=-1)
            st.caption(
                f"{ui.local_time(window.since)} – {ui.local_time(window.until)} · "
                "Fikstür filtreleri uygulanır. Hızlı seçim ve arama kullanılmaz. "
                "Başlamış maçlar geriye dönük hesaplanır."
            )
        eligible, missing = plan(conn, matches)
        done = len(eligible) - len(missing)
        st.html(
            f'<div class="fs-batch"><div>Toplam<b>{len(eligible)}</b></div>'
            f"<div>Simüle edilen<b>{done}</b></div><div>Kalan<b>{len(missing)}</b></div></div>"
        )
        selection = (scope, tuple(m["id"] for m in eligible))
        if st.session_state.get("batch_selection") != selection:
            st.session_state["batch_selection"] = selection
            st.session_state["batch_refresh"] = False
        refresh = st.toggle("Kayıtlı maçları da yeniden simüle et", key="batch_refresh", disabled=not done)
        selected = eligible if refresh else missing
        if not eligible:
            st.caption("Bu kapsamda simüle edilebilecek maç yok.")
        elif not selected:
            st.caption("Tüm maçlar zaten simüle edilmiş.")
        label = "Tüm" if refresh else "Kalan"
        if st.button(
            f"{label} {len(selected)} maçı simüle et",
            disabled=not selected,
            type="primary",
            width="stretch",
            key="run_batch_btn",
        ):
            total = len(selected)
            bar = st.progress(0.0, text=f"0 / {total} maç")

            def advance(frac):
                count = round(frac * total)
                match = selected[count - 1]
                bar.progress(frac, text=f"{count} / {total} · {match['home']} – {match['away']}")

            try:
                rep = service.run_batch(conn, selected, progress=advance)
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                st.warning("Veritabanı meşgul. Kalan maçlarla devam etmek için tekrar dene.")
                return
            st.session_state["batch_result"] = (
                f"{rep['total']} maç işlendi · {rep['created']} yeni kayıt · "
                f"{rep['updated']} güncelleme · {rep['retrospective']} geriye dönük"
            )
            st.rerun()
