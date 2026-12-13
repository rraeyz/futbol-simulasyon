import json
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
import ui

from matchsim import config, service
from matchsim.db import repo
from matchsim.eval import lineup_calibration, odds_freshness
from matchsim.ingest import scheduler

conn = repo.connect()
ui.css()
tz = ZoneInfo(config.settings()["timezone"])
st.title("📊 Veri durumu")

LABELS = [
    ("matches", "Maç"),
    ("teams", "Takım"),
    ("players", "Oyuncu"),
    ("lineups", "Kadro satırı"),
    ("player_match_stats", "Oyuncu istatistiği"),
    ("odds", "Oran satırı"),
    ("elo", "Elo kaydı"),
]
counts = [(label, conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]) for t, label in LABELS]
# 4 + 3 iki satirli izgarada binlik noktali oksuz kartlar (tek harfe kirpilma yok)
row1 = st.columns(4)
for col, (lbl, n) in zip(row1, counts[:4], strict=True):
    col.html(ui.stat_card(lbl, ui.fmt_int(n)))
row2 = st.columns(3)
for col, (lbl, n) in zip(row2, counts[4:], strict=True):
    col.html(ui.stat_card(lbl, ui.fmt_int(n)))

SOURCES = {
    "football_data_uk": "Kulüp ligleri (football-data.co.uk)",
    "intl": "Milli maçlar (martj42 arşivi)",
    "football_data_org": "Avrupa kupaları (football-data.org)",
    "odds_api": "Fikstür ve oranlar (The Odds API)",
    "beyondelo": "Avrupa kupaları (beyondELO, CC BY 4.0)",
    "api_football": "API-Football",
}
st.subheader("Kaynak başına maç")
by_source = dict(conn.execute("SELECT coalesce(source, '?'), count(*) FROM matches GROUP BY 1").fetchall())
st.dataframe(
    pd.DataFrame(
        [{"Kaynak": label, "Maç": by_source.get(key, 0)} for key, label in SOURCES.items()]
    ).set_index("Kaynak"),
    width="content",
)
if not by_source.get("football_data_uk"):
    st.warning(
        "Kulüp ligi sonuçları yok: takım güçleri ve sezon simülasyonu bu veriyle çalışır. Bilgisayarınızdan "
        "football-data.co.uk sitesine ulaşılamıyor olabilir; aşağıdaki son güncelleme raporuna bakın."
    )


def _error_hint(msg: str) -> str:
    low = msg.lower()
    if "sofascore" in low and ("403" in low or "forbidden" in low or "httperror" in low):
        return (
            " · Çözüm ipucu: Sofascore bu ağdan 403 erişim engeli döndürdü; sistem diğer ligleri "
            "denemeden anında durdu. Ayarlar → Veri kaynakları altından Sofascore'u kapatabilirsiniz."
        )
    if "understat" in low:
        return (
            " · Çözüm ipucu: Understat yanıtı geçersiz veya geçici bakım sayfası döndürdü; bozuk yanıt "
            "önbelleğe yazılmadı ve bir sonraki güncellemede yeniden denenecektir."
        )
    return ""


last = scheduler.LAST_FREE_JOB
if last.exists():
    info = json.loads(last.read_text(encoding="utf-8"))
    when = pd.Timestamp(info["utc"]).tz_convert(tz).strftime("%d.%m.%Y %H:%M")
    st.subheader(f"Son veri güncellemesi · {when}")
    errors, warnings = scheduler.problems(info["report"])
    for e in errors:
        st.error(e + _error_hint(e))
    unmatched = info.get("eslesmeyen_takimlar") or scheduler.unmatched_teams(info["report"])
    if unmatched:
        with st.expander(f"Eşleşmeyen takım adlarının tamamını gör ({len(unmatched)})"):
            st.caption(
                "Bu isimler config/team_aliases.yaml içindeki team_variants veya kaynak eşlemesine "
                "eklenerek kanonik kulüplere bağlanabilir."
            )
            st.dataframe(
                pd.DataFrame(unmatched).rename(
                    columns={"kaynak": "Kaynak", "takim_adi": "Eşleşmeyen takım adı"}
                ),
                hide_index=True,
                width="stretch",
            )
    if warnings:
        with st.expander(f"Uyarılar ve notlar ({len(warnings)})"):
            for w in warnings:
                st.caption(w)
    failed = {e.split(":")[0] for e in errors}
    for step, result in info["report"].items():
        if step in failed or (isinstance(result, str) and result.startswith("HATA")):
            continue
        n = sum(v for v in result.values() if isinstance(v, int)) if isinstance(result, dict) else result
        st.caption(
            f"✅ {step}: {ui.fmt_int(n) if isinstance(n, int) else n} yeni kayıt"
            if result
            else f"⚪ {step}: kapalı ya da yeni veri yok"
        )

st.subheader("Kaynak bazında ayrıntılı kayıtlar")
source_names = {
    "api_football": "API-Football",
    "football_data_uk": "football-data.co.uk",
    "football_data_org": "football-data.org",
    "intl": "Uluslararası maç arşivi",
    "odds_api": "The Odds API",
    "beyondelo": "beyondELO",
    "whoscored": "WhoScored",
    "fbref": "FBref",
    "understat": "Understat",
    "espn": "ESPN",
    "sofascore": "Sofascore",
}
source_keys = set(source_names)
for table, column in (
    ("matches", "source"),
    ("lineups", "source"),
    ("player_match_stats", "source"),
    ("matches", "xg_source"),
    ("soccerdata_scans", "source"),
):
    source_keys.update(
        row[0]
        for row in conn.execute(
            f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL AND {column} != ''"
        )
    )
match_counts = dict(
    conn.execute(
        "SELECT src, count(DISTINCT mid) FROM ("
        " SELECT id AS mid, source AS src FROM matches WHERE source IS NOT NULL AND source != ''"
        " UNION ALL SELECT id AS mid, xg_source AS src FROM matches"
        " WHERE xg_source IS NOT NULL AND xg_source != ''"
        " UNION ALL SELECT match_id AS mid, source AS src FROM lineups WHERE source != ''"
        " UNION ALL SELECT match_id AS mid, source AS src FROM player_match_stats"
        " WHERE source IS NOT NULL AND source != ''"
        ") GROUP BY src"
    ).fetchall()
)
lineup_counts = dict(conn.execute("SELECT source, count(*) FROM lineups GROUP BY source").fetchall())
pms_counts = dict(
    conn.execute(
        "SELECT source, count(*) FROM player_match_stats WHERE source IS NOT NULL GROUP BY source"
    ).fetchall()
)
xg_counts = dict(
    conn.execute(
        "SELECT xg_source, count(*) FROM matches WHERE xg_source IS NOT NULL GROUP BY xg_source"
    ).fetchall()
)
empty_counts = dict(
    conn.execute(
        "SELECT source, count(*) FROM soccerdata_scans WHERE status = 'scanned_empty' GROUP BY source"
    ).fetchall()
)
source_rows = [
    {
        "Kaynak": source_names.get(source, source),
        "Maç": match_counts.get(source, 0),
        "Kadro satırı": lineup_counts.get(source, 0),
        "Oyuncu istatistiği": pms_counts.get(source, 0),
        "xG": xg_counts.get(source, 0),
        "Boş tarama": empty_counts.get(source, 0),
    }
    for source in sorted(source_keys, key=lambda value: source_names.get(value, value).casefold())
]
st.dataframe(pd.DataFrame(source_rows).set_index("Kaynak"), width="stretch")

# Kadro katmani ablasyonu ozeti (YAPILACAKLAR 7.1)
lc = lineup_calibration.status(conn)
if lc["leagues"]:
    st.subheader("Kadro katmanı ablasyon durumu")
    ready_txt = (
        ", ".join(
            f"{ui.comp_label(lg['competition'], lg['name'])} ({lg['matches']})"
            for lg in lc["ready_leagues"]
        )
        if lc["ready_leagues"]
        else "henüz yok"
    )
    st.caption(
        f"Eşiği ({lc['min_matches']} çift kadrolu maç) aşan ligler: **{ready_txt}** · "
        f"Durum: **{'Aktif' if lc['enabled'] else 'Kapalı'}** (ayrıntı: Performans sayfası)."
    )

st.subheader("Tahmin günlüğü (son 14 gün)")
health = service.prediction_log_health(conn)
if not health["days"]:
    st.caption("Son 14 günde başlamış maç yok.")
else:
    msg = (
        f"Başlamadan önce kilitlenmiş tahmini olan maç oranı: %{health['coverage'] * 100:.0f}. "
        f"Günlük {health['span_days']} gündür tutuluyor."
    )
    if health["passed"]:
        st.success(msg + " Faz 3 kapısı: 2 hafta kesintisiz.")
    else:
        gaps = ", ".join(pd.Timestamp(d).strftime("%d.%m") for d in health["gap_days"][-7:])
        st.info(msg + (f" Tahminsiz günler: {gaps} (program kapalıydı olabilir)." if gaps else ""))
    st.bar_chart(
        pd.DataFrame(health["days"], columns=["gün", "maç", "tahminli"]).set_index("gün"),
        stack=False,
    )

st.subheader("Oran tazeliği (API-Football)")
if not config.env("API_FOOTBALL_KEY"):
    st.caption(
        "API-Football anahtarı etkin değil; sistem ücretsiz kaynaklarla çalışıyor. Anahtar eklendiğinde "
        "maç öncesi oran tazeliği burada ölçülür."
    )
else:
    fresh = odds_freshness.measure(conn)
    if not fresh["n"]:
        st.caption(
            "Henüz ölçüm yok: toplayıcı maçtan 45 dakika önce API-Football oranını kaydettikçe, oranın "
            "kaynakta ne kadar önce güncellendiği buradan ölçülür."
        )
    else:
        txt = (
            f"{fresh['n']} kayıtta oranın yaşı: ortanca {fresh['age_median']:.0f} dk, "
            f"%90'ı {fresh['age_p90']:.0f} dk'dan genç."
        )
        if fresh.get("interval_median") is not None:
            txt += (
                f" Güncellemeler arası ortanca {fresh['interval_median']:.0f} dk "
                f"({fresh['n_interval']} aralık)."
            )
        st.caption(txt + " Yaş büyükse kaydedilen değer 'son mevcut oran'dır, gerçek kapanış değil.")

st.subheader("Toplanan maçlar")
df = pd.read_sql_query(
    """SELECT m.kickoff_utc, m.competition, l.name AS lig, h.name AS ev, a.name AS deplasman,
              m.status AS durum,
              coalesce(m.home_goals || '-' || m.away_goals, '—') AS skor,
              (SELECT count(*) FROM odds o WHERE o.match_id = m.id AND o.missing = 0) AS "oran",
              CASE WHEN EXISTS (SELECT 1 FROM odds o WHERE o.match_id = m.id AND o.missing = 1)
                   THEN 'kaçtı' ELSE '' END AS "oran durumu",
              (SELECT count(*) FROM lineups x WHERE x.match_id = m.id AND x.is_starter = 1) AS "ilk 11",
              (SELECT count(*) FROM player_match_stats s WHERE s.match_id = m.id) AS "oyuncu ist."
       FROM matches m JOIN teams h ON h.id = m.home_team_id JOIN teams a ON a.id = m.away_team_id
       LEFT JOIN leagues l ON l.id = m.competition
       WHERE m.season >= (SELECT max(season) FROM matches) ORDER BY m.kickoff_utc DESC LIMIT 200""",
    conn,
)
if df.empty:
    st.info(
        "Henüz maç yok. Program açıkken veriler kendiliğinden indirilir; hemen başlatmak için "
        "Ayarlar → Veri kaynakları → 'Verileri şimdi güncelle'."
    )
else:
    df["lig"] = [ui.comp_label(c, n) for c, n in zip(df.pop("competition"), df["lig"], strict=True)]
    df["durum"] = df["durum"].fillna("—")
    df["saat (İstanbul)"] = pd.to_datetime(df.pop("kickoff_utc")).dt.tz_convert(tz).dt.strftime("%d.%m %H:%M")
    st.dataframe(df.set_index("saat (İstanbul)"), width="stretch")
