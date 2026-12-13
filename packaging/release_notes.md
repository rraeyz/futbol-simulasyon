## Futbol Maç Simülasyonu v0.15.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Oyuncu xG Entegrasyonu, İsim Birleştirici ve Tablo İyileştirmeleri

- **Understat oyuncu xG entegrasyonu (5 büyük lig):**
  - `load_understat_xg` artık yalnızca maç xG'sini değil, 5 büyük ligde (Premier League, La Liga, Serie A, Bundesliga, Ligue 1) eşleşen maçların eksik oyuncu xG'lerini de (`player_match_stats.xg`) doldurur.
  - Yalnızca `xg` alanı boş olan maçlar en yeniden eskiye taranır, disk önbellekli ve parçalı kayıtlıdır (`control.should_stop()` ile anında durdurulabilir); mevcut FBref/diğer xG verileri asla ezilmez.
  - Süper Lig gibi ücretsiz gerçek xG kaynağı olmayan liglerde şut/isabetli şut tabanlı `~xG (vekil)` hesabı yedek olarak korunur.
- **Takım içi oyuncu adı eşleştirici (`A. Bardakci` ↔ `Abdülkerim Bardakcı`):**
  - Türkçe ve Avrupa aksanlı karakter sadeleştirmesi (`ç/c, ğ/g, ı/i, ö/o, ş/s, ü/u`) + ön ad kısaltma eşleştirmesi hem `repair_duplicate_players` hem `lineup_editor` tarafında güçlendirildi.
  - Aynı takımdaki kısaltma ve tam ad kayıtları (aynı ilk harf + soyadı tekilse; kardeş/ikiz çakışması varsa dokunulmaz) tek oyuncu kimliğinde birleştirilir, farklı kaynaklardan gelen `rating` ve `xg` değerleri aynı satırda toplanır.
  - Her veri güncellemesi sonunda `repair_duplicate_players` otomatik çalışır.
- **Tablolarda ham `None` yerine `—` ve Keşfet arama ipucu:**
  - Keşfet (Oyuncular, Takımlar, Maç dökümü), Oyuncu profili ve Takım kadro tablolarında eksik sayısal hücrelerde ham Python `None` metni yerine temiz `—` ve Türkçe ondalık gösterimi uygulanır.
  - Keşfet → Oyuncular sekmesinde aranan oyuncu varsayılan `En az dakika: 270` filtresi altında kalıyorsa, `0` yapılarak görülebileceğini bildiren açıklayıcı ipucu gösterilir.
- **Model doğrulama (kısa form ablasyonu):**
  - 6 büyük ligde 597 görülmemiş test maçı üzerinde yapılan walk-forward deneyinde kısa dönem (6 maç) form ağırlığı eklemenin RPS'i kötüleştirdiği (`beta=0.0` en iyi: `0,19870`) bilimsel olarak doğrulandı; mevcut `XI = 0,002 + yerel lig Elo` mimarisi korundu.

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
- `ruff check .` temiz, `pytest` (279 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı doğrulaması tamamlandı.
