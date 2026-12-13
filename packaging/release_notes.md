## Kurulum

- **Windows:** `FutbolSim-Kurulum.exe` dosyasını indirip çalıştırın. Başlat menüsüne ve masaüstüne kısayol eklenir.
- **Linux:** `curl -fsSL https://github.com/rraeyz/futbol-simulasyon/releases/latest/download/install.sh | sh`

İlk kurulumda Python ve paketler indirilir (internet bağlantısı gerekir, birkaç dakika sürer).

---

## v0.9.0 Yenilikleri ve Düzeltmeleri

### Canlı Maç Takibi ve Toplu Simülasyon
- **Canlı maç takibi ekranı (`Canlı takip`):** ESPN canlı skor tablosu, dakika/uzatma (`45+`, `90+`) ayrıştırması, kırmızı kart etkisi ve kalan süre Monte Carlo simülasyonu eklendi; canlı maçlarda uzatma dakikaları sahte `%100` kilidine düşmeden simüle edilir.
- **Toplu ve geriye dönük simülasyon:** Filtredeki tüm yaklaşan veya oynanmış maçları tek düğmeyle simüle etme, `fingerprint` tekilleştirmesi ve sızıntısız geriye dönük kayıt ayrımı (`Performans` sayfasında ayrı raporlama).
- **Kupon tekilleştirme:** Kupon kutusu maç bazlı kanonik anahtarla çalışır; aynı maç farklı simülasyonlardan eklendiğinde kendisiyle çarpılmak yerine güncellenir.

### Veri Bütünlüğü, Takım Eşleme ve Ücretsiz Kaynaklar
- **Takım adları ve onarım göçü:** Avrupa harfleri (`ø, ł, đ, ß, æ, œ`) ve kelime içi kesme işaretleri (`Be'er`, `d'Escaldes`) için gelişmiş normalizasyon, çift yönlü `team_variants` çözümlemesi ve yanlış kulüp birleşme korumaları (`DISTINCT_CLUB_TOKENS`) eklendi.
- **Veritabanı veri onarımı ve indeksler:** Eski bozulmuş kulüp/UEFA maç eşleşmelerini ayıran `repair_corrupted_merges`, aynı takımdaki çift oyuncuları birleştiren `repair_duplicate_players` göçleri ve `idx_odds_closing`, `idx_players_team_pos` bileşik indeksleri eklendi.
- **ESPN, Understat, Sofascore ve tarayıcı kaynakları:** 23 ESPN liginin Türkçe adları, yerel önbellekli maçların `batch_limit` muafiyeti, Understat çerezli XHR yedek okuyucu (bozuk HTML önbellek korumasıyla), Sofascore ilk-istek fail-fast koruması, `scanned_empty_cache` aç/kapat ayarı ve Chromium tabanlı tarayıcı seçimi (Edge, Chrome, Chromium, Brave, Vivaldi, Opera) eklendi.

### İstatistik, Kalibrasyon ve Performans
- **Toplam golü koruyan kalibrasyon:** Skor matrisi kalibrasyonu toplam gol marjinalini (`i + j = k`) ve 2.5 Alt/Üst piyasasını koruyacak şekilde güncellendi; `prob_ranges` ve `analyse` aynı kalibrasyon katmanıyla hizalandı.
- **Sezon ve turnuva doğruluğu:** Sezon simülasyonuna log-normal ortalama düzeltmesi (`-strength_sd^2`), UEFA turnuva simülasyonuna 36 takım taşma koruması ve `ui.layers` olasılık katmanı sınır koruması eklendi.
- **Hız iyileştirmeleri:** `media.py` bellek önbelleği ve sıfır-bloklamalı takım baş harfli SVG rozetler, `teams_info_bulk` toplu sorgusu, `explore` CTE sorguları, tek model uyumlu `predict_league_pairs` ve `Ayarlar` disk boyutu önbelleğiyle sayfa açılışları belirgin biçimde hızlandırıldı.

### 10 Sayfalık Arayüz ve Türkçe UX Yenilemesi
- **Yeni ve yenilenmiş görünümler:** `Takım`, `Oyuncu` ve `Canlı takip` sayfaları eklendi; tüm sayfalarda yanıltıcı yukarı okları kaldıran oksuz metrik kartları, Türkçe sayı/oran/ülke/turnuva/mevki (`KL/DF/OS/FV`) biçimleri, taşmayan saha çizimi ve PyArrow `NumberColumn` düzeltmesi uygulandı.
- **Model şeffaflığı ve izleme:** `Performans` sayfasına `300` kilitli tahmin kalibrasyon ilerleme çubuğu ve kadro katmanı ablasyon raporu; `Veri durumu` sayfasına kırpılmayan `4 + 3` sayaç kartları ve tam eşleşmeyen takımlar listesi eklendi.

---

Bu bir bahis tavsiyesi değildir.
