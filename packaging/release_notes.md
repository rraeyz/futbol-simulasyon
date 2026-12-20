## Futbol Maç Simülasyonu v0.19.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Öne Çıkan Yenilikler ve Düzeltmeler

- **🎫 Ayrı Kuponlar Sayfası, Otomatik Sonuç Takibi, Öz-Öğrenme ve AI İncelemesi (`app/views/kuponlar.py`, `src/matchsim/coupons.py`):**
  - Yan menüye bağımsız **Kuponlar** sayfası eklendi: akıllı kupon üretme, kayıtlı kuponları maç sonuçlarıyla otomatik sonuçlandırma (`✅/❌/⏳`) ve **Pazar Bazlı Öz-Öğrenme** sekmesi.
  - Model, sonuçlanan kupon ayakları (2× ağırlık) ve bitmiş maç tahminlerinden her pazar grubunun (`Maç sonucu`, `Çifte şans`, `Alt / Üst`, `Karşılıklı gol`) ve veri kademesinin (`A/B/C/M`) gerçek tutma performansını ölçerek aşırı iyimser pazarları otomatik dengeler.
  - Tek tıkla **Yapay Zeka Kupon İncelemesi** (tuzak ayak, Kademe C/M ve kupa riski analizi) eklendi.
  - Ters duran *"Olasılık bandı"* etiketi **Risk düzeyi** (`Düşük risk = %75–92`, `Orta`, `Yüksek`, `Çok yüksek`) olarak düzeltildi; piyasa hibritli ve model–piyasa farkı küçük (`<10 puan`) Avrupa/kupa maçlarında her maça *"⚠️ yüksek belirsizlik"* basılması giderildi.

- **🧹 Veritabanı Bütünlüğü, Mükerrer Takımlar ve Transferli Oyuncular (`src/matchsim/db/aliases.py`, `repo.py`, `sportmonks.py`, `lambdas.py`):**
  - **Ulusal kupa hatası giderildi:** `domestic_league()` artık Copa del Rey, Türkiye Kupası, FA Cup gibi ulusal kupaları yerel lig saymaz; lig maçlarının yanlışlıkla *"Farklı lig eşleşmesi"* olarak sönümlenmesi ve puan durumunda kupa sırası görünmesi düzeltildi.
  - **Mükerrer takımlar birleştirildi:** `Deportivo A Coruña / La Coruna`, `Bayer 04 Leverkusen / Leverkusen`, `Borussia Mönchengladbach / M'gladbach`, `FSV Mainz 05 / Mainz`, `Hamburger SV / Hamburg`, `Leicester / Leicester City`, `Czech-Republic / Czech Republic` vb. tüm çift kayıtlar temizlendi.
  - **Bozuk rakip kadro (Lugano / `NAN`) temizliği:** Sportmonks'tan rakip ilk 11'inin `position=NULL` olarak karşı takıma yazıldığı maçlar temizlendi ve `parse_fixture()` tarafında baştan engellendi.
  - **Transferli oyuncu geçmişi birleştirme:** `sportmonks_id` ve tarih çakışmama + kaleci/saha kontrolüyle kulüp değiştiren oyuncuların (`Mason Greenwood` Marseille ↔ Fenerbahçe gibi) geçmiş xG ve puan verileri tek oyuncuda toplandı.

- **⚡ Hız Optimizasyonu, Geri Tuşu ve Arayüz İyileştirmeleri (`app/views/maclar.py`, `ayarlar.py`, `lineup_ui.py`, `media.py`):**
  - 1,47M+ satırlık `lineups` ve 1,08M+ satırlık `player_match_stats` tablolarına eksik indeksler (`idx_lineups_team_match`, `idx_lineups_player`, `idx_pms_team_match`, `idx_team_aliases_team_src`, `idx_players_sm_id`) ve SQLite bellek/cache pragma ayarları eklendi; aktif kadro sorgusu **7,3 sn → 2 ms** seviyesine indi.
  - **Aktif kadro filtresi ve yeniden simüle et:** Kadro düzenleyici varsayılan olarak son 120 günde süre/kadro almış aktif oyuncuları listeler (*"Eski oyuncuları göster"* seçeneğiyle); doğrudan **🔄 Seçili 11 ile yeniden simüle et** düğmesi eklendi ve sayfa açılışındaki gereksiz çift simülasyon kaldırıldı.
  - **Tarayıcı Geri tuşu düzeltildi:** Maç detayından tarayıcının geri tuşuna basıldığında URL (`?sim=`) ile durum eşitlenerek temiz biçimde `Maçlar` listesine dönülür.
  - **Kulüp armaları ve oyuncu fotoğrafları:** Önbellekteki `crests` logolarının atlanması düzeltildi, görünür kartlarda arka plan ön-indirme açıldı ve Sportmonks CDN (`logo_url` / `photo_url`) desteği eklendi.
  - **AI Maç Önü Analizi (`HTTPError` ve şablon):** Hata durumunda gerçek HTTP durum kodu/nedeni gösterilir, Gemini/OpenRouter için otomatik ücretsiz yedek model zinciri denenir ve şablon yedeği artık 3 risk profilindeki öne çıkan pazarları da içerir.
  - **Dinamik simülasyon & Ayarlar:** Tekrarlanan `Hata payı (%95)` sütunu yerine `Fark` (`Dinamik − Analitik`) sütunu eklendi; `Monte Carlo tekrar sayısı` ve `Tohum` ayarları **⚙️ Gelişmiş ayarlar** altına alındı; Sportmonks/ESPN büyük lig seçicileri açılır kutulara alınarak ayar ekranı takılması giderildi.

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
- Canlı arayüz doğrulaması (`/browser`) ve GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) yeşilde doğrulandı.
