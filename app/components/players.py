"""Ortak döneme göre oyuncu analizi ve kayıtlı takım geçişleri."""

import html
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui

from matchsim import explore
from matchsim.db import aliases, rosters


def rates(rows):
    games = [r for r in rows if (r["minutes"] or 0) > 0]
    minutes = sum(r["minutes"] for r in games)
    result = {"Maç": len(games), "Dakika": minutes}
    for key, label in (
        ("goals", "Gol"),
        ("assists", "Asist"),
        ("shots", "Şut"),
        ("shots_on_target", "İsabetli şut"),
        ("xg", "xG"),
        ("rating", "Puan"),
    ):
        data = [r for r in games if r[key] is not None]
        available = sum(r["minutes"] for r in data)
        value = None
        if data:
            value = sum(r[key] for r in data) * (1 / len(data) if key == "rating" else 90 / available)
        result[label if key == "rating" else label + " / 90"] = value
        if key == "xg":
            result["xG kapsamı"] = available / minutes if minutes else None
    return result


def compare(conn, player, load, label):
    with st.expander("Kulüp geçmişi", icon=":material/history:"):
        spells = rosters.spells(conn, player["id"])
        if spells:
            st.caption(
                "İlk ve son tarihler eldeki maç kayıtlarını gösterir. Resmî transfer tarihi bilinmeyebilir."
            )
            st.dataframe(pd.DataFrame(spells), hide_index=True, width="stretch")
        else:
            st.caption("Kulüp maçları için yeterli kayıt yok.")
    with st.expander("Oyuncu karşılaştır", icon=":material/compare_arrows:"):
        query = aliases.normalize(st.text_input("İkinci oyuncu veya takımı", key="compare_player"))
        if not query:
            return
        pool = [p for p in load() if p["id"] != player["id"] and (query in p["_nn"] or query in p["_nt"])]
        pool.sort(key=lambda p: (p["_nn"] != query, not p["_nn"].startswith(query), -p["minutes"]))
        if not pool:
            st.info("Başka bir oyuncu bulunamadı.")
            return
        candidates = {p["id"]: p for p in pool[:100]}
        pid = st.selectbox(
            "Karşılaştırılacak oyuncu",
            list(candidates),
            format_func=lambda n: label(candidates[n]),
            key="compare_id",
        )
        other = candidates[pid]
        period = st.segmented_control(
            "Ortak dönem",
            [90, 180, 365, 0],
            default=365,
            format_func=lambda d: f"{d} gün" if d else "Tümü",
            key="compare_period",
        )
        now = datetime.now(UTC)
        scope = explore.Filter(
            since=(now - timedelta(days=period)).isoformat() if period else None, until=now.isoformat()
        )
        left, right = [rates(explore.player_matches(conn, p["id"], scope)) for p in (player, other)]
        if not min(left["Dakika"], right["Dakika"]):
            st.info("Seçilen dönemde iki oyuncunun da süre aldığı kayıt yok. Tarih aralığını genişlet.")
            return
        st.caption("Sadece ilgili istatistiğin kaydedildiği dakikalar kullanılır. Puan maç ortalamasıdır.")
        if min(left["Dakika"], right["Dakika"]) < 450:
            st.warning(
                "Oyunculardan en az biri 450 dakikanın altında. 90 dakika başına değerler oynak olabilir."
            )
        lines = [
            f"<header><strong>{html.escape(player['name'])}</strong><span> / </span>"
            f"<strong>{html.escape(other['name'])}</strong></header>"
        ]
        for k, a in left.items():
            b = right[k]

            def fmt(v, k=k):
                if v is None:
                    return "—"
                if k == "xG kapsamı":
                    return ui.pct(v)
                return ui.fmt_num(v, 0 if k in ("Dakika", "Maç") else 2)

            scale = max(a or 0, b or 0, 0.001)
            lines.append(
                f"<section><b>{fmt(a)}</b><span>{k}</span><b>{fmt(b)}</b></section>"
                f'<footer><i style="width:{50 * (a or 0) / scale}%"></i>'
                f'<i style="width:{50 * (b or 0) / scale}%"></i></footer>'
            )
        st.html('<div class="fs-compare">' + "".join(lines) + "</div>")


def seasons(conn, tid):
    years = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT season FROM matches WHERE (home_team_id=? OR away_team_id=?) "
            "AND season IS NOT NULL AND home_goals IS NOT NULL ORDER BY season DESC",
            (tid, tid),
        )
    ]
    if not years:
        return
    with st.expander("Sezon kadroları", icon=":material/groups:"):
        year = st.selectbox("Sezon başlangıç yılı", years, key=f"roster_year_{tid}")
        rows = rosters.season(conn, tid, year)
        if rows:
            st.caption(
                "Kadro sütununda oyuncunun yer aldığı farklı maçlar sayılır. Eksik süre kayıtları olabilir."
            )
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.info("Bu sezonda kayıtlı maç kadrosu yok.")
