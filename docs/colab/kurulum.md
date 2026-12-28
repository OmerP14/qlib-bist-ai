# Google Colab kurulum ve kullanım rehberi

Colab, Google'ın tarayıcıda çalışan ücretsiz Python ortamıdır. Bu projede yalnızca **model araştırması** için kullanılır. Ücretli plan gerekmez.

> **Test durumu:** On defter, 28.12.2026'da Colab'ın yayımladığı paket sürümleriyle **yerel bir Windows ortamında**, sentetik veriyle baştan sona çalıştırıldı. **Gerçek Google Colab'da henüz çalıştırılmadı.** Dosya yükleme ve indirme pencereleri ile dizi modelleri (LSTM, GRU, Transformer) ve 08. defterdeki hazır dil modelleri hiç denenmedi.

## Ne nerede çalışır?

| Bilgisayarınız | Google Colab |
|---|---|
| Veri alma ve doğrulama | Özellik hesaplama |
| Yerel tahmin, sıralama, araştırma sinyalleri | Model eğitimi ve karşılaştırma |
| Risk kontrolü, sanal portföy | İleri yürüyen doğrulama, değerlendirme |
| API anahtarları ve gerçek veriler | Güvenli model dosyası üretme |

Colab sürekli çalışan bir sunucu değildir: oturum boşta kalınca kapanır, ücretsiz planda en çok 12 saat sürer ve GPU garanti edilmez. Oturum kapanınca makinedeki dosyalar silinir.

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
- Ana defter, az sayıda hisse veya kısa dönem içeren veride model eğitmez; gelişmiş modelleri ancak geniş ve endeks üyeliği bilinen veride önerir.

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
