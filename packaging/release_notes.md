## Futbol Maç Simülasyonu v0.13.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Model, Veri Kalitesi ve Analiz İyileştirmeleri

- **Bilimsel walk-forward ablasyonuyla model doğruluğu artırıldı:**
  - 6 büyük ligde (1.182 ayar / 596 görülmemiş test maçı) zaman sönümü (`XI`) ve `L2` ablasyonu yapıldı: `XI = 0,002` ile kısa form gürültüsüne aşırı uyum önlenerek görülmemiş test RPS'i **`0,19894 → 0,19848` (`-0,00047`)** iyileşti.
  - **Yerel lig-içi Elo ayrımı:** Lig içi maçlarda yalnızca yerel lig maçlarından hesaplanan Elo kullanılarak Avrupa kupalarındaki ağır yenilgilerin yerel lig tahminlerini kirletmesi engellendi (görülmemiş 596 lig maçında RPS **`0,19862 → 0,19848`**, `-0,00014`).
  - `self_learn.fit_model_params` içindeki `elo.walk_forward` hatası `elo.run` ile giderildi.
- **Lig / Avrupa xG pencere tutarlılığı (`dossier.py`):**
  - xG kıyaslaması artık **yalnızca xG'si bulunan aynı maçların gol ortalamasıyla** (`ayni_maclarda_attigi_gol_ort` / `ayni_maclarda_yedigi_gol_ort`) yapılır; Avrupa kupası maçları yerel lig xG'siyle karıştırılmaz ve `turnuva_dagilimi` ile ayrı özetlenir.
- **Çelişkisiz ve gerçek yüksek getirili Risk Profilleri (`preview.py`):**
  - **Dengeli** profilde önerilen bir pazarın (ör. `2,5 Üst`, `KG Var`) tam zıddı (`2,5 Alt`, `KG Yok`) artık **Riskli** profilde listelenmez.
  - **Yüksek Getirili / Riskli profil** artık skor matrisinden ana senaryoyla tutarlı yüksek oranlı seçenekler (`MS + 2,5 Üst`, `2+ farkla kazanır (-1,5 Handikap)`, `Gol yemeden kazanır`, `En olası 3 skor kümesi`) üretir.
- **Dürüst sakatlık durumu, bağlam netliği ve 2 ondalıklı sayılar:**
  - Sakat/cezalı verisi çekilmemiş maçlarda artık *"bildirilen eksik yok"* yerine açıkça **"sakat/cezalı verisi bu maç için çekilmedi (bilinmiyor)"** bilgisi verilir.
  - Dinlenme farkının modele dahil olup olmadığı (`baglam_modele_dahil`) açıkça belirtilir; `1,848` gibi 3 ondalıklı makine sayıları 2 ondalığa (`1,85`) yuvarlanır.
- **Derin analiz sekmesine Skor Kümesi kartları eklendi:**
  - Tek skorun doğası gereği düşük olasılık vermesi nedeniyle **En olası 3 skor toplamı** (ör. `0-2 / 1-2 / 0-3` ve adil oranı) ve **Toplam gol bandı** (`0–1 gol / 2–3 gol / 4+ gol`) kartları eklendi.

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
- `ruff check .` temiz, `pytest` (273 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı doğrulaması tamamlandı.
