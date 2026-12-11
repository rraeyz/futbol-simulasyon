# Futbol Maç Simülasyon Motoru

Seçilen iki takımın maçını o gün sahaya çıkacak kadroya göre simüle edip 1-X-2, Alt/Üst, KG ve skor
olasılıklarını veren, **yerelde çalışan** bir analiz aracı. Öncelik: Trendyol Süper Lig, UEFA Şampiyonlar
Ligi, UEFA Avrupa Ligi.

> **Bu bir bahis tavsiyesi değildir.** Program yalnızca model olasılıkları üretir; hiçbir sonuç kesin değildir.

Kurallar ve yol haritası: [CLAUDE.md](CLAUDE.md).

## Kurulum (Windows ve Linux)

```bash
uv sync                      # Python 3.12 ve bağımlılıklar
cp .env.example .env         # anahtarları girin (veya Ayarlar sekmesinden)
uv run streamlit run app/streamlit_app.py   # arayüz: http://localhost:8501
```

Gece/gündüz görünümü: sağ üstteki ⋮ menüsü → **Settings** → tema (Açık / Koyu / Sistem).

## Komutlar

```bash
uv run python -m matchsim status                              # kota ve tablo sayıları
uv run python -m matchsim collect                             # oran + kadro toplayıcı (açık kalmalı)
uv run python -m matchsim collect --once                      # günlük işi bir kez çalıştır
uv run python -m matchsim load-league --league 203 --season 2024  # bir lig-sezonun sonuçları (1 istek)
uv run python -m matchsim elo                                 # ClubElo listesi + kapsam raporu
uv run python -m matchsim tier "Palmeiras"                    # takımın veri kademesi
uv run pytest -q
```

## Veri kaynakları

| Kaynak | Kullanım | Maliyet |
| --- | --- | --- |
| [API-Football](https://www.api-football.com/) | Fikstür, kadro, oyuncu maç istatistikleri, maç öncesi oranlar | Ücretsiz plan (100 istek/gün) |
| [ClubElo](http://clubelo.com/) | Avrupa kulüpleri için Elo puanları | Ücretsiz |
| [football-data.org](https://www.football-data.org/) | Yedek sonuç verisi | Ücretsiz (anahtar gerekir) |
| [Open-Meteo](https://open-meteo.com/) | Maç saati hava durumu | Ticari olmayan kullanımda ücretsiz |

Ücretli kaynaklar (Sportmonks, The Odds API, TheStatsAPI vb.) isteğe bağlıdır; anahtar girilmezse sistem
ücretsiz yoldan çalışır. Ham API verisi ve veritabanı (`data/`) depoya eklenmez.
