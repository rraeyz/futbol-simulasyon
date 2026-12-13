## Futbol Maç Simülasyonu v0.10.1

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Hız, Kararlılık ve Canlı Takip İyileştirmeleri

- **Veri güncellemesi 100 kata kadar hızlandırıldı:** `load_international` (33.000+ milli maç) ve `football-data.co.uk` yükleyicisinde her 10 bilindik satırda yapılan gereksiz SQLite disk `commit` (fsync) fırtınası kaldırıldı; mevcut kayıtlar bellek kümesiyle anında atlanır, SSL/DNS engeli algılandığında 2 hatada hızlı durur.
- **"Güncellemeyi durdur" düğmesi düzeltildi:**
  - `Ayarlar → Veri kaynakları` güncelleme çubuğu `@st.fragment(run_every=2)` içine alındı (artık tüm sayfayı 0,5 saniyede bir yeniden yükleyip dondurmuyor).
  - İptal sinyali ağ beklemelerini (`wait_stop`) ve `football-data.org` uyku döngülerini anında keser; durdurulurken adım bilgisi ve **"Durduruluyor…"** uyarısı kalıcı olarak görünür.
- **Genel arayüz ve simülasyon hızı:** `score_matrix_uncertain` ve `%80 güven aralığı` (`prob_ranges`) saf NumPy matris operasyonlarıyla vektörize edilerek ~30× hızlandırıldı.
- **Canlı takip sayfası yenilendi:**
  - Üste **Lig filtresi** (varsayılan: Tümü; belirli lig seçildiğinde ESPN'den yalnızca o ligler çekilir), **Durum filtresi** (`Tümü / Canlı / Başlayacak / Biten`) ve **Takım arama** eklendi.
  - **"Canlı simüle et"** artık sayfanın en altında kaybolmak yerine **tam ekran canlı maç detay görünümüne** giriyor (büyük skorboard, 1-X-2 kartları, skor/alt-üst tabloları, olasılık grafiği, tek maç yenileme ve **"Ya şimdi gol/kırmızı kart olursa?"** anlık senaryosu).
  - `Otomatik yenile` açıkken düğme tıklamalarının tüm ligleri baştan çekip ekranı dondurma hatası giderildi.
  - ESPN `HTTP 403/429` hız sınırında 8 ayrı uyarı yerine ilk hatada durup tek açıklayıcı mesaj gösterme eklendi.
- **Bağlam katmanı ablasyonu:** Gerçek 3.279 maçlık kayan pencere ölçümü (`config/context_coefficients.yaml`) ve Performans sayfasına tek tık **"Geçmiş veride bağlam ablasyonunu ölç"** düğmesi eklendi (fiziksel yön kısıtlı).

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
- `ruff check .` temiz, `pytest` (255 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı doğrulaması tamamlandı.
