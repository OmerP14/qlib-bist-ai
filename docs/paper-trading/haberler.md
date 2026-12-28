# Haberler, bildirimler ve hisse raporu

Bot haberleri toplar, şirketlerle eşleştirir ve sınıflandırır. **Haberler hiçbir portföyün kararını değiştirmez.** Ücretli yapay zekâ servisi kullanılmaz; her şey bilgisayarınızda çalışır.

## Hemen deneyin (uydurma veri)

```powershell
.\bot.cmd demo
.\bot.cmd sirket-analiz SYN005 --demo
.\bot.cmd haberler --demo
```

## Komutlar

| İstediğiniz | Komut |
|---|---|
| Kaynakların durumu | `.\bot.cmd haber-durum` |
| Kaynakları şimdi oku | `.\bot.cmd haber-guncelle` |
| Son haberler | `.\bot.cmd haberler --gun 30` |
| Bir hissenin haberleri | `.\bot.cmd haberler --hisse THYAO` |
| Duygu dağılımı | `.\bot.cmd duygu-raporu` |
| Kuralların ölçülen başarısı | `.\bot.cmd duygu-raporu --olcum` |
| Hisse raporu | `.\bot.cmd sirket-analiz THYAO` |

## Merkez Bankası duyurularını açma

TCMB'nin resmî beslemesi ücretsizdir ve koşulları kaynak göstererek kullanıma izin verir. `var\paper\ayarlar.toml` dosyasına ekleyin:

```toml
[haber]
tcmb = true
dakika = 60      # en az 30
```

Bot çalışırken saatte bir okur. Ticari kullanım için TCMB'nin yazılı izni gerekir.

## Başka bir besleme (RSS) ekleme

Önce yayıncının kullanım koşullarını okuyun. Otomatik okumaya ve saklamaya izin veren cümleyi `izin` alanına yazın:

```toml
[[haber.rss]]
ad = "Yayıncı adı"
adres = "https://..."
izin = "Koşullardaki izin cümlesi"
kontrol = 2026-12-28     # koşulları okuduğunuz gün
```

Haber sitelerinin çoğu RSS'i yalnızca okuyucular için sunar; emin değilseniz eklemeyin. KAP, MKK ve Borsa İstanbul adresleri yazılı izin gerektiği için kabul edilmez.

## Elinizdeki haberleri içe aktarma

CSV dosyası (Excel'de "CSV UTF-8") hazırlayın. Zorunlu sütunlar `tarih` ve `baslik`:

```csv
tarih;baslik;metin;kod;adres
2026-12-28 09:30;Örnek başlık;Açıklama;THYAO;https://...
```

```powershell
.\bot.cmd haber-al haberler.csv --kaynak "Kendi notlarım" --izin "Kendi yazdığım özetler"
```

Saat yazmazsanız haber o günün sonunda yayımlanmış sayılır. Hatalı satırlar nedeniyle birlikte dışarıda bırakılır.

## KAP

KAP bağlantısı henüz yok, çünkü MKK API Portal'ın bireysel kullanım koşulları doğrulanamadı. Hesap açma adımları [başvuru rehberinde](../data/bist-basvuru-rehberi.md). Arayüz hazır ve uydurma bildirimlerle sınandı.

## Şirket adları

Bilinen 32 büyük şirketin adı hazır gelir. Eksikleri `var\paper\sirketler-BIST.csv` dosyasına yazın:

```csv
instrument_id,names
THYAO,Türk Hava Yolları|THY
```

## Sonuçları okuma

| Sonuç | Anlamı |
|---|---|
| `INSUFFICIENT_DATA` | Fiyat yok, eksik veya şüpheli |
| `NO_SIGNAL` | Çalışan model yok ya da modeller farklı söylüyor |
| `BUY`, `HOLD`, `SELL` | Çalışan bütün modeller aynı sınıfı verdi. **Araştırma çıktısıdır, öneri değildir** |

- Şu an BIST fiyat verisi olmadığı için gerçek BIST hisselerinde sonuç hep `INSUFFICIENT_DATA` olur.
- Sınıflandırma kurallara dayanır ve yanılır. Uydurma 55 cümlede olay sınıfı %87, duygu %69 doğru çıktı. Gerçek haberlerdeki başarı ölçülmedi. En sık hata, olumlu veya olumsuz haberi nötr saymaktır.

Ayrıntılar: [news.md](../research/news.md).
