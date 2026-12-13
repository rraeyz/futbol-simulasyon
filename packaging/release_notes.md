## Futbol Maç Simülasyonu v0.12.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Öne Çıkan Yenilikler ve Kritik Düzeltmeler

- **API-Football 0/100 kota hatası çözüldü:** `router.Routed` sınıfında eksik olan `raw_dir`, `match()` ve `injuries()` metodları eklendi; `api_football` adımının ilk çağrıda `AttributeError` ile düşmesi giderildi. Artık açık ve anahtar kayıtlıyken dünkü/bugünkü biten maç skorları, fikstür ve kadrolar gerçekten çekiliyor.
- **Hızlı artımlı güncelleme + paylaşılan süreç durumu + isteğe bağlı canlı loglar:**
  - Kısa süre önce başarıyla çekilen arşiv kaynakları ayar değişmediği sürece yeniden okunmadan atlanır; yeni lig veya daha geniş zaman aralığı seçildiğinde imza değiştiği için tam tarama otomatik yapılır (eski verinizi tamamlamanız engellenmez). İstenirse **"Tam yeniden tara"** kutucuğuyla zorla tarama yapılabilir.
  - ESPN zaten skoru ve 2 takım kadrosu tamamlanmış eski günleri SQL'de atlar; biten maçın eksik skorunu kadro veya maç sınırına takılmadan her zaman yazar.
  - Arka plan toplayıcı çalışsa bile arayüz aktif adımı ve ilerleme çubuğunu gösterir; istenirse **"📋 Güncelleme günlüklerini (log) göster"** anahtarıyla adım adım canlı loglar izlenebilir.
- **Ayarlar hızlı seçim & VPN Modu düğmeleri düzeltildi:**
  - **VPN Kapalı / VPN Açık Modu**, ESPN (**İlk 6 lig / İlk 8 / İlk 12 / Tümü**) ve tarayıcı lig preset düğmelerindeki Streamlit `session_state` senkronizasyon hatası `on_click` geri çağırımlarıyla kesin olarak giderildi.
  - ESPN zaman aralığına **`Son 1 yıl`**, **`Son 2 yıl`** ve **`Son 3 yıl`** eklendi; yaygın 16 ESPN kulübü (Wolves, QPR, West Brom, St Etienne vb.) yerleşik alias listesine eklendi.
- **Canlı takip yenilendi:**
  - Canlı taramadan gelen **biten maç skorları veritabanına otomatik yazılır** (çekilen veri boşa gitmez; Maçlar ekranındaki "Sonuç bekleniyor / Oynanıyor" kartları anında güncellenir).
  - Canlı maç detay görünümüne **Çifte Şans (`1X, 12, X2`)**, **KG Var/Yok**, **Alt/Üst (`0.5–4.5`) + adil oranlar**, ayrı **Olasılık değişimi grafiği** ve **🎫 Canlı kupona ekle** eklendi.
  - Maç içi senaryodaki `0-0` bug'ı maça özel anahtarlarla giderildi; tek tık **"⚽ Gol atarsa / 🟥 Kırmızı kart"** düğmeleri ve **Şu an vs. Senaryo fark tablosu** eklendi.
  - **"← Canlı maç listesine dön"** hayalet kart ve zorla yeniden tarama sorunu çözüldü.
- **Takım/Oyuncu profilleri, oyuncu bazlı xG ve biten maç ekranı:**
  - Favori takımınız yoksa **Takım** ve **Oyuncu** profilleri artık rastgele takım/oyuncu açmadan temiz seçim ekranıyla başlar; favori eklerseniz doğrudan favoriniz açılır.
  - `player_match_stats.xg` (FBref) mevcut olduğunda kadro gücü endeksindeki hücum katkısına (`0.5·gol + 0.5·xG + asist + 0.2·isabetli şut`) otomatik katılır.
  - Biten maç simülasyon ekranının en üstünde büyük **Gerçek Skor (`✅ Maç Bitti`)** ve altında model ön-tahmini gösterilir; beraberlik maçında `RPS 0,122` gibi güçlü bir skora *"kötü"* diyen yanıltıcı metin düzeltildi.
- **Performans sayfası sadeleştirildi & Yapay Zeka analizi güçlendirildi:**
  - **Performans** sayfası üstte *"Hepsi gece otomatik çalışır; sizin bir şey yapmanız gerekmez"* rehberiyle **3 düzenli sekmeye** (`📊 Başarı Özeti`, `🧠 Otomatik Öğrenme ve Katmanlar`, `🔬 Geçmiş Testler ve Arşiv`) ayrıldı.
  - **Yapay Zeka (LLM) Maç Analizi** dağınık paragraflar yerine kısa, taranabilir başlıklar, modelin kesin olasılıklarından **3 risk profili (Temkinli / Dengeli / Riskli)**, model eleştirisi ve biten maçlar için **Maç Sonu Değerlendirmesi** üretecek şekilde yenilendi (sayı doğrulaması ve *"Bu bir bahis tavsiyesi değildir."* kuralı korunur).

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
- `ruff check .` temiz, `pytest` (268 geçti, 6 ağ testi anahtar yoksa atlandı).
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) ve canlı etkileşimli tarayıcı doğrulaması tamamlandı.
