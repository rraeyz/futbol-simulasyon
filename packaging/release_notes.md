## Futbol Maç Simülasyonu v0.10.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Öne Çıkan Yenilikler

#### Model, Belirsizlik ve Kalibrasyon
- **Analitik parametre belirsizliği entegrasyonu:** Veri kademesine (`A/B/C/M`) ve model yöntemine göre log-normal $\lambda$ belirsizliği 5 noktalı Gauss-Hermite yöntemiyle skor matrisine analitik olarak entegre edildi; verisi zayıf veya ligler arası maçlarda aşırı emin olasılıklar yumuşar.
- **Elo köprüsü alt-lig / kupa sönümlemesi:** Farklı ligden gelen kupa veya yeni yükselen takımların alt ligdeki yüksek hücum/savunma oranları lig farkına göre sönümlenerek toplam gol şişmesi önlendi ve beraberlik katsayısı ($\rho = -0{,}08$) gerçekçi banda çekildi.
- **Ayrıntılı pazar kalibrasyonu ve yüksek güven denetimi:** Performans sayfasına **2,5 Üst Brier**, **Çifte Şans 12 Brier** ve `%60–70 / %70–80 / %80–90 / %90+` dilimlerinde model tahmini vs. gerçekleşen isabet denetimi (aşırı güven uyarılı) eklendi.
- **Katman 3 — Bağlam faktörleri ve Open-Meteo:** Dinlenme günü farkı, son 4 günde Avrupa maçı bayrağı, stadyum koordinatından deplasman mesafesi/rakım ve ücretsiz **Open-Meteo** maç saati hava durumu eklendi; bağlam ablasyonu Performans sayfasında şeffaf biçimde raporlanır.

#### Çoklu Maç Olasılık Senaryosu ve Veri Kaynakları
- **Çoklu maç senaryosu reformu:** Pazar çeşitliliği sınırı (aynı pazardan en fazla 1–3 seçim, varsayılan 2), yüksek belirsizlikli maç filtresi (Kademe M, farklı lig/kupa, az maçlı takımlar) ve 4+ maçlık kombinelerde bileşik olasılık/marj uyarısı eklendi.
- **ESPN ve `soccerdata` tam kapsam kontrolü:** ESPN özel tarih aralığı `future_days` hatası düzeltildi; **WhoScored, FBref, Understat (Rusya dahil 6 lig) ve Sofascore** için Ayarlar'a zaman aralığı, en güncel maç önceliği ve hızlı lig preset düğmeleri eklendi.
- **Süper Lig oyuncu şut vekili xG:** Gerçek xG'si bulunmayan liglerdeki oyuncular için şut/isabetli şut tabanlı şeffaf `~xG (vekil)` sütunu eklendi.

#### Tasarım, Arayüz ve Paylaşılabilir Çıktılar
- **Modüler arayüz ve 3 adımlı ilk kurulum (onboarding):** `maclar.py` alt bileşenlere (`app/components/`) ayrıldı; boş veritabanında ana ekranda 3 adımlı hızlı başlangıç rehberi açılır.
- **Özet kartlarında %80 güven aralığı ve hızlı kadro senaryoları:** 1-X-2, 2,5 Üst ve KG kartlarında %80 güven bandı gösterilir; kadro editörüne **Forvet yok / Kaleci yok / Rotasyon / Sıfırla** tek tık düğmeleri eklendi.
- **Paylaşılabilir analiz kartı ve açık karneler:** Maç ekranında **SVG analiz kartı** ve **Markdown özeti**, Sezon sayfasında **Markdown/CSV raporu**, Performans sayfasında **Açık Performans Karnesi (Markdown)** tek tıkla indirilebilir.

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
- `ruff check .` temiz, `pytest` (253 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı tarayıcı arayüz doğrulaması tamamlandı.
