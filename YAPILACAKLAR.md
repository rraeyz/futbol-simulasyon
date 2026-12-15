# Yapılacaklar

Yalnızca canlı veri/hesap birikimi veya kullanıcı kararı bekleyen dış bağımlılıklar burada tutulur.
Tamamlanan tüm fazlar ve kararlar [CLAUDE.md](CLAUDE.md) dosyasındadır. Son güncelleme: 15.12.2026 (v0.17.0).

## 1. Canlı veri veya dış erişime bağlı adımlar (kod altyapısı hazır)
- [ ] **Kadro katmanı canlı aktivasyonu (`≥ 80` çift kadrolu maç):** Altyapı + RAPM + gece ablasyonu (`lineup_calibration.auto`) hazır. Bu ortamda `football-data.co.uk` ISS/DNS engeline takıldığı, API-Football hesabı askıda olduğu ve ESPN toplu istek sonrası geçici HTTP 403 hız sınırına girdiği için `≥ 80` çift kadrolu gerçek maç çekilemedi; yerel kullanımda ESPN/WhoScored/FBref/API-Football verisi biriktiğinde gece ablasyonu otomatik çalışır.
- [ ] **Avrupa maçı sonrası bağlam tekrar ölçümü:** Dinlenme günü ablasyonu 5 ligde **3.279 gerçek maç** üzerinde ölçüldü (`config/context_coefficients.yaml`: test RPS `0,20295 → 0,20311`, iyileşmediği için açıklayıcı bırakıldı). UEFA maç sonuçları (ŞL/AL/KL) biriktiğinde Performans sayfasından tek tıkla yeniden ölçülebilir.
- [ ] **API-Football oran tazeliği ölçümü:** Hesap askıdan çıkıp anahtar eklendiğinde maçtan 45 dk önceki oran güncelleme sıklığı `odds_freshness` ile otomatik ölçülür.
- [ ] **Eksik Avrupa ligleri (ESPN kapsamı dışında):** `srb.1`, `ukr.1`, `hun.1`, `svk.1`, `svn.1`, `bul.1`, `cro.1` ESPN'de HTTP 400 döndürdü; `isr.1` ve `cyp.1` HTTP 200 ancak `events=0` döndürdü. Bu ligler (ör. Sırbistan Super Liga / Crvena Zvezda) yalnızca alternatif bir kaynak (örn. kullanıcı onaylı API-Football veya Sportmonks) üzerinden eklenebilir.

## 2. Kullanıcı kararı bekleyenler
- [ ] İsteğe bağlı salt-okunur web sürümü (FastAPI; sunucu/barındırma gerektirir).
- [ ] Repo gizlilik durumu (private'a çekme kararı kullanıcıda).
