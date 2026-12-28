# Panel: kullanım rehberi

Panel, botun ve araştırma araçlarının tarayıcıda açılan ekranıdır. Yalnızca bu bilgisayarda çalışır. İlk kez kullanıyorsanız [başlangıç rehberi](../baslangic.md) ile başlayın.

**Gerçek para, gerçek emir ve aracı kurum bağlantısı yoktur.** Rakamlar simülasyondur, yatırım tavsiyesi değildir.

## Kurulum (bir kez)

Projeyi [Windows kurulumu](../development/windows-setup.md) ile hazırladıysanız panel paketleri de kurulmuştur. Daha eski bir kurulumunuz varsa proje klasöründe, PowerShell içinde şunu çalıştırın:

```powershell
uv pip install --python .venv\Scripts\python.exe --require-hashes --only-binary :all: -r requirements\dashboard.lock
```

Yönetici izni gerekmez. Komut yalnızca `.venv` klasörünü değiştirir.

## Başlatma

| Komut | Açılış ekranı |
|---|---|
| `.\panel.cmd` | Seçenekli menü: panel, demo, durum, Colab paketi, bot |
| `.\panel.cmd bist` | BIST gerçek veri |
| `.\panel.cmd demo` | Sentetik demo |
| `.\panel.cmd abd` | ABD izinli veri |

Tarayıcı kendiliğinden açılır. Açılmazsa adres: `http://127.0.0.1:8501`. Bu port doluysa başka bir tane seçin: `.\panel.cmd bist --port 8600`.

Kapatmak için komut penceresinde `Ctrl+C` tuşlarına basın. Panel açılırken hiçbir işlem başlatmaz; kapanınca da çalışan botu durdurmaz.

Panel ağdaki başka cihazlardan, telefonunuzdan da, açılamaz. Güvenlik için böyle bırakın; tünel veya paylaşım aracı kullanmayın.

## Üç veri modu

Mod, her sayfanın sağ üstündedir.

| Mod | Ne gösterir? |
|---|---|
| BIST gerçek veri | İzinli veri gelene kadar `DATA_UNAVAILABLE`. Yerine uydurma veya ABD verisi konmaz |
| BIST sentetik demo | Uydurma şirketler (`SYN000` gibi) ve uydurma fiyatlar. Her sayfada SENTETİK DEMO yazar |
| ABD izinli veri | Kendi Twelve Data anahtarınızla alınmış fiyatlar, dolar cinsinden |

Demonun kendi klasörü ve veritabanı vardır. Demodaki hiçbir düğme gerçek kayıtlarınızı değiştiremez.

## Demoyu deneme

1. `.\panel.cmd demo` yazın. İlk açılışta demo yaklaşık yarım dakikada hazırlanır.
2. **Genel Bakış** sayfasında bir portföy seçin.
3. **Hisse Analizi** sayfasında grafikleri açıp kapatın.
4. **Risk Merkezi** sayfasında acil durdurmayı deneyin, sonra kaldırın.
5. Baştan başlamak için **Demoyu yeniden hazırla** düğmesine basın.

Demodaki kazanç ve kayıp hiçbir şey ifade etmez.

## Sayfalar

| Sayfa | Ne işe yarar? |
|---|---|
| Genel Bakış | Portföy değeri, günlük değişim, son sinyaller, uyarılar, kontroller |
| Piyasa Tarayıcı | Bütün hisseler; arama, sıralama, sektör ve sinyal süzgeci, veri kalitesi |
| Hisse Analizi | Mum grafiği, hacim, ortalamalar, RSI, MACD; ayrı sekmelerde bilanço, model, haber, KAP, risk ve eksikler |
| Haberler ve KAP | Haberler, kaynakları, yayın saatleri ve sınıflandırma nedeni |
| Sanal Portföy | Altı portföyün pozisyonları, emirleri, ret nedenleri, işlemleri ve takas bekleyen nakdi |
| Strateji Karşılaştırma | İleriye dönük sonuçlar ve geçmiş simülasyonlar, ayrı sekmelerde |
| Risk Merkezi | Sınırlar, sektör yoğunlaşması, acil durdurma |
| Yapay Zekâ Laboratuvarı | Modeller, 126 seanslık izleme, Google Colab |
| Bildirimler | Telegram durumu, önizleme, geçmiş |
| Ayarlar ve Sistem | Bot kontrolleri, veri, simülasyon ayarları, günlük |

RSI ve MACD yalnızca grafiği okumak içindir. Hiçbir strateji bunları kullanmaz.

## Botu yönetme

Düğmeler **Genel Bakış** ve **Ayarlar ve Sistem** sayfalarındadır.

- **Botu başlat:** Bot ayrı bir program olarak arka planda çalışır. Paneli kapatabilirsiniz, bilgisayarı kapatamazsınız.
- **Botu durdur:** Süren iş biter, sonra bot kapanır. Bu en çok bir dakika sürer.
- **Döngüyü çalıştır:** Zamanı gelmiş günlük işleri bir kez yapar. Bot çalışıyorsa gerekmez. Biten bir seans ikinci kez işlenmez.
- **Veriyi güncelle:** Yalnızca kayıtlı, izinli kaynaktan alır.
- **Rapor üret:** Seçtiğiniz günlük, haftalık veya aylık raporu yazar; sonra indirebilirsiniz.
- **Sanal izlemeyi başlat:** Veri varken ve portföyler yokken görünür. Veri yetersizse kapalıdır ve nedenleri yazar. `ONAYLIYORUM` ister.

Botu komutla yönetmek isterseniz: [bot rehberi](../paper-trading/kullanim.md).

## BIST verisi içe aktarma

1. İzin alın: [başvuru rehberi](../data/bist-basvuru-rehberi.md).
2. **Ayarlar ve Sistem → Veri** sekmesinde **Boş şablon klasörü oluştur** düğmesine basın ve dosyaları doldurun. Gerekli dosyalar ve sütunlar aynı sayfada listelenir.
3. **Klasörü denetle** ile verinin neye yettiğini görün: teknik gösterim, model eğitimi veya güvenilir araştırma. Bu adım hiçbir şey kaydetmez.
4. **Klasörü kaynak yap ve içe aktar** düğmesine basın. İlerleme sayfanın üstünde görünür.

Panel başka bir klasörü kabul etmez. Hatalı satırlar düzeltilmez; nedeniyle birlikte dışarıda bırakılır.

## Google Colab ile eğitim

**Yapay Zekâ Laboratuvarı → Google Colab** sekmesindeki üç adımı izleyin:

1. **Paketi hazırla.** İlk denemede *Yalnızca kod* seçin. Panel, dosyaların klasörünü ve SHA-256 özetini gösterir.
2. **Google Colab'ı aç.** Defteri ve paketi siz yüklersiniz; panel hiçbir şey göndermez. Ayrıntı: [Colab rehberi](../colab/kurulum.md).
3. **Modeli içe aktar.** Defterin yazdığı JSON dosyasını seçin ve özetini **defterin ekranından** yapıştırın. Özet uyuşmazsa dosya açılmaz.

- `.pkl`, `.pt` ve `.pth` dosyaları kabul edilmez.
- Gerçek veri, bulutta işleme izni yazılmadan paketlenmez. Twelve Data verisi hiçbir durumda paketlenmez.
- İçe aktarılan model `UNVALIDATED` olur ve sanal portföyleri değiştirmez.
- **Modeller → Sentetik veriyle dene**, modelin bu bilgisayarda çalıştığını uydurma fiyatlarla gösterir. Sıralamanın anlamı yoktur ve kaydedilmez.

## Risk yönetimi

**Acil durdurma**, her sayfanın solundaki **Acil durdur** düğmesidir. Bir neden ve `ONAYLIYORUM` sözcüğünü yazmanız istenir.

- Bekleyen sanal emirler iptal edilir ve yeni emir verilmez.
- Pozisyonlar satılmaz.
- Durdurma, o moddaki bütün pazarların portföylerini kapsar. Demo ayrıdır.
- Kaldırmak için Risk Merkezi sayfasında yine neden ve onay yazılır. İkisi de denetim kaydına geçer.

**Sınırları değiştirme:** Ayarlar ve Sistem → Simülasyon ayarları. Yeni ayarlar yalnızca bundan sonra açılan portföy sürümlerinde geçerlidir. **Yeni sürüm başlat** düğmesi portföyü baştan açar ve 126 seanslık sayacı sıfırlar; eski sonuçlar saklanır.

## Telegram

Kapalı gelir. Açmak için [Telegram rehberini](../paper-trading/telegram.md) izleyin; panel anahtar istemez ve göstermez. Anahtar `.env` dosyasında hazırsa **Bildirimler** sayfasından, onay yazarak tek bir deneme mesajı gönderebilirsiniz.

## Sorunlar

| Belirti | Çözüm |
|---|---|
| `Panel paketleri kurulu degil` | Yukarıdaki kurulum komutunu çalıştırın |
| `Panel zaten açık` | Açık olan pencereyi kullanın veya onu `Ctrl+C` ile kapatın |
| `Port 8501 is not available` | `.\panel.cmd bist --port 8600` |
| Bütün sayfalarda `DATA_UNAVAILABLE` | Beklenen durum: BIST verisi henüz yok. Demoya geçebilirsiniz |
| Düğmeler gri | Bot çalışıyor ya da başka bir iş sürüyor. İş bitince açılır |
| `Beklenmeyen hata` | Ayrıntı, panelin açıldığı komut penceresindedir |
