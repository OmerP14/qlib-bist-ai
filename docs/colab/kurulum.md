# Google Colab kurulum ve kullanım rehberi

Colab, Google'ın tarayıcıda çalışan ücretsiz Python ortamıdır. Bu projede yalnızca **model araştırması** için kullanılır. Ücretli plan gerekmez.

> **Test durumu:**
>
> - Ana defter **gerçek Google Colab'da** kullanıcı tarafından çalıştırıldı: on adım tamamlandı, sentetik veriyle bir Rastgele Orman eğitildi ve JSON olarak indirildi. Bu bilgi kullanıcının beyanıdır.
> - İnen dosya bu bilgisayarda, Colab ekranındaki SHA-256 özetiyle içe aktarıldı ve uydurma fiyatlarla çalıştı (28.12.2026, `random_forest-0da1d38f5f58`).
> - Dokuz ayrı defter yalnızca **yerel** bir ortamda, Colab'ın paket sürümleriyle denendi. Dizi modelleri (LSTM, GRU, Transformer) ve 08. defterdeki hazır dil modelleri hiç çalıştırılmadı.
>
> Sentetik eğitim yalnızca yolun çalıştığını gösterir; **tahmin gücü göstermez**.

## Ne nerede çalışır?

| Bilgisayarınız | Google Colab |
|---|---|
| Veri alma ve doğrulama | Özellik hesaplama |
| Yerel tahmin, sıralama, araştırma sinyalleri | Model eğitimi ve karşılaştırma |
| Risk kontrolü, sanal portföy | İleri yürüyen doğrulama, değerlendirme |
| API anahtarları ve gerçek veriler | Güvenli model dosyası üretme |

Colab sürekli çalışan bir sunucu değildir: oturum boşta kalınca kapanır, ücretsiz planda en çok 12 saat sürer ve GPU garanti edilmez. Oturum kapanınca makinedeki dosyalar silinir.

## Bütün yol, on adımda

| Adım | Nerede? | Nasıl? |
|---|---|---|
| 1. İzinli BIST verisini hazırla | Bilgisayar | Panel → Ayarlar ve Sistem → Veri, **Klasörü denetle** |
| 2. Paketi hazırla | Bilgisayar | `.\bot.cmd colab-paketi`; gerçek veri için [bulut izni](#gerçek-veri) gerekir |
| 3. Temel modelleri eğit | Colab | Ana defter, adım 1 ile 5 arası |
| 4. İleri yürüyen doğrulama | Colab | Model yalnızca kendinden sonraki yıllarda sınanır; test yılları bir kez kullanılır |
| 5. Klasik kurallarla karşılaştır | Colab | Al ve tut, eşit ağırlık, momentum, hareketli ortalama aynı tabloda |
| 6. Maliyetler | Colab | Komisyon, kayma ve takas süresi düşülmüş sonuçlar |
| 7. Güvenli dosya | Colab | Son adım JSON dosyasını ve SHA-256 özetini verir; **özeti ekrandan kopyalayın** |
| 8. İçe aktar | Bilgisayar | [Modeli bilgisayara alma](#modeli-bilgisayara-alma) |
| 9. Araştırma sinyali | Bilgisayar | `signals` komutu; sentetik deneme için panelde **Sentetik veriyle dene** |
| 10. İleriye dönük izleme | Bilgisayar | [Sanal izleme](../paper-trading/kullanim.md): 126 seans, sizin onayınızla başlar |

GPU'nun bulunması gelişmiş modelleri açmak için neden değildir: önce temel modellerin gerçek ve yeterli veride işe yaradığı görülmelidir. Daha önce sonucuna bakılmış yıllara göre ayar yapmayın. İçe aktarılan model sanal portföylere girmez; onlar kendi modellerini eğitir.

## En kısa yol: ana defter

1. **Paketi hazırlayın.** Proje klasöründe PowerShell açın:

   ```powershell
   .\bot.cmd colab-paketi
   ```

   Komut `var\colab\yukle` klasörüne iki dosya koyar: ana defter (`QLIB_AI_BIST_MASTER.ipynb`) ve `qlib-bist-kod.zip`. Pakette yalnızca listelenmiş 39 Python dosyası vardır; anahtar, veri veya Git geçmişi yoktur.

2. **Colab'ı açın:** [colab.research.google.com](https://colab.research.google.com/) adresinde Google hesabınızla oturum açın.
3. **Ana defteri yükleyin:** **Dosya → Not defteri yükle** ile `QLIB_AI_BIST_MASTER.ipynb` dosyasını seçin.
4. **GPU:** İlk denemede gerekmez, CPU seçili kalsın. İsterseniz **Çalışma zamanı → Çalışma zamanı türünü değiştir → T4 GPU → Kaydet**.
5. **Çalıştırın:** **Çalışma zamanı → Tümünü çalıştır**. İlk hücre dosya sorar; `qlib-bist-kod.zip` dosyasını seçin.
6. İsterseniz ilk hücredeki `KOD_SHA256` alanına komutun yazdığı özeti yapıştırın; dosya farklıysa defter durur.

Defter on adımı sırayla yürütür ve her adımda geçen süreyi, boş belleği ve diski yazar. Hiçbir ayarı değiştirmezseniz **sentetik demo** çalışır. GPU varsa algılanır, yoksa CPU kullanılır.

**İlk çalıştırmada yalnızca sentetik veri kullanın.** Twelve Data dosyası, `.env` veya anahtar yüklemeyin; gelişmiş model kutularını kapalı bırakın.

## Ayrı defterler

Adımları tek tek incelemek isterseniz `notebooks\colab` klasöründeki defterleri aynı paketle kullanın. Her defter ayrı bir makinede açılır, bu yüzden paketi her defterde yeniden yüklersiniz. Sentetik veri ve sonuçlar gerektiğinde aynı şekilde yeniden hesaplanır.


| Sıra | Dosya | Ne yapar? | Zorunlu mu? |
|---|---|---|---|
| 1 | [00_environment_setup.ipynb](../../notebooks/colab/00_environment_setup.ipynb) | Makineyi ve tekrarlanabilirliği sınar | Evet |
| 2 | [01_data_import_validation.ipynb](../../notebooks/colab/01_data_import_validation.ipynb) | Veriyi açar ve denetler | Evet |
| 3 | [02_feature_engineering.ipynb](../../notebooks/colab/02_feature_engineering.ipynb) | 28 girdiyi hesaplar, sızıntı testi yapar | Evet |
| 4 | [03_baseline_model_training.ipynb](../../notebooks/colab/03_baseline_model_training.ipynb) | Dört temel model ailesini karşılaştırır | Evet |
| 5 | [04_advanced_model_research.ipynb](../../notebooks/colab/04_advanced_model_research.ipynb) | XGBoost, topluluk, dizi modelleri | Hayır |
| 6 | [05_walk_forward_validation.ipynb](../../notebooks/colab/05_walk_forward_validation.ipynb) | Seçilen modeli yıl yıl sınar | Evet |
| 7 | [06_model_evaluation.ipynb](../../notebooks/colab/06_model_evaluation.ipynb) | Maliyetli simülasyon ve uygunluk raporu | Evet |
| 8 | [07_secure_model_export.ipynb](../../notebooks/colab/07_secure_model_export.ipynb) | Modeli güvenli dosyaya yazar | Modeli almak isterseniz |
| 9 | [08_turkish_nlp_evaluation.ipynb](../../notebooks/colab/08_turkish_nlp_evaluation.ipynb) | Türkçe haber sınıflandırmasını ölçer | Hayır |

## Oturum kesilirse

- 5. defter her yılı ayrı kaydeder. Aynı oturumda hücreyi yeniden çalıştırırsanız kaldığı yerden sürer.
- Ana defterde `KAYDI_INDIR` kutusunu işaretlerseniz ara kayıt (`calisma.zip`) iner. Ayrı defterlerde 5. defterin son hücresi aynı dosyayı indirir. Yeni oturumda veri hücresindeki `VERI` alanında `onceki_oturum` seçip bu dosyayı yükleyin.
- Google Drive'ı bağlamanız gerekmez. Bağlarsanız defterdeki kod Drive'ınızdaki bütün dosyalara erişebilir.

## GPU

Temel modeller GPU kullanmaz; CPU seçili bırakın. GPU yalnızca 04. defterde dizi modellerini veya 08. defterde hazır dil modellerini açarsanız işe yarar: **Çalışma zamanı → Çalışma zamanı türünü değiştir**.

## Gerçek veri

Varsayılan veri **sentetiktir**. Gerçek veri yüklemek için kaynağın **Google sunucularında işlemeye** izin vermesi gerekir:

```powershell
.\bot.cmd colab-paketi --veri VERI_ADI --izin "İzni kim verdi, hangi belgede yazıyor"
```

Veri tek paketin içine girer; ana defterde `VERI` alanını `paketteki` yapın. Ayrı defterler için veri arşivini `.venv\Scripts\python.exe -m qlib_bist.colab data VERI_ADI --permission "..."` ile hazırlayın.

- İzin beyanı olmadan gerçek veri paketlenmez. Beyanınızın doğruluğunu yazılım denetleyemez.
- **Twelve Data verisi her durumda reddedilir.** Koşulları üçüncü taraf bulut hizmetlerinden söz etmiyor. Yazılı izin alırsanız bu kural yeniden değerlendirilir.
- Ayrı defterlerde komutun yazdığı SHA-256 değerini `VERI_SHA256` alanına yapıştırın.
- Ana defter, az sayıda hisse, kısa dönem içeren veya kurumsal işlemleri eksik gerçek veride model eğitmez; gelişmiş modelleri ancak geniş ve endeks üyeliği bilinen veride önerir.

## Modeli bilgisayara alma

1. 07. defterin gösterdiği SHA-256 değerini kopyalayın ve dosyayı indirin.
2. Kontrol ederek içe aktarın:

   ```powershell
   .venv\Scripts\python.exe -m qlib_bist.models import C:\Users\...\Downloads\MODEL.json --sha256 OZET
   ```

3. Yerel veride sıralama alın:

   ```powershell
   .venv\Scripts\python.exe -m qlib_bist.models signals VERI_ADI --horizon 20 --model MODEL_SURUMU
   ```

Model `UNVALIDATED` durumuyla kaydedilir. Bir pazar için eğitilen model başka pazarda kullanılamaz.

## Yüklememeniz gerekenler

- `.env` dosyası, API anahtarları, şifreler
- Deponun tamamı veya `var` klasörü
- Twelve Data fiyatları
- Başkasından gelen `.pkl`, `.joblib`, `.pt` veya `.pth` dosyaları

Defterler hiçbir anahtar istemez. Bir defter anahtar isterse o defter bu projenin değildir.

## Sık karşılaşılan sorunlar

| Mesaj | Çözüm |
|---|---|
| "Tam olarak bir dosya seçin" | Hücreyi yeniden çalıştırıp yalnızca zip dosyasını seçin |
| "SHA-256 uyuşmuyor" | Kodu yeniden paketleyin, yeni özeti yapıştırın |
| "Eksik paketler" | Çalışma zamanı türünde en güncel sürümü seçin |
| "sonuçlar tekrarlanamıyor" | Bu ortamın sonuçlarını kullanmayın, yeni oturum açın |
| Oturum bağlantısı kesildi | Yeniden bağlanıp ilk hücreden başlayın |

Colab'ın sınırları: [resmî sık sorulan sorular](https://research.google.com/colaboratory/faq.html).
