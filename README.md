# Futbol Maç Simülasyonu

Seçtiğin iki takımın maçını hesaplayıp **1-X-2, Alt/Üst, karşılıklı gol ve skor olasılıklarını** veren,
bilgisayarında çalışan bir program. Kulüp maçları ve milli maçlar dahil.
Arayüz tarayıcında açılır, internete bir şey yüklemez.

> **Bu bir bahis tavsiyesi değildir.** Program olasılık hesaplar; hiçbir sonuç kesin değildir.

## v0.22.0 ile analiz

- **Maçlar** ekranında liste ve kart görünümü arasında geçiş yap. Renkli şerit sırasıyla ev sahibi, beraberlik ve deplasman olasılıklarını gösterir. Otomatik tahmin varsa öncelikle o gösterilir. Kaydedilmiş bir senaryo farklı olasılıklar içerebilir.
- **Performans → Genel bakış** altında son 10, 30 veya 50 maçın hareketli ortalamasını izle. Piyasa karşılaştırmasını açtığında yalnızca kapanış oranı olan maçlar iki seriye de dahil edilir.
- **Kuponlar → Seçimleri düzenle** bölümünde maçları çıkar veya geri ekle. Kayıt anında yalnızca kalan seçimler saklanır. Doğru seçim sayısı grafiğinde maçların bağımsız olduğu varsayılır.

- **Maçlar → Kadrolar** bölümünde taktik tahtasında iki mevkiye dokunarak oyuncuların yerini değiştir. Yalnızca yer değişimi tahmini etkilemez. Oyuncu değişikliğini senaryo olarak hesaplayabilirsin.
- **Oyuncu** sayfasında ikinci oyuncuyu arayarak ortak dönemde karşılaştır. **Takım** sayfasında sezon kadrosuna bak.
- **Performans** sayfasında lig seçerek 12 modeli karşılaştır. Deneyler kayıtlı tahmin ayarlarını korur. İsabet aralığı geçmiş test maçlarına, dinamik simülasyonun hata payı ise örnekleme değişkenliğine aittir.
- **Veri durumu** bölümünde maçtan önce alınmış ilk 11'leri ve sağlayıcı uyumunu kontrol et. Ortak oyuncu oranı kaynakların aynı fikirde olma düzeyini gösterir.

## Maç ve kadro takibi

- **Maçlar** ekranında gün ve favorilere göre filtrele. Bir maçı açıp kadroyu veya hücum ayarlarını değiştirerek aynı oturumda beş senaryoya kadar karşılaştır.
- **Veri durumu** ekranında maç öncesinde alınan 11'lerin kapsamını kontrol et. Tutarlılık taraması çift taraflı oyuncu kayıtlarını ve aynı kulübün iki tarafta göründüğü maçları sayar. Ham kayıtlar korunur.
- **Performans** ekranında aynı maç grubundaki tahminleri karşılaştır. Deneysel kalibrasyonun değerlendirilmesi varsayılan modeli değiştirmez.
- **Veri durumu → Veritabanı yedekleri** bölümünden anında kopya alabilir veya haftalık yedeklemeyi açabilirsin. Haftalık yedekleme başlangıçta kapalıdır. Son iki otomatik kopya veri dizinindeki `yedekler` klasöründe saklanır. Anahtarlar ve medya bu kopyalara dahil edilmez.

Maç önü takibi için otomatik güncellemeyi aç ve uygulamayı maçtan önce çalışır durumda tut. Kapsam sağlayıcıya ve lige bağlıdır. Güncel oyuncu listesi yakın tarihli maç kayıtlarından çıkarılır. Sakatlık, transfer veya uzun süre forma giymeme durumunda eksikler olabilir. Sürüm 0.20.0 öncesinde kaydedilmemiş kadro ve tahmin değişimleri zaman çizelgesinde yer almaz.

## Kurulum

### Windows
1. [Son sürüm](https://github.com/rraeyz/futbol-simulasyon/releases/latest) sayfasından
   `FutbolSim-Kurulum.exe` dosyasını indir.
2. Çalıştır ve *İleri*'ye bas. Yönetici izni istemez.
   İlk kurulumda gerekli bileşenler internetten indirilir; birkaç dakika sürebilir.
3. Başlat menüsünden ya da masaüstündeki **Futbol Maç Simülasyonu** simgesinden aç.
   Program varsayılan tarayıcında kendiliğinden açılır.

> Windows SmartScreen "tanınmayan uygulama" uyarısı verirse: **Ek bilgi → Yine de çalıştır**.
> Kurulum dosyası imzasız olduğu için bu uyarı çıkar.

### Linux
Terminale şunu yapıştır:

```bash
curl -fsSL https://github.com/rraeyz/futbol-simulasyon/releases/latest/download/install.sh | sh
```

Uygulama menüsüne ve masaüstüne **Futbol Maç Simülasyonu** simgesi eklenir. Tıklayınca program
tarayıcıda açılır. Kaldırmak için: `sh install.sh --uninstall`.

## Kullanım
- **Yaklaşan ve canlı maçlar:** önümüzdeki günlerin maçları kart olarak listelenir; lig seçip karta tıkla.
  *Canlı takip* sayfasında oynanan maçların skor, dakika ve kırmızı kart durumuna göre kalan süre simüle edilir.
- **Keşfet, Takım ve Oyuncu sayfaları:** ülke, kulüp/milli, lig, takım ve tarih filtresiyle fikstür,
  takım formu/Elo grafiği ve oyuncu istatistikleri incelenir.
- **Serbest eşleşme:** iki takımı arama kutusundan seç, *Simüle et*. Farklı liglerden takımlar da olur,
  örneğin Galatasaray – Real Madrid ya da Türkiye – İspanya.
- **Sonuç:** *Özet* (1-X-2, Alt/Üst, KG, adil oranlar), *Derin analiz* (skor ısı haritası, ilk yarı / maç
  sonu), *Model şeffaflığı* (tahminin nereden geldiği, eksik veri notları), *Dinamik simülasyon*
  (dakika dakika Monte Carlo).
- **Otomatik kupon önerisi:** seçtiğin liglerin yaklaşan maçlarından, modelin en olası bulduğu seçenekleri
  toplar ve hepsinin birlikte tutma olasılığını gösterir.
- **Kadro:** maç açılınca iki takım dizilişe göre sahada gösterilir (resmi 11, yoksa tahmini 11: son maçın
  11'inden sakat/cezalılar çıkarılıp yerlerine aynı mevkide en çok oynayan konur). *Kadroyu düzenle*
  bölümünde diziliş seçilir, her mevki için açılır listeden oyuncu seçilir ya da bir metinden 11 isim
  yapıştırılır (Türkçe karakter farkları tolere edilir, belirsiz isimler tahminle doldurulmaz, onay istenir).
  Program tam 1 kaleci + 10 saha oyuncusu, tekrar eden oyuncu ve eksik listesindeki oyuncuyu denetler.
- **Maç önü yazısı:** tahmini Türkçe bir paragrafa çevirir. Varsayılan şablondur (ücretsiz). Ayarlar'da
  Claude ya da OpenAI seçilirse metni dil modeli yazar; yazdığı her sayı tahminle karşılaştırılır,
  uyuşmayan sayı varsa metin reddedilir. Aylık harcama sınırı aşılmaz.
- **Senaryo:** iki takımın hücum ve savunma gücünü kaydırıcıyla değiştir (örneğin "golcü oynamıyor");
  sonuç anında önce / sonra farkıyla güncellenir ve "senaryo" etiketi alır.
- **Sezon:** bir ligin kalan maçlarını 10.000 kez oynatır; şampiyonluk, Avrupa, küme düşme olasılığı ve
  sıra dağılımı. İstediğin maçın sonucunu sabitleyip "ya şöyle biterse" denemesi yapabilirsin.
- **Avrupa kupaları:** Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi için 36 takımlı lig aşaması,
  play-off ve eleme ağacı (kura dahil); ilk 8, ilk 24, her turu geçme ve kupayı kazanma olasılığı.
  Otomatik verisi olmayan turnuvada puan tablosunu bir siteden kopyalayıp *Puan durumunu yapıştır*
  kutusuna yapıştırman yeterli; program satırları kontrol eder ve kalan maçları simüle eder.
- **Performans:** program yaklaşan maçların tahminini kendiliğinden kaydeder, maç başlayınca dondurur
  ve sonuç gelince isabetini ölçer. Geçmiş sezon testi (RPS, isabet oranı, piyasa kıyası) ve kalibrasyon
  grafiği de buradadır.
- **Son simülasyonlar** sen silene kadar saklanır.
- **Gece / gündüz görünümü:** sağ üstteki ⋮ menüsü → *Settings* → *Theme*.

## Veri nereden geliyor?
Varsayılan olarak her şey **ücretsiz ve anahtarsız** çalışır:

| Kaynak | Ne verir |
| --- | --- |
| [football-data.co.uk](https://www.football-data.co.uk) | 33 lig (Süper Lig, Premier League, La Liga, Serie A, Bundesliga, Ligue 1 ve diğerleri): güncel sezon dahil sonuçlar, haftalık fikstür, kapanış oranları |
| [Milli maç arşivi](https://github.com/martj42/international_results) (CC0) | 1872'den bu yana bütün milli maçlar |
| [football-data.org](https://www.football-data.org/client/register) (isteğe bağlı, ücretsiz anahtar) | Şampiyonlar Ligi'nin güncel sonuçları ve kalan fikstürü |
| [The Odds API](https://the-odds-api.com) (isteğe bağlı, ücretsiz anahtar, aylık 500 kredi) | Süper Lig ve Avrupa kupalarının maç öncesi oranları, Avrupa Ligi / Konferans Ligi fikstürü |
| [beyondELO](https://beyondelo.com/developers) (isteğe bağlı, ücretsiz anahtar, 100 istek/gün; CC BY 4.0) | Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi lig aşaması sonuçları. Veri: beyondELO (https://beyondelo.com), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); değiştirilmeden, takım adları programın takımlarıyla eşleştirilerek kullanılır |
| [soccerdata](https://github.com/probberechts/soccerdata) → [Understat](https://understat.com) (programla kurulur, Ayarlar'dan açılıp kapatılır) | Premier League, La Liga, Serie A, Bundesliga, Ligue 1 maçlarının xG değerleri (boş alanları doldurur) |
| [ESPN](https://www.espn.com) (anahtarsız, Ayarlar'dan lig ve tarih aralığı seçilir) | 23 turnuva (Süper Lig, TFF 1. Lig, büyük 5 lig ve ikinci ligleri, Hollanda, Portekiz, Belçika, İskoçya, Yunanistan, Brezilya, ABD, Arjantin, ŞL/AL/KL): ilk 11, yedekler ve oyuncu istatistiği; yalnızca eksik olanı doldurur |
| [WhoScored](https://www.whoscored.com), [FBref](https://fbref.com), [Sofascore](https://www.sofascore.com) — soccerdata ile (programla kurulur, her biri Ayarlar'dan lig ve tarih aralığıyla yönetilir; WhoScored ve FBref için Chromium tabanlı bir tarayıcı gerekir: Edge, Chrome, Chromium, Brave, Vivaldi veya Opera) | 25 turnuva (Süper Lig, TFF 1. Lig, büyük ligler ve ikinci ligleri, Hollanda, Portekiz, Belçika, İskoçya, Yunanistan, Brezilya, MLS, Arjantin, Şampiyonlar/Avrupa/Konferans Ligi, Dünya Kupası, Uluslar Ligi): ilk 11, oyuncu puanı, dakika, gol, asist, şut, kart, oyuncu xG'si, eksik skorlar; API-Football verisindeki boş alanları da doldurur |
| [API-Football](https://www.api-football.com) (isteğe bağlı, ücretsiz plan 100 istek/gün) | Resmi 11, sakat/cezalı listesi, oyuncu istatistiği (kadro katmanı), maç öncesi oranlar, logolar |
| [Anthropic](https://console.anthropic.com) / OpenAI (isteğe bağlı, ücretli) | Yalnızca maç önü yazısı; olasılık hesabına karışmaz |
| [Google Gemini](https://aistudio.google.com) (isteğe bağlı, ücretsiz katmanı var) | Yalnızca maç önü yazısı; ücretsiz katmanda gönderilen tahmin özeti Google tarafından ürün geliştirmede kullanılabilir |
| [OpenRouter](https://openrouter.ai) (isteğe bağlı, `:free` modelleri ücretsiz) | Yalnızca maç önü yazısı; yüzlerce model tek anahtarla, model listesi ve fiyatlar Ayarlar'da otomatik gelir |

- Program açıkken veriler günde bir kez **kendiliğinden** güncellenir. Simülasyon yerel veriyle anında yapılır.
- Bütün veri birkaç on MB yer kaplar: Windows'ta `%LOCALAPPDATA%\FutbolSim`, Linux'ta `~/.local/share/futbolsim`.
- API anahtarları **Ayarlar → Veri kaynakları**'ndan girilir ve sadece senin bilgisayarında saklanır.
  Birden fazla kaynak girilebilir. Program her veri türü için kullanılabilir ilk kaynağı seçer.
  Bir kaynağın kotası dolarsa sıradakine geçer.

## Model ne kadar doğru?
2025/26 sezonunun bütün maçlarıyla kayan pencere testi yapıldı. Her maç yalnızca o tarihten önceki
veriyle tahmin edildi. Ölçü RPS'tir; düşük değer daha iyidir.

| Lig | Basit Elo | Bu model | Kapanış oranları (aynı maçlar) |
| --- | --- | --- | --- |
| Süper Lig | 0,1959 | **0,1948** | 0,1769 / model 0,1885 |
| Premier League | 0,2133 | **0,2066** | 0,1993 / model 0,2001 |
| La Liga | 0,2039 | **0,2008** | 0,1864 / model 0,1915 |
| Serie A | 0,2084 | **0,2021** | 0,1933 / model 0,1990 |
| Bundesliga | **0,1954** | 0,1958 | 0,1851 / model 0,1952 |
| Ligue 1 | 0,2085 | **0,2054** | 0,2017 / model 0,2078 |

Model basit Elo'yu Bundesliga dışındaki liglerde geçiyor (Bundesliga'da fark 0,0004). Kapanış oranlarına
yaklaşıyor ama onları geçmiyor. Bu yüzden program "değerli seçenek" işareti vermez.

**Kesin skor:** model en olası skora Süper Lig'de ortalama %14,3 olasılık verdi, bu skor maçların %13,4'ünde
çıktı (Premier League: %11,9 / %12,9). Skor olasılıkları gerçekçi, ama tek bir skor yine de düşük olasılıktır.

**İsabet (en olası sonuç 1/X/2 çıktı mı?):** 2025/26'da model Süper Lig %50,0, Premier League %49,2,
La Liga %52,9, Serie A %52,4, Bundesliga %55,9, Ligue 1 %50,3. Kapanış oranı olan maçlarda model / piyasa:
Süper Lig %47,4 / %52,6, PL %53,8 / %51,4, La Liga %54,8 / %56,4, Serie A %50,5 / %51,5, Bundesliga
%56,4 / %58,4, Ligue 1 %52,9 / %52,3. Futbolda en iyi tahmin bile maçların yarısı civarını tutturur; bu
yüzden asıl ölçü olasılıkların doğruluğudur (RPS).

**Sezon tablosu:** 6 lig × 2 geçmiş sezonda sezonun dörtte biri, yarısı ve dörtte üçünden başlatılan
simülasyon sezon sonuyla kıyaslandı. Takım başına sezon sonu puan hatası: dörtte birde 7,2 (şimdiki puan
ortalamasıyla devam etseydi 9,5), yarıda 5,1 (5,8), dörtte üçte 3,3 (3,4). Gerçek şampiyona verilen
ortalama olasılık %47 → %61 → %81. Şampiyonlar Ligi 2024/25 lig aşamasında ilk 8 tahmininin Brier skoru
1. haftada 0,153, 8. haftada 0,045 (sabit tahmin 0,173).

**Kadro katmanı:** oyuncu değerleri, tahmini/resmi 11 ve sakat listesiyle gol beklentisini düzelten katman
hazır; ancak geçmiş maçların oyuncu istatistiğiyle kalibre edilip ayrı bir test sezonunda skoru
iyileştirmeden açılmaz. Oyuncu verisi API-Football'dan günlük kotayla birikir.

Model gol sayısının yanında isabetli şut ve xG'den de öğrenir (şans eseri atılan ya da kaçan goller takımın
gücünü daha az etkiler). Parametreler 10 ligde bir sezonda ayarlanıp başka bir sezonda doğrulandı.

## Geliştirici
```bash
uv sync                      # bağımlılıklar
uv run futbolsim             # arayüz + arka plan toplayıcı (tarayıcı kendiliğinden açılır)
uv run matchsim load-free    # ücretsiz kaynaklardan bütün veriyi yükle
uv run matchsim predict --home Galatasaray --away Fenerbahçe
uv run matchsim backtest --league 203 --start 2025-08-01 --end 2026-07-01
uv run pytest && uv run ruff check src tests app
```
Sürüm çıkarmak: `pyproject.toml`'daki `version` değerini artırıp `main`'e push et. GitHub Actions
Windows kurulum dosyasını ve Linux paketini üretip yeni Release'e ekler. Proje kuralları ve plan: [CLAUDE.md](CLAUDE.md).
