# Yapılacaklar

Öncelik sırasıyla. Her iş bitince kutusu işaretlenir ve CLAUDE.md karar günlüğüne yazılır.
Son güncelleme: 12.12.2026 (sürüm 0.8.1).

## 1. Toplu simülasyon: filtredeki bütün maçları simüle et

Amaç: performans analizi ve otomatik kalibrasyon için veri erken biriksin.

- [ ] Maçlar ekranında, seçili filtreye (ülke, kulüp/milli, lig, takım, gün) uyan bütün maçları tek düğmeyle simüle et.
- [ ] Hem yaklaşan maçlar hem başlamış/bitmiş maçlar seçilebilsin.
- [ ] İlerleme göstergesi; uzun işte sayfa kilitlenmesin (parça parça hesap).
- [ ] Aynı maç için kayıt çoğalmasın: aynı maç ve aynı veri için önceki simülasyon güncellenir.
- [ ] **Dürüstlük kuralı:** maç başladıktan sonra yapılan simülasyon "geriye dönük" etiketi alır.
  - Yalnızca o maçtan önceki veri kullanılır (sızıntı yok).
  - Performans sayfasında dondurulmuş (maç önü) tahminlerden ayrı gösterilir.
  - Kalibrasyona ancak ayrı tutulup sızıntısız olduğu test edilerek girer (`tests/test_no_leakage.py`).

## 2. "Başlayan ve biten maçlar" kullanıcının kontrolünde

- [ ] Ayarlar'dan aç/kapat.
- [ ] Kaç saat geriye bakılacağı Ayarlar'dan seçilir (şu an sabit 48 saat).
- [ ] "Yalnızca tahmini olanlar" varsayılanı Ayarlar'dan.

## 3. Gerçek veride doğrulama (bulutta denenemeyenler)

- [ ] WhoScored sakat/cezalı okuyucusu: ilk gerçek çalışmada sonuç ve hatalar kontrol edilir (yalnız sahte veriyle sınandı).
- [ ] ESPN 23 turnuva: ilk çalışmanın süresi, eşleşmeyen takım/oyuncu listesi.
- [ ] Keşfet ve Maçlar ekranının büyük veritabanında hızı (ör. 50.000+ maç); yavaşsa sorgu ve indeks iyileştirmesi.
- [ ] soccerdata site adları (WhoScored, FBref, Sofascore) gerçek listede doğrulanır.

## 4. Canlı maç takibi

Not: CLAUDE.md Bölüm 1'de "canlı tahmin kapsam dışı" yazıyor. Başlamadan önce karar günlüğüne kullanıcı onayıyla yazılır.

- [ ] ESPN canlı skor tablosundan dakika, skor ve kırmızı kart (anahtarsız; adresler önce küçük istekle doğrulanır).
- [ ] Dakika bazlı Monte Carlo o anki dakika, skor ve kart durumundan başlatılır; kalan süre simüle edilir.
- [ ] Simüle edilen maçlar için birkaç dakikada bir otomatik yenileme; canlı olasılık grafiği (maç boyunca nasıl değişti).
- [ ] Canlı oran gerekmez: canlı durum bilindiği için olasılık motor tarafından hesaplanır.
- [ ] "Bu bir bahis tavsiyesi değildir." notu canlı ekranda da.

## 5. Tarayıcı seçenekleri (WhoScored ve FBref için)

- [ ] Microsoft Edge (Windows'ta kurulu gelir), Chromium, Vivaldi, Opera yolları.
- [ ] Ayarlar'da bulunan tarayıcıların listesi ve seçim.
- [ ] Firefox desteklenmez (kütüphanenin tarayıcı modu yalnız Chromium tabanlılarda çalışıyor); Ayarlar'da bu yazılır.

## 6. Arayüz iyileştirmeleri

- [ ] Takım sayfası: form, kadro, sakat/cezalı, Elo grafiği, fikstür.
- [ ] Favori takımlar ve ligler; Maçlar ekranında önce onlar.
- [ ] Model ile piyasa olasılığı yan yana grafik (maç ekranı).
- [ ] "Bu 11 olasılığı neden değiştirdi" açıklaması (kadro katkısı oyuncu oyuncu).
- [ ] Oyuncu sayfası: Keşfet'teki döküme ek olarak sezon grafiği ve takım içindeki yeri.

## 7. Model ve ölçüm (veri biriktikçe kendiliğinden)

- [ ] Kadro katmanı ablasyonu: gece çalışıyor; ESPN ile kadrolu maç sayısı arttıkça karar verir. Sonuç kullanıcıya raporlanır.
- [ ] Otomatik kalibrasyon: 300 kilitli tahminde devreye girer; ilk sonuç raporlanır.
- [ ] API-Football oran güncelleme sıklığı ölçümü (hesap askıda; anahtar açılınca).
- [ ] Bağlam faktörleri (dinlenme, seyahat, motivasyon) veri birikince yeniden ablasyon.

## 8. Kullanıcı kararı bekleyenler

- [ ] İsteğe bağlı web sürümü (barındırma gerektirir; Bölüm 1 "sunucu yok" kuralına dokunur).
- [ ] Repo iş bitince private yapılacak (kullanıcı).
