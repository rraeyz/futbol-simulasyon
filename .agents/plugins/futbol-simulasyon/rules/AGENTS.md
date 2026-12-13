# Futbol Simülasyon Eklenti Kuralları (Taşınan Ayarlar)

Bu kurallar `.claude/settings.json`, `.githooks/` ve `CLAUDE.md` yapılandırmasından Antigravity eklenti yapısına taşınmıştır.

1. **Üstünlük Kuralı:** İdris Avlar'ın aktif sohbette verdiği kararlar `CLAUDE.md` ve `GEMINI.md` kurallarından üstündür.
2. **Gizlilik (`.claude/settings.json` karşılığı):**
   - `.env` ve `.env.*` (`.env.example` hariç) dosyalarını okuma ve içeriğini paylaşma.
   - Commit ve PR çıktılarında AI atfı (`attribution`) üretme.
3. **Git Kimliği ve Kancalar (`.githooks/` karşılığı):**
   - Commit ve push işlemleri yalnızca `İdris Avlar <84512352+rraeyz@users.noreply.github.com>` kimliğiyle yapılır.
   - Commit mesajlarında `Co-authored-by`, `Generated with`, `Claude-Session` veya herhangi bir yapay zeka imzası yer almaz.
   - `data/`, `*.sqlite`, `*.sqlite3`, `*.db`, `.env`, `secrets*` dosyaları asla stage/commit edilmez.
4. **Kod ve Doğrulama:**
   - Tüm kullanıcı iletişimi ve commit mesajları Türkçe; kod tanımlayıcıları İngilizce olur.
   - Kod değişikliği sonrası `.venv/bin/ruff check .` ve `.venv/bin/pytest` geçmeden iş tamamlanmış sayılmaz.
   - Hiçbir iş yarım bırakılmaz; mecburiyet veya dış bağımlılık nedeniyle açık kalan bir madde varsa iş sonunda gerekçesiyle açıkça bildirilir.
