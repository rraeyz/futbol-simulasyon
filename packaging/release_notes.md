## Futbol Maç Simülasyonu v0.16.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### En Yüksek Doğruluklu Hibrit Model, Gerçekçi xG/Şut Ağırlığı ve Tek Kutu Oyuncu Araması

- **Belirsizliğe Duyarlı Piyasa + İstatistiksel Model Hibrit Katmanı (`market_blend`):**
  - 1.500 oranlı bitmiş maç üzerinde sızıntısız walk-forward testiyle doğrulandı:
    - **Kademe A/B (lig içi):** Saf model RPS `0,19783`, saf piyasa `0,19488` → **Hibrit `0,19471`** (hem saf modelden hem saf piyasadan daha isabetli).
    - **Kademe C/M ve Avrupa kupaları:** Saf model RPS `0,20821` → **Hibrit `0,20154`** (`-0,0067` RPS iyileşmesi).
    - **Tüm pazarlar (n=250):** 1-X-2 RPS `0,20396 → 0,19926`, 2.5 Üst Brier `0,24357 → 0,24289`, KG Var Brier `0,24468 → 0,23962`; **%75+ yüksek olasılık diliminde** gerçek tutma oranı `%77,6 → %79,9` (ortalama tahmin `%80,7` ile neredeyse kusursuz kalibrasyon).
  - Piyasa olasılığı (yalnızca maç öncesi oranlar, sıfır veri sızıntısı) ters-lambda (2D log-λ) çözücüsüyle doğrudan `(lambda_home, lambda_away)` üzerine işlenir; böylece 1-X-2, skor matrisi, en olası skorlar, Alt/Üst, KG Var, Çifte Şans ve kupon olasılıkları tek bir tutarlı dağılımdan üretilir.
  - Maç özetindeki **Piyasa ile karşılaştırma** kartında **Saf model**, **Piyasa** ve **Nihai (Hibrit)** sütunları yan yana şeffafça gösterilir. **Ayarlar → Simülasyon** sekmesinden tek tıkla açılıp kapatılabilir veya Kademe A/B (%65) / Kademe C-M-Avrupa (%78) ağırlıkları ayarlanabilir.
- **Gerçek xG vs İsabetli Şut (Sözde-xG) Ağırlık Ayrımı (`dixon_coles.py`):**
  - Süper Lig gibi gerçek xG verisi bulunmayan liglerde yalnızca isabetli şut vekilinin (`GOAL_W = 0,50`) bitiriciliği düşük takımları şişirmesi düzeltildi: gerçek xG olan maçlarda `%55` gol / `%45` xG, yalnızca isabetli şut vekili olan maçlarda **`%75` gerçek gol / `%25` şut** ağırlığı uygulanır (`2026-27` sezonunda 806 lig maçında ve Süper Lig'de RPS iyileşti).
- **Kupon Güvenilirliği:**
  - Çoklu maç senaryosu artık piyasa destekli hibrit olasılıkları kullanır; yüksek belirsizlik kapısı açıkken piyasa oranı olmayan eksik verili maçları ve saf model ile piyasa arasında `≥ 15` puan uçurum bulunan maçları eler, `≥ 12` puan fark olanları kart üzerinde açıkça uyarır.
- **Oyuncu Profili Tek Arama Kutusu UX (`oyuncu.py`):**
  - İki ayrı arama kutusu karmaşası kaldırıldı. Tek arama kutusuyla tüm veritabanında (`12.000+` oyuncu) Türkçe/aksan duyarsız anında arama yapılır; tek eşleşme (ör. `Cristiano Ronaldo`, `Lamine Yamal`) doğrudan profili açar, çoklu eşleşmede sade sonuç listesi çıkar.

---

### Kurulum

#### Windows
1. Aşağıdaki `FutbolSim-Kurulum.exe` dosyasını indirip çalıştırın (yönetici izni istemez).
2. SmartScreen uyarısı çıkarsa **Ek bilgi → Yine de çalıştır** seçin.
3. Başlat menüsü veya masaüstü kısayolundan **Futbol Maç Simülasyonu** uygulamasını açın.

#### Linux
```bash
curl -fsSL https://github.com/rraeyz/futbol-simulasyon/releases/latest/download/install.sh | sh
```
Kaldırmak için: `sh install.sh --uninstall`.

---

### Doğrulama
- `ruff check .` temiz, `pytest` (283 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı doğrulaması tamamlandı.
