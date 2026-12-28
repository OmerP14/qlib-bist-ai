# BIST verisi için başvuru rehberi

Son kontrol: 28.12.2026. Hangi kaynağın neden seçildiği [kaynak raporunda](bist-veri-kaynaklari.md) anlatılır. Bu sayfa yalnızca yapılacakları listeler.

**Şu anki durum: `DATA_UNAVAILABLE`.** İzinli BIST fiyatı kaydedilene kadar bot BIST için işlem yapmaz. Yerine ABD verisi kullanılmaz.

## 1. Borsa İstanbul'a gönderilecek e-posta

Resmî [sık sorulan sorular](https://www.borsaistanbul.com/sss/veri-dagitim-ve-endeks-lisanslama) sayfası, veri ve endeks soruları için **vyk-marketing@borsaistanbul.com** adresini veriyor. Aynı sayfa, verinin "Gösterimsiz Kullanımı" için doğrudan Borsa İstanbul ile Veri Dağıtım Sözleşmesi imzalanması gerektiğini söylüyor. Yazılımın veriyi kendisinin işlemesi bu tanıma girebilir; bu yüzden metin bunu açıkça soruyor.

Köşeli parantezleri doldurup gönderin:

> **Konu:** Kişisel ve ticari olmayan araştırma için veri kullanım izni talebi
>
> Merhaba,
>
> Yalnızca kendi bilgisayarımda çalışan, kişisel ve ticari olmayan bir araştırma projesi geliştiriyorum. Proje, gün sonu verileriyle istatistiksel modelleri inceliyor ve sanal parayla simülasyon yapıyor. Gerçek emir iletilmiyor, üçüncü kişilere hizmet, sinyal veya veri sunulmuyor.
>
> Aşağıdaki kullanımlar için yazılı izninizi rica ediyorum:
>
> 1. Ekteki listede yer alan verilerin kişisel araştırma amacıyla kullanılması
> 2. Bu verilerin sitenizden veya göstereceğiniz bir kanaldan, düşük hızda ve günde bir kez **otomatik olarak indirilmesi**
> 3. Verilerin kendi bilgisayarımda **süresiz saklanması**
> 4. Aynı verilerin yalnızca bana ait bir **Google Colab** oturumunda, yani Google sunucularında, geçici olarak işlenmesi
>
> Ayrıca şu konularda bilgi rica ediyorum:
>
> - Bu kullanım "Gösterimsiz Kullanım" sayılır mı? Sayılırsa kişisel ve ticari olmayan araştırma için sözleşmesiz veya ücretsiz bir yol var mı?
> - Verilerden hesaplanan göstergeleri ve model sonuçlarını kendi bilgisayarımda saklamam "türetilmiş veri" kapsamına girer mi?
> - Bu izin verilemiyorsa DataStore üzerinden bireysel olarak hangi ürünleri, hangi fiyat ve taahhütname koşullarıyla alabilirim? DataStore verileri için otomatik işleme, saklama ve bulutta işleme koşulları nelerdir?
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

Portal sayfası 28.12.2026'da hata verdiği için bu üç nokta **doğrulanamadı**. Anahtarı yalnızca `.env` dosyasına yazın. Yazılımda MKK bağlantısı henüz yoktur (Faz 8).

## 4. İzinli dosyayı içe aktarma

1. [Şablon klasörünü](template/) `var\datasets\bist` olarak kopyalayın ve örnek satırları silin.
2. Dosyaları doldurun. CSV veya Parquet olabilir:

   | Dosya | İçerik | Zorunlu mu? |
   |---|---|---|
   | `dataset.toml` | Kaynak, izin ve pazar bilgisi | Evet |
   | `instruments` | Hisse kodları ve geçerlilik tarihleri | Evet |
   | `daily_prices` | Düzeltilmemiş günlük fiyat ve hacim | Evet |
   | `corporate_actions` | Temettü, bedelsiz, bölünme | Hayır, ama yokluğu yanlış zarar gösterir |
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

6. Bota tanıtın:

   ```powershell
   .\bot.cmd veri-al var\datasets\bist
   .\bot.cmd durum
   ```

Bu klasöre her gün yeni satırları eklenmiş dosyayı koyarsanız bot değişikliği kendisi fark eder. Hatalı satırlar düzeltilmez; nedeni kaydedilerek dışarıda bırakılır.
