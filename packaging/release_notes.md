## Futbol Maç Simülasyonu v0.18.2

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Acil Düzeltme: Açılışta `database is locked` Çökmesi Giderildi

- **Sıfır yazma kilidiyle hızlı açılış (`src/matchsim/db/repo.py`):**
  - Veritabanı şeması zaten güncelken (`PRAGMA user_version >= SCHEMA_VERSION`) `repo.connect()` artık her uygulama açılışında ağır `migrate` / `repair_duplicate_players` yazma işlemlerini tekrar çalıştırmaz.
  - Arka planda veri güncellemesi sürerken şema göçü gerekirse oluşan `OperationalError` (kilit) arayüzü çökertmeden güvenli şekilde atlanır ve sonraki açılışta tamamlanır.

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
