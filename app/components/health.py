"""Veri kapsamı ve yerel yedekleme."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui

from matchsim import config
from matchsim.db import prematch, rosters, snapshots
from matchsim.ingest import scheduler


def render(conn):
    now = datetime.now(UTC)
    with st.expander("Maç önü kadroları ve veri denetimi", icon=":material/fact_check:"):
        history = scheduler.squad_history()
        enabled = scheduler.squads_enabled()
        if not enabled:
            st.info("Sportmonks maç önü kadro kontrolü kapalı. Genel güncellemeyi açman gerekmez.")
            if st.button(
                "15 dakikalık kadro kontrolünü aç",
                key="enable_squad_check",
                help="Seçili liglerde Sportmonks istek kotasını kullanır.",
            ):
                config.save_local("collector.auto_squads_enabled", True)
                st.rerun()
        if history:
            latest = history[0]
            st.write(f"**Sportmonks · {ui.local_time(latest['UTC'])}** · {latest['Durum']}")
            if enabled and now - datetime.fromisoformat(latest["UTC"]) > timedelta(minutes=35):
                st.warning("Son kadro kontrolü 35 dakikadan eski. Arka plan toplayıcısını kontrol et.")
            st.dataframe(pd.DataFrame(history[:24]), width="stretch", hide_index=True)
        elif enabled:
            st.caption("İlk kontrol açılıştan 30 saniye sonra, diğer kontroller 15 dakikada bir yapılır.")
        rows = conn.execute(
            "SELECT m.kickoff_utc,h.name home,a.name away,x.provider xp,y.provider yp,"
            " x.first_seen hx,y.first_seen ax FROM matches m"
            " JOIN teams h ON h.id=m.home_team_id JOIN teams a ON a.id=m.away_team_id"
            " LEFT JOIN prematch_xi x ON x.match_id=m.id AND x.team_id=h.id"
            " LEFT JOIN prematch_xi y ON y.match_id=m.id AND y.team_id=a.id"
            " WHERE m.kickoff_utc BETWEEN ? AND ? AND m.home_team_id<>m.away_team_id"
            " ORDER BY m.kickoff_utc DESC LIMIT 150",
            ((now - timedelta(days=2)).isoformat(), (now + timedelta(minutes=75)).isoformat()),
        ).fetchall()
        st.caption("Son iki gün ve önümüzdeki 75 dakika · En yeni 150 maç. İlk görülme saatleri yereldir.")
        st.caption("Kayıt yoksa sağlayıcı henüz doğrulamamış veya veri bu sürümden önce toplanmış olabilir.")
        if rows:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Maç": f"{r['home']} – {r['away']}",
                            "Başlama": ui.local_time(r["kickoff_utc"]),
                            "Ev": ui.local_time(r["hx"]),
                            "Deplasman": ui.local_time(r["ax"]),
                            "Kaynak": " / ".join(sorted({p for p in (r["xp"], r["yp"]) if p})) or "—",
                        }
                        for r in rows
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        if st.button("Resmî 11 ve kilitli tahmini doğrula", key="verify_prematch"):
            audit = prematch.audit(conn)
            if audit:
                st.caption(
                    "Son 100 kadro · Maç sonu karşılaştırması aynı sağlayıcının tam 11 kayıtlarını kullanır."
                )
                st.dataframe(pd.DataFrame(audit), hide_index=True, width="stretch")
            else:
                st.info("Maçtan önce alınmış tam 11 henüz bulunamadı.")
        if st.button("Kaynak uyumunu karşılaştır", key="source_agreement"):
            evidence = rosters.agreement(conn)
            if evidence:
                st.caption(
                    "Puan, diğer kaynaklardaki aynı maç ve takımın ilk 11’i ile ortak oyuncu oranıdır. "
                    "Düşük uyum kimlik farkından veya son dakika değişikliğinden de kaynaklanabilir."
                )
                st.dataframe(pd.DataFrame(evidence), hide_index=True, width="stretch")
            else:
                st.info("Henüz birden çok sağlayıcıdan tam 11 alınmış ortak maç yok.")
        if st.button("Veri tutarlılığını tara", key="scan_data"):
            with st.spinner("Kulüpler ve kadrolar taranıyor…"):
                flags = rosters.identity_flags(conn)
                st.write(f"**{len(flags)} benzer ad grubu** · İnceleme amaçlıdır. Kayıtlar birleştirilmez.")
                if flags:
                    st.dataframe(pd.DataFrame(flags), width="stretch", hide_index=True)
                issues = [
                    ("Aynı takım iki tarafta", "SELECT id FROM matches WHERE home_team_id=away_team_id"),
                    (
                        "11’den fazla başlangıç kaydı (maç ve takım)",
                        "SELECT match_id FROM lineups WHERE is_starter=1 GROUP BY match_id,team_id "
                        "HAVING count(*)>11",
                    ),
                    (
                        "Bir maçta iki takımda görünen oyuncu",
                        "SELECT player_id FROM lineups GROUP BY match_id,player_id "
                        "HAVING count(distinct team_id)>1",
                    ),
                    (
                        "Birden fazla oyuncuda aynı sağlayıcı kimliği",
                        "SELECT sportmonks_id FROM players WHERE sportmonks_id IS NOT NULL GROUP BY 1 "
                        "HAVING count(*)>1",
                    ),
                ]
                for label, sql in issues:
                    n = conn.execute("SELECT count(*) FROM (" + sql + ")").fetchone()[0]
                    st.write(f"{label} · **{n}**")
                st.caption("Tarama kayıtları değiştirmez. Çoklu kaynaklarda tek bir tam 11 seçilir.")
    with st.expander("Veritabanı yedekleri", icon=":material/backup:"):
        st.caption("Yedek maçları, tahminleri ve simülasyonları içerir. Anahtarlar ve medya hariçtir.")
        enabled = bool(config.settings().get("app", {}).get("weekly_backup", False))
        weekly = st.toggle(
            "Haftalık yedekle · Son iki otomatik kopyayı tut", value=enabled, key="weekly_backup"
        )
        if weekly != enabled:
            config.save_local("app.weekly_backup", weekly)
        st.caption("Masaüstü uygulaması açıldığında ve açık kaldığı günlerde kontrol edilir.")
        if st.button("Şimdi yedekle", key="manual_backup"):
            try:
                with st.spinner("Kopyalanıyor ve doğrulanıyor…"):
                    dest = snapshots.save(config.DB_PATH)
                st.success(f"Doğrulandı · {dest}")
            except (OSError, sqlite3.Error) as exc:
                st.error(str(exc))
        files = sorted((config.DB_PATH.parent / "yedekler").glob("*.sqlite"), reverse=True)
        if files:
            st.code(str(files[0].parent), language=None)
            for path in files[:10]:
                st.caption(f"{path.name} · {path.stat().st_size / 1024**2:.1f} MB")
