## Futbol Maç Simülasyonu v0.24.2

- **Kuponlar → Kupon oluştur** ekranına **Toplu kupon oluştur** ve **Hepsini toplu kaydet** eklendi:
  - Mevcut filtrelerinize, risk düzeyinize, olasılık aralığınıza ve pazar/lig sınırlarınıza göre tek tıkla 2–30 arası benzersiz kupon üretilebilir.
  - İsteğe bağlı **"Kuponlar arası aynı maç tekrar etmesin (ayrık maçlar)"** seçeneğiyle sıfır ortak maçlı kupon seti hazırlanabilir.
  - Üretilen kuponlar tek tıkla **"Hepsini toplu kaydet"** ile ya da her kupon kartının yanındaki **"Kaydet"** düğmesiyle tek tek kaydedilebilir.

### v0.24.1 Notları (Bu Sürüme Dahildir)

- **Kuponlar → Performans ve öğrenme** bölümüne geçmiş maçlardan sızıntısız **walk-forward kupon pazar eğitimi** eklendi: son 1.500 oranlı geçmiş maçta MS, 2.5 Alt/Üst, KG ve Çifte Şans tutarlılığı ölçülüp düşük ağırlıklı istatistiksel taban (`kupon_pazar_tabani.json`) olarak öz-öğrenmeye bağlandı (günlük öz-öğrenmede de otomatik güncellenir).
- Özet kartındaki **"Sonuçlanan kupon"** başlığı **"Tutan kupon"** olarak netleştirildi ve yatan kupon sayısı (`%oran · N yattı`) ile geçmiş test maçı sayısı açıkça gösterildi.

### v0.24.0 Notları (Bu Sürüme Dahildir)

- Üç veya daha fazla maçı arka planda simüle edebilir, sırayı duraklatabilir ve başka bir sayfaya geçebilirsin. İşlenen maçlar kaydedilir.
- Genel güncellemeyi kapalı tutarken **Veri durumu → Maç önü kadroları ve veri denetimi** bölümünden Sportmonks kontrolünü açabilirsin. İlk ayar eski otomatik güncelleme tercihini izler. Kontrol, sağlayıcı kotasını kullanır.
- Maç detayına skor haritası, taktik tahtasına yedekten oyuncu seçme ve son hamleyi geri alma eklendi. Takım ve oyuncu profillerinde son maçların formu ve süreleri gösterilir.
- **Kuponlar → Performans ve öğrenme** bölümünde geçmiş günlerin kuponlarını yeniden kurabilir, tek seçimle kaybedilen kuponları lig ve pazar bazında inceleyebilirsin.
- Performans sayfası lig ve pazar sapmalarını gösterir. Lig laboratuvarı 36 ayarı karşılaştırır. Yeni hibrit aday yalnızca ölçülür.
- Yeni otomatik gol ağırlığı ve üstünlük ölçeği değişikliklerinden sonra bağımsız dönem kontrolü yapılır. Önceki ayarlar anlamlı biçimde daha başarılıysa geri yüklenir.

Mevcut tahmin katsayıları ve kulüp logosu kaynakları korunur.
