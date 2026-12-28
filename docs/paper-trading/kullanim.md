# Sanal portföy botu: kullanım rehberi

Bot, günde bir kez, piyasa kapandıktan sonra çalışır: fiyatları alır, denetler, altı ayrı sanal portföy için emir önerir, her emri risk kurallarından geçirir ve ertesi seansın **açılış fiyatıyla** gerçekleşmiş sayar.

**Gerçek para, gerçek emir ve aracı kurum bağlantısı yoktur.** Sonuçlar simülasyondur, yatırım tavsiyesi değildir.

Komut yazmak istemiyorsanız [paneli](../panel/kullanim.md) kullanabilirsiniz; aynı kayıtlarla çalışır.

Yeni başlıyorsanız önce [başlangıç rehberi](../baslangic.md).

Bütün komutlar proje klasöründe, PowerShell içinde yazılır. Python bilmeniz gerekmez.

## İlk deneme (internet ve veri gerekmez)

```powershell
.\bot.cmd demo
.\bot.cmd rapor --demo
```

Demo uydurma fiyatlar kullanır. Kazanç veya kayıp görmeniz hiçbir şey ifade etmez.

## Veri bağlama

**BIST:** Şu an izinli fiyat kaynağı yok; durum `DATA_UNAVAILABLE`. Yapılacaklar: [başvuru rehberi](../data/bist-basvuru-rehberi.md).

**ABD (ikincil, isteğe bağlı):** `.env` dosyanızdaki ücretsiz Twelve Data anahtarı kullanılır.

```powershell
.\bot.cmd veri-al var\datasets\us-77
```

Sektörü bilinmeyen hisse alınmaz. Sektörler `var\paper\sektorler-US.csv` ve `var\paper\sektorler-BIST.csv` dosyalarından okunur (`instrument_id,sector`).

Bir klasörü içe aktarmadan denetlemek için: `.\bot.cmd veri-kontrol KLASOR`.

## İzlemeyi başlatma

Veri gelince portföyler **kendiliğinden açılmaz**. Siz başlatırsınız:

```powershell
.\bot.cmd izlemeyi-baslat BIST
```

Komut veriyi denetler ve `ONAYLIYORUM` ister. Şunlardan biri eksikse başlamaz: gerçek ve güncel veri, 20 hisse, 1023 seans, kurumsal işlemler, hisselerin %80'inin sektörü. Onaydan sonra altı portföy açılır ve 126 seanslık sayaç işler.

- Yalnızca ertesi açılıştan önce işlenen gerçek seanslar sayılır. Kaçırılan seans ayrıca gösterilir.
- Demo ve geçmiş veri tekrarları hiç sayılmaz.

## Günlük kullanım

```powershell
.\bot.cmd baslat
```

Pencereyi açık bırakın. Bot kendi zamanını borsanın saatine göre hesaplar; bilgisayarınızın saat dilimi önemli değildir.

| Pazar | Veri bekleme saati (Türkiye) | Ertesi açılış (Türkiye) |
|---|---|---|
| BIST | 19:30 | 10:00 |
| ABD | 07:30 yazın, 08:30 kışın | 16:30 yazın, 17:30 kışın |

Emir verebilmesi için botun bu iki saat arasında çalışması gerekir. Veri gecikirse 30 dakikada bir, en çok 8 kez dener.

Pencereyi sürekli açık tutmak istemezseniz günde bir kez şunu çalıştırın:

```powershell
.\bot.cmd calistir
```

Durdurmak için `Ctrl+C` veya başka bir pencerede:

```powershell
.\bot.cmd durdur
```

## Komutlar

| Amaç | Komut |
|---|---|
| Durum | `.\bot.cmd durum` |
| Nakit ve portföy değeri | `.\bot.cmd bakiye` |
| Açık pozisyonlar | `.\bot.cmd pozisyonlar` |
| Önerilen emirler | `.\bot.cmd emirler` |
| Reddedilen emirler ve nedenleri | `.\bot.cmd reddedilenler` |
| Gerçekleşen sanal işlemler | `.\bot.cmd islemler` |
| Risk olayları | `.\bot.cmd risk` |
| Strateji sürümleri ve model durumu | `.\bot.cmd modeller` |
| Uzun dönem izleme sonuçları | `.\bot.cmd degerlendirme` |
| Günlük rapor | `.\bot.cmd rapor` |
| Haftalık, aylık rapor | `.\bot.cmd rapor --haftalik`, `.\bot.cmd rapor --aylik` |
| Veriyi şimdi güncelle | `.\bot.cmd veri-guncelle` |
| Kayıtları denetle | `.\bot.cmd dogrula` |
| Yedek al | `.\bot.cmd yedekle` |
| Colab paketi | `.\bot.cmd colab-paketi` |
| Hisse raporu, haberler | [Haber rehberi](haberler.md) |
| Telefon bildirimi | [Telegram rehberi](telegram.md) |
| Tüm komutlar | `.\bot.cmd yardim` |

Çoğu komuta `--pazar BIST` veya `--pazar US` ekleyebilirsiniz. Raporlar `var\paper\raporlar` klasörüne de yazılır.

## Altı portföy

Her birinin nakdi, pozisyonları ve geçmişi ayrıdır. BIST portföyleri 100.000 TRY, ABD portföyleri 10.000 USD ile başlar; iki para birimi toplanmaz.

| Portföy | Kural | Karar sıklığı |
|---|---|---|
| Al ve tut | En çok işlem gören 25 hisse, eşit pay | Bir kez |
| Eşit ağırlık | Aynı kural, yeniden dengelenir | 21 seans |
| Momentum | Son 12 ayın ilk 11 ayında en çok yükselen 10 hisse | 21 seans |
| Hareketli ortalama | En çok işlem gören 25 hisseden 200 günlük ortalamanın üstünde olanlar | 21 seans |
| Rastgele Orman | Modelin en üste koyduğu 10 hisse | 20 seans |
| Ridge | Modelin en üste koyduğu 10 hisse | 20 seans |

Son ikisi **UNVALIDATED**, yani doğrulanmamıştır. Bot en çok kazananı seçmez ve portföyler arasında geçiş yapmaz. Model için en az 20 hisse ve 750 seans gerekir; daha az veride bu iki portföy açılmaz.

## Acil durdurma

```powershell
.\bot.cmd acil-durdur --neden "Kontrol etmek istiyorum"
```

Bekleyen emirler iptal edilir, yeni emir verilmez, **pozisyonlar satılmaz**. Durdurma bilgisayar kapansa da sürer. Zirveden düşüş sınırı (%15) aşılırsa portföy kendiliğinden durur.

Kaldırmak için nedeni yazıp sorulduğunda `ONAYLIYORUM` girmeniz gerekir:

```powershell
.\bot.cmd durdurmayi-kaldir --neden "İnceledim"
.\bot.cmd durdurmayi-kaldir --portfoy 3 --neden "İnceledim"
```

Düşüş sınırı hâlâ aşılıyorsa portföy yeniden durur. O durumda yeni sürüm başlatın.

## Bot "bekleniyor" diyorsa

- **Açıklanamayan fiyat değişimi:** Büyük olasılıkla kayıtlı olmayan bir bölünme veya bedelsiz vardır. Veri klasöründeki `corporate_actions` dosyasına ekleyip `.\bot.cmd calistir` yazın. Değişim gerçekse onaylayın:

  ```powershell
  .\bot.cmd veri-onayla US 2027-01-15 NVDA --neden "Bilanço sonrası gerçek düşüş"
  ```

- **Seansın fiyatları eksik:** Veri kaynağını bekleyin. Hiç gelmeyecekse hisse adını yazmadan aynı komutla seansı onaylayın; fiyatı olmayan hisselerde işlem yapılmaz.

Onay fiyatı değiştirmez, yalnızca incelediğinizi kaydeder.

## Ayarları değiştirme

`var\paper\ayarlar.toml` dosyası oluşturun. Yazmadığınız ayar varsayılan kalır:

```toml
[BIST]
baslangic_sermayesi = 100000
komisyon = 0.00205          # varsayım; aracı kurumunuzun oranını yazın
kayma = 0.0005
temel_filtre = "yok"        # veya "pozitif_kar"
otomatik_guncelleme = true
etkin = true

[BIST.risk]
profil = "balanced"         # conservative, balanced, aggressive_research
azami_hisse = 0.10
azami_sektor = 0.30
asgari_nakit = 0.10
azami_gunluk_kayip = 0.03
azami_dusus = 0.15
azami_emir = 0.10
azami_gunluk_islem = 0.40
azami_hacim_payi = 0.01
```

Çalışan portföyler bu dosyadan etkilenmez, çünkü ayarları dondurulmuştur. Yeni ayarla **sıfırdan** başlatmak için:

```powershell
.\bot.cmd yeni-surum BIST momentum
```

Eski sürümün kayıtları saklanır, izleme süresi yeniden başlar.

`temel_filtre = "pozitif_kar"`, yayımlanmış net kârı pozitif olmayan veya bilinmeyen hisseyi almaz. Bilanço dosyası `var\paper\bilanco-BIST.csv` olarak konur; biçimi [fundamentals.md](../data/fundamentals.md) belgesindedir.

## Yedek ve geri yükleme

Bot her günlük rapordan önce yedek alır ve pazar başına son 10 tanesini saklar (`var\paper\yedekler`).

```powershell
.\bot.cmd durdur
.\bot.cmd geri-yukle var\paper\yedekler\DOSYA.db
```

Mevcut dosya silinmez, yeni adla saklanır. Etkin bir acil durdurma geri yüklemeyle kalkmaz.

## Bilgisayar açılınca başlatma (isteğe bağlı)

Bot Windows ayarlarını değiştirmez ve görev oluşturmaz. İsterseniz kendiniz yapabilirsiniz; yönetici yetkisi gerekmez:

1. `Win + R` tuşlarına basın, `shell:startup` yazın.
2. Açılan klasörde sağ tıklayın: **Yeni → Kısayol**.
3. Konum olarak `bot.cmd` dosyasının tam yolunu tırnak içinde yazın ve sonuna ` baslat` ekleyin: `"C:\...\qlib-bist-ai\bot.cmd" baslat`

Vazgeçmek için kısayolu silin. Bilgisayar uykudayken bot çalışmaz.

## Bilmeniz gereken sınırlar

- **Risk günde bir kez ölçülür.** Gün içindeki düşüş görülmez; ertesi açılış sınırın çok altında olabilir. %15 sınırı, en fazla %15 kaybedileceği anlamına gelmez.
- Kaçırılan seanslar sonradan değerlenir, ama o günler için geriye dönük emir verilmez.
- İşlem görmeyen hisse son fiyatıyla tutulur ve uydurma fiyatla satılmaz. O sürede portföy yeni alım yapmaz. Borsadan çıkan hisse için otomatik çözüm yoktur.
- Birleşme ve bölünerek ayrılma (demerger) desteklenmez; veri setinde varsa o pazar durur.
- Küçük sermayede pahalı hisseler alınamayabilir, çünkü yalnızca tam adet alınır.
- Endeks üyeliği geçmişi ve temettü verisi yoksa rapor bunu yazar. Böyle sonuçlar bir stratejinin gerçek başarısını göstermez.
- Tatil takvimi 31.12.2027'de biter; sonrasında bot tahmin etmez, durur.
- Doğrulama için en az 126 seans izleme gerekir. Bu süre dolmadan karar vermeyin.
