# Yapılacaklar

Öncelik sırasıyla. Her iş bitince kutusu işaretlenir ve CLAUDE.md karar günlüğüne yazılır.
Son güncelleme: 13.12.2026 (sürüm 0.8.1+).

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

- [ ] Kadro katmanı ablasyonu: gece çalışıyor; ESPN ile kadrolu maç sayısı arttıkça karar verir. Sonuç kullanıcıya raporlanır.
- [ ] Otomatik kalibrasyon: 300 kilitli tahminde devreye girer; ilk sonuç raporlanır.
- [ ] API-Football oran güncelleme sıklığı ölçümü (hesap askıda; anahtar açılınca).
- [ ] Bağlam faktörleri (dinlenme, seyahat, motivasyon) veri birikince yeniden ablasyon.

## 8. Kullanıcı kararı bekleyenler

- [ ] İsteğe bağlı web sürümü (barındırma gerektirir; Bölüm 1 "sunucu yok" kuralına dokunur).
- [ ] Repo iş bitince private yapılacak (kullanıcı).
