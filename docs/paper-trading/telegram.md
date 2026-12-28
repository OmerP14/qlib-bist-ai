# Telegram bildirimleri

Bot isterseniz telefonunuza **tek yönlü** Türkçe mesaj gönderir. Telegram'dan komut almaz; oradan alım satım veya durdurma yapılamaz. Varsayılan olarak **kapalıdır**.

Mesajlar Telegram'ın sunucularından geçer. Sanal portföy özetinizi Telegram ile paylaşmak istemiyorsanız açmayın.

## 1. Bot oluşturma

1. Telegram'da **@BotFather** hesabını açın. Adında mavi onay işareti olmalı.
2. `/newbot` yazın, bir ad ve sonu `bot` ile biten bir kullanıcı adı seçin.
3. BotFather bir anahtar (token) verir. **Kimseyle paylaşmayın**, ekran görüntüsünü almayın, sohbete veya koda yazmayın.
4. Oluşan botunuzu açıp **Başlat** düğmesine basın veya `/start` yazın.

## 2. Bilgisayarda ayarlama

Proje klasöründeki `.env` dosyasına bir satır ekleyin:

```text
TELEGRAM_BOT_TOKEN=BotFather'ın verdiği anahtar
```

Sohbet numaranızı bulun (`/start` yazdıktan sonra 24 saat içinde):

```powershell
.\bot.cmd telegram-kontrol --sohbet-bul
```

Birden fazla numara çıkarsa başkaları da botunuza yazmıştır; yalnızca kendinizinkini alın. Emin değilseniz `/start` yazmadan önce ve sonra komutu çalıştırıp karşılaştırın. Numarayı `.env` dosyasına ekleyin:

```text
TELEGRAM_CHAT_IDS=123456789
```

Yalnızca bu listedeki kişisel sohbetlere mesaj gider. Grup ve kanal kabul edilmez.

## 3. Önce deneme modu

`var\paper\ayarlar.toml`:

```toml
[telegram]
etkin = true
deneme = true
```

Bu durumda mesajlar hazırlanır ve kaydedilir ama **gönderilmez**. İçeriklerini görmek için:

```powershell
.\bot.cmd bildirim-onizle
.\bot.cmd bildirimler
```

## 4. Gerçek gönderim

```powershell
.\bot.cmd telegram-test
```

Komut sizden `ONAYLIYORUM` yazmanızı ister ve tek bir deneme mesajı gönderir. Mesaj geldiyse ayar dosyasında `deneme = false` yapın. Mesajlar bot çalışırken gider. Açmadan önceki olaylar gönderilmez.

## Mesaj türleri

| Tür | İçerik |
|---|---|
| `ACIL_DURDURMA` | Durdurulan portföy ve nedeni |
| `RISK` | Risk olayları |
| `HATA` | Tamamlanamayan iş, yanıt vermeyen kaynak |
| `VERI` | Eksik veri; BIST için haftada bir hatırlatma |
| `GUNLUK_OZET`, `HAFTALIK` | Sanal portföy değerleri |
| `SINYAL` | Modellerin üst sıraları, doğrulanmamış uyarısıyla |
| `DUYURU` | Portföydeki veya takip ettiğiniz hisselerin önemli haberleri |

Seçmek ve hisse izlemek için `[telegram]` altına ekleyin:

```toml
turler = ["ACIL_DURDURMA", "RISK", "HATA", "GUNLUK_OZET"]
takip = ["THYAO", "ASELS"]
```

Günde en fazla 40 mesaj gönderilir; acil durdurma bu sınıra takılmaz. Sonucu belirsiz kalan mesaj tekrarlanmaz, bu yüzden nadiren bir mesaj eksik kalabilir. **Bildirim gelmemesi sorun olmadığı anlamına gelmez**; arada `.\bot.cmd durum` ile bakın.

## Sorunlar

| Mesaj | Çözüm |
|---|---|
| Anahtar yok veya biçimi hatalı | `.env` satırını kontrol edin, tırnak ve boşluk bırakmayın |
| Anahtar geçersiz (401) | BotFather'dan yeni anahtar alın |
| Sohbet başlatılmamış (403) | Telegram'da botunuza `/start` yazın |
| Hız sınırı | Bekleyin; bot kendiliğinden yeniden dener |

Anahtar sızdıysa BotFather'da yeni anahtar üretin; eskisi geçersiz olur. Kapatmak için `etkin = false` yazın.
