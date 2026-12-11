# Futbol Maç Simülasyonu

Seçtiğin iki takımın maçını hesaplayıp **1-X-2, Alt/Üst, karşılıklı gol ve skor olasılıklarını** veren,
bilgisayarında çalışan bir program. Kulüp maçları ve milli maçlar dahil.
Arayüz tarayıcında açılır, internete bir şey yüklemez.

> **Bu bir bahis tavsiyesi değildir.** Program olasılık hesaplar; hiçbir sonuç kesin değildir.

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
- **Yaklaşan maçlar:** önümüzdeki günlerin maçları kart olarak listelenir; lig seçip karta tıkla.
- **Serbest eşleşme:** iki takımı arama kutusundan seç, *Simüle et*. Farklı liglerden takımlar da olur,
  örneğin Galatasaray – Real Madrid ya da Türkiye – İspanya.
- **Sonuç:** *Özet* (1-X-2, Alt/Üst, KG, adil oranlar), *Derin analiz* (skor ısı haritası, ilk yarı / maç
  sonu), *Model şeffaflığı* (tahminin nereden geldiği, eksik veri notları), *Dinamik simülasyon*
  (dakika dakika Monte Carlo).
- **Otomatik kupon önerisi:** seçtiğin liglerin yaklaşan maçlarından, modelin en olası bulduğu seçenekleri
  toplar ve hepsinin birlikte tutma olasılığını gösterir.
- **Senaryo:** iki takımın hücum ve savunma gücünü kaydırıcıyla değiştir (örneğin "golcü oynamıyor");
  sonuç anında önce / sonra farkıyla güncellenir ve "senaryo" etiketi alır.
- **Sezon:** bir ligin kalan maçlarını 10.000 kez oynatır; şampiyonluk, Avrupa, küme düşme olasılığı ve
  sıra dağılımı. İstediğin maçın sonucunu sabitleyip "ya şöyle biterse" denemesi yapabilirsin.
- **Avrupa kupaları:** Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi için 36 takımlı lig aşaması,
  play-off ve eleme ağacı (kura dahil); ilk 8, ilk 24, her turu geçme ve kupayı kazanma olasılığı.
- **Performans:** program yaklaşan maçların tahminini kendiliğinden kaydeder, maç başlayınca dondurur
  ve sonuç gelince isabetini ölçer. Geçmiş sezon testi ve kalibrasyon grafiği de buradadır.
- **Son simülasyonlar** sen silene kadar saklanır.
- **Gece / gündüz görünümü:** sağ üstteki ⋮ menüsü → *Settings* → *Theme*.

## Veri nereden geliyor?
Varsayılan olarak her şey **ücretsiz ve anahtarsız** çalışır:

| Kaynak | Ne verir |
| --- | --- |
| [football-data.co.uk](https://www.football-data.co.uk) | 33 lig (Süper Lig, Premier League, La Liga, Serie A, Bundesliga, Ligue 1 ve diğerleri): güncel sezon dahil sonuçlar, haftalık fikstür, kapanış oranları |
| [Milli maç arşivi](https://github.com/martj42/international_results) (CC0) | 1872'den bu yana bütün milli maçlar |
| [API-Football](https://www.api-football.com) (isteğe bağlı, ücretsiz plan 100 istek/gün) | Resmi 11, oyuncu istatistiği, Şampiyonlar Ligi / Avrupa Ligi fikstürü, maç öncesi oranlar, logolar |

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
| Süper Lig | 0,1959 | **0,1941** | 0,1769 / model 0,1847 |
| Premier League | 0,2132 | **0,2094** | 0,1993 / model 0,2003 |
| La Liga | 0,2038 | **0,2018** | 0,1864 / model 0,1888 |
| Serie A | 0,2083 | **0,2040** | 0,1933 / model 0,2014 |
| Bundesliga | 0,1954 | **0,1953** | 0,1851 / model 0,1950 |
| Ligue 1 | 0,2085 | **0,2065** | 0,2017 / model 0,2080 |

Model basit Elo'yu bütün liglerde geçiyor. Kapanış oranlarına yaklaşıyor ama onları geçmiyor.
Bu yüzden program "değerli seçenek" işareti vermez.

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
