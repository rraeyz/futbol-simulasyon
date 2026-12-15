## Futbol Maç Simülasyonu v0.17.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Sızıntısız Walk-Forward Değerlendirme, Kadro Sınırı, Lig Bazlı Öğrenme ve Saf Model Takibi

- **Sızıntısız Walk-Forward Değerlendirme Modülü (`eval/walkforward.py`) ve CLI (`matchsim eval-models`):**
  - Her maç yalnızca başlama haftasının Pazartesi 00:00 UTC'sine kadar olan verilerle tahmin edilerek **Saf model**, **Piyasa (Pinnacle/Shin)** ve **Hibrit** yan yana ölçülür.
  - 4.000 oranlı kulüp maçı (2.400 doğrulama + **1.600 görülmemiş test**) baz ölçüm sonuçları:
    - **Genel test (n=1.600):**
      - Saf model: 1-X-2 RPS `0,20576` · Favori isabeti `%52,9` · `≥%70` başarı `%76,7` (`n=4.923`) · `≥%80` başarı `%83,1` (`n=1.350`) · Gol MAE `1,397` · 2.5 Üst `%56,2` (Brier `0,2432`).
      - Piyasa: 1-X-2 RPS `0,19845` · Favori isabeti `%53,9` · `≥%70` başarı `%78,9` (`n=2.952`) · `≥%80` başarı `%87,8` (`n=835`) · 2.5 Üst `%59,5` (Brier `0,2370`).
      - **Hibrit:** 1-X-2 RPS `0,19925` · Favori isabeti **`%54,8`** (piyasadan yüksek) · `≥%70` başarı `%78,1` (`n=4.987`) · `≥%80` başarı `%86,1` (`n=1.449`) · Gol MAE `1,380` · 2.5 Üst `%58,4` (Brier `0,2381`).
    - **Kademe A/B (bol verili lig içi, n=263):** Hibrit favori isabeti **`%57,8`**, `≥%70` başarı **`%81,2`**, `≥%80` başarı **`%89,8`** (piyasanın `%87,5`'inden yüksek).
- **Performans Sayfasında Saf Model · Piyasa · Hibrit Karşılaştırması (`app/views/performans.py`):**
  - Başarı Özeti sekmesine üç kaynağın favori isabeti, `≥%70` / `≥%80` tutma oranı, 1-X-2 RPS, gol MAE, 2.5 Üst isabeti/Brier ve beraberlik kalibrasyonunu gösteren tablo ile tek tıkla **Karşılaştırmayı yenile (≈1500 maç)** düğmesi eklendi.
- **Kadro Katmanı Sınırlandırması (`model/lineup_adjust.py`, `service.py`):**
  - Az veride tahmini 11 değişikliklerinin `±0,5` gollük aşırı sıçrama yaratmasını önlemek için log-çarpan sınırı (`MAX_LOG = 0,20`, yaklaşık `±%22`) ve Tahmini 11 belirsizliği daraltması (`EST_XI_SCALE = 0,5`) eklendi.
- **Lig Bazlı Öğrenilen Parametreler Altyapısı (`model/league_params.py`, `eval/league_tuning.py`):**
  - `DATA_DIR/lig_parametreleri.yaml` üzerinden lig bazlı zaman sönümü (`xi`), piyasa ağırlığı (`market_w_ab`, `market_w_cm`) ve küresel `draw_k` / `fast_w` desteği eklendi ve gece öz-öğrenme akışına (`self_learn.run_all`) bağlandı.
  - Yalnızca en az 300 örneğe sahip liglerde hem lig hem genel görülmemiş test RPS'ini iyileştiren parametreler kabul edilir.
- **Bilimsel Ablasyonla Korunan Varsayılanlar (`dixon_coles.py`, `sim/analytic.py`):**
  - **Beraberlik düzeltmesi (`DRAW_K`):** 4.000 maçta model beraberliği eksik tahmin etmediği için (test: `%24,46` tahmin vs `%23,56` gerçek, `+0,89p`; `draw_k=0,06` test RPS `0,20576 → 0,20591`) varsayılan `0,0` bırakıldı.
  - **İki hızlı güç ve xG formu (`FAST_W`, `XI`):** `FAST_W=0,25/0,40` gol MAE (`1,397 → 1,388`) ve 2.5 Üst Brier'ı (`0,2432 → 0,2423`) iyileştirmesine karşın test 1-X-2 RPS'ini kötüleştirdiği için (`0,20576 → 0,20630`) varsayılan `FAST_W = 0,0`, `XI = 0,002` korundu; altyapı gelecekteki daha zengin xG verisiyle yeniden ölçüme hazır.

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
