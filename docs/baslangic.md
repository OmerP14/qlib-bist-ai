# Başlangıç rehberi

Kod bilgisi gerekmez. Bütün adımlar bu bilgisayarda, ücretsiz araçlarla yapılır.

**Gerçek para, gerçek emir ve aracı kurum bağlantısı yoktur.** Rakamlar simülasyondur, yatırım tavsiyesi değildir.

## Neresi hazır, neresi kanıtlanmadı?

| Çalıştığı sınandı | Kanıtlanmadı |
|---|---|
| Panel, bot, raporlar, risk kuralları, yedekleme | Herhangi bir modelin BIST'te tahmin gücü |
| Colab'da eğitim ve modeli buraya alma (sentetik veriyle) | Herhangi bir stratejinin gerçek kazancı |
| Uydurma BIST verisiyle bütün akış | Gerçek BIST verisiyle çalışma: **izinli veri henüz yok** |

## 1. Uygulamayı açma

Proje klasöründe `panel.cmd` dosyasına çift tıklayın veya PowerShell'de `.\panel.cmd` yazın. Menüden bir sayı seçin:

| Seçim | Ne yapar? |
|---|---|
| `1` veya Enter | Paneli tarayıcıda açar |
| `2` | Uydurma verili demoyu açar |
| `3` | Bot, veri ve portföy durumunu yazar |
| `4` | Google Colab paketini hazırlar |
| `5`, `6` | Botu başlatır, durdurur; `EVET` yazmanız istenir |
| `0` | Çıkar |

Panel açıkken o pencereyi kapatmayın. Kapatmak için pencerede `Ctrl+C`.

## 2. Demo

Menüden `2` seçin. Şirketler ve fiyatlar uydurmadır; her sayfada SENTETİK DEMO yazar. Demodaki kazanç bir şey ifade etmez ve 126 seanslık izlemeye sayılmaz.

## 3. İzinli BIST verisi alma

Şu an BIST durumu `DATA_UNAVAILABLE`. Ücretsiz ve izni açık bir kaynak bulunamadı. İki yol var:

1. Borsa İstanbul'a hazır e-postayı gönderin: [başvuru rehberi](data/bist-basvuru-rehberi.md).
2. DataStore'dan geçmiş veri satın alın. Önce koşulları okuyun.

İzin isterken **bulutta (Google Colab) işleme** iznini de sorun.

## 4. Veriyi içe aktarma

1. Panelde **Ayarlar ve Sistem → Veri** sekmesini açın ve **Boş şablon klasörü oluştur** düğmesine basın.
2. `var\datasets\bist-verim` içindeki dosyaları doldurun. CSV veya Parquet olabilir. `dataset.toml` dosyasına kaynağı ve izninizi yazın.
3. **Klasörü denetle** düğmesine basın. Hiçbir şey kaydedilmez; eksikler listelenir.
4. Eksikleri giderin, sonra **Klasörü kaynak yap ve içe aktar** düğmesine basın.
5. Sektörleri `var\paper\sektorler-BIST.csv` dosyasına yazın (`instrument_id,sector`).

Denetim üç düzey gösterir:

| Düzey | En az | Ne demek? |
|---|---|---|
| Teknik gösterim | Hatasız fiyat | Program çalışır; sonuç kanıt değildir |
| Temel model eğitimi ve sanal izleme | 20 hisse, 1023 seans (yaklaşık dört yıl), kurumsal işlemler | Modeller eğitilebilir; tahmin gücü olduğunu göstermez |
| Güvenilir nicel araştırma | 100 hisse, 2000 seans, tarihsel endeks üyeliği, temettüler, endeks fiyatı | Geçmiş sınama ciddiye alınabilir |

Eksik veriyle model kendiliğinden eğitilmez.

## 5. Google Colab'da eğitim

Menüden `4` seçin ve [Colab rehberini](colab/kurulum.md) izleyin. Ücretsiz plan ve CPU yeterlidir.

## 6. Modeli içe alma

1. Panelde **Yapay Zekâ Laboratuvarı → Google Colab** sekmesini açın.
2. JSON dosyasını seçin. SHA-256 özetini **Colab ekranından** kopyalayın; dosyadan yeniden hesaplanan özet bir şey kanıtlamaz.
3. **Denetle ve içe aktar** düğmesine basın.
4. **Modeller** sekmesinde **Sentetik veriyle dene** ile modelin burada çalıştığını görün.

Model `UNVALIDATED` kalır ve sanal portföylere girmez.

## 7. Sanal izlemeyi başlatma

Veri eğitim düzeyine ulaşınca panelde **Genel Bakış → Sanal izlemeyi başlat** düğmesi açılır. `ONAYLIYORUM` yazmanız istenir. Komutla:

```powershell
.\bot.cmd izlemeyi-baslat BIST
```

Altı portföy açılır ve 126 seanslık sayaç başlar. Sonra botu başlatın (menüde `5`).

- Bir seansın sayılması için bot, piyasa kapandıktan sonra ve ertesi açılıştan önce çalışmalıdır (BIST: 19:30 ile 10:00 arası).
- Kaçırılan seans sonradan değerlenir, ama işlem yapılmaz ve sayılmaz.
- Siz başlatmadan hiçbir portföy açılmaz. ABD portföyleri de kendiliğinden başlamaz.

## 8. Telegram (isteğe bağlı)

Kapalı gelir. Açmak için [Telegram rehberi](paper-trading/telegram.md). Telegram'dan komut alınmaz.

## 9. Sonuçları okuma

- **UNVALIDATED:** Modelin işe yaradığına dair kanıt yok.
- **x/126 seans:** Bu sayı dolmadan sonuç çıkarmayın. Dolması da tek başına doğrulama değildir.
- **Fark aralığı sıfırı içeriyorsa** fark şanstan ayırt edilemiyor demektir.
- **Net getiri** komisyon ve kayma sonrasıdır, ama oranlar varsayımdır. Kendi aracı kurumunuzun oranını ayarlara yazın.
- **Model kayması** 0,25'i aşarsa piyasa, modelin öğrendiğinden uzaklaşmıştır.
- **SEÇİM YANLILIĞI** yazıyorsa geçmiş sonuçlar olduğundan iyi görünür.

Raporlar `var\paper\raporlar` klasöründedir: her gün, her hafta ve her ay sonunda bir tane.

## 10. Güvenli durdurma

| Ne istiyorsunuz? | Nasıl? |
|---|---|
| Botu kapatmak | Menüde `6` veya `.\bot.cmd durdur`. Kayıtlar korunur |
| Paneli kapatmak | Panel penceresinde `Ctrl+C`. Bot çalışıyorsa sürer |
| Yeni emirleri hemen kesmek | Paneldeki **Acil durdur**. Pozisyonlar satılmaz; kaldırmak yazılı onay ister |
| Yedek almak | `.\bot.cmd yedekle`. Bot ayrıca her seans yedek alır |

Bilgisayar aniden kapanırsa yarım kalan seans hiç kaydedilmez ve bot yeniden açılınca baştan işlenir.

Ayrıntılar: [panel](panel/kullanim.md), [bot](paper-trading/kullanim.md), [haberler](paper-trading/haberler.md).
