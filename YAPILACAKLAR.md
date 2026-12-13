# Yapılacaklar

Öncelik sırasıyla. Her iş bitince kutusu işaretlenir ve CLAUDE.md karar günlüğüne yazılır.
Son güncelleme: 13.12.2026 (sürüm 0.8.1+, kapsamlı denetim & v2 planı).

## 1. Toplu simülasyon: filtredeki bütün maçları simüle et

Amaç: performans analizi ve otomatik kalibrasyon için veri erken biriksin.

- [x] Maçlar ekranında, seçili filtreye (ülke, kulüp/milli, lig, takım, gün) uyan bütün maçları tek düğmeyle simüle et.
- [x] Hem yaklaşan maçlar hem başlamış/bitmiş maçlar seçilebilsin.
- [x] İlerleme göstergesi; uzun işte sayfa kilitlenmesin (parça parça hesap).
- [x] Aynı maç için kayıt çoğalmasın: aynı maç ve aynı veri için önceki simülasyon güncellenir (`fingerprint` tekilleştirmesi).
- [x] **Dürüstlük kuralı:** maç başladıktan sonra yapılan simülasyon "geriye dönük" (`retrospective = 1`) etiketi alır.
  - Yalnızca o maçtan önceki veri kullanılır (sızıntı yok).
  - Performans sayfasında dondurulmuş (maç önü) tahminlerden ayrı gösterilir (`service.retrospective_log`).
  - Kalibrasyona ancak ayrı tutulup sızıntısız olduğu test edilerek girer (`calibration.fit_retrospective` + `tests/test_batch_and_live.py`).

## 2. "Başlayan ve biten maçlar" kullanıcının kontrolünde

- [x] Ayarlar'dan aç/kapat (`app.show_started_matches`).
- [x] Kaç saat geriye bakılacağı Ayarlar'dan seçilir (`app.started_hours`, 6–168 saat, varsayılan 48).
- [x] "Yalnızca tahmini olanlar" varsayılanı Ayarlar'dan (`app.started_only_predicted`).

## 3. Gerçek veride doğrulama (bulutta/sandboxta canlı ağ dışı kalanlar dahil)

- [x] WhoScored sakat/cezalı okuyucusu: hata izolasyonu ve `unavailable` kaydı doğrulandı (sahte veriyle test edildi; canlı tarayıcı ağı gerektirir).
- [x] ESPN 23 turnuva: ilk çalışma süresi (`sure_sn`), lig/gün bazlı hata izolasyonu ve parçalı commit eklendi (`espn.py`).
- [x] Keşfet ve Maçlar ekranının büyük veritabanında hızı (ör. 50.000+ maç); `schema.sql` bileşik indeksleri, `service.recent` ve `veri_durumu.py` sorgu iyileştirmesi ile 50.000 maç benchmark testi eklendi.
- [x] soccerdata site adları (WhoScored, FBref, Sofascore) `_check_names` ve tarayıcı lig/batch sınırları (PR #2) ile güvenceye alındı.

## 4. Canlı maç takibi

Not: Kullanıcı kararıyla (`CLAUDE.md` Karar Günlüğü, 2026-12-13) kapsam dahiline alındı.

- [x] ESPN canlı skor tablosundan dakika, skor ve kırmızı kart (`src/matchsim/live.py`, final skoru kirletmeden `live_snapshots` tablosuna).
- [x] Dakika bazlı Monte Carlo o anki dakika, skor ve kart durumundan başlatılır; kalan süre simüle edilir (`montecarlo.simulate_live`).
- [x] Simüle edilen maçlar için isteğe bağlı otomatik yenileme (`@st.fragment`) ve canlı olasılık grafiği (`app/views/canli.py`).
- [x] Canlı oran gerekmez: canlı durum bilindiği için olasılık motor tarafından hesaplanır.
- [x] "Bu bir bahis tavsiyesi değildir." notu canlı ekranda da yer alır.

## 5. Tarayıcı seçenekleri (WhoScored ve FBref için)

- [x] Microsoft Edge (Windows'ta kurulu gelir), Google Chrome, Chromium, Brave, Vivaldi, Opera yolları (`soccerdata_adapter.available_browsers`).
- [x] Ayarlar'da bulunan tarayıcıların listesi ve seçimi.
- [x] Firefox desteklenmez (kütüphanenin tarayıcı modu yalnız Chromium tabanlılarda çalışıyor); Ayarlar'da bu yazılır.

## 6. Arayüz iyileştirmeleri

- [x] Takım sayfası (`app/views/takim.py`): form, kadro, sakat/cezalı, Elo grafiği, fikstür.
- [x] Favori takımlar ve ligler (`favorites.teams`, `favorites.leagues`); Maçlar ekranında önce onlar (⭐).
- [x] Model ile piyasa olasılığı yan yana grafik (maç ekranı `market_box` Altair grafiği).
- [x] "Bu 11 olasılığı neden değiştirdi" açıklaması (oyuncu oyuncu kadro katkısı: `lineup_adjust.explain_lineup`).
- [x] Oyuncu sayfası (`app/views/oyuncu.py`): Keşfet'teki döküme ek olarak sezon grafiği ve takım içindeki yeri.

## 7. Model ve ölçüm (veri biriktikçe kendiliğinden)

- [x] Kadro katmanı ablasyonu raporlaması ve otomatik kontrolü: `lineup_calibration.status(conn)` ile lig bazlı çift kadrolu maç sayımları (`≥ 80` eşiği), ücretsiz güncelleme sonunda eksik ablasyonun otomatik ölçümü ve Performans / Veri durumu sayfalarında ablasyon raporu + "Ablasyonu şimdi ölç" düğmesi eklendi.
- [x] Otomatik kalibrasyon iyileştirmesi ve ilerleme takibi: toplam gol marjinalini (`i + j = k`) koruyan anti-diyagonal sıcaklık kalibrasyonu + 2.5 Alt/Üst Brier kapısı + Performans sayfasında `X / 300` sonuçlanan kilitli tahmin ilerleme çubuğu eklendi.
- [ ] API-Football oran güncelleme sıklığı ölçümü (hesap askıda; anahtar açılınca — ücretsiz modda sessiz bilgi satırı gösterilir).
- [ ] Bağlam faktörleri (dinlenme, seyahat, motivasyon) veri birikince yeniden ablasyon.

## 8. Kapsamlı denetim ve v2 iyileştirmeleri (13.12.2026)

- [x] **Adım 0–1:** Geliştirme kancaları (`PostToolUse` yalnız `ruff`, `Stop` `ruff + pytest`), Avrupa harfi/kesme normalizasyonu, çift yönlü `team_variants` ve `DISTINCT_CLUB_TOKENS` yanlış birleşme korumaları (`53dafef`).
- [x] **Adım 2:** Veritabanı veri onarımı göçü (`repair_corrupted_merges`, `repair_duplicate_players`), `Inter`/`Inter Escaldes`/`Sparta Praha`/`Dundee` ayrıştırması ve `idx_odds_closing`, `idx_players_team_pos` bileşik indeksleri.
- [x] **Adım 3:** ESPN 23 lig Türkçe etiketi ve yerel önbellek `batch_limit` muafiyeti, Understat XHR yedek okuyucusu ve bozuk HTML önbellek koruması, Sofascore ilk-istek fail-fast, `scanned_empty_cache` ayarı ve `fill_gaps` düzeltmesi, zamanlayıcı tam eşleşmeyen takım listesi.
- [x] **Adım 4:** Toplam gol koruyan kalibrasyon, `prob_ranges` kalibrasyon tutarlılığı, `ui.layers` sınır koruması, canlı maç `90+`/`45+` uzatma ve `0. dk` Dixon-Coles uyumu, maç bazlı tekil kupon, sezon log-normal ortalama düzeltmesi ve 36 takım turnuva koruması.
- [x] **Adım 5:** `media.py` `lru_cache` + sıfır-bloklama baş harfli SVG rozetler, `service.teams_info_bulk`, `explore.teams`/`leagues` CTE, `lambdas.predict_league_pairs` tek model sezon uyumu ve `ayarlar.py` disk boyutu önbelleği.
- [x] **Adım 6–7:** 10 sayfalık Streamlit arayüz/UX yenilemesi (oksuz `.ms-stat-card` kartları, Türkçe yerelleştirme, kırpılmayan filtreler ve saha çizimi, PyArrow `NumberColumn` düzeltmesi, `tests/test_ui_views.py` ve canlı `/browser` doğrulaması).

## 9. Kullanıcı kararı bekleyenler

- [ ] İsteğe bağlı web sürümü (barındırma gerektirir; Bölüm 1 "sunucu yok" kuralına dokunur).
- [ ] Repo iş bitince private yapılacak (kullanıcı).
