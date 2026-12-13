## Futbol Maç Simülasyonu v0.15.2

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Düzeltmeler

- **`sqlite3.OperationalError: database is locked` kilit hatası kökten çözüldü:**
  - Tüm Streamlit görünüm sayfaları her yenilemede yeni ve kapatılmayan SQLite bağlantısı açmak yerine paylaşılan tek `ui.conn()` bağlantısını kullanır.
  - `repo.connect()` artık `60 sn busy_timeout`, `PRAGMA synchronous = NORMAL` ve 3 denemeli `WAL` kurulumu uygular; simülasyon kaydına (`service.run`) otomatik geri alma + artan beklemeli yeniden deneme (`repo.write_retry`) eklendi.
  - `espn.py` her skor ve maç kaydından hemen sonra `conn.commit()` yaparak ağ isteği beklerken veritabanı yazma kilidi tutmayı bıraktı.
  - Olağanüstü uzun bir arka plan kilidi anında bile `Yenile` / `Simüle et` kırmızı Python hatası yerine sade Türkçe uyarı gösterir.
- **Oyuncu profili sınırsız arama (`LIMIT 2000` kaldırıldı):**
  - Veritabanında 2.000'den fazla oyuncu biriktiğinde daha az dakikaya sahip oyuncuların (ör. Lamine Yamal, Cristiano Ronaldo) `Oyuncu profili` listesinde görünmemesi düzeltildi.
  - Sayfanın üstüne tüm veritabanında Türkçe/aksan duyarsız arayan **"Oyuncu veya takım ara"** kutusu eklendi; yazılan isim veya takım eşleştiğinde 1 dakikalık oyuncu bile anında listelenip açılır.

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
