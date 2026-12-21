# FutbolSim geliştirme notları

## 21 Aralık 2026 · Devralma noktası

GitHub'daki v0.20.0 sürümü 8270c5c commitinden üretildi. Aşağıdaki değişiklikler main dalında bu sürümden sonra geliyor. Paket sürümü henüz artırılmadı.

| Commit | Yapılan iş |
| --- | --- |
| e4fc495 | Fikstürde takım ve lig arama, olasılığa göre sıralama, mobil maç panosu |
| b9d2e5f | Ortak tahmin matrisi, hızlı skor sayımı ve parçalara bölünürken kaybolan simülasyonların korunması |
| 3070a53 | Linux kurucusunda aynı sürüm zaten kurulu olsa bile --start isteğinin işlenmesi |
| 4d09951 | Etkin ayarları koruyan eşleştirilmiş test, kayıt yapmadan deneme ve kadro öncesi/sonrası ölçümü |
| 1901d42 | Kuponlarda lig ve pazar sınırları, birleşik seçimlerin sonuçlandırılması ve tekrarların süzülmesi |

## Doğrulananlar

- Çevrimdışı testlerde 325 test geçti, ağ gerektiren 6 test kapsam dışı kaldı. Ruff kontrolü geçti.
- 295 bitmiş maçın kayıtlı gol beklentileri ve rho değerleri kullanılarak hesaplanan skor matrisleri önceki sürümle aynı çıktı. Aynı tohumla 100.000 Monte Carlo denemesinin skorları da eşleşti. Bu ölçüm uçtan uca tahmin doğruluğunun arttığını göstermez.
- Veri kopyasında dört ligden 449 doğrulama ve 262 test maçı kullanıldı. Etkin gol ağırlığı 0,35 ve üstünlük ölçeği 1,20 korundu. Etkin modelin RPS değeri 0,19807, varsayılanın 0,19854 oldu. Farkın güven aralığı sıfırı içeriyor.
- Test kopyasında oyuncu arama, öz öğrenme denemesi, fikstür filtresi ve kupon oluşturma/kaydetme çalıştı. Linux kurucusunda aynı sürüm için başlatma isteğinin olduğu ve olmadığı durumlar izole testten geçti.

## Sıradaki işler

1. **Geçmiş maç karşılaştırmasını tamamla.** 1.500 maçlık geniş testin sonucu henüz doğrulanmadı. 8270c5c ile güncel kodu aynı veritabanı kopyası ve aynı katsayılarla çalıştır. Her sürümde matchsim.eval.walkforward.collect(conn, limit=1500) çıktısını maç kimliğine göre eşleştir. Gerçek eşleşme sayısını, bağımsız model, piyasa ve hibrit tahminler için RPS, log loss ve isabeti raporla. Yalnızca hızlandırma yapılan hesaplarda olasılıkların değişmediğini doğrula.
2. **Öz öğrenme.** Performans ekranında geçmiş denemeleri tarih, lig, sürüm ve örneklemle sakla. Sıcaklık kalibrasyonunda maç öncesi kayıt, normal süre sonucu ve kronolojik ayrım kontrollerini diğer katmanlarla eşitle. Günlük işlem ile manuel çalışmanın çakışmasını önle. Etkin ayarları geri alma ve yeni maçlarla bağımsız doğrulama ekle.
3. **Kuponlar.** Uzatma, penaltı, erteleme ve iptal durumlarını ayır. Normal süre sonucu bilinmeyen ayakları yanlış sonuçlandırma. Manuel kuponlarda başlamış maçları ve aynı karşılaşmanın farklı kimliklerini denetle. Geçmiş pazar ağırlıklarını yalnızca o gün bilinen sonuçlarla sınayıp örneklem ve Brier değerlerini karşılaştır. Aynı maçın hem tahmin hem kupon verisinden öğrenmeye katkısını incele.
4. **Kadrolar ve logolar.** Canlı fikstürde resmî ilk 11'in ilk görülme zamanını, tahmin yenilenmesini ve kilitlenmesini doğrula. Sağlayıcı kimliklerini, transfer tarihçesini ve sezon kadrolarını karşılaştır. Sadece isim benzerliğiyle kalıcı birleştirme yapma. Mevcut logo kaynak sırasını ve önbelleği koru.
5. **Arayüz.** Maç panosunu telefon ve masaüstünde uzun takım adlarıyla kontrol et. Oyunculara aynı zaman aralığında dakika, maç, 90 dakika başına katkı ve veri kapsamıyla karşılaştırma ekle. Taktik saha üzerinde oyuncu değişimini ve tahmin etkisini göster.
6. **Motor ve mimari.** Servis katmanını tahmin, simülasyon ve kayıt sorumluluklarına ayır. Lig bazlı zaman ağırlığı, Elo ve Dixon-Coles karışımı, belirsizlik ve Monte Carlo yakınsamasını ayrı deneylerle ölç. Doğrulanmış üstünlük olmadan etkin tahmin katsayılarını değiştirme.
7. **Sonraki yayın.** Linux'ta gerçek güncelleme sonrası yeniden açılmayı, Windows'ta sessiz kurulumu ve başlatmayı doğrula. Ağ testlerini çalıştır. Yeni paket için sürümü ve yayın notlarını güncelle. Aynı v0.20.0 etiketiyle mevcut paketin üzerine yazma.

## Kontrol komutları

```sh
uv run ruff check app src tests
uv run pytest -q -m 'not network'
uv run pytest -q -m network
```

Deneylerde ayrı bir MATCHSIM_DATA_DIR kullan. Kullanıcı veritabanını, anahtarları, yerel ayarları ve yedekleri depoya ekleme.
