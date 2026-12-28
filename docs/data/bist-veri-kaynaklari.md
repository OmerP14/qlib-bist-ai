# BIST veri kaynakları: araştırma sonucu ve yapılacaklar

Araştırma tarihi: 28.12.2026. Yalnızca herkese açık sayfalar okundu. Hesap açılmadı, ödeme yapılmadı, fiyat verisi indirilmedi. Koşullar hukukçu olmayan biri tarafından özetlendi. "Doğrulanmadı", birincil kaynağın okunamadığı anlamına gelir.

## Sonuç

**Ücretsiz, otomatik indirmeye ve saklamaya açıkça izin veren bir BIST günlük fiyat kaynağı bulunamadı.** Bu yüzden BIST verisi toplanmadı. Yazılım, izinli dosyaları içe aktarmaya hazır.

| İhtiyaç | En iyi yol | Maliyet | Durum |
|---|---|---|---|
| Günlük fiyat ve hacim | Borsa İstanbul'dan yazılı izin; olmazsa DataStore | İzin: ücretsiz. DataStore: ücretli | Sizin başvurunuz gerekli |
| BIST 100 üyelik geçmişi | Borsa İstanbul endeks duyuruları (2013'ten beri), aynı izinle | Ücretsiz | İzin gerekli |
| Tatil günleri | Borsa İstanbul'un resmî tabloları | Ücretsiz | **Hazır:** 2018–2027 yazılımda |
| Bilançolar ve KAP bildirimleri | MKK API Portal | Duyuruda ücretsiz | Hesap ve onay gerekli |
| Faiz, kur, enflasyon | TCMB EVDS | Ücretsiz | Koşullar uygun; anahtar gerekli |

## Kaynakların karşılaştırması

| Kaynak | Kapsam | Otomatik erişim | Yerel saklama | Bulutta (Colab) işleme | Fiyat | Yeniden dağıtım |
|---|---|---|---|---|---|---|
| Borsa İstanbul sitesi | Günlük bültenler (2011'den beri), endeks duyuruları | Yazılı izin gerekli | Yazılı izin gerekli | Belirtilmemiş | Görüntüleme ücretsiz | İzinsiz yasak |
| Borsa İstanbul DataStore | Tarihsel gün sonu verisi; ürün listesi yalnızca tarayıcıda görünüyor | Doğrulanmadı | Taahhütname koşullarına bağlı, doğrulanmadı | Doğrulanmadı | Aşağıya bakın | Doğrulanmadı |
| MKK API Portal (KAP) | 12 KAP veri hizmeti | Evet, API anahtarıyla | Doğrulanmadı | Doğrulanmadı | Duyuruda "ücretsizdir" | Doğrulanmadı |
| KAP sitesi | Tüm bildirimler | Hayır | Yazılı izin gerekli | Belirtilmemiş | Görüntüleme ücretsiz | İzinsiz yasak |
| Aracı kurumdan dışa aktarım | Kuruma göre değişir | Hayır, elle | Belirsiz | İzin yok | Hesap sahibine genelde ücretsiz | Yasak |
| TCMB EVDS | Makro seriler | Evet, web servisi | Yasaklanmamış | Yasaklanmamış | Ücretsiz | Kaynak göstererek serbest; ek ücret alınamaz |
| Twelve Data | BIST yalnızca Grow planında | Evet | Evet, iç kullanım | **Belirtilmemiş; yüklenmiyor** | Ayda 29 USD | Ayrı anlaşma |
| Yahoo Finance | BIST hisseleri (`.IS`) | Önceden izin gerekli | Belirtilmemiş | Belirtilmemiş | Ücretsiz | Yasak |
| Mostly Right veri seti | Fiyatlar ve KAP bilançoları, 2016'dan beri | Evet, hesapla | Açık bir madde bulunamadı | Belirtilmemiş | Kısıtlı ücretsiz kota | Yasak |
| Mendeley Data `pwj54b5f2z` | 460 şirketin **yıllık** bilançosu, 2014–2025 | Elle indirilir | CC BY 4.0 | CC BY 4.0 | Ücretsiz | CC BY 4.0 |
| Kaggle veri setleri | Değişken | Değişken | Lisans etiketi var | Değişken | Ücretsiz | Yükleyenin hakkı doğrulanamıyor |

Borsadan çıkan şirketleri, sembol değişikliklerini, sermaye artırımlarını ve temettüleri birlikte veren, izni net ve ücretsiz bir kaynak bulunamadı.

### Dikkat edilmesi gerekenler

- **DataStore fiyatı:** Bir arama sonucu, akademik olmayan gün sonu pay verisi için **bir aylık veri başına 50 TL** ve beş yıldan eski veride akademik başvurulara ücretsiz erişim gösterdi. Okuduğum sayfada bu tablo yoktu ve tarihi bilinmiyor. Fiyat hâlâ geçerliyse 10 yıllık veri yaklaşık 6.000 TL tutar.
- **Akademik başvuru:** Borsa İstanbul'un dilekçe örneği, akademik veya öğrenci kimliği ile bölüm başkanı ya da dekan imzası istiyor. Mezun olduysanız ve bir kuruma bağlı değilseniz büyük olasılıkla bu yolu kullanamazsınız.
- **Mostly Right:** Yayıncı, verinin üçüncü taraflardan derlendiğini söylüyor; fiyatların asıl kaynağını belirtmiyor. Satıcının izni, Borsa İstanbul'un hakkının yerine geçmez. Önerilmiyor.
- **Mendeley seti:** Yazar, verinin İş Yatırım'dan alındığını belirtiyor; o sitenin koşulları kopyalamayı yasaklıyor. Raporların **yayım tarihi de yok**, bu yüzden geriye dönük testte geleceği sızdırır. Ayrıca banka ve holdingler kapsam dışı. Model eğitimi için uygun değil.

## Önerilen yol

1. **Önce Borsa İstanbul'dan yazılı izin isteyin.** Ücretsizdir; hem fiyatları hem endeks üyeliğini çözer. Hazır metin [başvuru rehberinde](bist-basvuru-rehberi.md).
2. Yanıtı beklerken tarayıcıda [DataStore](https://datastore.borsaistanbul.com/) hesabı açmadan ürün listesine ve fiyatlara bakın. Satın almadan önce taahhütnamedeki saklama ve bulut maddelerini okuyun.
3. [MKK API Portal](https://apiportal.mkk.com.tr/) hesabı açıp kullanım koşullarını okuyun. Bireysel başvuru kabul edilip edilmediğini sorun.
4. EVDS'den ücretsiz anahtar alın. Anahtarı yalnızca `.env` dosyasına yazın. Yazılımda EVDS bağlantısı henüz yok.

Gönderime hazır e-posta, istenecek veri listesi, DataStore ve MKK adımları ile içe aktarma: **[başvuru rehberi](bist-basvuru-rehberi.md)**.

## Sözleşme ne diyor?

28.12.2026'da Borsa İstanbul'un herkese açık [Veri Dağıtım Sözleşmesi](https://www.borsaistanbul.com/veriler/veri-yayini/borsa-istanbul-veri-dagitim-sozlesmesi) (sürüm 21.a, 01.01.2026) ve ekleri okundu. Bu bir hukuki görüş değildir.

| Madde | İçerik | Projeye etkisi |
|---|---|---|
| 2.7 | Dağıtıcı bir **tüzel kişidir** | Birey olarak bu sözleşmeyi dağıtıcı sıfatıyla imzalayamazsınız |
| Ek-1, 6.2 | Gerçek kişi abone veriyi "sadece kendi kişisel kullanımına yönelik olarak" kullanabilir ve üçüncü taraflara dağıtamaz | Kişisel kullanım tanınıyor; kapsamı yazmıyor |
| 3.4 | Kullanma hakkı izleme, işleme, türetme ve saklamayla sınırlıdır | Lehinize okunabilir, ama maddenin konusu dağıtıcının hakkıdır |
| 2.13 | Gösterimsiz kullanım örnekleri arasında "Yatırım Analiz Hizmetleri" ve algoritmik sistemler var | Botun analizi buna girebilir |
| Ek-1, 8.1–8.3 | Türetilmiş veri ve gösterimsiz kullanım dağıtıcılara tanınır; imza ve onay ister. Kapsama Borsa İstanbul karar verir | Yazılı yanıt gerekir |

Bulutta işleme hiç geçmiyor.

## Aracı kurumdan indirdiğiniz veri kullanılabilir mi?

| Kullanım | Sonuç |
|---|---|
| Ekranda görmek, kişisel not | Kişisel kullanım; aracı kurumunuzun sözleşmesi de geçerlidir |
| Bu projede saklamak, simülasyon ve model | **Belirsiz: yazılı yanıt gelmeden yapmayın** |
| Google Colab'a yüklemek | **Hayır.** Google üçüncü taraftır, izin yazmıyor |
| Başkasına vermek veya yayımlamak | **Hayır** (Ek-1, 6.2) |

Aracı kurumunuza da sorun: "Dışa aktardığım geçmiş fiyatları kendi bilgisayarımda saklayıp kendi yazılımımla analiz edebilir miyim?" Yanıtı yazılı alın. Banka ve aracı kurumların abonelik sözleşmeleri okunamadı; kurallar kurumdan kuruma değişebilir. Hesap şifrenizi hiçbir yazılıma vermeyin.

## İzin geldikten sonra

1. İzin metnini saklayın ve bu belgeye kaydedin.
2. Dosyaları [içe aktarma rehberindeki](import.md) biçime getirin; `authorisation` alanına izni yazın.
3. Tatil takvimi için `builtin_calendar` kullanabilirsiniz (2018–2027).
4. Colab için ayrıca bulut izni gerekir: [Colab rehberi](../colab/kurulum.md).

## Kaynaklar

- Borsa İstanbul: [tarihsel veri](https://www.borsaistanbul.com/veriler/gecmise-donuk-veri-satisi), [DataStore](https://datastore.borsaistanbul.com/), [telif bildirimi](https://www.borsaistanbul.com/telif-hakki-ve-cekince-ihbari), [tatil tabloları](https://borsaistanbul.com/resmi-tatil-gunleri), [veri dilekçesi örneği](https://www.borsaistanbul.com/files/Veri_Talebi_icin_Dilekce_ve_Taahhutname_Ornegi-NG_ub_%285%29%282%29.doc)
- KAP ve MKK: [API Portal duyurusu](https://www.mkk.com.tr/haberler/mkk-api-portal-yayinda), [API Portal](https://apiportal.mkk.com.tr/)
- TCMB: [EVDS kullanım koşulları](https://evds3.tcmb.gov.tr/igmevdsms-dis/documents/showDocument?docId=19), madde 3 ve 5
- Diğer: [Twelve Data koşulları](https://twelvedata.com/terms) (2.2, 2.3), [Mostly Right koşulları](https://mostlyright.md/terms/), [Mendeley Data](https://doi.org/10.17632/pwj54b5f2z.1)
- Şubat 2023 kapanışı: [Medyascope](https://medyascope.tv/2023/02/08/borsa-istanbulda-islemler-durduruldu/), [Cumhuriyet](https://www.cumhuriyet.com.tr/ekonomi/depremin-3uncu-gununde-kapanan-borsada-islemler-5-gun-sonra-basladi-2051981)
- Ayrıntılı karşılaştırma (İngilizce): [providers.md](providers.md)
