## Futbol Maç Simülasyonu v0.18.0

> **Bu bir bahis tavsiyesi değildir.** Program olasılık ve senaryo hesaplar; hiçbir spor sonucu önceden bilinemez.

### Tam Sportmonks v3 Entegrasyonu (47 Lig, Gerçek Maç/Oyuncu xG, Resmi 11) ve Ayarlar Performans Düzeltmesi

- **Tam Sportmonks Football API v3 Adaptörü (`src/matchsim/ingest/sportmonks.py`):**
  - **47 öncelikli lig** desteği: Süper Lig, TFF 1. Lig, büyük 5 + 2. ligleri, UEFA kupaları (ŞL/AL/KL), Avrupa orta/üst ligleri, Amerika/Asya ligleri ve ESPN'de eksik olan **10 yeni Avrupa 1. ligi** (Sırbistan Super Liga, Hırvatistan 1. HNL, Ukrayna, İsrail, Kıbrıs, Macaristan, Slovakya, Slovenya, Bulgaristan, Azerbaycan).
  - **Gerçek maç xG ve oyuncu xG:** `xGFixture` (`type_id=5304`) ile gerçek maç xG'si (`repo.set_xg`, Understat varsa ezmez, yoksa doldurur) ve `lineups.details` ile gerçek oyuncu xG'si, oyuncu puanı (`rating`), dakika, gol, asist, şut, isabetli şut, kurtarış, kart ve yenilen gol kaydedilir.
  - **Öncelik ve güvenli kesinti:** `backup.PRIORITY` içinde `Sportmonks > WhoScored > FBref > ESPN`; API-Football kadrolarına dokunmadan yalnızca boş kalan `xg` ve `rating` alanlarını `fill_gaps` ile tamamlar. 90 günlük blok checkpoint'i ile geçmiş bloklar tekrar çekilmez; her sayfa sonrası `conn.commit()` ve `Durdur` desteği aktiftir.
  - **Bağlantı testi, zamanlayıcı ve CLI:** Ayarlar → Anahtarlar → Sportmonks altında canlı **Bağlantıyı test et** (kalan saatlik istek gösterir), `Verileri şimdi güncelle` akışına otomatik entegrasyon ve `matchsim load-sportmonks --years 3` CLI komutu eklendi.
- **Ayarlar Sayfası Toggle Takılma/Kasma Düzeltmesi (`app/views/ayarlar.py`):**
  - Tüm kaynak aç/kapa anahtarları `on_change` callback ile tek geçişte kaydedilir; önceki çifte tam sayfa yenileme (`st.rerun()`) kaldırıldı.
  - Tarayıcı tespiti, `soccerdata` kurulum kontrolü ve lig listesi `@st.cache_data(ttl=300)` ile önbelleğe alındı.
  - **Sportmonks kapsamı** kutusu (hızlı lig seçiciler + zaman aralığı) yalnızca Sportmonks anahtarı açıkken görünür.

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
- GitHub Actions `CI` (`ubuntu-latest` + `windows-latest`) yeşilde doğrulandı.
