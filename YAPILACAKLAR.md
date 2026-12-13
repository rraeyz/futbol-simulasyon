# Yapılacaklar

Yalnızca açık kalan işler burada tutulur. Tamamlanan fazlar ve kararlar [CLAUDE.md](CLAUDE.md) dosyasındadır.
Son güncelleme: 13.12.2026 (v0.9.0+).

## 1. Veri birikimine bağlı doğrulamalar
- [ ] **API-Football oran tazeliği ölçümü:** API-Football anahtarı etkinleştirildiğinde maçtan 45 dk önceki oran güncelleme sıklığının `odds_freshness` ile ölçülmesi (ücretsiz modda pasif).
- [ ] **Bağlam faktörleri ablasyonu:** Dinlenme günü, seyahat/iklim ve sezon motivasyonu için yeterli gerçek maç verisi biriktikten sonra yeniden ablasyon testi.
- [ ] **Kadro katmanı canlı aktivasyonu:** Lig başına `≥ 80` çift kadrolu bitmiş maç biriktiğinde gece ablasyonuyla (`lineup_calibration`) katsayıların açılması.

## 2. Model ve kupon iyileştirmeleri (sıradaki adaylar)
- [ ] **Lig değiştiren / kupa takımlarında Elo köprüsü gol ölçeği:** Alt ligden yükselen veya kupa maçında farklı ligden gelen takımların kendi ligindeki hücum/savunma oranlarının (`rel[t]`) Elo köprüsü toplam gol hesabını şişirmesini önleyen lig-farkı sönümlemesi.
- [ ] **Otomatik kupon çeşitliliği ve piyasa marjı uyarısı:** Kupon önerisinde aynı tip pazarların (ör. `Çifte şans 12`) art arda yığılmasını sınırlama ve çoklu kombinede bileşik olasılık/oran risk uyarısını güçlendirme.

## 3. Kullanıcı kararı bekleyenler
- [ ] İsteğe bağlı salt-okunur web sürümü (barındırma gerektirir; yerel çalışma kuralına dokunur).
- [ ] Repo gizlilik durumu (geliştirme olgunlaşınca private'a çekme kararı kullanıcıda).
