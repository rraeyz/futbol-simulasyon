## Futbol Maç Simülasyonu v0.17.1

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Ayarlar Sadeleştirmesi ve Sportmonks Anahtar Girişi

- **Kapalı kaynakların ayar kutuları gizlendi (`app/views/ayarlar.py`):**
  - `ESPN` anahtarı kapalıyken **ESPN kapsamı** kutusu artık ekranda görünmez.
  - `WhoScored` ve `FBref` ikisi de kapalıyken **Tarayıcı (WhoScored ve FBref)** kutusu artık ekranda görünmez.
- **Sportmonks anahtar girişi açıldı (`app/views/ayarlar.py`):**
  - **Ayarlar → Anahtarlar → Sportmonks** seçildiğinde API anahtarı eklenip yerel `.env` dosyasına güvenle kaydedilebilir (otomatik veri çekimi bağlayıcı tamamlanınca aktifleşir).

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
