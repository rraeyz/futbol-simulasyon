# GEMINI.md — Futbol Maç Simülasyon Motoru

Bu dosya Antigravity oturumları için kök kural dosyasıdır. Ayrıntılı proje planı, mimari, veri kaynakları ve faz kapıları için [CLAUDE.md](CLAUDE.md) ve [YAPILACAKLAR.md](YAPILACAKLAR.md) dosyaları geçerlidir.

---

## 1. Değişmez Öncelik ve Hiyerarşi Kuralı

1. **Kullanıcı Kararının Mutlak Üstünlüğü:** Proje sahibi **İdris Avlar**'ın bu sohbette doğrudan verdiği her karar ve talimat, `CLAUDE.md` ve `GEMINI.md` kurallarından **üstündür**.
2. **Proje Kurallarına Tam Uyum:** Kullanıcı aksini belirtmedikçe `CLAUDE.md` ve `.githooks/` kurallarına eksiksiz uyulur.
3. **Oturum Başlangıcı:** Kodlamaya başlamadan önce [CLAUDE.md](CLAUDE.md) ve [YAPILACAKLAR.md](YAPILACAKLAR.md) gözden geçirilir.

---

## 2. Commit, Push ve Kimlik Kuralları (Kesin ve Değişmez)

> Bu bölüm, `CLAUDE.md` Bölüm 0.1'deki eski bulut/Co-authored-by istisnalarını kullanıcı kararı gereği **geçersiz kılar**.

- **Tek Yetkili Kimlik:** Tüm commit ve push işlemleri **yalnızca** şu kimlikle atılır:
  `İdris Avlar <84512352+rraeyz@users.noreply.github.com>`
- **Yerel Git Ayarı:** Depo düzeyinde aşağıdaki ayarlar korunur (global git ayarlarına dokunulmaz):
  ```bash
  git config user.name "İdris Avlar"
  git config user.email "84512352+rraeyz@users.noreply.github.com"
  git config core.hooksPath .githooks
  ```
- **Yapay Zeka İmzası Kesinlikle Yasak:** Hiçbir commit mesajında, PR açıklamasında veya git notunda AI / Gemini / Claude / Copilot `Co-authored-by` satırı, `Generated with`, `Claude-Session` veya benzeri herhangi bir yapay zeka atıfı/imzası yer alamaz.
- **Kimlik Doğrulama:** Her committen sonra `git log -1 --format='%an <%ae> | %cn <%ce>'` ile yazar ve committer kimliği doğrulanır.
- **`.githooks/` Koruyucuları:** `.githooks/pre-commit` ve `.githooks/commit-msg` her zaman aktif tutulur ve atlatılmaz (`--no-verify` kullanılmaz).

---

## 3. Gizlilik, Güvenlik ve Public Repo Kuralları

`.claude/settings.json` ve `.githooks/pre-commit` kurallarının Antigravity karşılığıdır:

- **`.env` Okuma ve Sızıntı Yasağı:** `.env` ve `.env.*` (`.env.example` hariç) dosyaları **asla** okunmaz, araç çıktısına yazdırılmaz, loglanmaz ve commitlenmez.
- **Yasaklı Dosyalar:** `data/`, `*.sqlite`, `*.sqlite3`, `*.db`, `secrets*` ve anahtar içeren hiçbir dosya public repoya commitlenmez.
- **Sıfır Maliyet Varsayılanı:** Sistem ücretsiz kaynaklarla eksiksiz çalışır; kullanıcı açıkça onaylamadan ücretli API, abonelik veya yeni dış servis eklenmez.
- **Bahis Sorumluluğu:** Arayüzde ve metinlerde "garanti", "kesin", "banko" ifadeleri kullanılmaz; oran/olasılık gösterilen yerlerde *"Bu bir bahis tavsiyesi değildir."* notu korunur.

---

## 4. Kod, Dil ve Zorunlu Doğrulama Kuralları

- **Dil:** Kullanıcıyla tüm yazışmalar, ara durum mesajları, araç açıklama özetleri (`toolSummary`), görev başlıkları ve commit mesajları **yalnızca Türkçe** yazılır. Kod, değişken, fonksiyon ve tablo adları İngilizce kalır.
- **Platform ve Teknoloji:** Python 3.12+, `uv`, Windows ve Linux ortak çalışması (`pathlib`, `APScheduler`, `tzdata`, tek SQLite dosyası `data/matchsim.sqlite`).
- **Zaman Dilimi:** Veritabanında her zaman UTC (`*_utc`); arayüzde `Europe/Istanbul`.
- **Veri Sızıntısı ve Tahmin Kilidi:** Maç tahmininde yalnızca başlama saatinden önceki veri kullanılır; `locked = 1` tahminler değiştirilmez.
- **Hız ve Vektörizasyon:** Simülasyonlar NumPy ile vektörize yazılır (`tests/test_performance.py` ve `tests/test_no_leakage.py` sınırları korunur).
- **Zorunlu Doğrulama:** Her kod değişikliğinden sonra ve oturum kapanışından önce mutlaka şu iki komut çalıştırılıp geçirilir:
  ```bash
  .venv/bin/ruff check .
  .venv/bin/pytest
  ```
- **Push Sonrası CI Doğrulama (Kalıcı Kural):** Her `git push` işleminden sonra görevi bitirmeden önce `gh run watch` veya ~2 dakika bekleyip `gh run list` ile GitHub Actions `CI` sonucunu doğrula; kırmızıya düşen iş akışı varsa `gh run view --log-failed` ile hatayı çözüp yeniden pushla.
- **Tam Teslim ve Açık Madde Bildirimi (Kalıcı Kural):** Öncelik hiçbir işi yarım bırakmamaktır. Eğer dış bağımlılık, canlı veri/hesap eksikliği veya mecburiyet nedeniyle yarım/açık kalan bir madde olursa, iş bitiminde kullanıcıya mutlaka gerekçesiyle açıkça bildirilir; sessizce bırakılmaz.
