## Futbol Maç Simülasyonu v0.14.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Veri Kaynakları Genişletmesi ve Kısıtlamaların Kaldırılması

- **ESPN 23'ten 42 turnuvaya çıkarıldı (tam kapasite, ücretsiz ve anahtarsız):**
  - Canlı HTTP 200 ile doğrulanan 19 yeni lig ve kupa eklendi: Avusturya Bundesliga, İsviçre Süper Ligi, Danimarka Superliga, Norveç Eliteserien, İsveç Allsvenskan, Çekya 1. Ligi, Romanya Liga 1, Rusya Premier Ligi, Suudi Pro Lig, Meksika Liga MX, Japonya J1 League, FA Cup, Copa del Rey, DFB-Pokal, Coppa Italia, Coupe de France, Copa Libertadores, UEFA Uluslar Ligi ve FIFA Dünya Kupası.
- **ESPN ve Tarayıcı maç sınırı üst engelleri kaldırıldı:**
  - `ESPN tek seferlik maç sınırı` (eski tavan: 500) ve `Tarayıcı tek seferlik maç sınırı` (eski tavan: 20) üzerindeki kırmızı üst sınır kısıtlamaları kaldırıldı; artık dilediğiniz sayıyı girebilir veya **`0 = sınırsız`** kullanabilirsiniz.
  - Yüksek değerlerde işlem engellenmez; yalnızca hız sınırı/bekleme süresi hakkında bilgilendirici sarı uyarı gösterilir (işlem sırasında **"Güncellemeyi durdur"** ile istediğiniz an kesilebilir).
- **Understat (`RUS-Premier League`) düzeltmesi:**
  - Kurulu `soccerdata` sürümünde kaldırıldığı için tüm 5 büyük ligin Understat çağrısını bozan `RUS-Premier League` silindi; Understat artık Avrupa'nın 5 büyük liginde temiz çalışır ve olası boş/HTML yanıtta 6 ayrı kırmızı kutu yerine tek kısa uyarı gösterir.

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
- `ruff check .` temiz, `pytest` (274 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı doğrulaması tamamlandı.
