"""Maç merkezinde toplu simülasyon seçimi ve ilerleme göstergesi."""

import sqlite3
from dataclasses import replace
from datetime import timedelta

import streamlit as st
import ui

from matchsim import config, explore, service
from matchsim.batch import Queue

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


@st.fragment(run_every=2)
def monitor(job):
    state, index, stats, errors = job.snapshot()
    total = len(job.rows)
    if state in ("done", "stopped", "failed"):
        st.session_state.pop("batch_job", None)
        st.session_state["batch_errors"] = errors
        label = {"done": "Tamamlandı", "stopped": "Durduruldu", "failed": "İşlem kesildi"}[state]
        st.session_state["batch_result"] = (
            f"{label} · {index}/{total} maç · {stats['created']} yeni · "
            f"{stats['updated']} güncelleme · {stats['skipped']} atlandı · {len(errors)} hata"
        )
        st.rerun()
    with st.container(border=True):
        m = job.rows[min(index, total - 1)]
        label = {"running": "Simüle ediliyor", "paused": "Duraklatıldı", "stopping": "Durduruluyor"}[state]
        st.progress(index / total, text=f"{label} · {index}/{total} · {m['home']} – {m['away']}")
        st.caption(
            "Sayfa değiştirebilirsin. Duraklatma ve durdurma, işlenen maçtan sonra uygulanır. "
            "Uygulama kapanırsa tamamlanan kayıtlar korunur."
        )
        a, b = st.columns(2)
        if a.button(
            "Devam et" if state == "paused" else "Duraklat", disabled=state == "stopping", width="stretch"
        ):
            job.command("running" if state == "paused" else "paused")
            st.rerun(scope="fragment")
        if b.button("Durdur", disabled=state == "stopping", width="stretch"):
            job.command("stopping")
            st.rerun(scope="fragment")


def panel(conn, listed, fx, now, days):
    if job := st.session_state.get("batch_job"):
        monitor(job)
        return
    result = st.session_state.pop("batch_result", None)
    if result:
        st.session_state["batch_refresh"] = False
        errors = st.session_state.pop("batch_errors", [])
        if errors:
            st.warning(result)
            st.caption(" · ".join(f"Maç {mid or '—'} ({kind})" for mid, kind in errors[:10]))
        else:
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
        if len(selected) > 2:
            st.caption("Arka planda çalışır. İstediğin anda duraklatıp devam edebilirsin.")
        label = "Tüm" if refresh else "Kalan"
        if st.button(
            f"{label} {len(selected)} maçı simüle et",
            disabled=not selected,
            type="primary",
            width="stretch",
            key="run_batch_btn",
        ):
            total = len(selected)
            if total > 2:
                job = Queue(config.DB_PATH, selected, refresh)
                job.worker.start()
                st.session_state["batch_job"] = job
                st.rerun()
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
