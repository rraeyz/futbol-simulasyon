## Futbol Maç Simülasyonu v0.20.0

- Maç merkezinde gün ve favori filtreleri, sayfalı arşiv ve senaryo karşılaştırması eklendi.
- Maçtan önce alınan tam 11'ler ve tahmin değişimleri ayrı kaydediliyor. Eksik sağlayıcı yanıtlarında önceki tam kadro korunuyor.
- Güncel kadro seçiminde son maçlar ve kulüp değişiklikleri dikkate alınıyor. Aynı oyuncuya ait olabilecek uyumlu kayıtlar kadroda birlikte gösteriliyor.
- Oyuncu araması ve kadro gücü sorguları hızlandırıldı. Tek tip puan gelen örneklerde oyuncular arasındaki puan farkı korunuyor.
- Performans ekranına geçmiş verilerle model karşılaştırması, Veri durumu ekranına tutarlılık taraması ve doğrulamalı veritabanı yedekleri eklendi.

İlk açılışta veritabanı sürümü 4'e yükseltilir. Eski tahminler için geçmiş kadro ve değişim zamanları geriye dönük üretilmez.
