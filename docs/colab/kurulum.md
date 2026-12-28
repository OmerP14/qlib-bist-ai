# Google Colab kurulum ve kullanım rehberi

Colab, Google'ın tarayıcıda çalışan ücretsiz Python ortamıdır. Bu projede yalnızca **model araştırması** için kullanılır. Ücretli plan gerekmez.

> **Test durumu:** Sekiz defter, 28.12.2026'da Colab'ın yayımladığı paket sürümleriyle **yerel bir Windows ortamında**, sentetik veriyle baştan sona çalıştırıldı. **Gerçek Google Colab'da henüz çalıştırılmadı.** Dosya yükleme ve indirme pencereleri ile dizi modelleri (LSTM, GRU, Transformer) hiç denenmedi.

## Ne nerede çalışır?

| Bilgisayarınız | Google Colab |
|---|---|
| Veri alma ve doğrulama | Özellik hesaplama |
| Yerel tahmin, sıralama, araştırma sinyalleri | Model eğitimi ve karşılaştırma |
| Risk kontrolü, sanal portföy | İleri yürüyen doğrulama, değerlendirme |
| API anahtarları ve gerçek veriler | Güvenli model dosyası üretme |

Colab sürekli çalışan bir sunucu değildir: oturum boşta kalınca kapanır, ücretsiz planda en çok 12 saat sürer ve GPU garanti edilmez. Oturum kapanınca makinedeki dosyalar silinir.

## İlk kullanım

1. **Kodu paketleyin.** Proje klasöründe PowerShell açın:

   ```powershell
   .venv\Scripts\python.exe -m qlib_bist.colab code
   ```

   Komut `var\colab\qlib-bist-kod.zip` dosyasını oluşturur ve SHA-256 özetini yazar. Pakette yalnızca listelenmiş 32 Python dosyası vardır; anahtar, veri veya Git geçmişi yoktur.

2. **Colab'ı açın:** [colab.research.google.com](https://colab.research.google.com/) adresinde Google hesabınızla oturum açın.
3. **Defteri yükleyin:** **Dosya → Not defteri yükle** ile `notebooks\colab\00_environment_setup.ipynb` dosyasını seçin.
4. **Çalıştırın:** **Çalışma zamanı → Tümünü çalıştır**. İlk hücre dosya sorar; `var\colab\qlib-bist-kod.zip` dosyasını seçin.
5. İsterseniz ilk hücredeki `KOD_SHA256` alanına 1. adımdaki özeti yapıştırın; dosya farklıysa defter durur.
6. Son satırda "Ortam hazır" yazıyorsa sıradaki deftere geçin.

Her defter ayrı bir makinede açılır, bu yüzden kod paketini her defterde yeniden yüklersiniz. Sentetik veri ve sonuçlar gerektiğinde aynı şekilde yeniden hesaplanır.

## Çalıştırma sırası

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

## Oturum kesilirse

- 5. defter her yılı ayrı kaydeder. Aynı oturumda hücreyi yeniden çalıştırırsanız kaldığı yerden sürer.
- Uzun çalışmalarda defterin sonundaki hücreyle `calisma.zip` dosyasını indirin. Yeni oturumda **2. ADIM**'da `onceki_oturum` seçip bu dosyayı yükleyin.
- Google Drive'ı bağlamanız gerekmez. Bağlarsanız defterdeki kod Drive'ınızdaki bütün dosyalara erişebilir.

## GPU

Temel modeller GPU kullanmaz; CPU seçili bırakın. GPU yalnızca 04. defterde dizi modellerini açarsanız işe yarar: **Çalışma zamanı → Çalışma zamanı türünü değiştir**.

## Gerçek veri

Varsayılan veri **sentetiktir**. Gerçek veri yüklemek için kaynağın **Google sunucularında işlemeye** izin vermesi gerekir:

```powershell
.venv\Scripts\python.exe -m qlib_bist.colab data VERI_ADI --permission "İzni kim verdi, hangi belgede yazıyor"
```

- İzin beyanı olmadan gerçek veri paketlenmez. Beyanınızın doğruluğunu yazılım denetleyemez.
- **Twelve Data verisi her durumda reddedilir.** Koşulları üçüncü taraf bulut hizmetlerinden söz etmiyor. Yazılı izin alırsanız bu kural yeniden değerlendirilir.
- Komutun yazdığı SHA-256 değerini defterdeki `VERI_SHA256` alanına yapıştırın.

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
