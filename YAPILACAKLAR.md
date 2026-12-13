# Yapılacaklar

Yalnızca canlı veri/hesap birikimi veya kullanıcı kararı bekleyen dış bağımlılıklar burada tutulur.
Tamamlanan tüm fazlar ve kararlar [CLAUDE.md](CLAUDE.md) dosyasındadır. Son güncelleme: 13.12.2026 (v0.10.0).

## 1. Canlı veri veya hesap birikimine bağlı adımlar (kod altyapısı hazır)
- [ ] **API-Football oran tazeliği ölçümü:** Hesap askıdan çıkıp anahtar eklendiğinde maçtan 45 dk önceki oran güncelleme sıklığının `odds_freshness` ile ölçülmesi (ücretsiz modda pasif).
- [ ] **Kadro katmanı canlı aktivasyonu:** Yerel veritabanında lig başına `≥ 80` çift kadrolu bitmiş maç biriktiğinde gece ablasyonu (`lineup_calibration`) katsayıları otomatik ölçer ve RPS iyileşirse açar.
- [ ] **Bağlam katmanı canlı aktivasyonu:** Yerel veritabanında `≥ 80` sonuçlanan kilitli tahmin biriktiğinde `context.ablation` dinlenme günü ve Avrupa fikstürü katsayılarını test eder.

## 2. Kullanıcı kararı bekleyenler
- [ ] İsteğe bağlı salt-okunur web sürümü (FastAPI; sunucu/barındırma gerektirir).
- [ ] Repo gizlilik durumu (private'a çekme kararı kullanıcıda).
