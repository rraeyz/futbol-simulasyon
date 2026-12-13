## Futbol Maç Simülasyonu v0.11.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Yenilikler ve Hata Düzeltmeleri

- **Eşleşmeyen takım sorununa kalıcı ve tek tıkla çözüm:**
  - `FC Iberia 1999` (`Iberia Tbilisi`) ve `FK Borac Banja Luka` (`Borac`) eşlemeleri yerleşik alias tablosuna eklendi.
  - **Veri durumu** sayfasında artık eşleşmeyen her takım için benzerlik puanlı kulüp önerisiyle **"🔗 Bağla"** ve **"➕ Yeni takım"** düğmeleri bulunuyor; kararlar yerel `team_aliases.local.yaml` dosyasına kalıcı olarak yazılır ve sonraki güncellemelerde bir daha uyarı vermez.
  - **Ayarlar** güncelleme sonucunda eşleşmeyen takım çıkarsa doğrudan **Veri durumu** çözücüsüne götüren hızlı düğme eklendi.
- **VPN / Ağ Modu + `football-data.co.uk` ve `API-Football` aç/kapa anahtarları:**
  - `Ayarlar → Veri kaynakları` altına **🛡️ VPN Kapalı Modu** (`API-Football` + `ESPN` açık, `football-data.co.uk` kapalı) ve **🌐 VPN Açık Modu** (`football-data.co.uk` açık, `API-Football` + `ESPN` kapalı) tek tık düğmeleri ile iki ayrı aç/kapa anahtarı eklendi.
  - `API-Football` kapalıyken programın hiçbir yerinden (güncelleme, maç kadrosu, toplayıcı) API anahtarıyla tek bir istek bile gönderilmez; VPN kaynaklı hesap askıya alma riski ortadan kalkar.
- **"Sonuç bekleniyor", `API-Football 0/100` ve `kulup: OperationalError` düzeltmeleri:**
  - Manuel **"Verileri şimdi güncelle"** akışına **API-Football** (`daily_job`) adımı da eklendi; açık ve anahtar kayıtlıysa biten maç skorları ve fikstür anında güncellenir.
  - SQLite bağlantısına 30 saniyelik `PRAGMA busy_timeout` ve süreçler arası dosya kilidi (`guncelleme.lock`) eklenerek arka plan toplayıcı ile arayüz çakışmasından doğan `kulup: OperationalError` hatası giderildi.
- **Program açıkken otomatik veri güncellemesi:**
  - `Ayarlar → Veri toplama` sekmesinde program açıkken yalnızca açık bırakılan kaynaklardan belirlenen saat aralığında (`1, 2, 3, 6, 12, 24` saat) otomatik veri güncellemesi açılıp ayarlanabilir.
- **Güncelleme sırasında ekranın yanıp sönükleşmesi (flicker) ve TheStatsAPI düzeltmesi:**
  - Güncelleme durduğunda yenileme tamamen kapanır (`run_every=None`), çalışırken de yalnızca güncelleme paneli sönükleşmeden (anti-flicker CSS) güncellenir.
  - `TheStatsAPI` ve `Sportmonks` gibi pasif/iskelet bağlayıcılar için açık bilgi kutusu eklendi ve eski form kalıntısı giderildi.
- **Oyuncu fotoğrafları ilk açılışta hızlı yüklenir:**
  - Saha çizimi öncesi eksik oyuncu fotoğrafları 8 paralel bağlantıyla en fazla 2 saniye beklenerek önbelleğe alınır; süre aşılırsa arayüzü dondurmadan arka planda tamamlanır.
- **Sızıntısız Öz-Öğrenme (Self-Learning) Motoru:**
  - Yeni `src/matchsim/eval/self_learn.py` modülü ham maç skorlarını veya xG gözlemlerini bozmadan; geçmiş kayan pencere ve sonuçlanan kilitli tahmin hataları üzerinden **yalnızca görülmemiş test diliminde RPS'i iyileştiren** `goal_w` (gol/xG ağırlığı), `sup_scale` (üstünlük ölçeği), sıcaklık kalibrasyonu, kadro ve bağlam katmanlarını otomatik günceller.
  - **Performans** sayfasına **🧠 Öz-öğrenme** kartı, en yüksek hatalı tahminler ve tek tıkla **"🧠 Öz-öğrenmeyi şimdi çalıştır"** düğmesi eklendi; gece ön-hesaplamada da otomatik çalışır.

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
- `ruff check .` temiz, `pytest` (261 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı doğrulaması tamamlandı.
