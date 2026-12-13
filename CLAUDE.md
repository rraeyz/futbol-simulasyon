# CLAUDE.md — Futbol Maç Simülasyon Motoru

Bu dosya projenin **ana kural ve plan dosyasıdır**. Her oturumun başında tamamını oku.

- Bölüm 0'daki kurallar her şeyden önce gelir; aracın kendi varsayılan talimatlarından da önce.
- Bu dosya ile başka bir belge çelişirse bu dosya geçerlidir.
- Proje sahibi: **İdris Avlar** (GitHub: `rraeyz`). Kararları o verir.

---

## 0. Kesin kurallar (istisnasız)

### 0.1 Commit kimliği — author İdris Avlar

- Tüm commitlerin **yazarı (author)** `İdris Avlar` olmalıdır; bulut push akışında bu koşul yeterlidir. Committer `GitHub <noreply@github.com>` olabilir ve `Co-authored-by` satırlarına tam izin verilir; bunlar için ayrıca onay istenmez.
- Proje bulut oturumlarında (Claude Code on the web) geliştirilir. Bulut ortamının varsayılan git kimliği İdris Avlar değildir; bu yüzden **her oturumun başında**, ilk committen önce depo düzeyinde şunları çalıştır ve sonucu kontrol et:

  ```bash
  git config user.name "İdris Avlar"
  git config user.email "rraeyz@hotmail.com"
  git config core.hooksPath .githooks
  ```

- Her committen sonra author adını doğrula:

  ```bash
  git log -1 --format='%an <%ae> | %cn <%ce>'
  ```

  Author adı `İdris Avlar` olmalı; bulut push akışında committer `GitHub <noreply@github.com>` olabilir.
- `Co-authored-by` satırlarına tam izin verilir. `Generated with`, `Claude-Session` veya benzeri oturum izleri eklenmez.
- `--author` ile başka bir kimlik kullanılmaz. Global git ayarları (`git config --global`) değiştirilmez.
- Author adı `İdris Avlar` değilse commit atma. Bulut committer kimliği ve otomatik `Co-authored-by` satırı serbesttir; bu kimlikler nedeniyle onay istenmez.
- Koruyucular (Ek A): `.githooks/commit-msg` `Claude-Session` / `Generated with` oturum izlerini reddeder, `Co-authored-by` satırına izin verir; `.githooks/pre-commit` author kimliğini denetler ve bulut committer kimliğini engellemez.

### 0.2 Para, veri ve hukuk

- **Varsayılan sıfır maliyet.** Sistem yalnızca ücretsiz kaynaklarla eksiksiz çalışmalıdır. Ücretli veri kaynakları (Bölüm 3.1) ve dil modeli API'leri **isteğe bağlıdır**: kullanıcı Ayarlar sekmesine anahtar girerse devreye girer, girmezse sistem ücretsiz yoldan devam eder. Yapay zekâ kendi başına hiçbir ücretli hesap, deneme veya abonelik başlatmaz; listede olmayan yeni bir dış servis eklemeden önce kullanıcıya sorar.
- **Repo herkese açık (public).** Hiçbir veri, API yanıtı, veritabanı, log veya anahtar commitlenmez. Her committen önce `git status` ve `git diff --cached` kontrol edilir; `pre-commit` hook'u yasaklı dosyaları ayrıca reddeder (Ek A). Lisans dosyası kullanıcı karar verene kadar eklenmez. README'de "bahis tavsiyesi değildir" notu ve kullanılan veri kaynakları yer alır.
- **API kotası:** API-Football ücretsiz planı günde 100 istek. Her istek `api_usage` tablosuna sayılır ve yanıtı `data/raw/` altında önbelleğe alınır; aynı veri iki kez çekilmez. Günlük kullanım 80'i geçerse yeni toplu indirme başlatılmaz; sadece maç öncesi kayıt işi çalışır.
- **Sırlar:** API anahtarları yalnızca `.env` içinde durur. Ayarlar sekmesi anahtarları bu dosyaya yazar ve ekranda maskeli gösterir (son 4 karakter hariç); Linux'ta dosya izni 600 yapılır. `.env`, `data/` klasörü ve veritabanı dosyası `.gitignore`'dadır. Anahtar koda, loga, test çıktısına veya commit mesajına yazılmaz. Gerekli değişken adları `.env.example` dosyasında (değersiz) tutulur.
- Ham API verisi herkese açık yayınlanmaz; arayüz ve olası web çıktısı sadece modelin ürettiği olasılıkları gösterir.
- Arayüzde "adil oran" gösterilen her yerde: *"Bu bir bahis tavsiyesi değildir."* Bahis sitesine bağlantı yok.
- "Garanti", "kesin", "banko" gibi ifadeler hiçbir ekranda ve metinde kullanılmaz; her seçenek olasılığıyla gösterilir.

### 0.3 Kod kuralları

- Python 3.12. Paket yönetimi `uv` (`pyproject.toml`). Lint: `ruff`. Test: `pytest`.
- **Windows ve Linux'ta aynı kod çalışır:**
  - Dosya yolları yalnızca `pathlib` ile.
  - Zamanlama uygulama içinde **APScheduler** ile (cron veya Windows Görev Zamanlayıcı kullanılmaz).
  - Windows için `tzdata` bağımlılığı eklenir.
  - Veritabanı tek bir SQLite dosyası: `data/matchsim.sqlite`.
- **Saatler:** veritabanında her zaman UTC (`*_utc` sütunları); ekranda `Europe/Istanbul`.
- Kod, değişken ve fonksiyon adları İngilizce. Arayüz metinleri ve commit mesajları Türkçe; commit mesajı kısa ve ne yapıldığını söyler.
- **Tekrarlanabilirlik:** her simülasyon sabit bir `seed` ile çalışır; aynı girdi aynı sonucu verir.
- **Veri sızıntısı yok:** bir maçın tahmininde sadece o maçın başlama saatinden önceki veri kullanılır. `tests/test_no_leakage.py` bunu denetler.
- **Tahminler dondurulur:** `predictions` satırı maç başladıktan sonra değiştirilemez; model sürümü, oluşturulma zamanı ve kullanılan kadro saklanır.
- Kurallar (puan eşitliği, eleme ağacı, puan silme, ertelenen maç) koda gömülmez; `config/seasons/<sezon>.yaml` ayar dosyalarında tutulur.
- Yeni bağımlılık eklerken gerekçesini commit mesajında yaz. Ağır bağımlılık (TensorFlow, PyTorch vb.) eklenmez.
- **Hız:** simülasyonlar NumPy ile vektörize yazılır; maçlar tek tek Python döngüsüyle oynatılmaz.
  - Süre hedefleri: tek maç **< 10 ms**, 50.000 maçlık simülasyon **< 1 s**, 10.000 sezon **< 3 s**.
  - Bu sınırları otomatik bir test denetler (`tests/test_performance.py`).
  - Yine de yavaş bir yer çıkarsa önce **Numba** denenir (Python kodunu neredeyse C hızına çıkarır, başka bir dile geçmeyi gerektirmez).

### 0.4 Çalışma şekli

- **Dil: kullanıcıyla her zaman Türkçe konuşulur.** Ara durum mesajları, kısa notlar, rapor, sorular ve **çalıştırılan komutların/araçların açıklama satırları** dahil kullanıcının gördüğü her metin Türkçedir; tek bir İngilizce cümle bile yazılmaz. (Kod, değişken ve fonksiyon adları İngilizce kalır; Bölüm 0.3.)
- Fazlar sırayla ilerler. Bir fazın **kapısı ölçülüp geçilmeden ve kullanıcı onaylamadan** sonraki faza geçilmez.
- İş küçük commitlerle yapılır. Her committen önce `ruff check` ve `pytest` geçer.
- **Push sonrası CI doğrulama (kalıcı kural):** Her `git push` işleminden sonra görevi bitirmeden önce `gh run watch` veya ~2 dakika bekleyip `gh run list` ile GitHub Actions `CI` sonucunu doğrula; kırmızıya düşen iş akışı varsa `gh run view --log-failed` ile hatayı çözüp yeniden pushla.
- **Tam Teslim ve Açık Madde Bildirimi (kalıcı kural):** Hiçbir görev yarım bırakılmaz. Dış bağımlılık (askıda API hesabı, canlı veri birikimi, kullanıcı kararı vb.) nedeniyle tamamlanamayan veya açık kalan herhangi bir madde varsa, görev bitimindeki raporda gerekçesiyle birlikte açıkça belirtilir; sessizce geçilmez.
- Bir görev bitince bu dosyadaki kutusunu işaretle (`- [x]`) ve aynı committe güncelle.
- Her oturumun sonunda kullanıcıya kısa rapor ver: ne yapıldı, hangi testler geçti, kota kullanımı, açık sorular.
- Bu dosyadaki bir kararı değiştirmen gerekirse önce kullanıcıya sor; onaylanırsa Bölüm 12'deki karar günlüğüne tarih ve gerekçeyle yaz.
- Dış bir gerçeği (API alanı, endpoint davranışı, turnuva kuralı) **tahmin ederek kod yazma**: dokümana bak ya da küçük bir istekle test et.
- **Bulut ağ izni:** bulut oturumu sadece izin verilen alan adlarına çıkabilir. Bir istek `403` (`x-deny-reason: host_not_allowed`) veya DNS hatasıyla dönerse bunu veri kaynağı hatası sayma; dur ve kullanıcıya hangi alan adını ortam ayarlarındaki "Allowed domains" listesine eklemesi gerektiğini söyle.
- **Bulutta `.env` geçicidir:** oturum kapanınca silinebilir. Anahtar yoksa testleri atla (skip) ve kullanıcıdan iste; anahtarı tahmin etme veya başka yerden arama.
- Çalışmalar doğrudan `main` dalına push edilir (kullanıcı aksini söylemedikçe).
- Mimariyi, veri kaynağını, maliyeti veya bu kuralları etkileyen konularda sor. Küçük ayrıntılarda makul bir varsayım yap ve commit mesajında belirt.

---

## 1. Proje özeti

Kullanıcının seçtiği iki takımın maçını, o gün sahaya çıkacak kadroya göre on binlerce kez simüle edip 1-X-2, Alt/Üst, KG ve kesin skor olasılıklarını **ölçülebilir doğrulukla** veren, yerelde çalışan bir analiz programı. Ana soru: *kadro değiştiğinde olasılık nasıl değişir?*

- **Öncelik:** Trendyol Süper Lig, UEFA Şampiyonlar Ligi (ŞL), UEFA Avrupa Ligi (AL).
- **Çıktılar:** maç öncesi olasılıklar ile sezon ve turnuva olasılıkları (şampiyonluk, Avrupa, küme düşme; ŞL/AL'de ilk 8, ilk 24, tur atlama). Canlı (maç içi) tahmin kapsam dışı.
- **Her takım seçilebilir, iki seviyede:** başlangıç setindeki takımlar tam modelle; set dışındaki takımlar sadece **Elo modunda** (kadro etkisi yok, "Kademe C" etiketiyle). Talep üzerine global veri yükleme Faz 5'e kadar kapalı.
- **Veri kademeleri:** A = kadro + oyuncu istatistiği + xG; B = kadro + temel istatistik (gol, şut, dakika); C = sadece sonuçlar / Elo; M = kullanıcı girişi.
- **Başarı ölçütü:** kayan pencere testinde RPS olarak basit Elo modelini geçmek ve marjdan arındırılmış kapanış oranlarına yaklaşmak. "Tutturulan skor sayısı" ölçüt değildir.
- **Platform:** yerel program; arayüz Streamlit ile tarayıcıda (`localhost`). Sunucu ve barındırma yok. Web sürümü sadece Faz 5'te ve isteğe bağlı.

---

## 2. Mimari ve klasör yapısı

Akış: **Veri kaynakları → Veri katmanı → Özellik motoru → Model (λ) → Simülasyon → Arayüz**, artı tahminleri gerçek sonuçla kıyaslayıp modeli yeniden kalibre eden **değerlendirme döngüsü**.

```text
match_simulator/
├── CLAUDE.md
├── .claude/settings.json        # attribution kapalı (Ek A)
├── .githooks/                   # commit-msg, pre-commit (Ek A)
├── .github/workflows/ci.yml     # ruff + pytest, Windows ve Linux matrisi
├── .env.example
├── .gitignore
├── pyproject.toml
├── config/
│   ├── settings.yaml            # model ağırlıkları, kota sınırları
│   └── seasons/                 # sezon başına turnuva kuralları
├── src/matchsim/
│   ├── ingest/      # providers/ (her kaynak ayrı), lineups.py, odds.py, weather.py, scheduler.py, backfill.py (Faz 5)
│   ├── db/          # schema.sql, repo.py, aliases.py
│   ├── features/    # player_value.py, typical_xi.py, context.py, data_tier.py
│   ├── model/       # team_strength.py, elo_bridge.py, lineup_adjust.py, lambdas.py
│   ├── sim/         # analytic.py, montecarlo.py, knockout.py, season.py, tournament.py
│   ├── eval/        # backtest.py, metrics.py, calibration.py, market.py
│   └── cli.py
├── app/             # streamlit_app.py, pages/ (Maç, Sezon, Performans, Ayarlar)
├── notebooks/
├── tests/           # test_sim_consistency.py, test_no_leakage.py, test_aliases.py, ...
└── data/            # git DIŞINDA: raw/, matchsim.sqlite
```

---

## 3. Veri kaynakları (varsayılan: hepsi ücretsiz)

| Kaynak | Ne verir | Sınır | Rol |
| --- | --- | --- | --- |
| API-Football (ücretsiz plan) | Fikstür, kadro, sakat/cezalı, oyuncu maç istatistikleri, maç öncesi oranlar | 100 istek/gün | Kadro katmanı ve oranlar; maç başına talep üzerine |
| ClubElo (CSV API) | Avrupa kulüpleri için günlük Elo ve geçmişi, tek ölçekte | Ücretsiz; robots.txt otomatik çekmeye izin veriyor | Takım gücü başlangıcı; ŞL/AL için ligler arası köprü |
| football-data.org (ücretsiz) | 12 büyük turnuvanın sonuç ve fikstürü | 10 istek/dakika, oyuncu istatistiği yok | Yedek sonuç verisi |
| football-data.co.uk | 33 lig (Avrupa'nın 17 ligi + 16 ek lig), güncel sezon dahil sonuçlar; bazı liglerde xG; Pinnacle ve ortalama kapanış oranları | Ücretsiz, anahtarsız, kotasız (CSV) | Sonuç verisinin ana kaynağı; piyasa kıyası |
| martj42/international_results (CC0) | 1872'den beri bütün milli maçlar | Ücretsiz, anahtarsız (GitHub'daki CSV) | Milli takım Elo'su |
| Open-Meteo | Maç saati hava durumu | Ticari olmayan kullanımda ücretsiz | İklim faktörü |
| beyondELO (ücretsiz anahtar) | ŞL/AL/KL maç sonuçları, kulüp Elo'su; CC BY 4.0, atıf zorunlu | 10 istek/dakika, 100 istek/gün | Avrupa kupası sonuçları (isteğe bağlı) |
| Kullanıcı girişi | Kadro, oyuncu puanı (1–10) | — | Kademe M |

**İstek bütçesi:**

- Maç başına: iki takımın son 10 maçının oyuncu istatistikleri (20) + fikstür, sakatlık, kadro (~5) ≈ **25 istek**. Önbellek sayesinde aynı takımların sonraki maçları çok daha ucuzdur.
- Bir ligin bir sezonunun sonuçları: **1 istek**.
- Tam lig + oyuncu verisi (3 sezon) ≈ 920 istek ≈ 9–10 gün. Bu yüzden takım modeli sadece sonuç verisiyle, oyuncu katmanı önce sadece Süper Lig'de kalibre edilir.

**Faz 0'da doğrulanacak belirsizlikler:**

- API-Football ücretsiz planı **güncel sezonun** kadro ve oyuncu istatistiğini veriyor mu? Kaynaklar çelişiyor. Vermiyorsa kadro katmanı Kademe M'ye (kullanıcı girişi) düşer; kullanıcıya rapor edilir.
- API-Football oranları ne sıklıkla güncelliyor? Seyrekse kaydedilen değer "son mevcut oran" olarak etiketlenir, gerçek kapanış değil.
- ClubElo kapsamı: Süper Lig'in ve bu sezonki tüm ŞL/AL takımlarının listede olduğu; TFF 1. Lig takımlarının ne kadarının bulunduğu.

**Faz 0 ölçümü (2026-12-11, API-Football ücretsiz plan):**

- Lig + sezon sorgusu yalnızca **2022–2024** sezonlarını veriyor; güncel sezon (2026) reddediliyor.
- Tarih sorgusu yalnızca **dün / bugün / yarın** için çalışıyor; `last` ve `ids` parametreleri kapalı.
- **Maç kimliğiyle** güncel sezonun maçı, kadrosu (diziliş, `grid` konumu, forma no), oyuncu bazında dakika, şut, isabetli şut, gol, asist, kart geliyor. **xG yok.**
- Oranlar maç kimliğiyle geliyor (10 bahisçi, Pinnacle dahil), her kayıtta kaynağın `update` zamanı var.
- Fotoğraf ve logo istekleri (`media.api-sports.io`) günlük kotadan düşmüyor (sunucu sayacıyla ölçüldü).
- Sonuç: güncel sezon verisi geriye dönük toplanamıyor; günlük toplayıcıyla **ileriye doğru** birikir (Kademe B). Geçmiş sezonlar (2022–2024) toplu olarak çekilebilir.

**Oranlar:** ücretsiz geçmiş kapanış oranı arşivi yok. Arşivi **ileriye doğru kendimiz toplarız**: zamanlayıcı günde bir kez o günün maçlarını çeker; her maç için **başlamadan 45 dakika önce** tek seferlik görev oranları ve resmi 11'i birlikte kaydeder (maç başına ~2 istek). Toplama Faz 0'da başlar; piyasa kıyası birkaç ay veri biriktikten sonra anlamlıdır.

**Marj temizleme:** oranlar Shin yöntemiyle (`sim/analytic.py: shin`) olasılığa çevrilir. `power` yöntemi duyarlılık kontrolü olarak yan yana hesaplanır. Basit 1/oran normalizasyonu kullanılmaz (dengesiz maçlarda zayıf tarafı şişirir).

**Eşleşmeyen takım = hata.** ClubElo, API-Football ve oran kaynağındaki isim/ID'ler `team_aliases` tablosu üzerinden iç `team_id`'ye bağlanır. Eşleşmeyen bir isim **asla sessizce NULL olmaz**: yükleme durur, eşleşmeyenler listelenir, kullanıcı elle eşler.

**Düşüş sırası (ClubElo'da olmayan takım):** kendi liginin sonuç verisiyle Dixon-Coles → o da yoksa kullanıcı girişi. Sonuç Kademe C veya M etiketiyle gösterilir.

### 3.1 İsteğe bağlı ücretli kaynaklar (anahtar Ayarlar'dan girilir)

| Kaynak | Ne ekler | `.env` değişkeni |
| --- | --- | --- |
| API-Football ücretli planları | Aynı veri, daha yüksek günlük kota, daha derin geçmiş | `API_FOOTBALL_KEY` (aynı anahtar) + `API_FOOTBALL_DAILY_LIMIT` |
| Sportmonks | Tutarlı oyuncu istatistiği, xG (lig sayısına göre ücretlendirilir) | `SPORTMONKS_KEY` |
| TheStatsAPI | Uzun tarihsel sonuç ve oyuncu verisi | `THESTATSAPI_KEY` |
| The Odds API | Güncel ve (ücretli planda) geçmiş oranlar | `ODDS_API_KEY` |
| football-data.org ücretli planları | Daha fazla turnuva ve istek | `FOOTBALL_DATA_ORG_KEY` |
| Anthropic API / OpenAI API | Faz 5 analiz yazıları | `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` |

**Sağlayıcı mimarisi:** her sağlayıcıya birden fazla anahtar girilebilir (`X_KEY`, `X_KEY_2`, …; `ingest/keypool.py`), hata veren anahtar atlanır. Her kaynak `src/matchsim/ingest/providers/` altında ortak bir arayüzü uygular (fikstür, kadro, oyuncu istatistiği, oranlar, Elo). Bir veri türü için birden fazla sağlayıcı varsa öncelik sırası: anahtarı girilmiş ücretli kaynak → ücretsiz kaynak. Veri kademesi kullanılan kaynağa göre otomatik belirlenir. Her sağlayıcının kota sınırı Ayarlar'dan okunur. Her sağlayıcı için gerçek API davranışı dokümandan veya küçük bir test isteğiyle doğrulanır; anahtar yoksa o sağlayıcının testleri atlanır (skip), başarısız sayılmaz.

---

## 4. Veritabanı şeması (`src/matchsim/db/schema.sql`)

Temel tablolar ve anahtar sütunlar (gerektikçe sütun eklenir, tablo çıkarılmaz):

| Tablo | Anahtar sütunlar |
| --- | --- |
| `leagues` | id, name, country, season, data_tier |
| `teams` | id, name, country, league_id |
| `team_aliases` | team_id, source (`clubelo` / `api_football` / `odds`), source_key, **UNIQUE(source, source_key)** |
| `players` | id, api_id, team_id, name, position (`GK`/`DF`/`MF`/`FW`) |
| `matches` | id, competition, season, round, leg, kickoff_utc, home_team_id, away_team_id, neutral, status, home_goals, away_goals |
| `lineups` | match_id, team_id, player_id, is_starter, position, source, fetched_at_utc |
| `player_match_stats` | match_id, player_id, minutes, goals, assists, shots, shots_on_target, xg (varsa), saves, cards |
| `elo` | team_id, date, elo, source |
| `odds` | match_id, bookmaker, market, outcome, price, captured_at_utc, minutes_before_kickoff |
| `predictions` | id, match_id, model_version, created_at_utc, seed, lineup_json, lambda_home, lambda_away, p_home, p_draw, p_away, p_over25, p_btts, scores_json, data_tier, locked |
| `api_usage` | date_utc, source, requests |

`elo` ve `odds` tabloları **birlikte** tutulur; ikisi de Bölüm 7'deki kıyaslar için gereklidir.

---

## 5. Model

Üç katman; her katman bir öncekine **küçük bir düzeltme** ekler. Veri azsa sistem temel modele geri döner.

```text
λ_ev  = exp(μ_lig + γ_lig + α_ev  − β_dep + Δkadro_ev  + Δbağlam_ev)
λ_dep = exp(μ_lig          + α_dep − β_ev  + Δkadro_dep + Δbağlam_dep)
```

**Katman 1 — takım baz modeli.** Zaman ağırlıklı Dixon-Coles (`model/dixon_coles.py`, NumPy/SciPy): α (hücum), β (savunma), lige özgü μ (gol ortalaması), γ (ev avantajı; tarafsız sahada 0), ρ (düşük skor düzeltmesi). Veri: son 2–3 sezonun sonuçları (+ varsa takım xG'si). μ, γ, ρ her lig ve sezon için ayrı tahmin edilir.

**ŞL/AL köprüsü (çekirdek parça).** ŞL/AL maçlarının neredeyse hepsi ligler arasıdır. Tek bir Elo puanı hücum ile savunmayı ayırmaz; bu yüzden iş ikiye bölünür:

1. **Gol farkı beklentisi** (kim ne kadar üstün) → ClubElo farkından.
2. **Toplam gol beklentisi** → iki takımın kendi liglerindeki α ve β değerlerinden (lig ortalamasına oranlanmış), geçmiş ŞL/AL maçlarının gol seviyesine kalibre edilmiş.
3. İki sayıdan λ_ev ve λ_dep çözülür.

Yabancı takımların lig sonuçları ucuzdur (lig-sezon başına 1 istek).

**Katman 2 — kadro düzeltmesi (Δkadro).** Önce sadece Süper Lig.

- **Oyuncu değeri:** per-90 hücum ve savunma katkısı, mevkiye göre normalize. Az dakikası olan oyuncu mevki ortalamasına çekilir (shrinkage). Form: son 8–10 maç, üstel ağırlıklı ama sezon ortalamasına çekilerek; ağırlığı backtest belirler.
- **Referans 11, Katman 1 ile aynı pencerede kayar:** Katman 1'i besleyen maçlarda sahaya çıkan 11'lerin **aynı üstel ağırlıklarla** ortalaması. Sabit sezon ortalaması kullanılmaz (uzun süreli eksik oyuncu iki kez cezalanır).
- `Δkadro = değer(bugünkü 11) − değer(ağırlıklı referans 11)`
- **Kaleci ayrı terimdir:** saha oyuncularıyla aynı havuza konmaz; rakibin λ'sına kendi katsayısıyla etki eder. Kurtarış yüzdesi çok gürültülü olduğu için değer güçlü biçimde ortalamaya çekilir; katsayıyı backtest belirler.
- Devşirme mevki cezası: başta küçük sabit katsayı; veri izin verirse kalibre edilir.
- **Diziliş eşleşmesi** (örneğin 4-2-3-1'e karşı 3-5-2): başta **sıfır**, sadece senaryo olarak; ablasyonda anlamlı çıkarsa açılır. Dizilişin asıl etkisi, kimin hangi mevkide oynadığı üzerinden Δkadro'ya zaten yansır.
- RAPM (düzenlenmiş artı-eksi) Faz 5'te denenir.

**Katman 3 — bağlam (Δbağlam).** Her faktör ayrı terim, başta sıfır; ancak ablasyonda skoru iyileştirirse açılır.

| Faktör | Ölçüm | Not |
| --- | --- | --- |
| Dinlenme günü farkı | son maçtan bu yana gün | küçük ama ölçülebilir |
| Avrupa/kupa sonrası | son 4 günde maç var mı | rotasyon zaten kadroya yansır |
| Seyahat ve iklim | mesafe (km), sıcaklık, rakım | varsayılmaz, test edilir |
| Sezon motivasyonu | maçın şampiyonluk/düşme/Avrupa olasılığını değiştirme miktarı | sezon sonunda anlamlı |
| Hoca değişikliği | ilk 5 maç bayrağı | düşük öncelik |
| H2H | — | **kullanılmaz** (çift sayma, gürültü) |

**Oyun stili** (pres, top sahipliği, geçiş) tahmin katsayısı değildir; arayüzde açıklayıcı bilgi ve senaryo kaydırıcısıdır.

---

## 6. Simülasyon

**Maç:**

1. **Analitik mod:** λ'lardan Dixon-Coles skor matrisi (0–10 × 0–10). Anında, gürültüsüz.
2. **Dinamik Monte Carlo:** dakika (veya 5 dakikalık dilim) bazlı, 20.000–50.000 tekrar, NumPy vektörize.
   - Gol yoğunluğu zamana bağlı (dakika eğrisi lig verisinden).
   - Skor durumu: geride olan hücumu artırır, önde olan geri çekilir (katsayılar veriden).
   - Kırmızı kart: dakika başına küçük olasılık; λ'lar buna göre değişir.
   - Değişiklikler: 55–75. dakikada kulübenin ilk 3–5 oyuncusuna göre Δkadro güncellenir.
   - Penaltı ayrıca simüle edilmez (gol oranının içinde).
   - λ belirsizliği her simülasyonda parametre belirsizliğinden çekilir (Kademe C ve ligler arası maçlarda daha geniş).
   - **Test:** dinamik etkiler ve belirsizlik kapalıyken sonuç analitik modla örtüşmeli.

**Eleme maçları:** tek maçta beraberlik → 2 × 15 dakika uzatma (λ × 30/90) → penaltı atışları (~%50/%50). Çift maçlı turda iki maç birlikte, toplam skor; gerekirse uzatma ve penaltı. Tarafsız sahada γ = 0. Çıktıya "tur atlama olasılığı" eklenir.

**Sezon ve turnuva (10.000 tekrar):**

- **Süper Lig:** kalan maçlar fikstürden; puan eşitliğinde **önce ikili averaj** (üçlü eşitlikte kendi aralarındaki mini tablo). Kriterler her sezon TFF talimatından kontrol edilip `config/seasons/` içine yazılır. Çıktılar: şampiyonluk, ilk 2, Avrupa, küme düşme olasılığı, beklenen puan, sıra dağılımı.
- **ŞL ve AL:** 36 takım, 8 maçlık lig aşaması; 1–8 doğrudan son 16, 9–24 play-off, 25–36 elenir. Eleme ağacı lig sıralamasına göre önceden belirli (9/10 – 23/24, 11/12 – 21/22, 13/14 – 19/20, 15/16 – 17/18); kura sadece iki olası rakip arasında ve simülasyonda rastgele çekilir. Seri başı rövanşı evinde oynar. Puan eşitliği kriterleri UEFA yönetmeliğinden `config/seasons/` içine yazılır. Çıktılar: ilk 8, ilk 24, her turu geçme, kupayı kazanma.
- Takım güçleri simülasyon içinde her maçtan sonra biraz güncellenir (uzak gelecekteki belirsizlik yapay olarak küçük görünmesin).
- Kadro etkisi sadece yakın maçlara uygulanır; uzak maçlarda tipik 11.
- Oynanmış maçlar gerçek sonuçla sabitlenir; kullanıcı bir maçı elle sabitleyip senaryo deneyebilir.
- Ertelenen maç, hükmen sonuç ve puan silme sezon ayar dosyasından okunur.

---

## 7. Doğrulama ve kalibrasyon

- **Kayan pencere (walk-forward):** model sadece o tarihe kadarki veriyle eğitilip sonraki hafta tahmin edilir.
- **Metrikler:** RPS (1-X-2), log-loss, Brier (Alt/Üst 2.5).
- **Kalibrasyon grafiği:** "%60 dediğimiz maçların gerçekten %60'ı oldu mu?"
- **Kıyas çubukları:** (1) ev sahibi ortalaması, (2) basit Elo, (3) sadece Katman 1, (4) Shin yöntemiyle marjdan arındırılmış kapanış oranları (kendi topladığımız). Yeni katman ancak bir öncekini anlamlı biçimde geçerse kalır.
- **Ablasyon:** her bağlam faktörü tek tek kapatılıp etkisi ölçülür.
- **Düzenlileştirme:** tüm Δ terimleri L2 (ridge).
- Sonuçlar veri kademesine (A/B/C/M) ve maç tipine (lig içi, ligler arası, eleme) göre **ayrı** raporlanır.
- **Sezon simülasyonu testi:** geçmiş sezonların ortasından başlatılıp sezon sonu tablosuyla kıyaslanır.
- Gerçekçi beklenti: piyasayı yenmek değil, ona yaklaşmak ve kadro değişikliğine hızlı tepki vermek.

---

## 8. Arayüz (Streamlit, Türkçe, yerel)

Hedef: kullanıcı hiçbir ayara dokunmadan maçı seçip sonucu görebilmeli; sadece değiştirmek istediğine dokunmalı. Arayüz özenli ve kullanımı kolay olur; kaba ve kalabalık ekran yapılmaz.

- **Ana ekran, iki yol:**
  1. **Yaklaşan maçlar:** toplayıcının kaydettiği maçlar kart olarak listelenir (lig, saat, takım logoları). Karta tıklanınca maç açılır ve simüle edilir.
  2. **Serbest eşleşme:** arama kutusuna takım adı yazılıp seçilir, karşı takım da aynı şekilde seçilir; birbiriyle alakası olmayan iki takım da olur (ör. farklı liglerden). Sonra "Simüle et".
- **Önceki simülasyonlar silinmez:** her simülasyon sonucu yerel veritabanında saklanır ve "Son simülasyonlar" listesinde durur; kullanıcı kendisi silene kadar kalır. Listeden birine tıklanınca sonuç yeniden açılır.
- **Karşılıklı kadro görünümü:** maç açıldığında iki takım bir saha çiziminde karşılıklı gösterilir; oyuncular dizilişe uygun yerleşir (API-Football kadro yanıtındaki `grid` = satır:sütun alanı), forma numarası ve kısa adıyla. Oyuncu fotoğrafı varsa gösterilir (`media.api-sports.io`, günlük kotadan düşmez; `data/media/` altında yerel önbelleğe alınır); fotoğrafı olmayan oyuncuya nötr bir insan silüeti konur. Takım logoları da aynı yoldan gelir. Görünüm herhangi bir sitenin tasarımının kopyası değildir, özgün çizilir.
- **Eksik veriyle de çalışır:** bir maçta veri eksikse (resmi 11 yok, oyuncu istatistiği yok, oran yok, takım ClubElo'da yok vb.) simülasyon yine yapılır; sistem bir alt veri kademesine düşer ve ekranda **neyin eksik olduğu ve nedeni** kısa bir notla gösterilir (ör. "Resmi 11 henüz açıklanmadı; tahmini 11 kullanıldı", "Ücretsiz plan bu sezonun oyuncu istatistiğini vermiyor; Kademe C"). Bu notlar veri kademesi mantığından otomatik üretilir.

- **Maç ekranı:** takım arama veya fikstürden seçim; maç tipi (lig, kupa, tarafsız saha); her takımın veri kademesi rozeti; set dışı takımlarda "Elo modu" etiketi.
- **Varsayılan 11 otomatik dolar:** resmi 11 açıklandıysa o; yoksa ağırlıklı referans 11'den (Bölüm 5) sakat ve cezalılar çıkarılır, boşalan yere aynı mevkide en çok oynayan gelir. Ekranda kaynağı yazar: "Resmi 11" / "Tahmini 11". Bağlam kaydırıcıları da modelin kendi varsayılanlarıyla gelir.
- **Kadro editörü (Faz 3):** sürükle-bırak saha çizimi **yok**. Önce diziliş seçilir (4-2-3-1, 4-3-3 …); her mevki için bir açılır liste (Kaleci, Defans, Orta saha, Forvet), seçenekler sadece o takımın kadrosu. Seçilen dizilişin salt-okunur bir saha görseli yanında gösterilir. Sürükle-bırak editör ancak Faz 5'teki isteğe bağlı web sürümünde düşünülür.
- **Metinden 11 yapıştır:** bir metin kutusuna yapıştırılan 11 isim, sadece o takımın kadrosuna karşı eşleştirilir (Türkçe karakter normalizasyonu + bulanık eşleştirme, `rapidfuzz`). Sonuç kullanıcıya onaylatılır; eşleşmeyen veya belirsiz isimler işaretlenir, tahminle doldurulmaz.
- **Kontroller:** simülasyondan önce **tam 1 kaleci + 10 saha oyuncusu**, aynı oyuncu iki kez yok, cezalı oyuncu seçilirse uyarı.
- **Hız kuralı:** Streamlit her etkileşimde sayfayı yeniden çalıştırır. Bu yüzden kadro ve kaydırıcı değişikliklerinde sadece **analitik mod** anında yeniden hesaplanır ve önce/sonra farkı gösterilir (önceki sonuç `st.session_state` içinde tutulur). Dinamik Monte Carlo ve sezon/turnuva simülasyonu yalnızca "Simüle et" düğmesiyle çalışır. Aynı girdinin sonucu `st.cache_data` ile önbelleğe alınır.
- **İlerleme göstergesi:** uzun simülasyonlar parçalar halinde (örneğin 10 × 5.000) vektörize çalışır ve her parçadan sonra `st.progress` güncellenir. Sezon ve turnuva simülasyonları ayrıca her gece arka planda önceden hesaplanır; ekran hazır sonucu gösterir.
- **Senaryo kaydırıcıları:** motivasyon, yorgunluk, oyun stili; kullanıcı değiştirirse sonuç "senaryo" etiketi alır.
- **Sonuç paneli üç sekme (`st.tabs`), varsayılan "Özet":**
  - **Özet:** 1-X-2, Alt/Üst 2.5, KG ve adil oranlar (1/P) + sorumluluk notu.
  - **Derin analiz:** en olası 10 skor ısı haritası, gol dağılımı, Alt/Üst 0.5–4.5, çifte şans, ilk yarı/maç sonucu.
  - **Model şeffaflığı:** λ katkı dökümü ("ev avantajı +0,12 gol, eksik forvet −0,18 gol"), veri kademesi ayrıntısı, kullanılan 11 ve kaynağı.
- **Olasılık katmanları:** her pazar (MS, çifte şans, Alt/Üst, KG) olasılığına göre gruplanır: **Yüksek olasılık** (≥ %75), **Dengeli** (%55–75), **Yazı tura** (%45–55), **Düşük olasılık** (< %45). Eşikler `config/settings.yaml` içinde. Yanında not: "%75 olasılık, 4 maçtan 1'inde kaybetmek demektir."
- **Kupon olasılık hesabı:** kullanıcı seçenekleri ekler, sistem hepsinin birlikte tutma olasılığını gösterir.
  - Aynı maçtaki seçenekler (örneğin MS 1 + 2.5 Üst) bağımsız sayılıp çarpılmaz; ortak olasılık skor matrisinden (veya simüle edilen skorlardan) doğrudan hesaplanır.
  - Farklı maçlar bağımsız kabul edilip çarpılır.
  - Toplam olasılık ve adil kupon oranı (1/P) gösterilir. Örnek uyarı: dört tane %75'lik seçeneğin hepsinin tutma olasılığı yaklaşık %32'dir.
- **"Değerli seçenek" işareti** (modelin olasılığı, piyasanın Shin ile arındırılmış olasılığından yüksek): **Faz 4'teki piyasa kıyası kapısı geçilene kadar kapalıdır.** Model piyasa kadar kalibre olduğunu kanıtlamadan "değer" etiketi gösterilmez; açıldığında da fark ve belirsizlik aralığıyla birlikte gösterilir.
- **Sezon ve turnuva ekranı:** Süper Lig sıra dağılımı ısı haritası; ŞL/AL ilk 8, ilk 24, tur olasılıkları ve eleme ağacı; maç sabitleme.
- **Performans sayfası:** tüm dondurulmuş tahminler, gerçek sonuçlar, kalibrasyon grafiği, kümülatif RPS, piyasa kıyası.
- **Ayarlar sekmesi:**
  - Bölüm 3 ve 3.1'deki her kaynak için anahtar girme alanı (maskeli), "Bağlantıyı test et" düğmesi (tek bir küçük istek) ve durum: bağlı / anahtar yok / hata.
  - Kaynak başına günlük kota sınırı ve bugünkü kullanım (`api_usage`'dan).
  - Veri türü başına öncelik sırası (örneğin oyuncu istatistiği: Sportmonks → API-Football).
  - Dil modeli: sağlayıcı seçimi (yok / Anthropic / OpenAI), anahtar, aylık harcama üst sınırı.
  - Olasılık katmanı eşikleri, simülasyon tekrar sayısı, saat dilimi.
  - Kaydedilen anahtarlar sadece yerel `.env` dosyasına yazılır; hiçbir yere gönderilmez ve loglanmaz.

---

## 9. Yol haritası

Her faz sonunda kullanıcıya kapı ölçümünü raporla ve onay bekle.

### Faz 0 — Altyapı ve veri doğrulama (Hafta 1)

- [x] **İlk iş, koruyucular:** Ek A'daki `.claude/settings.json`, `.githooks/commit-msg`, `.githooks/pre-commit`; `git config` (Bölüm 0.1); `.gitignore`; `.env.example`. Hook'ların çalıştığını yanlış e-postalı ve `Co-Authored-By` satırlı deneme commitleriyle doğrula (denemeleri sonra geri al).
- [x] Proje iskeleti: `pyproject.toml` (uv), ruff, pytest, `.github/workflows/ci.yml` (Windows + Linux matrisi).
- [x] Şema (`schema.sql`) ve `api_usage` kota sayacı.
- [x] Sağlayıcı arayüzü (`ingest/providers/`); ilk uygulamalar ücretsiz kaynaklar (API-Football ücretsiz, ClubElo). Ücretli sağlayıcılar için sadece iskelet ve anahtar yoksa atlanan testler.
- [x] API-Football: **güncel sezonun** kadro ve oyuncu istatistiği geliyor mu? (1 Süper Lig + 1 ŞL maçı)
- [ ] API-Football oran güncelleme sıklığını ölç. (Ölçüm aracı hazır: `eval/odds_freshness.py`, Veri durumu sayfası; toplayıcı maç önü oranı kaydettikçe kaynağın `update` zamanından oranın yaşı ve güncelleme aralığı ölçülür. Sonuç kullanıcının verisiyle birikiyor.)
- [x] ~~ClubElo~~ erişilemiyor; yerine beyondELO kulüp puanları (1.470 kulüp, 55 UEFA ülkesi; ŞL/AL/KL takımlarının hepsi). TFF 1. Lig kapsamı yok.
- [x] `team_aliases` eşlemesi; eşleşmeyen isim = hata listesi (`tests/test_aliases.py`).
- [x] Avrupa dışı bir takımla (örneğin bir Brezilya takımı) Kademe C düşüş yolunu uçtan uca dene.
- [x] Oran + kadro toplayıcı: günde 1 fikstür çekimi, her maç için başlamadan 45 dakika önce kayıt (APScheduler). Program açıkken başlatıcı içinde çalışır; API anahtarı gerekir.

**Kapı:** güncel sezon için oyuncu bazında dakika ve şut geliyor mu (xG varsa o da)? Gelmiyorsa kullanıcıya rapor ver, Kademe M planını öner.

### Faz 1 — Baz model ve test hattı (Hafta 2–3)

- [x] Süper Lig son 3 sezon sonuçları; ŞL/AL rakiplerinin lig sonuçları (football-data.co.uk, 33 lig).
- [x] Zaman ağırlıklı Dixon-Coles; lig bazlı μ, γ, ρ.
- [x] ŞL/AL köprüsü: Elo'dan gol farkı, lig parametrelerinden toplam gol.
- [x] Analitik skor matrisi ve tüm maç çıktıları.
- [x] Kayan pencere backtest; RPS, log-loss, Brier; kalibrasyon grafiği; Elo kıyası.
- [x] CLI: `python -m matchsim predict --home <takım> --away <takım>`.

**Kapı:** RPS basit Elo'dan iyi mi?

**Kapı ölçümü (2026-12-11, Süper Lig, kayan pencere, haftalık yeniden eğitim):** parametreler 2023-24'te ayarlandı (sönüm ξ = 0,005, ridge 5, gol farkında DC payı 0,4), 2024-25 ayrı test sezonu.

| Model | RPS 2023-24 (ayar) | RPS 2024-25 (test) | log-loss 2024-25 | Brier Ü/A 2.5 2024-25 |
| --- | --- | --- | --- | --- |
| Ev sahibi ortalaması | — | 0,2267 | 1,0499 | — |
| Basit Elo | 0,1977 | **0,1899** | 0,9435 | 0,2478 |
| Sadece Dixon-Coles | 0,1986 | 0,1937 | 0,9540 | 0,2426 |
| Karma (DC toplam gol + DC/Elo gol farkı) | **0,1958** | 0,1905 | **0,9434** | **0,2427** |

**İkinci ölçüm (2026-12-11, football-data.co.uk verisiyle, 2025-26 sezonu, 6 lig):** karma model bütün liglerde Elo'yu geçti (Süper Lig 0,1941 / Elo 0,1959; PL 0,2094 / 0,2132; La Liga 0,2018 / 0,2038; Serie A 0,2040 / 0,2083; Bundesliga 0,1953 / 0,1954; Ligue 1 0,2065 / 0,2085). Pinnacle kapanış oranları (Shin) aynı maçlarda daha iyi: fark PL'de 0,001, diğerlerinde 0,002–0,010. Kapı geçildi; "değerli seçenek" işareti kapalı kalır.

**Üçüncü ölçüm (2026-12-11, yeni parametreler + sözde-xG, 2025-26):** 6 ligin ortalama RPS'i 0,2019 → 0,2009. Süper Lig 0,1948 / Elo 0,1959; PL 0,2066 / 0,2133; La Liga 0,2008 / 0,2039; Serie A 0,2021 / 0,2084; Bundesliga 0,1958 / 0,1954 (Elo önde, fark 0,0004); Ligue 1 0,2054 / 0,2085. Kesin skor kalibrasyonu: en olası skora verilen ortalama olasılık Süper Lig'de %14,3, gerçekleşen %13,4 (PL %11,9 / %12,9).

**Dördüncü ölçüm (2026-12-12, gol farkı ×1,20 ile, 2025-26):** karma model altı ligin hepsinde Elo'yu geçti: Süper Lig 0,1942 / 0,1959; PL 0,2061 / 0,2133; La Liga 0,1989 / 0,2038; Serie A 0,2013 / 0,2083; Bundesliga 0,1938 / 0,1954; Ligue 1 0,2044 / 0,2085. Kapanış oranlarıyla aynı maçlarda piyasa beş ligde önde (PL'de model 0,198 / piyasa 0,199).

Sonuç: saf Dixon-Coles Elo'yu geçemedi, bu yüzden kullanılan model **karma**. 1-X-2'de karma ile Elo arasındaki fark gürültü düzeyinde (bir sezon önde, bir sezon çok az geride); Alt/Üst'te karma açıkça daha iyi. Kapı "anlamlı üstünlük" anlamında geçilmedi; kullanıcı onayıyla (karar günlüğü) devam edildi. İyileştirme yolları: güncel sezon verisi (tarama/ücretli plan), Avrupa liglerinin geçmişi (Elo ağı), ClubElo.

### Faz 2 — Kadro katmanı (Hafta 4–5)

- [x] Oyuncu değeri (per-90, shrinkage); kaleci ayrı terim. (`features/player_value.py`: maç puanı + gol/asist/isabetli şut, mevki ortalamasına çekilir)
- [x] Aynı ağırlıklı referans 11 ve Δkadro. (`model/lineup_adjust.py`; katsayılar `eval/lineup_calibration.py`, `matchsim calibrate-lineup`)
- [x] Sakat/cezalı verisi. (API-Football `/injuries`, maç öncesi görevde; tahmini 11'de eksik oyuncu aynı mevkide en çok başlayanla değişir)
- [ ] Ablasyon testi. (Gece kendiliğinden: `lineup_calibration.auto`, en az 80 kadrolu maçta zamana göre 2/3 ayar, 1/3 test; maç puanı ve RAPM ayrı ölçülür, katman yalnızca testte RPS iyileşirse açılır, sonuç `data/kadro_katmani.yaml`. Bulutta 53 maçla denendi: hat çalışıyor, veri karar için az.)

**Kapı:** kadro katmanı RPS'i iyileştiriyor mu?

### Faz 3 — Streamlit arayüz ve Süper Lig sezon simülasyonu (Hafta 6–7)

- [x] Maç ekranı, otomatik varsayılan 11 (son maçın 11'i), veri kademesi rozeti, Elo modu.
- [x] Kadro editörü: diziliş seçimi + mevki açılır listeleri, salt-okunur saha görseli, diziliş kontrolü.
- [x] "Metinden 11 yapıştır" (bulanık eşleştirme + onay). (`rapidfuzz` yerine standart kütüphane `difflib`: yeni bağımlılık gerekmedi)
- [x] Sonuç paneli üç sekme; analitik anında, Monte Carlo düğmeyle; önbellek ve ilerleme göstergesi.
- [x] Olasılık katmanları ve kupon olasılık hesabı (aynı maçta ortak olasılık skor matrisinden).
- [x] Ayarlar sekmesi (anahtarlar, bağlantı testi, kota, öncelik sırası, eşikler).
- [x] Otomatik kupon önerisi (her maçtan en fazla bir seçenek, olasılık sıralaması; piyasa kıyası değil).
- [x] Her tahmin için yapılandırılmış JSON çıktısı (`predictions` satırıyla aynı içerik): λ'lar, katkı dökümü, tüm pazarlar, katmanlar, veri kademesi.
- [x] Süper Lig sezon simülasyonu (ikili averaj, maç sabitleme), sıra ısı haritası; diğer ligler genel kurallarla.
- [x] Tahmin dondurma ve performans sayfası.

**Kapı:** tahmin günlüğü 2 hafta boyunca otomatik çalışıyor mu?

### Faz 4 — Dinamik simülasyon ve ŞL/AL turnuvası (Hafta 8–9)

- [x] Dakika bazlı Monte Carlo (skor durumu, kırmızı kart, λ belirsizliği; katsayılar 19.505 maçlık ilk yarı verisinden). Oyuncu değişikliği: 65. dakikadan sonra kulübe derinliği λ'ları göreli kaydırır (toplam gol korunur); kadro katmanı açıkken çalışır.
- [x] Eleme kuralları (uzatma, penaltı, çift maç, tarafsız saha).
- [x] ŞL/AL lig aşaması + eleme ağacı + kura simülasyonu (Ek B ağaç görseli okunamadı; ağaç 2024/25 eşleşmelerinden, `bracket_verified: false`).
- [x] Bağlam faktörleri ablasyonla: dinlenme günü farkı ölçüldü (25.396 maç; 3+ gün eksik dinlenme −0,08 ± 0,05 gol, anlamlı değil, kupa maçları veride eksik) → kapalı. Seyahat/iklim/motivasyon/hoca için veri yok → kapalı.
- [x] Piyasa kıyası (Shin + power, Performans sayfasında). Model piyasayı geçmedi → "değerli seçenek" işareti kapalı.

**Kapı:** dinamik mod (etkiler kapalıyken) analitikle tutarlı mı; ligler arası maçlarda RPS kabul edilebilir mi?

**Kapı ölçümü (2026-12-11):** etkiler kapalıyken dinamik mod analitikle örtüşüyor (`tests/test_sim_consistency.py`); etkiler açıkken de beklenen gol λ'da kalıyor (pilot düzeltme). Ligler arası: 2024/25 ŞL/AL 540 maçta RPS 0,2137 (ülke ofsetiyle; ofsetsiz 0,2199).

**Tablo testi (2026-12-12, `matchsim table-backtest`, sızıntısız):** 6 lig (Süper Lig, PL, La Liga, Serie A, Bundesliga, Ligue 1) × 2023-24 ve 2024-25; sezonun %25 / %50 / %75'inde başlatılan 4.000 tekrarlık simülasyon sezon sonuyla kıyaslandı. Takım başına sezon sonu puan hatası: %25'te model 7,23 / naif (şimdiki puan ortalamasıyla devam) 9,49 (12/12 testte model iyi); %50'de 5,10 / 5,75 (10/12); %75'te 3,30 / 3,42 (6/12, başa baş). Sıra korelasyonu 0,80 → 0,90 → 0,94; gerçek şampiyona verilen ortalama olasılık %47 → %61 → %81. ŞL/AL 2024-25 lig aşaması (hafta hafta): ilk 8 Brier ŞL 0,153 → 0,045, AL 0,173 → 0,064 (sabit tahmin 0,173); ilk 24 Brier ŞL 0,133 → 0,017. Kupa sahipleri düşük olasılıkla başladı (PSG lig aşamasını 15. bitirdi, %1; Tottenham AL'de %5–18).

### Faz 5 — Genişleme (Hafta 10+, her kalem kullanıcı onayıyla tek tek açılır)

- [x] Çok lig + milli takımlar (football-data.co.uk + milli maç arşivi, kotasız).
- [x] Kolay kurulum: Windows `.exe`, Linux `install.sh`, GitHub Release iş akışı.
- [x] Talep üzerine global veri yükleme (`backfill.py`): sezon fikstürü + bitmiş maçların oyuncu istatistiği (`collector.player_backfill`, kalan toplu kotayla, kesilirse ertesi gün devam). API-Football hesabı askıda olduğu için canlı çalıştırılamadı.
- [x] RAPM oyuncu değeri (`features/rapm.py`: maç düzeyinde, dakika ağırlıklı ridge artı-eksi; hücum ve savunma ayrı). Kullanılıp kullanılmayacağına gece ablasyonu karar verir.
- [ ] İsteğe bağlı web sürümü (sadece olasılıklar, ham veri yok). (Kullanıcı kararı bekliyor: barındırma gerektirir, Bölüm 1 "sunucu yok" kuralına dokunur.)
- [x] Otomatik maç önü analiz yazıları, iki aşamalı (`preview.py`; Anthropic, Gemini ve OpenRouter yolları sahte yanıtla test edildi, OpenRouter gerçek anahtarla da denendi (`openrouter/free` geçti, bir model sayı uydurduğu için reddedildi); Ayarlar'da her sağlayıcının modeli kendi listesinden seçilir, OpenAI yolu anahtar olmadığı için canlı denenmedi):
    - **Kural:** dil modeli olasılık hesabına asla karışmaz. Bütün sayılar Python motorunun JSON çıktısından gelir; dil modeli sadece bu JSON'u okuyup yorumlar.
    - **Doğrulama:** üretilen metindeki her sayı JSON ile otomatik karşılaştırılır; uyuşmayan sayı varsa metin reddedilir ve yeniden üretilir ya da yayınlanmaz.
    - **Sağlayıcı:** Ayarlar'da Anthropic veya OpenAI anahtarı varsa o kullanılır ve aylık harcama üst sınırına uyulur; anahtar yoksa şablon tabanlı metin (dil modeli yok) üretilir. Sistem iki durumda da çalışır.

---

## 10. Riskler

| Risk | Çözüm |
| --- | --- |
| Güncel sezon verisi ücretsiz planda yok | Faz 0'da test; Kademe M'ye düşüş |
| Takım isimleri kaynaklar arasında farklı | `team_aliases`; eşleşmeyen = hata, asla sessiz NULL |
| ClubElo sadece Avrupa | Düşüş sırası: lig Dixon-Coles → kullanıcı girişi |
| Kapanış oranı arşivi yok | İleriye doğru kendimiz topla; kıyas birkaç ay sonra |
| Kota (100/gün) | Maç başına talep üzerine çekim, önbellek, kota sayacı |
| Çift sayma (takım gücü + form + kadro) | Referans 11 aynı ağırlıkla; H2H yok |
| Aşırı öğrenme | Az parametre, ridge, kayan pencere, ablasyon |
| Sahte kesinlik | Aralık göster, kalibrasyon grafiğini yayınla |
| Zamanlayıcı kaçırma (bilgisayar kapalı) | Kabul edilir; kaçan maç `odds` tablosunda eksik işaretlenir. GitHub Actions zamanlanmış görevleri bu iş için kullanılmaz (saatleri kayabiliyor) |
| Turnuva kuralları sezona göre değişir | Kurallar `config/seasons/` içinde, koda gömülmez |
| Public repoda anahtar veya veri sızması | `.gitignore` + `pre-commit` yasaklı dosya kontrolü + her commit öncesi `git diff --cached` |

---

## 11. Açık sorular

- ~~Güncel sezon verisi ücretsiz planda geliyor mu?~~ Toplu sorguyla hayır, maç kimliğiyle evet (Faz 0 ölçümü). Sonuçlar artık football-data.co.uk'tan güncel geliyor.
- API-Football oran güncelleme sıklığı: ölçüm yarım kaldı (hesap 2026-12-11 16:15'te askıya alındı). Piyasa kıyası football-data.co.uk kapanış oranlarıyla yapılıyor.
- ClubElo kapsamı (TFF 1. Lig dahil): `api.clubelo.com` hem buluttan hem kullanıcının bilgisayarından (VPN dahil) çalışmıyor (2026-12-12; bulutta 503, `clubelo.com/API` ana sayfaya yönleniyor). Ülke ofsetli kendi Elo'muz kullanılıyor; Avrupa kupası sonuçları için beyondELO eklendi.
- ~~football-data.co.uk kullanıcının ağında `SSLError` veriyor.~~ İnternet sağlayıcısı engeli; kullanıcı VPN ile çözdü (2026-12-12, 47.485 maç yüklendi).
- Değerlendirilip kullanılmayan kaynaklar (2026-12-12; WhoScored, FBref ve Sofascore sonradan eklendi, karar günlüğü): elofootball.com (API yok, robots.txt toplu çekimi engelliyor); Understat (Süper Lig yok; büyük 5 ligin xG'si için isteğe bağlı soccerdata kaynağı olarak eklendi); OpenFootball ve StatsBomb açık verisi (eski / seyrek turnuvalar).
- Hava durumu (Open-Meteo): stat koordinatı verisi yok; bağlam terimi zaten ablasyonsuz kapalı. Stat listesi bulununca bakılır.

## 12. Karar günlüğü

| Tarih | Karar | Gerekçe |
| --- | --- | --- |
| 2026-12-11 | Varsayılan sıfır maliyet; ücretli veri ve dil modeli API'leri Ayarlar'dan isteğe bağlı | Kullanıcı kararı |
| 2026-12-11 | Repo: github.com/rraeyz/futbol-simulasyon, şimdilik public | Kullanıcı kararı |
| 2026-12-11 | Öncelik: Süper Lig, ŞL, AL | Kullanıcı kararı |
| 2026-12-11 | Yerel program, arayüz Streamlit; Windows + Linux | Kullanıcı kararı |
| 2026-12-13 | Commit author adı İdris Avlar olmalıdır; bulut committer `GitHub <noreply@github.com>` ve otomatik Co-authored-by satırları serbesttir, bunlar için ayrıca onay istenmez | Kullanıcının açık kararı |
| 2026-12-13 | Canlı maç takibi (`live.py`, `montecarlo.simulate_live`, `app/views/canli.py`), toplu geriye dönük simülasyon (`retrospective = 1`), SQLite 50k+ indeksleme, tarayıcı seçici (Edge/Chrome/Chromium/Brave/Vivaldi/Opera) ve Takım/Oyuncu/Piyasa grafiği arayüz iyileştirmeleri eklendi | Kullanıcı kararı (`YAPILACAKLAR.md` #1–#6) |
| 2026-12-13 | Kapsamlı v2 denetim planı (Adım 0–7) tamamlandı: hızlı kanca ayrımı, çift yönlü `team_variants` ve `repair_corrupted_merges` / `repair_duplicate_players` göçleri, Understat XHR fallback & Sofascore fail-fast, toplam gol marjinalini koruyan anti-diyagonal kalibrasyon, canlı `90+`/`45+` uzatma süresi, sezon log-normal ortalama düzeltmesi (`-strength_sd^2`), sıfır-bloklamalı `media.py` önbelleği + `teams_info_bulk` + `explore` CTE + tek model `predict_league_pairs` ve 10 sayfalık Türkçe UX/oksuz kart yenilemesi | Denetim bulgularının eksiksiz giderilmesi (`uygulama_plani_v2.md`) |
| 2026-12-11 | Faz 3'te saha çizimi yerine mevki açılır listeleri; sonuçlar üç sekmede | Streamlit sürükle-bırak için uygun değil; tek ekran kalabalık |
| 2026-12-11 | Olasılık katmanları + kupon olasılık hesabı; "garanti" yok; "değer" etiketi piyasa kapısından sonra | Kullanıcı isteği; yanıltıcı kesinlikten kaçınmak |
| 2026-12-11 | Dil modeli sadece JSON'u yorumlar, sayı üretmez; önce şablon metin | Uydurma istatistik riski; sıfır maliyet |
| 2026-12-11 | Simülasyon NumPy vektörize; hız hedefleri (tek maç < 10 ms, 50.000 maç < 1 s, 10.000 sezon < 3 s) otomatik testle denetlenir; yavaş yerde önce Numba | Kullanıcı kararı |
| 2026-12-11 | Eksik veride simülasyon durmaz; alt kademeye düşer, eksik olan ve nedeni ekranda yazar | Kullanıcı isteği |
| 2026-12-11 | Arayüz: yaklaşan maç kartları + serbest takım arama, kalıcı simülasyon geçmişi, dizilişe göre karşılıklı kadro görünümü (fotoğraf, yoksa silüet) | Kullanıcı isteği |
| 2026-12-11 | Kullanıcı gerekirse aylık en fazla 20 $'lık bir veri planı alabilir; satın alma kararı her zaman kullanıcınındır | Kullanıcı kararı |
| 2026-12-11 | Kullanıcı tam yetki verdi: program tek bir veri sağlayıcısına bağlı kalmadan bitirilecek; fazlar onay beklemeden sırayla ilerler, her fazın kapı ölçümü yine yapılıp raporlanır | Kullanıcı kararı |
| 2026-12-11 | `penaltyblog` yerine Dixon-Coles, Shin ve power yöntemleri NumPy/SciPy ile projede yazıldı (testli) | penaltyblog 1.13 yirmiden fazla ağır paket getiriyor (kazıma kütüphaneleri, Jupyter bileşenleri, kaleido); Bölüm 0.3 ağır bağımlılığı yasaklıyor |
| 2026-12-11 | Sonuçların ana kaynağı football-data.co.uk (33 lig, güncel sezon, kapanış oranları) ve milli maç arşivi (martj42, CC0); API-Football kadro/oran/fikstür için | Kullanıcı isteği: çok lig + milli takımlar; kotasız ve güncel; API bağımlılığı azalır |
| 2026-12-11 | Ligler arası güç farkı: Avrupa kupası maçlarından ülke ofseti (ridge); ölçülen değerler `config/league_offsets.yaml` ile programla gelir | ClubElo buluttan erişilemiyor; 2024/25 ŞL/AL'de RPS 0,2199 → 0,2137 |
| 2026-12-11 | API-Football hesabı askıya alındı (16:15 UTC, `/status` yanıtı); program ücretsiz kaynaklarla çalışmaya devam eder, kullanıcı panelden kontrol edecek | Ölçüm |
| 2026-12-11 | Otomatik kupon önerisi eklendi (olasılık sıralaması, her maçtan en fazla bir seçenek) | Kullanıcı isteği |
| 2026-12-11 | Kurulum: Windows'ta Inno Setup `.exe` (yönetici izni yok), Linux'ta `curl … install.sh \| sh`; başlat menüsü/masaüstü kısayolu, tarayıcı kendiliğinden açılır; GitHub Release ile dağıtılır | Kullanıcı isteği |
| 2026-12-11 | Ücretsiz planda güncel sezon, maç kimliği taramasıyla doldurulur (`ingest/backfill.py`); ücretli planda tek istek | Faz 0 ölçümü: kimlikler lig-sezon başına ardışık blokta; ücretsiz plan dakikada 10 istek |
| 2026-12-11 | Model parametreleri: zaman sönümü ξ 0,005 → 0,003, gol farkında DC payı 0,4 → 0,8 (ridge 5 aynı) | 10 lig, 2024/25'te ayarlandı (RPS 0,2020 → 0,2005), 2025/26'da doğrulandı (0,2045 → 0,2037; Brier Ü/A 0,2473 → 0,2465) |
| 2026-12-11 | Dinamik simülasyon katsayıları veriden: ilk yarı payı 0,446, geride +%15, önde −%3, kırmızı kart ×0,65 / ×1,40; etkiler beklenen golü değiştirmez | 19.505 maç (ilk yarı skoru + Pinnacle kapanış oranından çözülen λ) |
| 2026-12-11 | Dixon-Coles eğitim hedefi: %50 gol + %50 xG (yoksa isabetli şut × lig gol/şut oranı) | 10 lig: 2024/25 RPS 0,2004 → 0,1995, 2025/26 0,2037 → 0,2033; Brier Ü/A 0,2436 → 0,2420 ve 0,2465 → 0,2447 |
| 2026-12-12 | Kullanıcıyla bütün yazışma (ara mesajlar dahil) Türkçe | Kullanıcı kararı (kesin) |
| 2026-12-12 | Maç önü yazısında Claude için resmi `anthropic` paketi (varsayılan model `claude-opus-5-5`, düşük efor; Ayarlar'dan değiştirilebilir); OpenAI için doğrudan HTTP | Anthropic'in resmi istemcisi; yazı varsayılan olarak şablondan, ücretsiz |
| 2026-12-12 | Maç önü yazısına Google Gemini eklendi (varsayılan `gemini-3.8-flash`, REST `generateContent`); ücretsiz katmanda fiyat 0 kabul edilir | Kullanıcı isteği: ücretsiz dil modeli seçeneği |
| 2026-12-12 | Maç önü yazısına OpenRouter eklendi (varsayılan `openrouter/free`); model seçimi her sağlayıcının model listesinden, OpenRouter fiyatı listeden otomatik | Kullanıcı isteği |
| 2026-12-12 | API-Football: yeni anahtar 08:32 UTC'de açıktı (ücretsiz plan), toplayıcının ~27 isteğinden sonra 08:37'de yeniden askıya alındı; askı sırasında güncel sezon kimlik taraması çalışıyordu. Neden doğrulanamadı (site belgeleri otomatik okumaya 403); toplayıcı durduruldu, kullanıcı panelden bakacak | Ölçüm |
| 2026-12-12 | Sürüm numarası arayüzde; kurulum betikleri kurulu sürümü denetler (aynıysa indirmez, eskiyse eski → yeni yazar); program içinden güncelleme denetimi ve otomatik güncelleme | Kullanıcı isteği |
| 2026-12-12 | Programı kapatmak: son tarayıcı sekmesi kapanınca 60 sn sonra kendiliğinden kapanır (Ayarlar → Görünüm'den kapatılabilir), yan menüde "Programı kapat", uygulama menüsünde/Başlat menüsünde kapatma kısayolu | Kullanıcı isteği: her seferinde `pkill` gerekmesin |
| 2026-12-12 | Sezon ve Avrupa kupaları tablolarında bugünkü puan durumu (O, G, B, M, AG, YG, AV, puan); takım listesi eksik turnuva (ör. AL) çökmez, puan durumu yapıştırmaya yönlendirir | Kullanıcı isteği |
| 2026-12-12 | Kupon hesabı: seçenekler gruplu ve olasılıklı düğmeler, kuponda maç başına satır ve çıkarma, çelişen seçimde uyarı | Kullanıcı isteği |
| 2026-12-12 | Dixon-Coles ρ, λ'lar bulunduktan sonra gerçek tam sayı skorlardan yeniden tahmin edilir | Kesirli (gol + xG) hedefte ρ sınıra (−0,25) dayanıp beraberliği şişiriyordu; 6 lig 2024-25 RPS 0,20187 → 0,20152, log-loss toplamı 5,928 → 5,907; 2025-26 RPS 0,20118 → 0,20103 |
| 2026-12-12 | Dinamik Monte Carlo skor matrisi Dixon-Coles τ ile yeniden ağırlıklanır | Etkiler kapalıyken dinamik mod analitikle örtüşmüyordu (ρ yalnız analitikte vardı); test eklendi |
| 2026-12-12 | Maç ekranında takımların son 5 maçı ve 1-X-2 / Ü/A için %80 belirsizlik aralığı; Performans'ta kademe ve maç tipine göre döküm, kümülatif RPS, kilitli tahmin kalibrasyonu | Kullanıcı isteği ve dış eleştiri (Gemini); Bölüm 7 raporlama kuralı |
| 2026-12-12 | Sezon ve turnuva simülasyonları gece önceden hesaplanır (`data/onhesap/`); veri değişince eski hesap kullanılmaz | Bölüm 8 ("her gece arka planda önceden hesaplanır"); sezon simülasyonu ~8 sn sürüyordu |
| 2026-12-12 | beyondELO (ücretsiz anahtar, CC BY 4.0) isteğe bağlı kaynak olarak eklendi: ŞL/AL/KL lig aşaması sonuçları; atıf README ve Turnuva sayfasında | Kullanıcı önerdi; Avrupa Ligi / Konferans Ligi sonuçlarının başka ücretsiz kaynağı yok. Eleme turları alınmıyor (uzatma golü skora dahil mi belgede yok) |
| 2026-12-12 | Olasılık katmanlarına "Yazı tura" (%45–55) eklendi; "Düşük olasılık" < %45 | %50'lik seçeneğin "düşük olasılık" görünmesi yanıltıcıydı; kullanıcı kararı bana bıraktı |
| 2026-12-12 | Varsayılan: sekme kapanınca program arka planda veri toplamaya devam eder; tamamen kapatmak "Programı kapat" ile; eski davranış Ayarlar → Görünüm'den açılır | Maç önü oran/11 kaydı ve tahmin günlüğü (Faz 3 kapısı) program kapalıyken eksik kalıyordu; kullanıcı kararı bana bıraktı |
| 2026-12-12 | Ligler arası maçta (farklı ülke, iki takımın da son 60 günde puanı varsa) güç farkı beyondELO kulüp puanından; yoksa ülke ofsetli kendi Elo'muz | UEFA lig aşaması RPS: 2025-26 0,2071 → 0,1978 (ayar), 2026-27 0,2175 → 0,1892 (test); 2024-25'te kendi yöntemimiz iyiydi (0,1963 / 0,2067). ClubElo'nun yerini aldı |
| 2026-12-12 | Canlı maçın anlık skoru sonuç sayılmaz (yalnız FT/AET/PEN); eski kayıtlar göçte temizlenir | Performans sayfası devre arası skorunu sonuç sanıyordu |
| 2026-12-12 | Otomatik kuponda risk seçimi (Düşük/Orta/Yüksek/Çok yüksek) ve olasılık aralığı | Kullanıcı isteği: yalnız çok yüksek olasılıklı, düşük oranlı seçenekler geliyordu |
| 2026-12-12 | Maç özetinde piyasa karşılaştırması (Pinnacle, yoksa ortalama; Shin) gösterilir; "değerli seçenek" etiketi kapalı kalır | Kullanıcı kararı: karşılaştırma görülebilir, değer etiketi Faz 4 kapısına bağlı |
| 2026-12-12 | Bilgisayar açılınca arka planda başlatma isteğe bağlı (Ayarlar; varsayılan kapalı) | Kullanıcı isteği |
| 2026-12-12 | Otomatik kalibrasyon: kilitli tahmin ≥ 300 olunca skor matrisine üs (0,70–1,30) uydurulur; yalnız son üçte birde RPS iyileşirse açılır; gece hesabında yenilenir | Kullanıcı isteği ("kendini eğitsin"); aşırı öğrenmeye karşı ayrık doğrulama |
| 2026-12-12 | Uygulama içinden güncelleme ev dizininden çalışır | Kurulum betiği çalıştığı uygulama dizinini silip `uv sync`'i bozuyordu; `futbolsim` komutu kayboluyordu |
| 2026-12-12 | Takım adı eşlemesinde "içerme" kuralı en fazla bir kelime farkla; gevşek eşlemeler ve onlardan gelen UEFA maçları göçte silinir | "Lincoln Red Imps" İngiliz Lincoln City'ye bağlanmıştı |
| 2026-12-12 | API-Football kimliği olmayan takımın arması football-data.org'dan (8 lig, haftada bir takım listesi) | Kullanıcı: büyük takımlarda arma yoktu |
| 2026-12-12 | Veritabanı WAL kipinde, bekleme 30 sn; şema/göç süreç başına bir kez; toplayıcı ağ isteğinden önce commit eder | Arka planda toplayıcı yazarken sayfalar 'database is locked' veriyordu |
| 2026-12-12 | API-Football `fixtures?id` yanıtı (ilk 11, yedekler, oyuncu istatistiği tek istekte) tam kaydedilir; önbellekteki eski tarama yanıtları kotasız işlenir; maç sonrası ilk 11 + oyuncu verisi Süper Lig, büyük 5 lig ve ŞL/AL/KL için öncelikli (toplu sınıra takılmaz) | Gerçek yanıtla doğrulandı; tarama bu veriyi atıp aynı maç için ikinci istek atıyordu. Kullanıcı: büyük takımlarda kadro yoktu |
| 2026-12-12 | İsteğe bağlı soccerdata kaynağı (`ingest/soccerdata_adapter.py`, varsayılan kapalı, kütüphane ayrıca kurulur): Understat'tan büyük 5 ligin boş xG alanları doldurulur; ClubElo, MatchHistory, ESPN, Understat okuyucuları; hata/yoksa diğer kaynaklarla devam. Sofascore okuyucusu eklenmedi (soccerdata'da yalnız lig, sezon, puan durumu ve fikstür veriyor; oyuncu puanı, 11 ve xG yok) | Kullanıcı isteği |
| 2026-12-12 | Kural 0.2'deki otomatik çekme kısıtı ve ona bağlı kısıtlama kararları (bot koruması, anahtar döndürme, Transfermarkt/ESPN) kaldırıldı. Anahtar havuzu: her sağlayıcıya sınırsız anahtar (`X_KEY`, `X_KEY_2`, …; Ayarlar'da ekle/sırala/sil/test); 401/403/429 ya da gövdedeki askı/geçersiz/kota hatasında anahtar o gün kapanır ve sıradakine geçilir, bağlantı hatasında sıradakine geçilir; günlük sınır ve sayaç anahtar başına | Kullanıcı kararı |
| 2026-12-12 | İsteğe bağlı ESPN kaynağı (`ingest/espn.py`, varsayılan kapalı, anahtarsız): bitmiş Süper Lig maçlarının eksik ilk 11'i ve oyuncu istatistiği (`source = 'espn'`). Yalnız boşluk doldurur: takımın 11'i başka kaynaktan varsa dokunmaz, oyuncu yalnız takımın bilinen kadrosuyla eşlenir, 11'in tamamı eşlenmezse yazmaz; API-Football verisi gelince ESPN satırları silinip onun verisi yazılır. soccerdata'nın `ESPN.read_lineup`'ı Süper Lig'de çalışmadığı için (yanıtta `boxscore.form` yok) aynı ESPN adreslerine doğrudan istek atılır | Kullanıcı isteği; ölçüm |
| 2026-12-12 | soccerdata projenin bağımlılığı (`uv.lock`): kurulum ve güncellemede kendiliğinden yüklenir, kullanıcı hiçbir şey kurmaz. soccerdata ve ESPN kaynakları varsayılan açık; Ayarlar'dan kapatılır. Kütüphanenin dosyaları `data/soccerdata` altında | Kullanıcı kararı: kurulumla uğraşılmayacak, kaynaklar yalnız aç/kapa |
| 2026-12-12 | soccerdata'nın WhoScored, FBref ve Sofascore okuyucuları eklendi; her biri Ayarlar'dan ayrı açılır (varsayılan kapalı). WhoScored: ilk 11, oyuncu puanı, dakika, gol, şut; FBref: ilk 11, dakika, gol, asist, şut, kart, oyuncu xG'si; Sofascore: eksik skor. Ligler `soccerdata.leagues`, Süper Lig'in site adları `soccerdata.custom_leagues` (canlı doğrulanmadı). Yedek kadro önceliği `ingest/backup.py`: API-Football > WhoScored > FBref > ESPN; daha öncelikli kaynak düşük öncelikli yedeğin satırlarını siler, ana kaynağa dokunulmaz, yarım 11 yazılmaz. İstek hızına ek sınır konmadı (diğer sağlayıcılar gibi) | Kullanıcı kararı |
| 2026-12-12 | soccerdata kaynakları 25 turnuvaya genişledi (`soccerdata.leagues`); lig lig okunur, bir ligin hatası diğerlerini durdurmaz. Site adları her çalışmada sitenin kendi listesiyle karşılaştırılır, tek ve yakın ad varsa o kullanılır, yoksa hata gösterilir. Başka kaynağı olmayan ligde (TFF 1. Lig, `create`) bitmiş maçlar ve takımlar bu kaynaklardan açılır. Kadroda olmayan oyuncu açılır (api_id boş); API-Football aynı oyuncuyu getirince o kayda bağlanır (`fixtures._adopt`). Ana kaynağın boş bıraktığı alanlar (oyuncu xG'si, puan, şut, asist) doldurulur, dolu alan ezilmez. Tarayıcı: Ayarlar'daki yol, yoksa Chrome, o da yoksa Brave. Her kaynak hatası sol menüde ve Veri durumu'nda gösterilir | Kullanıcı isteği |
| 2026-12-12 | Karma modelde gol farkı ×1,20 (toplam gol aynı) | Kalibrasyon: favoriler %65–69 denip %70–84 kazanıyordu. 6 lig 2024-25'te ayarlandı, 2025-26'da sınandı: RPS 0,20101 → 0,20003, log-loss 0,9942 → 0,9908, Alt/Üst Brier aynı; altı ligin altısında iyileşme. Bütün matrisi keskinleştiren üs (1,24) RPS'i daha az iyileştirip Alt/Üst'ü bozuyordu, seçilmedi |
| 2026-12-12 | Oyuncu puanı tek ölçekte: API-Football puanı `rating`, WhoScored puanı ayrı `rating_ws` sütununda; WhoScored puanı oyuncu değerinde API-Football ölçeğine çevrilir (ikisinin birlikte olduğu ≥ 100 oyuncu-maçta doğrusal regresyon, yoksa iki dağılımın ortalama ve sapması eşlenir). API-Football yedek satırları silerken WhoScored puanını ve FBref xG'sini korur | İki sitenin puanları farklı ölçekte; ham karışınca kaynağa göre oyuncu sistematik iyi/kötü görünüyordu (kullanıcı onayı) |
| 2026-12-12 | Maç xG'si kaynağıyla saklanır (`xg_source`); öncelik Understat > FBref > diğerleri, iyi kaynak zayıfın üstüne yazar. Ligde yine de birden çok kaynak kalırsa eğitimde her kaynağın xG/gol oranı en yaygın kaynağınkine eşitlenir | Kullanıcı kararı: ligde tek xG modeli, mecbur kalınırsa ortak veriye (gol) göre normalleştirme |
| 2026-12-12 | Başlayan maç listeden kaybolmaz: ana ekranda "Başlayan ve biten maçlar" (son 48 saat; durum, skor, maça kilitli tahmin ya da kullanıcının simülasyonu). Maç bitince her tahmin sonuçla karşılaştırılır (`eval/review.py`: gerçek sonuca verilen olasılık, RPS, Alt/Üst 2.5 ve KG isabeti, gerçek skorun sırası, beklenen-atılan gol); simülasyon geçmişinde ve maç ekranında da gösterilir | Kullanıcı isteği: program tahminini sonuçla kendisi karşılaştırsın; toplu kalibrasyon Performans'ta |
| 2026-12-12 | Her takım için kadro: ESPN kaynağı 23 turnuvaya genişledi (Süper Lig, TFF 1. Lig, büyük 5 lig ve ikinci ligleri, Hollanda, Portekiz, Belçika, İskoçya, Yunanistan, Brezilya, ABD, Arjantin, ŞL/AL/KL; kodlar tek istekle doğrulandı). WhoScored maç önü sayfasından önümüzdeki 4 günün sakat/cezalı listesi her gün yenilenir (`unavailable.source = 'whoscored'`). Serbest eşleşmede (ör. Fenerbahçe – Real Madrid) her takımın en son (≤ 10 gün) eksik listesi kullanılır; geçmiş tarihli hesap sonradan çekilen listeyi görmez | Kullanıcı isteği: alakasız iki takımda bile o günkü kadro, sakat ve cezalıyla simülasyon |
| 2026-12-12 | Maç önü yazısı analist gibi: motorun çıktısına ek olarak analiz dosyası verilir (`dossier.py`: son 6 maç, son 10 maçta G/B/M ve gol ortalamaları, xG ile gol farkı, iç saha/deplasman kaydı, dinlenme günü, lig sırası, kullanılan 11, eksiklerin önemi, kilit oyuncular, piyasa farkı; hepsi maçtan önceki veriden). Dil modeli olasılıkları saymaz, yorumlar (durum, gol üretimi, eşleşme, kadro, modelin eleştirisi, izlenecekler); olgu uyduramaz, her sayı dosyayla denetlenir, reddedilen sayılar ikinci denemede modele bildirilir. Şablon metin de dosyadan analiz bölümleri üretir. Claude'da efor orta | Kullanıcı isteği: yazı papağan gibi tekrar etmesin; OpenRouter ücretsiz modelle denendi (ilk denemede denetimi geçti) |
| 2026-12-12 | Keşfet sayfası (`explore.py`, `app/views/kesfet.py`): ortak filtre (ülke, kulüp/milli, lig, takım, tarih aralığı); oyuncu tablosu (mevki, en az dakika, ad, sıralama; satıra tıklayınca maç maç döküm), takım tablosu (G/B/M, gol ve xG ortalaması, puan/maç, kadro kapsamı), lig tablosu (gol ortalaması, ev/beraberlik/deplasman yüzdesi, xG ve kadro kapsamı) | Kullanıcı isteği: çok lig ve veri için oyuncu/takım/lig arama ve ayrıntılı filtre |
| 2026-12-12 | Fikstürden simülasyon: Keşfet'te Fikstür sekmesi (yaklaşan / oynanmış / hepsi; tarih ve tura göre) ve Ligler tablosunda lige tıklayınca o ligin fikstürü; her maç tek tıkla kendi saatiyle simüle edilir (oynanmış maçta yalnız o andan önceki veri, sonuçla karşılaştırma). Ortak filtre (`ui.match_filter`: ülke, kulüp/milli, lig, takım) Maçlar ekranında yaklaşan maçlarda, kupon önerisinde ve başlayan maçlarda da | Kullanıcı isteği |
| 2026-12-12 | The Odds API adları elle eşlendi (Atlético Madrid, Brighton and Hove Albion, Hapoel Be'er Sheva, Inter Club d'Escaldes; Sparta Prague zaten vardı; kanonik adlar beyondELO listesinden). Aynı kulübün iki kaydı (normalize adı aynı ya da elle eşlemede eşit, ülkesi aynı; ülkesiz kayıt o adda tek ülke varsa) program açılışında birleştirilir; aynı maç iki kez kayıtlıysa tek kayda iner, iki kaydın da dondurulmuş tahmini varsa ikisi kalır | Kullanıcı loglarında bu adlar eşleşmiyordu; aynı kulübün iki kaydı varken kaynaklar takımı bulamıyordu (iki aday) |
| 2026-12-12 | Dixon-Coles τ sıfırın altına inemez | Yüksek λ ve pozitif ρ'da 0-0 hücresi negatif olasılık alıyordu (özellik testi `test_market_invariants.py` buldu) |
| 2026-12-11 | Dinlenme günü bağlam terimi kapalı | Ablasyon: etki küçük ve anlamsız (−0,08 ± 0,05 gol), kupa maçları veride eksik |

---

## Ek A — Koruyucu dosyalar (Faz 0'ın ilk görevi)

`.claude/settings.json`:

```json
{
  "attribution": { "commit": "", "pr": "", "sessionUrl": false },
  "permissions": {
    "deny": ["Read(./.env)", "Read(./.env.*)"]
  }
}
```

`.githooks/commit-msg`:

```sh
#!/bin/sh
# Claude oturum izlerini reddeder; co-author satirina izin verilir.
if grep -qiE '^(claude-session:)|generated with' "$1"; then
  echo "HATA: Commit mesajinda yapay zeka atif satiri var. Kaldirip tekrar dene." >&2
  exit 1
fi
```

`.githooks/pre-commit`:

```sh
#!/bin/sh
# Yazar adinin Idris Avlar oldugunu dogrular; bulut isleyen kimligine izin verir.
author_name=$(git var GIT_AUTHOR_IDENT | sed -n 's/^\(.*\) <.*/\1/p')
if [ "$author_name" != "İdris Avlar" ]; then
  echo "HATA: Commit yazari yanlis (author: $author_name). Bolum 0.1'e bak." >&2
  exit 1
fi
# Public repo: anahtar ve veri dosyalarinin commitlenmesini engeller.
blocked=$(git diff --cached --name-only --diff-filter=ACMR \
  | grep -vE '(^|/)\.env\.example$' \
  | grep -E '(^|/)\.env(\..*)?$|^data/|\.(sqlite|sqlite3|db)$|(^|/)secrets?\.' )
if [ -n "$blocked" ]; then
  echo "HATA: Yasakli dosya commitlenmeye calisiliyor:" >&2
  echo "$blocked" >&2
  exit 1
fi
```

Linux'ta hook'ları çalıştırılabilir yap: `chmod +x .githooks/*` ve `git update-index --chmod=+x .githooks/commit-msg .githooks/pre-commit`. Windows'ta Git for Windows hook'ları kendi `sh`'ı ile çalıştırır.

`.gitignore` en az şunları içerir:

```text
.env
.env.*
!.env.example
data/
*.sqlite
__pycache__/
.venv/
.claude/settings.local.json
```
