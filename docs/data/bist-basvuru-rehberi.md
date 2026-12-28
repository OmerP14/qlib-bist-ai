# BIST verisi için başvuru rehberi

Son kontrol: 28.12.2026. Hangi kaynağın neden seçildiği [kaynak raporunda](bist-veri-kaynaklari.md) anlatılır. Bu sayfa yalnızca yapılacakları listeler.

**Şu anki durum: `DATA_UNAVAILABLE`.** İzinli BIST fiyatı kaydedilene kadar bot BIST için işlem yapmaz. Yerine ABD verisi kullanılmaz.

## 1. Borsa İstanbul'a gönderilecek e-posta

**Adres:** vyk-marketing@borsaistanbul.com (Veri, Teknoloji ve Üye Hizmetleri Direktörlüğü). Telefon: 0212 298 25 72, yedek 0212 298 28 36. Kaynak: [Veri Dağıtım Sözleşmesi](https://www.borsaistanbul.com/veriler/veri-yayini/borsa-istanbul-veri-dagitim-sozlesmesi), sürüm 21.a, Ek-10.

E-posta, sözleşmedeki açık noktaları madde numarasıyla sorar. Neden önemli oldukları [kaynak raporunda](bist-veri-kaynaklari.md#sözleşme-ne-diyor).

Köşeli parantezleri doldurup gönderin:

> **Konu:** Bireysel ve ticari olmayan araştırma için gün sonu verisi kullanım izni
>
> Merhaba,
>
> Yalnızca kendi bilgisayarımda çalışan, kişisel ve ticari olmayan bir araştırma yazılımı geliştiriyorum. Yazılım gün sonu verileriyle istatistiksel modelleri inceliyor ve sanal parayla simülasyon yapıyor. Gerçek emir iletmiyor. Üçüncü kişilere veri, sinyal veya hizmet sunmuyorum.
>
> Aşağıdaki kullanımlar için yazılı izninizi rica ediyorum:
>
> 1. Ekte listelenen gün sonu ve geçmiş verilerin kişisel araştırma amacıyla kullanılması
> 2. Verilerin göstereceğiniz bir kanaldan, günde bir kez otomatik olarak indirilmesi
> 3. Verilerin kendi bilgisayarımda saklanması ve yazılımla işlenmesi
> 4. Verilerin yalnızca bana ait bir Google Colab oturumunda, yani Google'ın sunucularında, geçici olarak işlenmesi
>
> Veri Dağıtım Sözleşmesi'ni (sürüm 21.a) inceledim. Şu noktaları netleştirmenizi rica ederim:
>
> - Ek-1 madde 6.2, gerçek kişi abonenin veriyi kişisel kullanımı için kullanabileceğini belirtiyor. Aracı kurumumdan veya bir veri dağıtıcısından aldığım gün sonu verisini kendi bilgisayarımda saklamam ve yazılımla analiz etmem bu kapsamda mıdır?
> - Bu kullanım madde 2.13'teki "Gösterimsiz Kullanım" veya madde 2.25'teki "Türetilmiş Veri" sayılır mı? Sayılırsa, Ek-1 madde 8.2 sözleşme imzalanmasını istiyor; dağıtıcı ise madde 2.7'ye göre tüzel kişidir. Gerçek kişiler için uygun yol nedir?
> - Verinin yalnızca benim eriştiğim bir bulut oturumunda işlenmesi üçüncü tarafa dağıtım sayılır mı?
> - DataStore'dan bireysel olarak satın alınan geçmiş veriler için saklama, yazılımla işleme ve bulutta işleme koşulları nelerdir?
> - Ücretsiz izin mümkün değilse, bireysel araştırma için en uygun ürün ve bedeli nedir?
>
> Verileri yeniden dağıtmayacağımı ve belirteceğiniz kaynak gösterme koşullarına uyacağımı beyan ederim.
>
> Saygılarımla,
> [Ad Soyad]
> [E-posta] · [Telefon, isteğe bağlı]
>
> **Ek: Talep edilen veriler**
>
> | Veri | Dönem | Ayrıntı |
> |---|---|---|
> | Pay piyasası gün sonu fiyatları | 2013'ten bugüne; mümkün değilse son 10 yıl | Düzeltilmemiş açılış, en yüksek, en düşük, kapanış; işlem adedi ve hacmi |
> | Borsadan çıkan paylar | Aynı dönem | Aynı alanlar ve kottan çıkış tarihi |
> | BIST 100 üyelik değişiklikleri | Aynı dönem | Giriş ve çıkış tarihi, duyuru tarihi |
> | BIST 100 endeks kapanışı | Aynı dönem | Fiyat ve getiri endeksi |
> | Kurumsal işlemler | Aynı dönem | Temettü, bedelsiz, bedelli, bölünme, birleşme; duyuru ve hak kullanım tarihi |
> | Kod ve unvan değişiklikleri | Aynı dönem | Eski ve yeni kod, tarih |
> | Pazar ve sektör bilgisi | Aynı dönem | Yıldız, Ana, Alt Pazar vb. ile geçerlilik tarihleri |

Yanıtı saklayın. İzin yalnızca bazı maddeleri kapsıyorsa yalnızca onları kullanın; Colab maddesi yoksa veri Colab'a yüklenmez.

## 2. DataStore

[DataStore](https://datastore.borsaistanbul.com/) sayfası tarayıcı olmadan okunamadı. **Ürün listesi, güncel fiyat ve bireysel üyelik koşulları doğrulanmadı.** Şu sırayla ilerleyin:

1. Sayfayı tarayıcıda açın. Üyelikten önce ürünleri ve fiyatları inceleyin.
2. Üyelik koşullarını okuyun. Bir arama özetine göre hesabı gerçek kişinin kendisi açmalı ve bilgileri doğru vermelidir.
3. Satın almadan önce taahhütnamede şunları arayın: saklama süresi, bilgisayar programıyla işleme, bulutta işleme, yeniden dağıtım, türetilmiş veri.
4. Bir madde açık değilse satın almayın; 1. bölümdeki adrese sorun.
5. İlk alımda tek ay ile başlayın ve içe aktarmayı deneyin.

Proje sizin yerinize hesap açmaz ve ödeme yapmaz.

## 3. MKK API Portal (KAP bildirimleri ve bilançolar)

Bu portal **fiyat verisi vermez**; bilanço ve bildirimler içindir. Adımlar [MKK duyurusundan](https://www.mkk.com.tr/haberler/mkk-api-portal-yayinda) (13.01.2025) alınmıştır:

1. [apiportal.mkk.com.tr](https://apiportal.mkk.com.tr/) adresinde **kullanıcı hesabı** oluşturun.
2. Hesabın **onaylanmasını** bekleyin.
3. Portalda bir **uygulama** oluşturup **API Key** alın.
4. Denemek istediğiniz **API ürününe kaydolun**. İlk aşamada 12 KAP veri yayın servisi var.
5. Önce **test ortamında** deneyin. Üretim ortamına geçiş için portal üzerinden MKK ile iletişime geçin; duyuru ayrıntı vermiyor.

Kayıttan önce veya kayıt sırasında MKK'ya sorun (duyurudaki telefon: 0212 334 57 00):

- Bireysel ve ticari olmayan başvuru kabul ediliyor mu?
- Duyurudaki "ücretsizdir" ifadesi üretim ortamını da kapsıyor mu?
- Veriler yerel olarak saklanabilir mi, Google Colab'da işlenebilir mi?

Portal sayfası 28.12.2026'da hata verdiği için bu üç nokta **doğrulanamadı**. Anahtarı yalnızca `.env` dosyasına yazın. Yazılımda bağlantının arayüzü hazırdır, ancak koşullar ve alanlar doğrulanana kadar MKK'ya bağlanmaz.

## 4. İzinli dosyayı içe aktarma

1. Panelde **Ayarlar ve Sistem → Veri → Boş şablon klasörü oluştur** düğmesine basın; takvim satırları hazır gelir. Elle yapmak isterseniz [şablon klasörünü](template/) `var\datasets\bist` olarak kopyalayın ve örnek satırları silin.
2. Dosyaları doldurun. CSV veya Parquet olabilir:

   | Dosya | İçerik | Zorunlu mu? |
   |---|---|---|
   | `dataset.toml` | Kaynak, izin ve pazar bilgisi | Evet |
   | `instruments` | Hisse kodları ve geçerlilik tarihleri | Evet |
   | `daily_prices` | Düzeltilmemiş günlük fiyat ve hacim | Evet |
   | `corporate_actions` | Temettü, bedelsiz, bölünme | Model eğitimi ve sanal izleme için evet |
   | `index_membership` | BIST 100 giriş ve çıkışları | Hayır, ama yokluğu sonuçları yanlı yapar |
   | `market_segments`, `price_limits` | Pazar ve fiyat sınırı | Hayır |

3. `dataset.toml` içinde `market = "BIST"`, `is_synthetic = false` yazın ve `authorisation` alanına izni verenle belge tarihini girin. Takvim için şunu ekleyip `trading_calendar.csv` dosyasını silin:

   ```toml
   [builtin_calendar]
   start = 2018-01-01
   end = 2026-12-31
   ```

4. Fiyatlar **ham** olmalı; bölünme ve temettüye göre düzeltilmiş fiyat kullanmayın. Tarih `2026-12-28`, ondalık ayırıcı nokta, boş alan "bilinmiyor" demektir. Ayrıntılı kurallar: [import.md](import.md).
5. Sektörleri `var\paper\sektorler-BIST.csv` dosyasına yazın. Sektörü bilinmeyen hisse alınmaz:

   ```csv
   instrument_id,sector
   THYAO,Ulaştırma
   ```

6. Önce denetleyin, sonra bota tanıtın:

   ```powershell
   .\bot.cmd veri-kontrol var\datasets\bist
   .\bot.cmd veri-al var\datasets\bist
   .\bot.cmd durum
   ```

Bu klasöre her gün yeni satırları eklenmiş dosyayı koyarsanız bot değişikliği kendisi fark eder. Hatalı satırlar düzeltilmez; nedeni kaydedilerek dışarıda bırakılır.
