# Futbol Maç Simülasyon Motoru — Kapsamlı Denetim Raporu ve Uygulama Planı v2

- **Tarih:** 13.12.2026
- **Denetlenen Sürüm / Commit:** `v0.8.1+` (`843bf00`)
- **Denetlenen Veritabanı Ölçeği:** Gerçek kullanıcı veritabanı kopyası (`55,6 MB` SQLite — `80.932` maç, `345.219` oran, `48.811` kadro satırı, `36.142` oyuncu maç istatistiği, `13.019` oyuncu, `1.250` takım, `2.666` takım takma adı, `175` tahmin, `14` kayıtlı simülasyon)
- **Hedef Uygulayıcı:** `Gemini 4 Neon` (Bölüm 3'teki sıralı görev listesi doğrudan uygulanabilir niteliktedir)

> **Kapsam Notu:** Bu belgenin üretildiği denetim turunda depodaki hiçbir kod, şema, test veya yapılandırma dosyası değiştirilmemiş; tüm SQL, istatistik, performans ve `/browser` arayüz testleri gerçek veritabanının yalıtılmış kopyası üzerinde çalıştırılmıştır.

---

## Bölüm 1 — Denetim Bulguları ve Eleştiriler

### 1.1. Kod Tabanı ve Veritabanı Bütünlük Denetimi

Gerçek veritabanı ve kaynak kodu çapraz incelendiğinde **11 kritik kod/veri hatası** tespit edilmiştir:

#### 1. `team_variants` Sözlüğünün `_manual_name` ve `_resolve_team` Tarafından Yok Sayılması
- **Konum:** `src/matchsim/db/aliases.py:110-115`, `src/matchsim/ingest/free_sources.py:613-633`, `config/team_aliases.yaml:89-121`
- **Kök Neden:** `config/team_aliases.yaml` içindeki `team_variants` bölümü (`Real Madrid CF: Real Madrid`, `1. FC Köln: FC Cologne`, `Club Atlético de Madrid: Atlético Madrid`, `Sparta Praha: Sparta Prague`, `Brighton and Hove Albion: Brighton`, `Hapoel Be'er Sheva: H. Beer-Sheva`, `Inter Club d'Escaldes: Inter Escaldes` vb.) **yalnızca** `aliases.merge_duplicates()` içinde okunmaktadır. Kaynaklardan veri çekerken çağrılan `aliases._manual_name(source, key)` ve `free_sources._resolve_team(conn, name, source)` yalnızca kaynak bazlı alt sözlüklere (`espn`, `odds_api`, `whoscored`, `fbref` vb.) bakmakta, `team_variants` eşlemelerini (ve ters yönlü kanonik karşılıklarını) hiç kontrol etmemektedir.
- **Veritabanı Kanıtı:** Gerçek DB üzerinde `_resolve_team(conn, "FC Cologne", source=...)` çağrısı **6 kaynağın tamamında** (`espn`, `odds_api`, `beyondelo`, `whoscored`, `fbref`, `understat`) `None` dönmektedir. Aynı şekilde `"Brighton & Hove Albion"` 6 kaynağın tamamında `None`, `"Brighton and Hove Albion"`, `"Hapoel Be'er Sheva"` ve `"Inter Club d'Escaldes"` ise `espn` kaynağında `None` dönmektedir.

#### 2. `_contains` Gevşek Alt-Dizi Eşleşmesi ve Eksik Kaynak Koruması Nedeniyle Yanlış Kulüp Birleşmeleri
- **Konum:** `src/matchsim/db/aliases.py:70-78`, `src/matchsim/ingest/free_sources.py:618-632`
- **Kök Neden:**
  1. `aliases.find_or_create()` (`satır 143`) bulanık eşleşmede `NOT EXISTS (SELECT 1 FROM team_aliases a WHERE a.team_id = t.id AND a.source = ?)` şartını zorunlu tutarken, `free_sources._resolve_team()` aynı kaynakta zaten başka bir takma adı olan takıma **ikinci/üçüncü farklı kulübü** bağlayabilmektedir.
  2. `_contains(a, b)` fonksiyonu 5+ karakterli tek kelimelik bir kulüp adını (`"inter"`, `"tokyo"`, `"dundee"`, `"lausanne"`, `"zalgiris"`), kelime sayısı farkı `<= 1` olduğu sürece farklı ülkedeki veya rakip nitelikteki iki kelimelik kulüplerle (`"inter escaldes"`, `"inter turku"`, `"tokyo verdy"`, `"dundee utd"`, `"lausanne ouchy"`) eşleştirmektedir.
- **Gerçek Veritabanında Kanıtlanan Veri Bozulmaları:**
  - **`teams.id = 333` (`Inter`, İtalya):** `beyondelo` kaynağında hem `'Inter'`, hem `'Inter Escaldes'` (Andorra), hem `'Inter Turku'` (Finlandiya) takma adlarını yutmuştur. Bunun sonucunda İtalyan `Inter`'in fikstürüne **5 adet sahte UEFA Konferans Ligi maçı** (`matches.id IN (80777, 80782, 80796, 80799, 80891)`) yazılmış ve **UEFA Konferans Ligi (`competition = 848`) 36 yerine 37 takıma** çıkarak bozulmuştur.
  - **`teams.id = 430` (`Dundee`) ve `teams.id = 425` (`Dundee Utd`):** İskoçya'nın iki ezeli rakibi çapraz bağlanmıştır (`id=430 Dundee` -> `football_data_uk: Dundee United`; `id=425 Dundee Utd` -> `football_data_uk: Dundee`).
  - **`teams.id = 399` (`Tokyo Verdy`):** `FC Tokyo` kayıtlarını yutmuştur.
  - **`teams.id = 809` (`Independiente`):** `espn` kaynağında `Independiente Rivadavia` takımını yutmuştur.
  - **`teams.id = 1027` (`U Craiova 1948`):** `beyondelo` kaynağında `U. Craiova` takımını yutmuştur (`Univ. Craiova` ayrıca mevcuttur; Konferans Ligi'ndeki 37. takım sapmasının ikinci ayağıdır).
  - **`teams.id = 1095` (`Lausanne`):** `Lausanne Ouchy` takımını yutmuştur.
  - **`teams.id = 1130` (`Kauno Žalgiris`):** Vilnius kulübü `Žalgiris`'i yutmuştur.

#### 3. `Sparta Praha` Kulübünün `Slavia Praha` Benzerlik Engeline Takılması ve Avrupa Ligi Simülasyonunun Çökmesi
- **Konum:** `src/matchsim/ingest/free_sources.py:836-839`, `src/matchsim/service.py:648-655`
- **Kök Neden:** `_beyondelo_team()` aynı ülkede `SequenceMatcher.ratio() >= 0.75` benzerlikte bir takım varsa yeni takım açmayı reddetmektedir. Çekya'da `SK Slavia Praha` (normalize: `"slavia praha"`) ile `Sparta Praha` (`"sparta praha"`) arasındaki karakter benzerliği **`0.8333 >= 0.75`** olduğu için `Sparta Praha` veritabanında hiç oluşturulamamıştır!
- **Etki:** `Sparta Praha` hiçbir kaynakta çözümlenememekte, Avrupa Ligi (`competition = 3`) maçları eksik kalmakta ve `Avrupa kupaları → Avrupa Ligi` ekranı **`35 / 36` takım** nedeniyle `{"too_few_teams": 35, "needed": 36}` uyarısıyla simülasyonu tamamen durdurmaktadır.

#### 4. Unicode Normalizasyonunda Harf Silinmesi (`ø, ł, đ, ß, æ`) ve Kesme İşareti (`'`) Kelime Bölünmesi
- **Konum:** `src/matchsim/db/aliases.py:11, 24-31`
- **Kök Neden:**
  - `unicodedata.normalize("NFKD", s).encode("ascii", "ignore")` ayrışmayan Avrupa harflerini (`ø/Ø`, `ł/Ł`, `đ/Đ`, `ß`, `æ/Æ`, `œ/Œ`) tamamen silmektedir: `'FK Bodø/Glimt'` -> `'bod glimt'`, `'F.C. København'` -> `'f c kbenhavn'`, `'Widzew Łódź'` -> `'widzew odz'`, `'Jagiellonia Białystok'` -> `'jagiellonia biaystok'`.
  - Kesme işaretinin (`'`, `’`, `` ` ``) boşlukla değiştirilmesi `"Hapoel Be'er Sheva"` adını 4 kelimeye (`"hapoel be er sheva"`), `"H. Beer-Sheva"` adını ise 3 kelimeye (`"h beer sheva"`) çevirmekte ve eşleşmeyi kırmaktadır.

#### 5. Büyük Ligler ve UEFA Kupalarında `0` Oyuncu İstatistiği Olan 25 Takım-Turnuva Kaydı ve ESPN `batch_limit` Tüketimi
- **Konum:** `src/matchsim/ingest/espn.py:258-341`, `data/raw/espn/*.json`
- **Kök Neden:** Diskteki önbellekli ESPN JSON dosyaları tarandığında, oyuncu istatistiği `0` kalan 25 büyük lig/UEFA takımının tamamının isim çözümleme hatasından kaynaklandığı kanıtlanmıştır:
  - `eng.1`: `'Brighton & Hove Albion'`, `'Hull City'` (`len("hull") == 4 < 5` olduğu için `_contains` çalışmıyor)
  - `esp.1`: `'Deportivo'` (DB: `'La Coruna'`), `'Club Atlético de Madrid'` (`843bf00` öncesi `club/de` gürültüsü yüzünden `0` kalmıştı; önbellekten yeniden okutulmalı)
  - `fra.1`: `'Stade Rennais'` (DB: `'Rennes'`)
  - `ger.1`: `'FC Cologne'` (DB'de `'1. FC Köln'` `id=422` ve `'FC Koln'` `id=572` bölünmüştü)
  - `ita.1`: `'Internazionale'` (DB: `'Inter'`)
  - `ned.1`: `'Ajax Amsterdam'` (DB: `'Ajax'`, 4 harf)
  - `bel.1`: `'KAA Gent'` (DB: `'Gent'`, 4 harf), `'Racing Genk'`, `'Royal Charleroi SC'`, `'Sint-Truidense'`
  - `uefa.*`: `'Internazionale'`, `'Slavia Prague'`, `"Hapoel Be'er"`, `'Omonia Nicosia'`, `'Sparta Prague'`, `'Stade Rennais'`, `'AGF'`, `'Ajax Amsterdam'`, `'Borac Banja Luka'`, `'Brighton & Hove Albion'`, `'F.C. København'`, `'Iberia 1999'`, `"Inter D'Escaldes"`, `'KAA Gent'`, `'Sint-Truidense'`
- **Ek Kusur (`espn.load_lineups`):** Diskte zaten önbellekte bulunan `summary_{event_id}.json` dosyaları okunurken bile `scanned_matches >= batch_limit` (`20`) sayacı artmakta, bu yüzden yerel önbellekteki yüzlerce hazır maç tek seferde içeri alınamamaktadır. `batch_limit` ve `1 sn` bekleme yalnızca **önbellekte olmayan gerçek HTTP isteklerine** uygulanmalıdır.

#### 6. Understat (`understat_xg`) Üç Katmanlı Kırılma ve Önbellek Zehirlenmesi
- **Konum:** `src/matchsim/ingest/soccerdata_adapter.py:244-305`, `src/matchsim/ingest/router.py:183-188`
- **Kök Neden:**
  1. `load_understat()` başındaki `if not (enabled() and installed()): return {}` kontrolü, `soccerdata` kütüphanesi kurulu olmadığında doğrudan yedek HTTP okuyucusuna düşmesini **engellemektedir**.
  2. `sd.Understat(leagues=..., seasons="2627")` çağrısı `"2627"` göndermekte; kullanıcı gereksinimi ve Understat URL yapısı `2026` sezon kodunu beklemektedir.
  3. Understat ön yüzü değişmiştir: `/league/{slug}/2026` adresine çıplak `"User-Agent": "Mozilla/5.0"` ile gidildiğinde gömülü `datesData` yerine `26.719` baytlık `<p>We will come back soon</p>` bot/bakım sayfası dönmekte; gerçek JSON verisi oturum çerezi + `X-Requested-With: XMLHttpRequest` + `Referer: https://understat.com/league/{slug}/{year}` başlıklarıyla `https://understat.com/getLeagueData/{slug}/{year}` uç noktasından (`dates` ve `players` anahtarlarıyla) gelmektedir. Üstelik mevcut `_understat_embedded()` fonksiyonu dönen geçersiz HTML'i JSON doğrulaması yapmadan `data/raw/understat/*.html` dosyasına yazarak önbelleği 24 saat boyunca zehirlemektedir.

#### 7. Sofascore `fail-fast` Korumasının `HTTPError: 403` ve İlk Turnuva Listesi Hatasını Kaçırması
- **Konum:** `src/matchsim/ingest/soccerdata_adapter.py:349-382, 486-502`
- **Kök Neden:** `_check_names("Sofascore", out)` ilk olarak `_site_names("Sofascore")` üzerinden genel turnuva listesini (`default-unique-tournaments/EN/football`) çekmektedir. Gerçek `soccerdata/logs/error.log` kaydında Sofascore `HTTPError: 403 Forbidden` döndürmüş, `_site_names` `None` dönünce `_check_names` döngüyü durdurmak yerine **25 ligin tamamını** geri döndürmüştür! Ardından `_each_league` yalnızca `("ConnectionError", "Timeout", "ReadTimeout", "ConnectTimeout")` öneklerine baktığı için `HTTPError` / `MaxRetryError` / `RequestsError` hatalarında durmamış ve tüm ligleri tek tek deneyip zaman kaybetmiştir.

#### 8. `scanned_empty` Boşluk Doldurma (`fill_gaps`) Yanlış Pozitif Hatası ve Kullanılmayan Ayar Anahtarı
- **Konum:** `config/settings.yaml:76`, `src/matchsim/ingest/soccerdata_adapter.py:76-99, 602-607, 779-784`, `app/views/ayarlar.py:139-160`
- **Kök Neden:**
  - `load_whoscored` (`satır 602`) ve `load_fbref` (`satır 779`), maçta veri bulunup bulunmadığını `SELECT 1 FROM lineups WHERE match_id = ? AND source = 'fbref'` (veya `'whoscored'`) ile kontrol etmektedir. Oysa maçın ilk 11'i daha önce `espn` veya `api_football` tarafından yazılmışsa ve tarayıcı yalnızca eksik `xg` / `rating_ws` sütunlarını doldurmak (`backup.fill_gaps`) için çağrılmışsa `lineups.source` değişmediği için sorgu `None` dönmekte ve verisi başarıyla doldurulan maç bile yanlışlıkla **`scanned_empty` olarak damgalanmaktadır!**
  - `config/settings.yaml:76` içindeki `scanned_empty_cache: true` anahtarı kodda hiçbir yerde okunmamakta ve `Ayarlar` sayfasında aç/kapat anahtarı bulunmamaktadır (yalnızca sıfırlama düğmesi vardır).
  - Selenium sürücüsü hata aldığında (`InvalidSessionIdException`) ölü oturum temizlenip (`driver.quit()`) güvenli şekilde kapatılmamaktadır.

#### 9. `Takım → Kadro` Sayfasında Çift Oyuncu Kayıtları
- **Konum:** `app/views/takim.py:109`, `src/matchsim/ingest/backup.py:148-175`, `src/matchsim/ingest/lineups_events.py`
- **Veritabanı ve `/browser` Kanıtı:** `Arsenal FC` kadro ekranında her oyuncu iki kez listelenmektedir (biri mevki/API kimliği dolu ana kayıt, diğeri yedek kaynakların mevki bilgisi olmadan `position = None` ile açtığı mükerrer kayıt). Aynı `team_id` altında normalize adı eşleşen oyuncular birleştirilmeli ve `players.position` boşsa `lineups.pos` / `player_match_stats.position` üzerinden tamamlanmalıdır.

#### 10. Maç Detayında Saha Görseli (`pitch`) ile `Model Şeffaflığı` Kadro Açıklaması Uyuşmazlığı
- **Konum:** `app/views/maclar.py:277` vs `app/views/maclar.py:655`, `src/matchsim/service.py:390-415`
- **`/browser` Kanıtı (`?sim=14`, Fenerbahçe SK vs Trabzonspor):** Üstteki saha çizimi `lineups(res)` üzerinden veritabanındaki güncel 11'i gösterirken, alttaki `"Bu 11 olasılığı neden değiştirdi"` tablosu simülasyon üretildiği anda dondurulmuş `res["lineup"]["xi"]` listesini okumakta; sonradan kadro güncellendiğinde sahadaki oyuncularla açıklama tablosundaki oyuncular birbirini tutmamaktadır.

#### 11. Kurulu Veritabanında (`v0.8.1`) Güncel Şema İndekslerinin Henüz Çalışmamış Olması ve Eksik Bileşik İndeksler
- **Konum:** `src/matchsim/db/schema.sql`, `src/matchsim/db/repo.py`
- **Veritabanı Kanıtı:** Kullanıcının gerçek `matchsim.sqlite` dosyasında yalnızca 5 eski indeks bulunmakta; ayrıca güncel `schema.sql` içinde bile `odds(match_id, bookmaker, market, minutes_before_kickoff)` ve `players(team_id, position)` bileşik indeksleri yer almamaktadır.

---

### 1.2. İstatistik ve Analiz Motoru Kontrolü ve Eleştiriler

Sayısal doğrulama betikleriyle simülasyon, kalibrasyon, olasılık katmanları, kupon korelasyonu ve canlı maç modelleri test edilmiş; **6 matematiksel/istatistiksel kusur** yakalanmıştır:

1. **Üs Kalibrasyonunun (`calibration.power`: $M_{ij}^{(a)} = M_{ij}^a / \sum M^a$) Toplam Gol ve Alt/Üst Piyasalarını Bozması (`src/matchsim/eval/calibration.py:28-59`):**
   - `11×11` skor matrisinin tüm hücrelerinin $a < 1$ kuvvetini almak dağılımı `{0..10}×{0..10}` düzgün (uniform) dağılımına yaklaştırdığı için kuyruk skorlarını (`4-3`, `5-4`, `6-2`) yapay biçimde şişirmektedir.
   - **Sayısal Kanıt:** $(\lambda_H, \lambda_A) = (1.80, 1.10)$ (beklenen toplam gol `2.90`, `2.5 Üst = %55,4`) olan bir maçta $a = 0.75$ uygulandığında beklenen goller `(1.99, 1.29)` (`3.28` gol!) olmakta ve **`2.5 Üst` olasılığı `%55,4`'ten `%61,5`'e (+6,1 puan!)** fırlamaktadır. Üstelik `fit()` yalnızca `1-X-2 RPS` metriğine bakmakta, `2.5 Alt/Üst Brier` hatasını hiç denetlememektedir.
   - **Çözüm:** Matris hücrelerinin ham kuvvetini almak yerine toplam gol marjinalini ($\lambda_H + \lambda_A$) koruyan **gol farkı / üstünlük sıcaklığı** ($\log(\lambda_H/\lambda_A) \leftarrow c \cdot \log(\lambda_H/\lambda_A)$, $\lambda_H + \lambda_A = \text{sabit}$) kalibre edilmeli ve kalibrasyon yalnızca **hem `1-X-2 RPS` hem `Alt/Üst 2.5 Brier`** iyileştiğinde etkinleştirilmelidir.

2. **`ui.layers(k)` Olasılık Katmanı Eşiğinin `balanced < 0.50` Olduğunda Ters Yüz Olması (`app/ui.py:171-187`, `app/views/ayarlar.py:333`):**
   - `Ayarlar` sayfasındaki kaydırıcı `balanced` değerinin `0.40`'a kadar indirilmesine izin vermektedir. `balanced = 0.45` seçildiğinde `low = 1.0 - bal = 0.55 > 0.45` olmakta; `"Yazı tura"` aralığı `[0.55, 0.45)` boş kümeye dönüşmekte ve `%46` olasılıklı sonuçlar yanlışlıkla `"Dengeli"` katmanına düşmektedir.
   - **Çözüm:** `balanced` kaydırıcısı `[0.50, 0.72]` aralığına sınırlandırılmalı (`strong` her zaman `>= balanced + 0.05` olmalı) ve `ui.layers()` içinde alt/üst sınırlar `low, high = min(bal, 1.0 - bal), max(bal, 1.0 - bal)` olarak güvenceye alınmalıdır.

3. **Canlı Maç Motorunda (`live.py` & `montecarlo.py`) Uzatma Dakikası (`90+`) Sahte Kesinliği ve `0. Dakika` Dixon-Coles Tutarsızlığı:**
   - **Uzatma Dakikası Hatası (`src/matchsim/live.py:40`, `src/matchsim/sim/montecarlo.py:118`):** `parse_clock("90'+2'")` `90` döndürmekte; maç hâlâ oynanırken (`state == "in"`) `simulate_live(..., minute=90)` kalan süreyi `0` sayıp mevcut skora **`%100,0` kesinlik** vermektedir! Futbolda `90+` uzatma dakikalarında ortalama 4–6 dakika oynanmakta ve gollerin ~%7'si bu bölümde atılmaktadır. Aynı şekilde `45'+3'` ilk yarı uzatması `45`'e çöküp kalan 3 dakikayı yutmaktadır.
   - **Çözüm:** `parse_clock` hem taban dakikayı hem uzatmayı (`90'+2'` -> taban `90`, ek `2`, metin `"90+2'"`) ayrıştırmalı; maç durumu `state == "in"` iken kalan efektif süre en az `max(90.0 + expected_stoppage - elapsed, 3.0)` dakika (ilk yarı `45+` uzatmasında ikinci yarının tam `45` dakikası + kalan ilk yarı uzatması) olarak simüle edilmelidir.
   - **Maç Önü (`minute=0`) Dixon-Coles Sapması:** `service.monte_carlo()` `rho` (`dixon_coles.tau` yeniden ağırlıklandırması) uygularken `live.simulate_live_match()` `minute=0, skor=0-0` durumunda `rho` uygulamamakta; aynı maçın `Maçlar` ve `Canlı takip` ekranlarındaki beraberlik/`0-0`/`1-1` olasılıkları farklı çıkmaktadır.
   - **Pilot Ölçekleme ve Sabit Tohum (`seed`):** `simulate_live` içindeki tam 90 dakikalık koşulsuz pilot düzeltmesi (`lh^2 / ph.mean()`), maç içi skora koşullu (`2-0`, `0-2` vb.) kalan süreye koşulsuz 0-0 sürüklenmesini dayatmaktadır. Pilot kalibrasyon doğrudan kalan süre dilimi üzerinden hesaplanmalı ve dakika bazlı tohum `seed + minute` yapılarak `live_snapshots` grafiğindeki yapay kırılmalar önlenmelidir.

4. **Kupon / Kombine Kutusunda (`coupon_box`) Aynı Maçın Kendisiyle Çarpılması (`app/views/maclar.py:775-835`):**
   - `st.session_state["coupon"]` sözlüğü `match_id` yerine simülasyon kimliği (`res["id"]`) ile anahtarlanmaktadır. Kullanıcı aynı maçı farklı kadro/ayar ile ikinci kez simüle edip kupona eklediğinde sistem aynı maçın iki olasılığını **bağımsız iki ayrı maçmış gibi birbiriyle çarpmaktadır!**
   - **Çözüm:** Kupon anahtarı kanonik maç anahtarı (`match_id` veya `(home_id, away_id, kickoff_date)`) olmalı; aynı maça ait yeni seçim eklendiğinde eski seçimin üzerine yazmalı ve kullanıcıya bilgi verilmelidir (`CLAUDE.md` uyarınca aynı maç içi korelasyonlu piyasalar ise yalnızca tek maçın kendi `11×11` `M` skor matrisi üzerinden toplanabilir).

5. **`service.prob_ranges` ile `service.analyse` Arasında Kalibrasyon Tutarsızlığı (`src/matchsim/service.py:102` vs `124`):**
   - `analyse()` skor matrisine `calibration.apply()` uygularken, belirsizlik bandını hesaplayan `prob_ranges()` ham matrisi kullanmakta; bu nedenle merkez olasılık güven aralığının dışına kayabilmektedir. Her ikisi de aynı kalibrasyon katmanından geçmelidir.

6. **Sezon ve Turnuva Simülasyonu Sapmaları (`src/matchsim/sim/season.py:90`, `src/matchsim/service.py:610, 648`):**
   - `season.py:90` içinde takım gücü gürültüsü `np.exp(s[:, H] - s[:, A])` olarak çarpılmakta; $s \sim \mathcal{N}(0, \sigma^2)$ için $\mathbb{E}[e^{s_H - s_A}] = e^{\sigma^2} > 1$ olduğundan sezon gol ortalaması yapay olarak şişmektedir. Üstel terime $-\sigma^2$ (`- strength_sd ** 2`) log-normal ortalama düzeltmesi eklenmelidir.
   - `tournament_outlook(conn, comp)` içinde `len(teams) > 36` durumunda (ör. Konferans Ligi'ndeki 37 takım bozulması) sessizce yanlış format çalışmaktadır; en çok maça sahip 36 gerçek turnuva katılımcısını süzen koruma eklenmelidir.

---

### 1.3. Hız Testi (Benchmark) Sonuçları ve Darboğaz Analizi (`80.932` Maç Ölçeği)

Gerçek `80.932` maçlık veritabanı üzerinde yapılan ölçümler:

| Katman / İşlem | Ölçülen Süre | Darboğazın Kök Nedeni | Hedef Süre |
|---|---:|---|---:|
| `views/maclar.py` (soğuk medya / çevrimdışı) | **24.973,7 ms** | `ui.logo() -> media.data_uri()` içinde önbellekte olmayan her logo için ana UI iş parçacığında seri `requests.get(timeout=10)` çağrılması | **< 250 ms** |
| `views/maclar.py` (sıcak medya önbelleği) | **1.168,1 ms** | Her rerun'da 100+ logonun diskten tekrar okunup `base64` kodlanması + 108 adet N+1 `service.team_info()` SQL sorgusu | **< 220 ms** |
| `coupon_candidates` (7 gün, 95 maç) | **2.434,4 ms** | 95 maç için seri `predict()` + her maçta ayrı `team_info()` sorgusu | **< 350 ms** |
| `service.season_outlook(203, n=10000)` | **1.781,6 ms** | Python döngüsünde $T(T-1) = 306$ kez ayrı `lambdas.predict()` çağrılması | **< 300 ms** |
| `views/ayarlar.py` (her düğme/anahtar tıklaması) | **849,0 ms** | Satır 359'da her render'da `config.DATA_DIR.rglob("*")` ile binlerce önbellek dosyasının senkron taranması | **< 90 ms** |
| `explore.teams` (tüm geçmiş, 80.932 maç) | **303,8 ms** | Her maç satırı için 2 kez korele `EXISTS (SELECT 1 FROM lineups ...)` alt sorgusu | **< 80 ms** |
| `views/veri_durumu.py` | **255,4 ms** | Tekrarlı kaynak sayımları + önbelleksiz durum sorguları | **< 120 ms** |
| `lambdas.predict` (soğuk önbellek) | **225,3 ms** | 80.932 maç üzerinde saf Python `elo.run` döngüsü + `dixon_coles.fit` | **< 120 ms** (sıcak: **8,5 ms**) |
| `views/oyuncu.py` / `takim.py` / `canli.py` / `performans.py` | **121–178 ms** | Makul; `st.cache_data(ttl=60)` ve toplu meta sorgusuyla yarıya iner | **< 90 ms** |
| `explore.players` (365 gün, `36.142` satır) | **47,4 ms** | Hızlı ancak `EXPLAIN QUERY PLAN` tam tablo taraması (`SCAN s`) gösteriyor ve `kesfet.py:157` `Puan` sütununda **PyArrow `ConversionError`** fırlatıyor | **< 25 ms** (hatasız) |

---

### 1.4. `YAPILACAKLAR.md` ve Önceki Özel İsteklerin Eksik Kontrol Matrisi

#### A. `YAPILACAKLAR.md` Açık Kalan Bölümler (Bölüm 7 ve Bölüm 8)
- **Bölüm 1–6:** Kodlanmış durumda; ancak yukarıda listelenen kupon `sim_id` hatası, `Takım → Kadro` çift oyuncu hatası, saha vs kadro açıklaması uyuşmazlığı ve `Canlı takip` `90+` uzatma hatası düzeltilmelidir.
- **Bölüm 7.1 — Kadro katmanı ablasyonu (`lineup_calibration.auto`):**
  - **Kritik Bulgu:** Gerçek veritabanında **MLS (`comp=253`: 160 çift kadrolu maç)** ve **Süper Lig (`comp=203`: 92 çift kadrolu maç)** `MIN_MATCHES = 80` sınırını **zaten aşmıştır!** Ancak `lineup_calibration.auto` yalnızca gece `04:00` zamanlayıcısına bağlı olduğu ve `Performans` / `Veri durumu` ekranlarında hiçbir raporlama kartı bulunmadığı için `data/lineup_coefficients.yaml` hiç üretilmemiş ve sonuç kullanıcıya raporlanmamıştır.
  - **Plana Dahil Edilen Çözüm:** Ücretsiz güncelleme sonunda ≥80 çift kadrolu maça ulaşan tüm ligleri değerlendiren hafif kontrol + `Performans` ve `Veri durumu` sayfalarında **"Kadro Katmanı Ablasyon Raporu"** kartı + isteğe bağlı `"Ablasyonu şimdi ölç"` düğmesi eklenecektir.
- **Bölüm 7.2 — Otomatik kalibrasyon (300 kilitli tahmin):** Veritabanında şu an `92` kilitli tahmin (`0` sonuçlanmış) bulunmaktadır. `Performans` sayfasına `300` eşiğine ilerleme çubuğu (`Sonuçlanan kilitli tahmin: X / 300`) eklenecek ve üs kalibrasyonu gol toplamını bozmayacak şekilde (Madde 1.2.1) düzeltilecektir.
- **Bölüm 7.3 — API-Football oran güncelleme sıklığı:** Kullanıcı hesabı askıda olduğu için ücretsiz modda devre dışıdır; `Veri durumu` ekranında anahtar aktif değilken sessiz/açıklayıcı bilgi satırı korunacaktır.
- **Bölüm 7.4 — Bağlam faktörleri ablasyonu:** `Performans` sayfasındaki model şeffaflığı/ablasyon panelinde mevcut veri birikimi ve aktif katsayı durumu görünür kılınacaktır.
- **Bölüm 8 (`İsteğe bağlı web sürümü` ve `Repo private yapılacak`):** Kullanıcı kararı bekleyen maddelerdir (`CLAUDE.md` Bölüm 1 gereği yerel masaüstü mimarisi korunmaktadır).

#### B. Tarayıcı Otomasyonu (`WhoScored` & `FBref`) ve `Ayarlar` Kontrolleri
- **Yapılmış Olanlar (`PR #2` & `843bf00`):** Varsayılan lig beyaz listesi (`[203, 39, 140, 78, 135, 61, 2, 3]` — 8 büyük lig/kupa, TFF 1. Lig hariç), `browser_batch_limit: 20` sınırı, `scanned_empty` tablosu ve `Ayarlar` sayfasındaki `"Boş maç önbelleğini sıfırla"` düğmesi mevcuttur.
- **Eksik / Hatalı Kalanlar (Plana Eklendi):**
  1. `settings.yaml` içindeki `scanned_empty_cache: true` ayarı kodda okunmuyor ve `Ayarlar`'da aç/kapat kontrolü yok.
  2. `fill_gaps` modunda `lineups.source` kontrolü yüzünden dolu maçlar yanlışlıkla `scanned_empty` işaretleniyor (Madde 1.1.8).
  3. `Ayarlar` sayfasında lig seçici `TUR-Süper Lig`, `ENG-Premier League` gibi ham `soccerdata` anahtarları ve İngilizce `"Tarayıcı Batch Limit"` başlığı gösteriyor.
  4. Ölü Selenium oturumları (`InvalidSessionIdException`) güvenli kapatılmıyor.

#### C. ESPN Veri Çekim Kapsamı Kontrolleri
- **Yapılmış Olanlar:** `Ayarlar` sayfasında kapsam seçimi (`Son 7 gün + gelecek fikstür`, `Son 30 gün + gelecek fikstür`, `Son 90 gün`, `Tüm aktif sezon`, `Özel gün aralığı`), turnuva çoklu seçimi ve maç detayı seçimi mevcuttur.
- **Eksik / Hatalı Kalanlar (Plana Eklendi):**
  1. `espn.LEAGUES` içindeki 23 ligin 14'ünün `LEAGUE_LABELS` Türkçe adı eksiktir (`Ayarlar`'da `ned.1`, `por.1`, `bra.1` gibi ham kodlar görünüyor).
  2. Yerel disk önbelleğindeki (`data/raw/espn/summary_*.json`) hazır dosyalar ağ `batch_limit` kotasını tüketiyor.
  3. `live.py:fetch_espn_live` ortak `_get_with_pool` ve `1 sn` bekleme korumasını atlıyor.

#### D. Takım İsim Normalizasyonu ve 10 Kulüp Grubu (`team_aliases`) Kontrolü

| # | Kulüp Grubu | Mevcut Durum (`843bf00` + Gerçek DB) | Yapılacak Düzeltme |
|---|---|---|---|
| 1 | `Atlético Madrid` / `Atletico Madrid` ↔ `Club Atlético de Madrid` | `NOISE` içinde `club, de` var ancak gerçek DB'de geçmiş ESPN kadroları `0` kalmış | `team_variants` çift yönlü aktifleşecek + önbellekli ESPN özetlerinden eksik kadrolar doldurulacak |
| 2 | `Sparta Prague` ↔ `Sparta Praha` | **KIRIK:** `Slavia Praha` (`0.833 >= 0.75`) nedeniyle `teams` tablosunda hiç yok; Avrupa Ligi 35/36 takımda çöküyor | Kanonik `Sparta Praha` oluşturulacak, `Sparta Prague` / `AC Sparta Praha` bağlanacak, önbellekli UEFA maçları işlenecek |
| 3 | `Brighton` ↔ `Brighton and Hove Albion` | **KIRIK:** ESPN `'Brighton & Hove Albion'` gönderiyor; 6 kaynağın tamamında `None` dönüyor | `&` -> `and` / gürültü temizliği + `team_variants` entegrasyonu ile `Brighton` altında birleşecek |
| 4 | `Hapoel Be'er Sheva` ve `Inter Club d'Escaldes` | **KIRIK:** Kesme işareti `Be'er`'i iki kelimeye bölüyor; `Inter Escaldes` ise İtalyan `Inter` (`id=333`) içine yanlış gömülüp 5 sahte UECL maçı yaratmış! | Kesme işareti bitişikleştirilecek (`beer`); `Inter Escaldes` İtalyan `Inter`'den ayrılıp kendi `team_id` kaydına ve 5 UECL maçına taşınacak |
| 5 | `Real Madrid` ↔ `Real Madrid CF` | Eşleşiyor (`cf` `NOISE` içinde) | `team_variants` doğrudan bakışı ile deterministik hale getirilecek |
| 6 | `Barcelona` ↔ `FC Barcelona` | Eşleşiyor (`fc` `NOISE` içinde) | Korunacak + birim testi eklenecek |
| 7 | `Manchester City` ↔ `Manchester City FC` | Eşleşiyor | Korunacak + birim testi eklenecek |
| 8 | `Aston Villa` ↔ `Aston Villa FC` | Eşleşiyor | Korunacak + birim testi eklenecek |
| 9 | `FC Cologne` ↔ `1. FC Köln` | **KIRIK:** DB'de `id=422` (`1. FC Köln`) ve `id=572` (`FC Koln`) bölünmüş; `'FC Cologne'` 6 kaynağın tamamında `None` dönüyor! | `team_variants` `_manual_name` içine bağlanacak; `422` ve `572` tek ana `team_id` altında birleştirilecek |
| 10 | `Bayern Munich` ↔ `FC Bayern München` | `espn`/`odds_api` özel girdisiyle eşleşiyor, genel kaynaklarda `team_variants` okunmadığı için kırılgan | Tüm kaynaklarda `team_variants` üzerinden tam güvenceye alınacak |

- **Eşleşmeyen Takımların `Veri durumu` Uyarı Listesi:** `scheduler.problems()` uyarı üretiyor ancak yalnızca ilk 5 takımı (`names[:5]` + `…`) gösterip geri kalanları gizliyor. `Veri durumu` sayfasına tüm eşleşmeyen takım adlarını kaynak ve lig bazında gösteren açılır (`st.expander`) tam tablo eklenecektir.
- **0 Oyuncu İstatistikli Takımların Dolu Takımları Tekrar Çekmeden Tamamlanması:** `backup.wanted` / `backup.needed` zaten Liverpool, Galatasaray, Bayern gibi 11'i dolu takımları atlamaktadır; alias düzeltmesi + önbellekli `summary_*.json` dosyalarının `batch_limit` dışı tutulması ile yalnızca eksik 25 takımın verisi artımlı doldurulacaktır.

#### E. ESPN, Understat ve Sofascore Hata Yönetimi
- **ESPN:** `espn.py` içinde başlıklar ve `1 sn` bekleme var; `live.py` canlı skor çekicisine de aynı başlık + hız sınırı uygulanacaktır.
- **Understat (`understat_xg`):** `installed()` ön engeli kaldırılacak, `seasons=2026` düzeltilecek, gerçek hata sınıfı (`type(e).__name__: str(e)`) korunacak ve `https://understat.com/getLeagueData/{slug}/2026` XHR uç noktasını çerezli oturumla okuyan (bozuk HTML'i önbelleğe yazmayan) yedek HTTP okuyucu devreye alınacaktır.
- **Sofascore:** İlk `_site_names` (`read_leagues`) isteği başarısız olduğunda (`HTTPError 403`, `ConnectionError`, `Timeout`, `MaxRetryError` dahil) diğer liglere hiç girmeden anında tek satır özet hatayla duran gerçek **fail-fast** uygulanacaktır.

#### F. Geliştirme Hızı (`hooks.json`)
- Şu an kancalar `.agents/plugins/futbol-simulasyon/hooks.json` (ve `scripts/hook_runner.py`) altında tanımlıdır ve `PostToolUse` aşamasında her dosya düzenlemesinde hem `ruff check .` hem `33 saniyelik` tam `pytest` paketini koşturmaktadır. Hem `.agents/plugins/futbol-simulasyon/hooks.json` (+ `hook_runner.py`) hem `.gemini/hooks/hooks.json` güncellenerek `PostToolUse` yalnızca hızlı `.venv/bin/ruff check .` çalıştıracak, tam `.venv/bin/pytest` paketi yalnızca `Stop` (oturum kapanışı) aşamasında koşacaktır.

---

## Bölüm 2 — Arayüz ve UX Tasarım Planı (`/browser` Görsel Denetimine Dayalı)

`http://localhost:8501` üzerinde 10 sayfanın tamamı ve maç detay ekranı (`?sim=14`) tarayıcı alt ajanıyla tek tek incelenmiş; aşağıdaki küresel tasarım kuralları ve sayfa bazlı iyileştirme planı çıkarılmıştır.

### 2.1. Küresel Görsel Sistem ve Yerelleştirme Standartları

1. **Yanıltıcı Yeşil `↑` Okların Kaldırılması (`app/ui.py` & Tüm Metrik Kartları):**
   - Streamlit'in `st.metric(..., delta="adil oran 2.26", delta_color="off")` bileşeni gri renkte olsa bile yukarı yönlü `↑` oku çizmekte ve oran yükselmiş/değerliymiş izlenimi vermektedir. Yön belirtmeyen alt bilgiler (`adil oran`, `aralık`, `örnek sayısı`) `delta` parametresi yerine özel `.ms-stat-card` HTML kartı veya `caption` içinde oksuz gösterilecektir.
2. **Sayı, Yüzde ve Tarih Biçimi Tutarlılığı (`app/ui.py`):**
   - Tek bir yardımcı biçimlendirici ailesi (`ui.fmt_pct`, `ui.fmt_odds`, `ui.fmt_num`, `ui.fmt_dt_tr`) kullanılacaktır: yüzdeler `%64,2`, oranlar `1,85`, gol beklentisi `1,74`, tarih-saat `13.12.2026 19:00` (TSİ / `Europe/Istanbul`).
   - Tablolardaki hiçbir hücrede ham `None`, `nan` veya `0.22551873013043833` gibi 17 basamaklı kayan nokta sayısı görünmeyecek; eksik değerler `—` ile gösterilecektir.
3. **%100 Türkçe Arayüz ve Kodsuz Etiketler:**
   - Kalan tüm İngilizce/ham ifadeler Türkçeleştirilecektir:
     - `ESPN Batch Limit` -> `ESPN tek seferlik maç sınırı`
     - `Tarayıcı Batch Limit` -> `Tarayıcı tek seferlik maç sınırı`
     - `GK / DF / MF / FW` -> `KL / DF / OS / FV` (`Kaleci / Defans / Orta saha / Forvet`)
     - `TUR-Süper Lig`, `ENG-Premier League` ve `ned.1`, `por.1`, `bra.1` -> temiz Türkçe turnuva adları (`Süper Lig`, `Premier League`, `Eredivisie`, `Primeira Liga`, `Brasileirão` vb.)
     - `Performans` lig tablosundaki ham `1, 4, 5, 32, 960` kimlikleri -> `Dünya Kupası`, `Avrupa Şampiyonası`, `UEFA Uluslar Ligi`, `Dünya Kupası Elemeleri (Avrupa)`, `Avrupa Şampiyonası Elemeleri`
     - `England / USA / Brazil` ülke filtreleri -> Türkçe ülke adları sözlüğü (`İngiltere`, `ABD`, `Brezilya`, `Türkiye`, `İspanya`, `Almanya`, `İtalya`, `Fransa` vb.)
     - Linux ortamında Windows dosya yolu örneği (`C:\...`) yerine platforma duyarlı (`sys.platform`) yol ipucu.
4. **Saha (`pitch`) Çiziminde Kırpılma ve Orta Saha Çakışması Düzeltmesi (`app/ui.py`):**
   - Sağ kaleci etiketinin (`A. Onana`) sağ kenardan kırpılması ve iki takım forvetlerinin orta çizgide üst üste binmesi giderilecektir: ev sahibi yatay koordinatları `%8..%43`, deplasman yatay koordinatları `%57..%92` aralığına çekilecek; kenar kaleci etiketlerine `transform: translateX(...)` taşma koruması ve kalabalık orta saha/forvet hatlarına dikey kademelendirme (`stagger`) eklenecektir.
5. **Logo Yükleme Dayanıklılığı ve Asenkron/Önbellekli Görünüm:**
   - Diskte bulunmayan logolar sayfa render'ını asla ağ isteğiyle bloklamayacak; anında takım baş harfli şık SVG rozet (`placeholder`) dönecek, indirme yalnızca arka plan/önbellek görevinde yapılacaktır.
6. **Bahis Sorumluluğu Koruyucusu:**
   - Oran ve olasılık gösterilen tüm ekranlarda *"Bu bir bahis tavsiyesi değildir."* uyarısı sabit ve görünür kalacak; hiçbir metinde *"garanti"*, *"kesin"*, *"banko"* kelimeleri yer almayacaktır.

---

### 2.2. Sayfa Bazlı Somut Görsel ve İşlevsel İyileştirme Planı

1. **`Maçlar` ve `Maç Detayı` (`app/views/maclar.py`):**
   - Sol filtre sütunundaki `Takım türü` (`Tümü | Kulüp | Milli`) dar sütunda kırpılmaması için tam genişlikli `st.segmented_control` / `st.pills` yapısına alınacak.
   - Fikstür kartlarında `"Simüle et"` / `"Aç"` düğmesi kartın dışına kopuk düşmek yerine `.ms-card` konteyner hizasında bütünleşik aksiyon satırına yerleştirilecek; simüle edilmiş maçlarda rozet (`Simüle edildi · %54 - %24 - %22`) kart üzerinde gösterilecek.
   - Maç detayında saha (`pitch`) ile `"Bu 11 olasılığı neden değiştirdi"` tablosu **aynı kadro kaynağını** kullanacak (kullanıcı sahada değişiklik yaptıysa simülasyonun kendi 11'i, aksi halde güncel 11 + `"Güncel kadroyla yenile"` uyarısı).
   - `Dinamik simülasyon` açıklamasındaki yazım hatası (`"...baskı kurar). kırmızı kart..."` -> `"...baskı kurar). Kırmızı kart..."`) düzeltilecek.
   - Kupon kutusu maç bazlı tekilleştirilecek ve kupon kartında toplam olasılık, adil toplam oran ve korelasyon uyarısı temiz kart düzeniyle sunulacak.

2. **`Canlı takip` (`app/views/canli.py`):**
   - `90+` ve `45+` uzatma dakikaları kart başlığında gerçek haliyle (`90+3'`, `45+2'`) gösterilecek; maç devam ederken `%100` sahte kesinlik yerine uzatma süresi dahil canlı olasılıklar görünecek.
   - Altair olasılık grafiğinde araç çubuğunun (`toolbar`) alt açıklamayla çakışması üst boşluk (`padding`) ve `usermeta={"embedOptions": {"actions": False}}` ile giderilecek.
   - `"20,000 simülasyon, Bu..."` noktalama/sayı biçimi `"20.000 simülasyon · Bu bir bahis tavsiyesi değildir."` olarak düzeltilecek.

3. **`Keşfet` (`app/views/kesfet.py`):**
   - `Oyuncular` sekmesindeki `Mevki` filtresinin dar sütunda `"Orta s..."` olarak kesilip `"Forvet"` seçeneğini gizlemesi, filtrelerin üst yatay şeride (`3 + 2` geniş sütun) taşınmasıyla çözülecek.
   - `Puan` sütunundaki `astype(object).where(..., "–")` kaynaklı **PyArrow `ConversionError`** kaldırılıp sayısal `float` sütun + `st.column_config.NumberColumn("Puan", format="%.2f")` kullanılacak (böylece sütun başlığına tıklayınca sayısal sıralama da doğru çalışacak).

4. **`Takım` (`app/views/takim.py`):**
   - Açılışta alfabetik ilk takım (`A. Klagenfurt` gibi verisi zayıf bir takım) yerine sırasıyla: (1) kullanıcının favori takımlarından ilki, yoksa (2) Süper Lig veya büyük liglerden aktif bir takım varsayılan seçilecek.
   - `Kadro` sekmesindeki çift oyuncu satırları tekilleştirilecek, eksik mevkiler Türkçe kısaltmalarla (`KL`, `DF`, `OS`, `FV`) doldurulacak ve tablo varsayılan olarak dakika/maç sayısına göre azalan sıralanacak.

5. **`Oyuncu` (`app/views/oyuncu.py`):**
   - Açılışta `0` istatistikli yedek kaleci (`Matt Turner` — düz `0.000000` çizgi grafiği) yerine en çok süre alan / favori takım oyuncularından biri varsayılan seçilecek.
   - Oyuncunun süre/gol verisi yoksa boş `0.000000` eksenli grafik yerine anlamlı bilgi kutusu gösterilecek; grafik Y ekseni `format=".2f"` ile 2 ondalığa sabitlenecek; tablodaki `None` hücreler `—` olacak.

6. **`Sezon` (`app/views/sezon.py`):**
   - Geniş puan tablosunda şampiyonluk, ilk 4 ve küme düşme olasılıklarının sağda ekran dışına taşmaması için sütunlar `st.column_config.ProgressColumn` / kompakt sayısal genişliklerle tek bakışta sığdırılacak.

7. **`Avrupa kupaları` (`app/views/turnuva.py`):**
   - `Sparta Praha` ve `Inter Escaldes` / `U Craiova` veri onarımıyla **Şampiyonlar Ligi (`36/36`), Avrupa Ligi (`36/36`) ve Konferans Ligi (`36/36`)** eksiksiz açılacak.
   - Eksik/fazla takım durumunda ham teknik mesaj yerine hangi takımın eksik/fazla olduğunu açıklayan anlaşılır Türkçe durum kutusu gösterilecek.

8. **`Performans` (`app/views/performans.py`):**
   - Metrik tablolarındaki 17 basamaklı float sayılar `4` ondalığa (`0,1942`), yüzdeler `1` ondalığa (`%13,4`), `None` hücreler `—` işaretine dönüştürülecek; Türkçe ek uyumu (`"%13,4'ünde"`) düzeltilecek.
   - Lig bazlı performans tablosundaki ham `competition` ID'leri Türkçe turnuva adlarıyla eşlenecek.
   - **Yeni Panel:** `YAPILACAKLAR.md` Bölüm 7.1 ve 7.2 gereği **"Otomatik Kalibrasyon İlerlemesi (`X / 300` kilitli tahmin)"** ve **"Kadro Katmanı Ablasyon Sonucu (MLS / Süper Lig RPS karşılaştırması)"** kartları eklenecek.

9. **`Veri durumu` (`app/views/veri_durumu.py`):**
   - Tek satıra sıkıştırıldığı için `8...`, `1...` şeklinde tek harfe kırpılan 7 metrik kartı **`4 + 3` iki satırlı ızgaraya** bölünecek ve sayılar binlik noktalı (`80.932`, `345.219`) yazılacak.
   - Eşleşmeyen takım adları 5 isimde kesilmek yerine, özet uyarı altında **`"Eşleşmeyen takım adlarının tamamını gör (N)"`** açılır tablosunda kaynak ve ham isimle eksiksiz listelenecek.
   - Understat ve Sofascore hata kutuları gerçek istisna sınıfı ve Türkçe çözüm ipucuyla gösterilecek.

10. **`Ayarlar` (`app/views/ayarlar.py`):**
    - `config.DATA_DIR.rglob("*")` disk boyutu hesabı `@st.cache_data(ttl=120)` ile önbelleğe alınarak sayfadaki `850 ms` gecikme `< 90 ms` altına indirilecek.
    - `scanned_empty_cache` (`"Boş dönen maçları önbelleğe al ve sonraki taramalarda atla"`) aç/kapat anahtarı sıfırlama düğmesinin hemen yanına eklenecek.
    - Olasılık katmanı `Dengeli` eşik kaydırıcısı `[0.50, 0.72]` aralığına sabitlenerek `"Yazı tura"` katmanının çökmesi önlenecek.
    - Tüm lig çoklu seçicileri (ESPN 23 lig + Tarayıcı ligleri) temiz Türkçe adlarla (`format_func`) gösterilecek ve Linux'ta `Settings → Theme` / Windows yolu metinleri Türkçeleştirilecek.

---

## Bölüm 3 — Adım Adım Uygulama Planı (`Gemini 4 Neon` İçin Sıralı Görev Listesi)

> **Uygulama Kuralları (`GEMINI.md` & `CLAUDE.md`):**
> - Tüm kullanıcı mesajları, arayüz metinleri ve commit mesajları **Türkçe**, kod tanımlayıcıları **İngilizce** yazılır.
> - `.env` ve `.env.*` (`.env.example` hariç) dosyaları kesinlikle okunmaz; `data/`, `*.sqlite*`, `*.db` dosyaları asla commitlenmez.
> - Commit kimliği yalnızca `İdris Avlar <84512352+rraeyz@users.noreply.github.com>` olur; hiçbir yapay zeka `Co-authored-by` veya imzası eklenmez.

---

### Adım 0 — Geliştirme Hızı Kancalarının (`hooks.json`) Ayrıştırılması
- **Hedef:** Düzenleme sonrası (`PostToolUse`) kancasının `33 sn` süren tam `pytest` paketini çalıştırmasını durdurup yalnızca hızlı `ruff check` çalıştırmasını sağlamak; tam `pytest` paketini `Stop` aşamasına bırakmak.
- **Dokunulacak Dosyalar:**
  - `.agents/plugins/futbol-simulasyon/scripts/hook_runner.py`
  - `.agents/plugins/futbol-simulasyon/hooks.json`
  - `.gemini/hooks/hooks.json` (Antigravity çalışma alanı kanca uyumluluğu için senkron kopya/yönlendirme)
- **Yapılacak Değişiklikler:**
  1. `hook_runner.py` içinde `mode == "post_edit"` dalı **yalnızca** `[str(RUFF), "check", "."]` çalıştıracak (`PYTEST` çağrısı `post_edit` dalından çıkarılacak); `mode == "stop"` dalı ise sırasıyla `ruff check .` ve `pytest -q` çalıştırmaya devam edecek.
  2. `hooks.json` dosyalarında `PostToolUse` zaman aşımı `15` saniyeye indirilecek, `Stop` zaman aşımı `180` saniye olarak korunacak.
- **Doğrulama:**
  - `python3 .agents/plugins/futbol-simulasyon/scripts/hook_runner.py stop < /dev/null` çalıştırılıp çıkış kodunun `0` olduğu ve `post_edit` modunun `< 1 sn` sürdüğü doğrulanır.

---

### Adım 1 — Takım İsim Normalizasyonu, `team_variants` ve Yanlış Eşleşme Korumaları
- **Hedef:** 10 kulüp grubunun ve tüm Avrupa/UEFA takımlarının tüm kaynaklarda deterministik olarak tek `team_id` altında çözümlenmesi; `Inter` / `Sparta Praha` / `Dundee` tipi yanlış birleşmelerin kalıcı olarak engellenmesi.
- **Dokunulacak Dosyalar:**
  - `src/matchsim/db/aliases.py`
  - `src/matchsim/ingest/free_sources.py`
  - `config/team_aliases.yaml`
  - `tests/test_team_aliases.py` (yeni veya genişletilmiş test dosyası)
- **Yapılacak Değişiklikler:**
  1. **`aliases.normalize()` güçlendirmesi (`src/matchsim/db/aliases.py`):**
     - `CHAR_MAP` içine `ø/Ø -> o`, `ł/Ł -> l`, `đ/Đ -> d`, `ß -> ss`, `æ/Æ -> ae`, `œ/Œ -> oe` dönüşümlerini `NFKD` öncesinde ekle.
     - `&` karakterini boşluğa çevirmeden önce gürültü kelimesi olarak temizle (`"Brighton & Hove Albion"` <-> `"Brighton and Hove Albion"`).
     - İki harf arasındaki kesme işaretlerini (`'`, `’`, `` ` ``) boşluk yerine **bitişik** birleştir (`"Be'er"` -> `"beer"`, `"M'gladbach"` -> `"mgladbach"`, `"d'Escaldes"` -> `"descaldes"` — ayrıca `d'` ön eki için `"Inter Club d'Escaldes"` <-> `"Inter Escaldes"` `team_variants` kaydını koru).
     - `NOISE` kümesine `"and"` kelimesini yalnızca karşılaştırma anahtarında ekle veya `team_variants` üzerinden bağla.
  2. **`_manual_name()` içine çift yönlü `team_variants` entegrasyonu (`aliases.py:110`):**
     - Kaynak özel sözlüğünde (`data.get(source)`) bulunamazsa `data.get("team_variants")` sözlüğüne (hem `variant -> canonical` hem `canonical -> canonical` normalize anahtarlarıyla) bak.
  3. **`config/team_aliases.yaml` tamamlamaları:**
     - 10 kulüp grubunun tamamını (`Atlético Madrid`, `Sparta Praha` / `Sparta Prague`, `Brighton` / `Brighton & Hove Albion` / `Brighton and Hove Albion`, `Hapoel Be'er Sheva` / `Hapoel Be'er` / `H. Beer-Sheva`, `Inter Escaldes` / `Inter Club d'Escaldes` / `Inter D'Escaldes`, `Real Madrid` / `Real Madrid CF`, `Barcelona` / `FC Barcelona`, `Manchester City` / `Manchester City FC`, `Aston Villa` / `Aston Villa FC`, `1. FC Köln` / `FC Cologne` / `FC Koln`, `Bayern Munich` / `FC Bayern München`) ve 0 istatistikli kalan 25 ESPN kulübünü (`Internazionale -> Inter`, `Stade Rennais -> Rennes`, `Deportivo -> La Coruna`, `Hull City -> Hull`, `Ajax Amsterdam -> Ajax`, `KAA Gent -> Gent`, `Racing Genk -> Genk`, `Royal Charleroi SC -> Charleroi`, `Sint-Truidense -> St. Truiden`, `Slavia Prague -> SK Slavia Praha`, `Omonia Nicosia -> Omonia`, `F.C. København -> FC Copenhagen` / `København`, `AGF -> Aarhus`, `Borac Banja Luka`, `Iberia 1999`) eksiksiz tanımla.
  4. **`_contains()` ve `_resolve_team()` güvenlik kilitleri (`aliases.py:70`, `free_sources.py:618`):**
     - `_resolve_team()` içindeki bulanık/`_contains` aşamasına `aliases.find_or_create` ile aynı **aynı kaynakta ikinci takma ad yasağını** (`NOT EXISTS (SELECT 1 FROM team_aliases a WHERE a.team_id = t.id AND a.source = ?)`) ve ülke uyum kontrolünü (`country` biliniyorsa farklı ülke takımına bulanık bağlamama) ekle.
     - `_contains(a, b)` fonksiyonunda fark kelimesi kulüp ayırt edici bir nitelik (`united`, `utd`, `city`, `verdy`, `ouchy`, `rivadavia`, `escaldes`, `turku`, `kauno`, `1948`, `b`, `ii`) içeriyorsa otomatik alt-dizi eşleşmesini **reddet**.
  5. **`_beyondelo_team()` `Sparta` vs `Slavia` düzeltmesi (`free_sources.py:836`):**
     - Aynı ülkede ilk kelimesi farklı olan kulüplerin (`sparta praha` vs `slavia praha`) `0.75` karakter oranı yüzünden engellenmesini kaldır; benzerlik engelini yalnızca `>= 0.90` veya ilk anlamlı kök kelimesi aynı olduğunda uygula.
- **Doğrulama:**
  - `.venv/bin/pytest tests/test_team_aliases.py` ile 10 kulüp grubunun tamamının tüm kaynaklarda aynı `team_id`'ye çözümlendiği ve `Inter` ≠ `Inter Escaldes`, `Sparta Praha` ≠ `Slavia Praha`, `Dundee` ≠ `Dundee Utd`, `FC Tokyo` ≠ `Tokyo Verdy` ayrımının korunduğu test edilir.

---

### Adım 2 — Veritabanı Veri Onarımı Göçü (`migrate`), Çift Oyuncu Tekilleştirmesi ve İndeksler
- **Hedef:** Mevcut SQLite veritabanındaki bozulmuş takım birleşmelerini, bölünmüş `team_id` kayıtlarını ve çift oyuncu satırlarını veri kaybı olmadan onarmak; eksik bileşik indeksleri eklemek.
- **Dokunulacak Dosyalar:**
  - `src/matchsim/db/schema.sql`
  - `src/matchsim/db/repo.py` (`migrate` akışı)
  - `src/matchsim/db/aliases.py` (`merge_duplicates` & veri onarım yardımcıları)
  - `tests/test_db_repair.py` (yeni test dosyası)
- **Yapılacak Değişiklikler:**
  1. **`schema.sql` yeni indeksler:**
     - `CREATE INDEX IF NOT EXISTS idx_odds_closing ON odds(match_id, bookmaker, market, minutes_before_kickoff);`
     - `CREATE INDEX IF NOT EXISTS idx_players_team_pos ON players(team_id, position);`
  2. **Bozulmuş Takma Ad ve Maç Ayırma Göçü (`aliases.repair_corrupted_merges(conn)`):**
     - `Inter` (`country='ITA'` veya `name='Inter'`) üzerindeki `'Inter Escaldes'`, `'Inter Club d\'Escaldes'`, `'Inter D\'Escaldes'` ve `'Inter Turku'` takma adlarını ayır; `'Inter Escaldes'` (Andorra) için bağımsız `teams` kaydı aç ve `competition = 848` (Konferans Ligi) altındaki yanlış bağlanmış maçları gerçek `Inter Escaldes` `team_id`'sine taşı.
     - `Dundee` / `Dundee Utd`, `Tokyo Verdy` / `FC Tokyo`, `Independiente` / `Independiente Rivadavia`, `U Craiova 1948` / `Univ. Craiova`, `Lausanne` / `Lausanne Ouchy`, `Kauno Žalgiris` / `Žalgiris` üzerindeki yanlış çapraz `team_aliases` satırlarını düzelt.
     - `Sparta Praha` (`country='CZE'`) ana kaydını güvenceye al.
     - Ardından geliştirilmiş `aliases.merge_duplicates(conn)` fonksiyonunu çalıştırarak 10 kulüp grubundaki tüm bölünmüş `team_id` kayıtlarını (`matches`, `lineups`, `player_match_stats`, `players`, `unavailable`, `team_aliases`, `elo_ratings`, `predictions`, `simulations`) tek kanonik `team_id` altında birleştir (idempotent, `user_version` veya tek seferlik onarım bayrağı ile hızlı geçilir).
  3. **Çift Oyuncu Tekilleştirmesi (`repair_duplicate_players(conn)`):**
     - Aynı `team_id` altında `aliases.normalize(player.name)` değeri birebir aynı olan mükerrer `players` satırlarında `api_id` / `position` dolu olan ana kaydı koruyup diğerinin `lineups`, `player_match_stats` ve `unavailable` referanslarını ana `player_id`'ye aktar; boş `players.position` alanlarını `lineups.pos` / `player_match_stats.position` üzerinden doldur.
- **Doğrulama:**
  - `.venv/bin/pytest tests/test_db_repair.py` ve gerçek DB kopyası üzerinde doğrulama: Şampiyonlar Ligi (`comp=2`), Avrupa Ligi (`comp=3`) ve Konferans Ligi (`comp=848`) katılımcı sayılarının tam `36` olduğu ve `Arsenal FC` kadrosunda çift oyuncu kalmadığı doğrulanır.

---

### Adım 3 — ESPN, Understat, Sofascore ve `scanned_empty` Veri Çekme İyileştirmeleri
- **Hedef:** Ücretsiz veri kaynaklarındaki hata yönetimini, önbellek kullanımını ve eksik takım istatistiği doldurma akışını kusursuz hale getirmek.
- **Dokunulacak Dosyalar:**
  - `src/matchsim/ingest/espn.py`
  - `src/matchsim/live.py`
  - `src/matchsim/ingest/soccerdata_adapter.py`
  - `src/matchsim/ingest/scheduler.py`
  - `config/settings.yaml`
  - `tests/test_free_ingest.py` (yeni/güncel testler)
- **Yapılacak Değişiklikler:**
  1. **ESPN (`espn.py` & `live.py`):**
     - `espn.LEAGUE_LABELS` sözlüğüne eksik 14 ligin Türkçe adını ekle (`ned.1: Eredivisie`, `por.1: Primeira Liga`, `bel.1: Belçika Pro Lig`, `sco.1: İskoçya Premiership`, `aut.1: Avusturya Bundesliga`, `sui.1: İsviçre Süper Ligi`, `gre.1: Yunanistan Süper Ligi`, `bra.1: Brasileirão`, `arg.1: Arjantin Primera`, `usa.1: MLS` vb.).
     - `espn.load_lineups()` içinde `summary_{event_id}.json` dosyası yerel disk önbelleğinde zaten varsa **ağ `batch_limit` kotasını düşürmeden ve `1 sn` uyumadan** işle; `batch_limit` ve `1 sn` beklemeyi yalnızca gerçek HTTP isteklerine uygula. Böylece önbellekte hazır bekleyen 25 eksik kulübün kadro/oyuncu istatistikleri dolu takımlara (`Liverpool`, `Galatasaray`, `Bayern` vb.) dokunmadan tek geçişte tamamlanır.
     - `live.py:fetch_espn_live()` isteklerini de `espn.HEADERS` (`User-Agent`, `Accept: application/json`, `Referer: https://www.espn.com/`) ve ligler arası hız korumasıyla çalıştır.
  2. **Understat (`soccerdata_adapter.py:244-305`):**
     - `load_understat()` başındaki `installed()` şartını kaldır (`enabled()` ise `soccerdata` kurulu olmasa da yedek HTTP okuyucu çalışsın).
     - `sd.Understat` çağrısında `seasons=2026` (aktif sezon yılı tamsayı/dize formatı) kullan; hata yakalandığında `f"{type(e).__name__}: {e}"` bilgisini koru.
     - Yedek HTTP okuyucuyu (`_understat_http_fallback`) `requests.Session()` ile önce `https://understat.com/league/{slug}/{year}` sayfasından çerez alıp ardından `https://understat.com/getLeagueData/{slug}/{year}` uç noktasına `X-Requested-With: XMLHttpRequest` ve `Referer` başlıklarıyla gidecek şekilde güncelle (hem yeni XHR JSON yanıtını hem eski gömülü `datesData`/`playersData` biçimini destekle).
     - **Önbellek Koruması:** Dönen içerik geçerli `dates` / `datesData` JSON verisi içermiyorsa (`"We will come back soon"` vb.) diske (`data/raw/understat/`) **kesinlikle yazma** ve mevcut bozuk HTML önbellek dosyalarını yok say.
  3. **Sofascore Fail-Fast (`soccerdata_adapter.py:349-382, 486-502`):**
     - `_site_names("Sofascore")` çağrısı hata fırlattığında veya boş döndüğünde diğer 25 ligi denemek yerine **ilk hatada anında dur** ve gerçek hata sınıfını tek satır olarak raporla.
     - `_each_league` içindeki erken çıkış (`fail-fast`) listesine `HTTPError` (`403`, `429`, `503`), `MaxRetryError`, `RequestsError`, `CurlError` istisnalarını ekle.
  4. **`scanned_empty` Doğruluğu ve Selenium Temizliği (`soccerdata_adapter.py:76, 602, 779`):**
     - `_cfg().get("scanned_empty_cache", True)` kapalıysa `scanned_empty` okuma/yazma yapma.
     - `load_whoscored` ve `load_fbref` içinde maçın boş dönüp dönmediğini `source = 'fbref'` kısıtı yerine, çağrı öncesi/sonrası `lineups` veya `player_match_stats` (`xg`, `rating_ws`) satırlarının gerçekten yazılıp yazılmadığıyla ölç (`fill_gaps` yanlış pozitifini bitir).
     - `InvalidSessionIdException` veya tarama bitişinde Selenium sürücüsünü `finally` bloğunda güvenli kapat.
  5. **Eşleşmeyen Takımların Eksiksiz Kaydı (`scheduler.py`):**
     - `son_ucretsiz_guncelleme.json` raporuna kısaltılmış özetin yanında `eslesmeyen_takimlar` tam listesini (`kaynak`, `takim_adi`) kaydet.
- **Doğrulama:**
  - `.venv/bin/pytest tests/test_free_ingest.py` ile Understat XHR fallback (ve bozuk HTML önbelleklememe), Sofascore ilk hatada fail-fast, ESPN önbellek `batch_limit` muafiyeti ve `scanned_empty` `fill_gaps` davranışı doğrulanır.

---

### Adım 4 — İstatistik, Kalibrasyon, Kupon, Canlı Maç ve Kadro Ablasyonu Düzeltmeleri
- **Hedef:** Denetimde yakalanan 6 matematiksel kusuru gidermek ve `YAPILACAKLAR.md` Bölüm 7.1–7.2 ölçüm raporlamasını devreye almak.
- **Dokunulacak Dosyalar:**
  - `src/matchsim/eval/calibration.py`
  - `src/matchsim/eval/lineup_calibration.py`
  - `src/matchsim/sim/montecarlo.py`
  - `src/matchsim/sim/season.py`
  - `src/matchsim/live.py`
  - `src/matchsim/service.py`
  - `app/ui.py` (`layers`)
  - `tests/test_calibration_and_live_math.py` (yeni test dosyası)
- **Yapılacak Değişiklikler:**
  1. **Toplam Golü Koruyan Kalibrasyon (`calibration.py`):**
     - Matrisin ham üssünü alıp `2.5 Üst` olasılığını şişirmek yerine, toplam gol marjinalini ($\sum (i+j) M_{ij}$) bozmayan 1-X-2 sıcaklık/üstünlük ölçeklemesi uygula veya aktivasyon kapısına **hem `RPS_cal < RPS_raw` hem `Brier_OU25_cal <= Brier_OU25_raw + 1e-4`** şartını koy.
     - `service.prob_ranges()` içinde de `service.analyse()` ile aynı `calibration.apply()` katmanını uygula.
  2. **Olasılık Katmanı Sınır Koruması (`app/ui.py:171`):**
     - `low, high = min(bal, 1.0 - bal), max(bal, 1.0 - bal)` ve `strong = max(strong, high + 0.05)` korumasıyla `"Yazı tura"` ve `"Dengeli"` katmanlarının ters yüz olmasını matematiksel olarak imkânsız kıl.
  3. **Canlı Maç Uzatma Dakikası ve Dixon-Coles Tutarlılığı (`live.py`, `montecarlo.py`):**
     - `parse_clock()` fonksiyonunun `"90'+3'"` / `"45'+2'"` ifadelerinden hem gösterim etiketini (`"90+3'"`) hem efektif geçen/kalan dakikayı döndürmesini sağla; maç `state == "in"` olduğu sürece `90+` dakikalarında en az `3.0` dakikalık canlı kalan süre (`rem_minutes >= 3.0`), `45+` ilk yarı uzatmasında ise `45.0 + max(1.0, 3.0 - added)` dakika kalan süre simüle et.
     - `minute == 0` ve `0-0` başlangıcında `rho` (`dixon_coles.tau`) düzeltmesini maç önü motorla birebir uyumlu hale getir; pilot ölçeklemesini kalan süre dilimi üzerinden yap ve RNG tohumunu `seed + int(minute)` olarak ayarla.
  4. **Kupon Aynı Maç Tekilleştirmesi (`service.py` / `maclar.py`):**
     - Kupon sözlüğünü kanonik maç kimliği (`match_key = match_id or f"{home_id}:{away_id}:{kickoff[:10]}"`) ile indeksle; aynı maçtan ikinci bir simülasyon eklendiğinde kendisiyle çarpmak yerine önceki seçimi güncelle.
  5. **Sezon Simülasyonu Log-Normal Düzeltmesi ve Turnuva 36 Takım Koruması (`season.py:90`, `service.py:648`):**
     - `season.py:90` içinde `np.exp(s[:, H] - s[:, A] - strength_sd ** 2)` düzeltmesini uygula.
     - `service.tournament_outlook()` içinde `len(teams) > 36` ise o turnuvada en çok resmi lig aşaması maçı olan ilk 36 takımı seçerek taşmayı önle.
  6. **Kadro Ablasyonu Durum Özeti (`lineup_calibration.py` & `service.py`):**
     - `lineup_calibration.status(conn)` yardımcısını ekle (hangi ligde kaç çift kadrolu maç biriktiğini — ör. `MLS: 160`, `Süper Lig: 92` — ve en son ölçülen `rps_temel` vs `rps_kadro` sonucunu döndürür); ≥80 maça ulaşmış lig varsa ve henüz ölçüm dosyası yoksa otomatik ölçüp sonucu `auto_path()` dosyasına yazar.
- **Doğrulama:**
  - `.venv/bin/pytest tests/test_calibration_and_live_math.py tests/test_batch_and_live.py` çalıştırılır (`90'+3'` canlı maçta olasılığın `%100`'e kilitlenmediği, kalibrasyonun beklenen toplam golü saptırmadığı ve kuponda aynı maçın kendisiyle çarpılmadığı doğrulanır).

---

### Adım 5 — Performans ve SQLite Hızlandırmaları (`25 sn -> < 250 ms`)
- **Hedef:** `80.932` maç ölçeğinde tüm sayfaların soğuk/sıcak açılışını akıcı hale getirmek.
- **Dokunulacak Dosyalar:**
  - `src/matchsim/media.py`
  - `src/matchsim/service.py`
  - `src/matchsim/features/explore.py`
  - `app/ui.py`
  - `app/views/ayarlar.py`
  - `tests/test_performance.py`
- **Yapılacak Değişiklikler:**
  1. **`media.data_uri()` Bellek Önbelleği ve Sıfır-Bloklama Kuralı (`media.py`):**
     - `@functools.lru_cache(maxsize=2048)` ile diskteki logoların `base64` veri URI'lerini bellekte tut (`1,17 sn -> < 50 ms`).
     - UI render sırasında (`allow_network=False` varsayılanı) diskte olmayan logo için **asla senkron `requests.get` yapma**; anında takım baş harfli SVG rozet döndür (soğuk açılıştaki `25 saniyelik` donmayı tamamen bitirir). Ağdan logo indirme yalnızca arka plan medya işinde çalışsın.
  2. **Toplu Takım Meta Sorgusu (`service.teams_info_bulk`):**
     - `Maçlar` ve `Kupon` ekranlarındaki 100+ N+1 `team_info()` sorgusunu tek bir `WHERE id IN (...)` toplu sorgusuyla değiştir.
  3. **`ayarlar.py` Disk Boyutu Önbelleği (`app/views/ayarlar.py:359`):**
     - `config.DATA_DIR.rglob("*")` taramasını `@st.cache_data(ttl=120)` fonksiyonuna taşı (`849 ms -> < 50 ms`).
  4. **`explore.teams()` ve `service.season_outlook()` Hızlandırması:**
     - `explore.teams()` içindeki maç başı korele `EXISTS (SELECT 1 FROM lineups ...)` alt sorgusunu tek bir ön-toplulaştırılmış (`GROUP BY match_id, team_id`) CTE ile değiştir (`304 ms -> < 70 ms`).
     - `service.season_outlook()` içinde Dixon-Coles ve Elo durumunu lig için **bir kez** hesaplayıp $T(T-1)$ çiftin $\lambda$ değerlerini aynı model nesnesinden üret (`1.781 ms -> < 250 ms`).
- **Doğrulama:**
  - `.venv/bin/pytest tests/test_performance.py` ve gerçek `80.932` maçlık kopya üzerinde sayfa render benchmarkı (`maclar < 300 ms`, `ayarlar < 100 ms`, `season_outlook < 350 ms`).

---

### Adım 6 — 10 Sayfalık Streamlit Arayüz ve UX Yenilemesi
- **Hedef:** Bölüm 2'de tanımlanan tüm görsel, yerleşim, Türkçe yerelleştirme ve tablo/grafik düzeltmelerini 10 sayfanın tamamına uygulamak.
- **Dokunulacak Dosyalar:**
  - `app/ui.py`
  - `app/streamlit_app.py`
  - `app/views/maclar.py`
  - `app/views/canli.py`
  - `app/views/kesfet.py`
  - `app/views/takim.py`
  - `app/views/oyuncu.py`
  - `app/views/sezon.py`
  - `app/views/turnuva.py`
  - `app/views/performans.py`
  - `app/views/veri_durumu.py`
  - `app/views/ayarlar.py`
- **Yapılacak Değişiklikler:**
  1. `app/ui.py`:
     - Oksuz özel metrik kartı (`ui.stat_card`), Türkçe sayı/oran/tarih biçimlendiricileri (`fmt_pct`, `fmt_odds`, `fmt_dt_tr`), Türkçe ülke ve milli turnuva sözlükleri (`1, 4, 5, 32, 960` dahil), Türkçe mevki etiketleri (`KL/DF/OS/FV`) ve taşmayan/çakışmayan saha (`pitch`) CSS düzeni.
  2. `maclar.py`:
     - Kırpılmayan `Takım türü` seçicisi, kart içi hizalı `"Simüle et"` aksiyonu, saha ile `"Bu 11 olasılığı neden değiştirdi"` tablosunun tek kadro kaynağından beslenmesi, yazım hatası düzeltmesi ve maç bazlı tekil kupon kutusu.
  3. `canli.py`:
     - `90+` / `45+` uzatma etiketi gösterimi, Altair araç çubuğu çakışmasının giderilmesi ve noktalama/sorumluluk notu düzeltmesi.
  4. `kesfet.py`:
     - `Mevki` filtresinin kırpılmayan üst şeride alınması ve `Puan` sütunundaki PyArrow `ConversionError` hatasının `NumberColumn(format="%.2f")` ile giderilmesi.
  5. `takim.py` & `oyuncu.py`:
     - Akıllı varsayılan takım/oyuncu seçimi (favoriler -> Süper Lig/aktif oyuncular), çift oyuncu temizliği, Türkçe mevkiler, `0` verili oyuncuda boş grafik yerine bilgi kutusu ve `None -> —` dönüşümü.
  6. `sezon.py` & `turnuva.py`:
     - Taşmayan kompakt olasılık sütunları (`ProgressColumn` / `NumberColumn`) ve 36 takımlı 3 UEFA kupasının hatasız simülasyonu.
  7. `performans.py`:
     - 4 ondalıklı metrik tabloları, Türkçe turnuva adları, `"%13,4'ünde"` ek düzeltmesi, **300 Kilitli Tahmin Kalibrasyon İlerleme Çubuğu** ve **Kadro Katmanı Ablasyon Sonuç Kartı**.
  8. `veri_durumu.py`:
     - Kırpılmayan `4 + 3` iki satırlı sayaç kartları, tam **Eşleşmeyen Takımlar** açılır tablosu, detaylı Understat/Sofascore hata kutuları.
  9. `ayarlar.py`:
     - `scanned_empty_cache` aç/kapat anahtarı, Türkçe `"tek seferlik maç sınırı"` başlıkları, 23 ESPN ligi + 8 tarayıcı ligi için temiz Türkçe turnuva adları, `[0.50, 0.72]` güvenli `Dengeli` eşik kaydırıcısı ve Linux uyumlu Türkçe tema/yol metinleri.
- **Doğrulama:**
  - Streamlit `AppTest` ile 10 görünümün tamamının istisnasız ve PyArrow hatası olmadan render edildiğini doğrulayan `tests/test_ui_views.py` testi çalıştırılır.

---

### Adım 7 — Uçtan Uca Doğrulama, `/browser` Görsel Testi ve Belge Güncellemesi
- **Hedef:** Tüm değişikliklerin sızıntısızlık, performans, kod kalitesi ve canlı tarayıcı testlerinden sıfır hatayla geçtiğini kanıtlamak.
- **Dokunulacak Dosyalar:**
  - `tests/test_ui_views.py` (yeni kapsamlı görünüm testi)
  - `YAPILACAKLAR.md` ve `CLAUDE.md` (tamamlanan maddelerin ve karar günlüğünün güncellenmesi)
- **Doğrulama Adımları:**
  1. Kod kalitesi ve tüm birim/entegrasyon testleri:
     ```bash
     .venv/bin/ruff check .
     .venv/bin/pytest
     ```
  2. Streamlit sunucusunu `http://localhost:8501` üzerinde başlatıp `/browser` alt ajanıyla 10 sayfanın tamamını (`Maçlar`, `Canlı takip`, `Keşfet`, `Takım`, `Oyuncu`, `Sezon`, `Avrupa kupaları`, `Performans`, `Veri durumu`, `Ayarlar`) görsel olarak doğrula:
     - Metrik kartlarında kırpılma (`8...`) veya yanıltıcı yeşil `↑` ok kalmadığını,
     - `Keşfet → Oyuncular` sekmesinde `Forvet` filtresinin göründüğünü ve PyArrow hatası olmadığını,
     - `Avrupa kupaları → Avrupa Ligi` ve `Konferans Ligi` simülasyonlarının `36/36` takımla çalıştığını,
     - `Takım → Kadro` ekranında çift oyuncu kalmadığını,
     - `Ayarlar` ve `Veri durumu` sayfalarında tüm özel kontrollerin Türkçe ve eksiksiz çalıştığını onayla.
  3. Git kimlik ve kanca kurallarına (`İdris Avlar <84512352+rraeyz@users.noreply.github.com>`, yapay zeka imzası olmadan, `.githooks/` aktif) tam uyumla commit oluştur.
