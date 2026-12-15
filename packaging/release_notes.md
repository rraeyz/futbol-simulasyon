## Futbol Maç Simülasyonu v0.18.1

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Sportmonks Kapsamı 71 Lig/Kupa/Turnuvaya Genişletildi

- **15 Büyük Kulüp Kupası eklendi (`src/matchsim/ingest/sportmonks.py`):**
  - Türkiye Kupası, Türkiye Süper Kupa, İngiltere FA Cup, Carabao Cup, İspanya Copa del Rey, Almanya DFB-Pokal, İtalya Coppa Italia, Fransa Coupe de France, Hollanda KNVB Beker, Portekiz Taça de Portugal, Belçika Kupası, İskoçya Kupası, UEFA Süper Kupa, Copa Libertadores ve Copa Sudamericana.
  - Yerel kupa maçları aynı ülkedeki mevcut kulüp takımlarıyla eşleştirilerek takım çiftlenmesi engellenir.
- **9 Uluslararası Milli Turnuva eklendi (`national = 1` korumasıyla):**
  - FIFA Dünya Kupası, EURO, UEFA Uluslar Ligi, EURO Elemeleri, Dünya Kupası Elemeleri (Avrupa ve Güney Amerika), Copa América, AFCON ve Asya Kupası.
- **Ayarlar hızlı seçicileri güncellendi (`app/views/ayarlar.py`):**
  - Sportmonks kapsamına `Tümü (71)`, `Süper Lig + Büyük 5 + UEFA`, `Büyük kupalar (15)` ve `Milli + Eksik Avrupa (19)` hızlı seçicileri eklendi.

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
- `ruff check .` temiz, `pytest` tam paket geçti.
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) yeşilde doğrulandı.
