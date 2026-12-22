# FutbolSim geliştirme notları

## 22 Aralık 2026 · v0.24.0

- Üç veya daha çok maç için oturum başına ayrı işçi ve SQLite bağlantısı kullanılır. Duraklatma maç sonunda uygulanır. Uygulama yeniden başlatıldığında kalanlar seçilerek devam edilir.
- Genel otomatik veri güncellemesinden bağımsız kadro kontrolü için `collector.auto_squads_enabled` kullanılır. Tanımlı değilse eski tercihi izler. Son 192 Sportmonks kontrolü yerelde tutulur. Gerçek teslimi doğrulamak için Veri durumu ekranından ilk görülme, kilitli tahmin ve maç sonrası ortak oyuncu sayısını kontrol et.
- Öz öğrenme günlüğündeki yeni etkinleştirmeler için etkinleştirme tarihinden sonraki en az 120 maç ve 15 gün ile önceki katsayıları yeniden karşılaştır. Eşleştirilmiş günlük RPS kontrolü eski ayarı desteklerse gol ağırlığı ve üstünlük ölçeği geri alınır. Diğer katmanlara uygulanmaz.
- Lig laboratuvarı 36 adayı karşılaştırır. On ligde 4.752 doğrulama ve 2.397 test maçında adayların hiçbiri güven eşiğini geçmedi. Lig katsayıları değişmedi.
- 9.499 maçlık haftalık geçmiş hesaplamada %75 hibrit ve %25 piyasa karışımı son 4.071 maçta RPS değerini 0,202863'ten 0,202422'ye düşürdü. Piyasa 0,201535 ile daha iyiydi. Bu dönem önceki çalışmayla örtüşüyor. Aday yalnızca gözlem amaçlıdır.
- Sabit veri ve ayarlarda önceki sürüm ile karşılaştırılan 1.499 maçın model ve hibrit 1X2, hibrit 2,5 üst ve karşılıklı gol olasılıkları aynı kaldı.
- Kupon tekrarında yedi kullanılabilir gün yetersiz. Yeni günler toplandıkça ham seçimle lig düzeltmeli seçimi tekrar ölç. Tekrarlanan kuponlar bağımsız örnekler değildir.

## 21 Aralık 2026 · v0.22.0

- Maç merkezi için liste ve kart görünümleri, güncel tahmin seçimi ve iki resmî kadro filtresi eklendi. Kayıtlı simülasyonlar ayrı açılır.
- Performansta hareketli RPS, eşleştirilmiş piyasa grafiği ve kuponlarda doğru seçim sayısı dağılımı eklendi. Taslaktan maç çıkarılınca eski değerlendirme temizlenir. Kayıtlı kuponlar düzenlemeye kapalıdır.
- GitHub Actions içinde CI, Windows ve Linux testleri başarıyla sonuçlanınca ana daldaki aynı commit ile yayın işini çağırır. Manuel tekrar için CI iş akışını kullan.
- Uygulama sürümü 0.22.0, matematiksel model sürümü 0.21.0 olarak kaldı. Yeni katsayı etkinleştirilmedi.
- Yerelde 340 test geçti. Dış servis anahtarı isteyen 6 test atlandı. Taslaktan maç çıkarma, geri yükleme ve kalan seçimleri kaydetme ayrı veritabanı kopyasında doğrulandı.

## 21 Aralık 2026 · v0.21.0

Maç merkezi, taktik tahtası, karşılaştırma, canlı grafikler ve model katkıları güncellendi. Sezon kadroları ve kulüp geçmişi maç kayıtlarına dayanır. API-Football kimliklerine ek olarak ESPN ve Sportmonks için dış kimlik bağlantıları tutulur. Logo kaynağı ve önbellek sırası korundu.

Tahmin analizi sim/analysis.py, kayıt işlemleri db/simulations.py ve kupon işlemleri coupons.py içinde ayrıldı. Sorgularda indeks kullanımı iyileştirildi. Maç düzeltmeleri model önbelleğini geçersiz kılar. Dinamik simülasyon parçalar hâlinde skor sayar ve 1X2 için örnekleme hatasını gösterir.

## Doğrulama

v0.20.0 ile aynı veritabanı kopyasında walkforward.collect için 1.500 maç sınırında 1.499 eşleşme bulundu. Her maçta üç yöntemin de 1X2 olasılıkları aynı kaldı.

| Yöntem | RPS | Log kaybı | İsabet |
| --- | ---: | ---: | ---: |
| Model | 0,20633 | 0,98930 | %52,84 |
| Hibrit | 0,20124 | 0,97324 | %54,17 |
| Piyasa | 0,20037 | 0,96954 | %53,24 |

- Yerel geçmiş taraması 611 saniyeden 21,8 saniyeye indi. Eşzamanlı yük ve önbellek koşulları farklıydı. Tek maçta analitik hesap ilk çalışmada 852 ms'den 406 ms'ye, tekrarda 422 ms'den 32 ms'ye indi. Monte Carlo kısmı yaklaşık 210 ms sürdü.
- 295 kayıtlı maçın skor matrisleri ve aynı tohumlu 100.000 denemenin skorları eşleşti.
- Öz öğrenme 449 doğrulama ve 262 test maçında etkin 0,35 gol ağırlığını ve 1,20 üstünlük ölçeğini korudu. Gün bazlı eşleştirilmiş yeniden örnekleme ile fark ölçülüyor.
- Altı ligde haftalık Dixon-Coles uyarlaması, zaman ağırlığı ve Elo payı birlikte denendi. Süper Lig'deki 159 test maçında RPS 0,20732'den 0,20616'ya indi. Farkın %95 aralığı sıfırı içerdiği için etkin ayar değişmedi. Bayesçi aralık, testteki isabet oranına aittir.
- 167 arşivlenmiş maçın sağlayıcı yanıtı maçtan 40 dakika önce ve 2 saat sonra yeniden işlendi. 334 tam 11 korundu. Bu test canlı veri teslim zamanını ölçmez.
- 336 test geçti. Anahtar gerektiren altı sağlayıcı testi atlandı. Oyuncu karşılaştırması, taktik değişimi, dinamik simülasyon, canlı grafik, öğrenme ve kupon kaydı ayrı veri kopyasında denendi.

## Sonraki saha kontrolleri

1. Veri denetiminde yeni maçların ilk görülme saatlerini, kilitli tahmin kaynağını ve maç sonu ortak oyuncu sayısını izle. Uygulama açıkken alınan kayıtları arşiv canlandırmasından ayrı değerlendir.
2. Yeni bağımsız dönemlerde lig deneylerini ve kupon pazarlarının Brier skorlarını tekrar ölç. Aynı test dönemini tekrar tekrar kullanarak katsayı seçme.
3. Maç kadrosundan çıkarılan kulüp geçişlerini resmî transfer tarihi gibi kullanma. Farklı kimlikli adaşları ve uzayan sakatlıkları ayrıca incele.
4. Linux'ta sürüm değişimi sonrası gerçek masaüstü oturumunda yeniden açılmayı izle. Aynı sürüm ve --start yolu izole testten geçti.

## Kontrol komutları

```sh
uv run ruff check app src tests
uv run pytest -q -m 'not network'
uv lock --check
```

Deneyler için ayrı bir MATCHSIM_DATA_DIR kullan. Yerel veri, anahtar ve yedekleri depoya ekleme.
