---
name: futbol-sim-dev
description: >-
  Futbol Maç Simülasyon Motoru geliştirme standartları: Streamlit arayüzünü
  gerektiğinde (yeni etkileşimli bileşen, görsel yerleşim değişikliği veya
  kullanıcı isteği) /browser alt ajanı ile doğrulama, SQLite WAL/indeks
  performans optimizasyonu ve ESPN ile soccerdata gibi ücretsiz kaynaklarda
  parçalı (incremental) veri kaydetme kuralları. Arayüz, veritabanı
  şeması/sorguları veya veri çekme modülleri üzerinde çalışırken bu beceriyi
  kullan.
---

# Futbol Simülasyon Geliştirme Standartları (`futbol-sim-dev`)

Bu beceri, proje kod tabanında ([app/](../../../app), [src/matchsim/db/](../../../src/matchsim/db), [src/matchsim/ingest/](../../../src/matchsim/ingest)) güvenli, hızlı ve kesintiye dayanıklı değişiklikler yapmak için standart iş akışını tanımlar.

---

## 1. Streamlit Arayüzünü `/browser` Aracıyla Doğrulama (Koşullu)

Canlı tarayıcı alt ajanı (`/browser`) her değişiklikte değil, yalnızca gerçekten gerektiğinde şu 3 durumda başlatılır:

1. Kullanıcı açıkça `/browser` veya "tarayıcıda test et" dediğinde.
2. Arayüze (`app/streamlit_app.py`, `app/views/*.py`) yeni bir buton, filtre veya etkileşimli bileşen eklendiğinde (çalışıp çalışmadığını doğrulamak için).
3. Görsel tasarım veya yerleşim (layout) değişikliği yapıldığında (kayma, taşma veya hizalama sorunu olup olmadığını kontrol etmek için).

- **Başlatma:** Saf backend, veri çekici, veritabanı, simülasyon/hesaplama mantığı veya basit metin değişikliklerinde `/browser` başlatma.

Canlı tarayıcı doğrulaması gerektiğinde aşağıdaki akış uygulanır:

1. **Yerel Sunucuyu Başlat (`IsDaemon: true`):**
   - `run_command` aracında `IsDaemon: true`, `WaitMsBeforeAsync: 2000` ile headless Streamlit sunucusu başlatılır:
     ```bash
     .venv/bin/streamlit run app/streamlit_app.py --server.headless true --server.port 8501 --browser.gatherUsageStats false
     ```
   - `ps`, `curl`, `lsof` ile portu yoklamaya çalışma; doğrudan `/browser` (`browser` alt ajanı) ile `http://localhost:8501` adresini aç.

2. **`browser` Alt Ajanı Kontrol Listesi:**
   - **Sayfalar (`app/streamlit_app.py`):** Ana sayfa ve yan menüdeki tüm görünümleri gezerek kontrol et:
     - `Maçlar` (`views/maclar.py`)
     - `Keşfet` (`views/kesfet.py`)
     - `Sezon` (`views/sezon.py`)
     - `Avrupa kupaları` (`views/turnuva.py`)
     - `Performans` (`views/performans.py`)
     - `Veri durumu` (`views/veri_durumu.py`)
     - `Ayarlar` (`views/ayarlar.py`)
   - **Hata ve Çökme Denetimi:** Hiçbir sayfada `Traceback`, kırmızı `StreamlitException` veya beklenmeyen hata kutusu olmamalıdır.
   - **Türkçe ve Uyum Denetimi:** Tüm metinler Türkçe olmalı; oran/olasılık gösterilen alanlarda *"Bu bir bahis tavsiyesi değildir."* notu yer almalı; *"garanti"*, *"kesin"*, *"banko"* gibi ifadeler bulunmamalıdır.
   - **Tema ve Yerleşim:** `.streamlit/config.toml` içindeki açık/koyu tema renkleriyle kontrast sorunu veya taşan tablo/grafik olmamalıdır.
   - **Performans Kuralları (`CLAUDE.md` Bölüm 8):** Etkileşimlerde yalnız analitik mod anında güncellenmeli; Monte Carlo / sezon simülasyonu düğme ile tetiklenmeli ve `st.cache_data` kullanılmalıdır.

3. **Temizlik:**
   - Doğrulama bitince arka planda çalışan Streamlit daemon görevini `manage_task` (`Action: "kill"`) ile kapat.

---

## 2. SQLite Performans ve İndeks Optimizasyonu

Veritabanı tek yerel SQLite dosyasıdır (`data/matchsim.sqlite`; yol yönetimi `src/matchsim/config.py:DB_PATH`). Büyük veritabanlarında (50.000+ maç, `YAPILACAKLAR.md` #3) yavaşlığı önlemek için şu kurallara uy:

1. **Bağlantı ve Kilit Yönetimi (`src/matchsim/db/repo.py`):**
   - Tüm bağlantılar `repo.connect()` üzerinden açılır (`timeout=30`, `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`).
   - Şema ve göç (`schema.sql` + `migrate()`) `_READY` seti sayesinde süreç başına **bir kez** çalıştırılır; sorgu yollarında tekrarlı DDL/göç çalıştırılmaz.
   - Arka plan toplayıcıları uzun sürecek ağ isteklerinden **önce** `conn.commit()` yaparak yazma kilidini serbest bırakır (`database is locked` hatasını önler).

2. **Şema Evrimi ve Tetikleyiciler (`src/matchsim/db/schema.sql`):**
   - Var olan tablolar **asla silinmez**; yeni sütunlar `schema.sql` içine ve geriye dönük uyumluluk için `repo.py:COLUMNS` sözlüğüne eklenir.
   - `predictions_frozen` ve `predictions_frozen_delete` tetikleyicileri (`locked = 1` koruması) asla gevşetilmez veya kaldırılmaz.

3. **İndeksleme ve Sorgu Planı:**
   - Sık filtrelenen ve sıralanan sorgular için bileşik indeksler (`WHERE` + `ORDER BY` sütun sırası) kullanılır (ör. `idx_matches_home (home_team_id, kickoff_utc)`, `idx_matches_away (away_team_id, kickoff_utc)`, `idx_odds_match (match_id)`).
   - `Keşfet`, `Maçlar` ve `Performans` görünümlerinde N+1 sorgu döngüsü yerine `JOIN`, `GROUP BY` veya toplu `IN (...)` sorguları tercih edilir; `SELECT *` yerine yalnızca gereken sütunlar çekilir.
   - Yeni veya değiştirilen her karmaşık sorgu için geçici test veritabanında `EXPLAIN QUERY PLAN` çalıştırılarak `SCAN` yerine `SEARCH ... USING INDEX` kullanıldığı doğrulanır.

---

## 3. Ücretsiz Veri Kaynaklarında (`ESPN`, `soccerdata`) Parçalı (Incremental) Veri Kaydetme

`src/matchsim/ingest/espn.py`, `src/matchsim/ingest/soccerdata_adapter.py`, `src/matchsim/ingest/backup.py` ve `src/matchsim/ingest/free_sources.py` için zorunlu standartlar:

1. **Ham Önbellek ve Tekrarlı İstekten Kaçınma:**
   - Ham yanıtlar `data/raw/` (`_download`) ve `data/soccerdata/` altında önbelleğe alınır.
   - Geçmiş gün/maç verileri kalıcı önbellekten (`max_age=None`) okunur; yalnızca son günlerin fikstür/puan tahtaları kısa süreli TTL (ör. ESPN'de son 3 gün için `6` saat) ile yenilenir.
   - Sonucu boş dönen taramalar `soccerdata_scans (match_id, source, status='scanned_empty')` tablosuna işlenir; aynı kaynak boşuna tekrar taranmaz.

2. **Parçalı İşleme (Batch) ve Güvenli Kesinti:**
   - Tek çalışmada işlenecek maç sayısı `batch_limit` / `browser_batch_limit` ile sınırlandırılır; her adımda `control.should_stop()` kontrol edilir.
   - Uzun döngülerde her belirli aralıkta (ör. ESPN'de her 10 maçta bir `if out["tarayilan_mac"] % 10 == 0: conn.commit()`) ve lig/döngü sonunda mutlaka `conn.commit()` çağrılır. Böylece işlem yarıda kesilse bile o ana kadar kaydedilen veriler kaybolmaz.
   - Bir ligde veya kaynakta ağ/ayrıştırma hatası oluşursa hata raporlanır ancak diğer ligler ve kaynaklar durdurulmaz.

3. **Öncelik Sırası ve Boşluk Doldurma (`ingest/backup.py` & `repo.set_xg`):**
   - Kadro/istatistik önceliği: `API-Football > WhoScored (3) > FBref (2) > ESPN (1)`.
   - Daha öncelikli kaynaktan verisi olan takımın kadrosu ezilmez; yalnızca `fill_gaps()` ile boş (`NULL`) sütunlar (`coalesce(col, ?)`) doldurulur.
   - **Yarım 11 yasaktır:** `len(starters) != 11` veya belirsiz oyuncu eşleşmesi (`'belirsiz'`) varsa o takımın kadrosu hiç yazılmaz (`atlanan_kadro` artırılır).
   - Takım adları yalnızca `team_aliases` / `_resolve_team` ile güvenli eşleştirilir; eşleşmeyen takım sessizce `NULL` bırakılmaz, rapora (`eslesmeyen_takim`) yazılır.
   - Maç xG değeri yalnızca `repo.set_xg()` üzerinden yazılır (`understat > fbref` önceliği korunur).

4. **Doğrulama:**
   - Ara adımlarda tüm test paketini çalıştırma; yalnızca değişen modülün testini `.venv/bin/pytest tests/<ilgili_test>.py -q --tb=short` ile doğrula.
   - Sürüm veya push aşamasında `.venv/bin/ruff check .` ve tam `.venv/bin/pytest` paketini bir kez eksiksiz çalıştır (ağ isteyen testler anahtar/bağlantı yoksa `@pytest.mark.network` ile atlanır, sahte/mock veriyle birim testleri eklenir).
