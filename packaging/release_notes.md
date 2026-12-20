## Futbol Maç Simülasyonu v0.19.4

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Arayüz Sekme, Filtre ve Toggle Gecikmelerinin Giderilmesi (`v0.19.4`)

- **`config.settings()` ve `.env` mtime tabanlı bellek önbelleği (`config.py`, `keystore.py`):**
  - `Ayarlar` sayfasında her tek tıklamada `config.settings()` 76 kez çağrılıp `yaml.safe_load()` ile 152 kez diskten saf Python YAML ayrıştırıyordu (**~1,45 sn** yalnızca YAML okuma gecikmesi).
  - Dosya değişiklik zamanı (`mtime_ns`, `size`) kontrollü bellek önbelleği ve `CSafeLoader` ile sunucu yanıt süresi **`1.455 ms` → `~70 ms` (20× hızlanma)** seviyesine indirildi; dosya değiştiğinde önbellek anında yenilenir.
- **`Kuponlar` sayfası filtre geçişi gecikmesi kaldırıldı (`kuponlar.py`, `ui.py`):**
  - `Kayıtlı kuponlarım` sekmesinde 50 kayıtlı kuponun her biri ayrı bir ağır `st.dataframe` (52 Canvas veri ızgarası) ile çizildiği için `Tümü / Yatan / Bekleyen` geçişlerinde tarayıcı 1,5–2 sn kilitleniyordu; hafif HTML tablosuna (`.ms-table`) ve 10'arlı sayfalamaya geçilerek geçişler **~28 ms**'ye indi.
  - Sekmeler tembel (lazy) bölüm seçiciye alındı; filtre değişiminde diğer sekmelerin sorguları çalışmaz.
- **`Ayarlar` sekmeleri ve kaynak anahtarları hızlandırıldı (`ayarlar.py`):**
  - 5 sekme tembel bölüm seçiciye alındı: `Veri kaynakları` sekmesinde ESPN/Sofascore anahtarına basıldığında artık `Görünüm` sekmesindeki 3.867 takımlık multiselect, 553 saat dilimi veya `Analiz yazısı` model listesi yeniden çalıştırılmaz.
  - Toggle anahtarları `session_state` üzerinden tek kaynaklı yönetilerek tıklama sonrası geri zıplama engellendi; `Favori takımlar` aramalı hızlı yüklemeye geçirildi.

### v0.19.3 Kupon Pazar Seçicisi (Bu Sürüme Dahildir)

- **Çifte şans ve `1.5 Üst / 3.5 Alt` yığılması kaldırıldı (`service.py`, `kuponlar.py`, `coupon.py`):**
  - Kupon üreticisine **Dahil edilecek pazarlar** seçicisi eklendi: varsayılan olarak yalnızca ana analitik pazarlar (**`MS (1 / X / 2)`**, **`2.5 Alt / Üst`**, **`KG Var / Yok`**) aktiftir; **`Çifte şans`** ve **`1.5 Üst / 3.5 Alt`** varsayılan olarak kapalıdır (isteyen tek tıkla açabilir).
  - Risk düzeyi aralıkları ana pazarlara göre gerçekçi hale getirildi (`Düşük risk: %62–88`, `Orta risk: %50–68`, `Yüksek risk: %35–52`), aynı pazardan en fazla varsayılanı `1` yapıldı ve ana pazarlara sıralama önceliği verildi.

### v0.19.2 Arayüz Donma Giderme (Bu Sürüme Dahildir)

- **`Oyuncu profili` ve sayfa arası 10–15 sn donma giderildi (`player_value.py`, `oyuncu.py`):**
  - `ws_to_api()` her sayfa açılışında ve aramada 1,08M satırlık `player_match_stats` tablosunu 3 kez baştan tarayıp ~800 bin satırı Python belleğine çekiyordu; önbellekleme, hızlı kısa devre ve SQL toplu özet (`avg`) ile **milisaniye** seviyesine indi.
  - `Oyuncu profili` sayfasındaki 1,08M satırlık tam oyuncu listesi `@st.cache_data` ve ön-normalize adlarla önbelleklendi; takım içi sıralama sorgusundaki indeksi devre dışı bırakan `coalesce(s.team_id, p.team_id)` kaldırılarak `idx_pms_team_match` kullanımına geçildi.

### v0.19.1 Hızlı Veri Güncelleme Ara Sürümü (Bu Sürüme Dahildir)

- **Güncelleme sonundaki 3,5+ dakikalık "Sofascore'da takılı kalma" giderildi (`scheduler.py`):**
  - Sofascore aslında 0,0 sn'de geçmesine rağmen hemen sonrasında `free_job` içinde tüm 33.500+ maçlık ağır kadro kalibrasyonu (`run_if_missing=True`) ve koşulsuz 94k oyuncu ikiz taraması çalıştığından ilerleme çubuğu son adımda 3,5+ dakika donuyordu.
  - Ağır kadro kalibrasyonu artık veri güncellemesini bloklamaz (`run_if_missing=False`); oyuncu ikiz taraması yalnızca yeni kadro/oyuncu eklendiyse ve ilerleme metni güncellenerek çalışır.
  - Kapalı tutulan kaynaklar (Sofascore, FBref, WhoScored, Understat, API-Football, football-data.co.uk vb.) artık aktif adım listesine eklenmez, başta tek satırda atlandığı bildirilir.
- **`beyondELO` 245 sn → <1 sn hızlandırıldı (`free_sources.py`):**
  - 3.500+ kulüp için her seferinde tüm `teams` tablosunu tarayan N+1 sorgu döngüsü tek seferlik bellek içi eşleştirmeye (`O(1)`) alındı.

### v0.19.0 ile Gelen Ana Yenilikler (Bu Sürüme Dahildir)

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
