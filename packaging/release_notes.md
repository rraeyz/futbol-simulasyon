## Futbol Maç Simülasyonu v0.21.0

- **Maç merkezi** bölümünde fikstürü ara, taktik tahtasında iki mevki seçerek yer değiştir ve gol beklentisine katkıları incele. Canlı grafikte skor ve kartlarla birlikte sonuç ve gol olasılıklarını izle.
- **Oyuncu ve takım** sayfalarında aynı dönem için oyuncu başına 90 dakikalık verileri karşılaştır, kulüp geçmişini ve sezon kadrosunu incele.
- **Performans** ekranında lig başına 12 model seçeneğini kayıtlı ayarları değiştirmeden sına. Öz öğrenme geçmişini incele ve son parametre değişikliğini geri al.
- **Kuponlarda** lig ve pazar sınırları birlikte uygulanıyor. Birleşik seçimler, erteleme ve normal süre sonuçları ayrı işleniyor.
- **Veri denetimi** maç öncesi 11'leri kilitlenen tahmin ve maç sonu kayıtlarıyla karşılaştırıyor. Kaynak uyumu ortak oyuncu oranıyla ölçülüyor.
- Simülasyon önbelleği skor düzeltmelerini izliyor. Dinamik simülasyonda örnekleme hatası gösteriliyor. Linux kurucusunda aynı sürüm için yeniden başlatma isteği düzeltildi.

İlk açılışta veritabanı şeması 6'ya yükseltilir. Eski maçlar için gözlenmemiş kadro açıklama saatleri üretilmez. Lig deneyleri etkin tahmin ayarlarını değiştirmez.
