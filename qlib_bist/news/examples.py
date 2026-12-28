"""Labelled examples: part | event | sentiment | text. Every company and event is invented.

The test part was written before the rules. Never tune the rules on it; see docs/research/news.md.
"""

EXAMPLES = """\
gelistirme|FINANSAL_SONUC|OLUMLU|Örnek Çimento'nun üçüncü çeyrek net kârı yüzde 40 artarak 820 milyon TL oldu
gelistirme|FINANSAL_SONUC|OLUMSUZ|Deneme Tekstil yılın ilk yarısında 150 milyon TL zarar açıkladı
gelistirme|FINANSAL_SONUC|OLUMSUZ|Örnek Gıda'nın net kârı geçen yılın aynı dönemine göre yüzde 25 geriledi
gelistirme|FINANSAL_SONUC|NOTR|Deneme Enerji 2026 yılı 9 aylık finansal raporunu yayımladı
gelistirme|FINANSAL_SONUC|OLUMLU|Örnek Lojistik zararını azalttı: dönem zararı 90 milyon TL'den 12 milyon TL'ye düştü
gelistirme|FINANSAL_SONUC|OLUMLU|Deneme Perakende'nin cirosu ikinci çeyrekte beklentilerin üzerinde büyüdü
gelistirme|TEMETTU|OLUMLU|Örnek Holding pay başına brüt 2,50 TL nakit temettü dağıtacak
gelistirme|TEMETTU|OLUMSUZ|Deneme Kimya yönetim kurulu 2025 yılı için kâr payı dağıtılmamasına karar verdi
gelistirme|TEMETTU|OLUMLU|Örnek Sigorta kâr payı dağıtım teklifini genel kurulun onayına sundu
gelistirme|TEMETTU|NOTR|Deneme Cam kâr dağıtım politikasını güncelledi
gelistirme|SERMAYE_ARTIRIMI|OLUMLU|Örnek Teknoloji yüzde 200 bedelsiz sermaye artırımı için SPK'ya başvurdu
gelistirme|SERMAYE_ARTIRIMI|OLUMSUZ|Deneme Metal yüzde 150 bedelli sermaye artırımı kararı aldı
gelistirme|SERMAYE_ARTIRIMI|NOTR|Örnek Yatırım kayıtlı sermaye tavanını 5 milyar TL'ye yükseltmek için başvurdu
gelistirme|SERMAYE_ARTIRIMI|NOTR|Deneme Plastik sermaye artırımında yeni pay alma haklarının kullanım süresi başladı
gelistirme|PAY_GERI_ALIM|OLUMLU|Örnek Otomotiv 500 milyon TL tutarında pay geri alım programı başlattı
gelistirme|PAY_GERI_ALIM|NOTR|Deneme Kağıt geri alınan payların bir kısmını Borsa'da sattı
gelistirme|PAY_GERI_ALIM|OLUMLU|Örnek Turizm geri alım programı kapsamında 200 bin adet kendi payını aldı
gelistirme|PAY_GERI_ALIM|OLUMSUZ|Deneme Yazılım pay geri alım programını süresinden önce sonlandırdı
gelistirme|YENI_SOZLESME|OLUMLU|Örnek Savunma 120 milyon dolarlık yeni ihracat sözleşmesi imzaladı
gelistirme|YENI_SOZLESME|OLUMLU|Deneme İnşaat metro hattı ihalesini kazandı
gelistirme|YENI_SOZLESME|OLUMSUZ|Örnek Makine'nin yurt dışındaki müşterisi 40 milyon avroluk siparişini iptal etti
gelistirme|YENI_SOZLESME|OLUMLU|Deneme Elektrik kamu kurumundan 900 milyon TL tutarında sipariş aldı
gelistirme|YENI_SOZLESME|OLUMSUZ|Örnek Altyapı'nın katıldığı ihale idare tarafından iptal edildi
gelistirme|YATIRIM|OLUMLU|Deneme Seramik Eskişehir'de yeni fabrika yatırımına başlıyor
gelistirme|YATIRIM|OLUMLU|Örnek Enerji 50 MW kapasiteli güneş santralini devreye aldı
gelistirme|YATIRIM|OLUMSUZ|Deneme Boya planlanan kapasite artışı yatırımını süresiz erteledi
gelistirme|YATIRIM|OLUMLU|Örnek Ambalaj üretim kapasitesini iki katına çıkaracak yatırım için teşvik belgesi aldı
gelistirme|BIRLESME_DEVRALMA|NOTR|Deneme Gıda, Örnek Süt'ün paylarının yüzde 60'ını devralmak için görüşmelere başladı
gelistirme|BIRLESME_DEVRALMA|NOTR|Örnek Holding bağlı ortaklığını birleşme yoluyla bünyesine katıyor
gelistirme|BIRLESME_DEVRALMA|OLUMSUZ|Deneme Sağlık ile Örnek İlaç arasındaki birleşme görüşmeleri sonuçsuz kaldı
gelistirme|BIRLESME_DEVRALMA|NOTR|Örnek Medya'daki payların tamamının satışı için hisse devir sözleşmesi imzalandı
gelistirme|YONETIM_DEGISIKLIGI|NOTR|Deneme Bankacılık genel müdürlüğüne yeni atama yapıldı
gelistirme|YONETIM_DEGISIKLIGI|NOTR|Örnek Demir yönetim kurulu üyesi görevinden istifa etti
gelistirme|YONETIM_DEGISIKLIGI|NOTR|Deneme Havacılık'ta finans direktörü değişti
gelistirme|DUZENLEYICI_KARAR|OLUMSUZ|SPK, Örnek Aracılık'a 4 milyon TL idari para cezası verdi
gelistirme|DUZENLEYICI_KARAR|OLUMSUZ|Rekabet Kurulu Deneme Market hakkında soruşturma açtı
gelistirme|DUZENLEYICI_KARAR|OLUMLU|Rekabet Kurulu Örnek Kimya hakkındaki soruşturmayı ceza vermeden kapattı
gelistirme|DUZENLEYICI_KARAR|NOTR|EPDK yeni tarife tebliğini yayımladı
gelistirme|DUZENLEYICI_KARAR|OLUMLU|SPK Deneme Gayrimenkul'ün halka arz başvurusunu onayladı
gelistirme|HUKUKI_SUREC|OLUMSUZ|Örnek İnşaat aleyhine 75 milyon TL tutarında tazminat davası açıldı
gelistirme|HUKUKI_SUREC|OLUMLU|Deneme Tarım vergi davasını kazandı
gelistirme|HUKUKI_SUREC|OLUMSUZ|Mahkeme Örnek Turizm hakkında iflas kararı verdi
gelistirme|HUKUKI_SUREC|OLUMSUZ|Deneme Denizcilik konkordato talebiyle mahkemeye başvurdu
gelistirme|BORC_FINANSMAN|NOTR|Örnek Finans 300 milyon TL nominal değerli bono ihracını tamamladı
gelistirme|BORC_FINANSMAN|OLUMSUZ|Deneme Yapı tahvil kupon ödemesini yapamadı ve temerrüde düştü
gelistirme|BORC_FINANSMAN|OLUMLU|Örnek Enerji 80 milyon avroluk kredisini vadesinden önce kapattı
gelistirme|BORC_FINANSMAN|NOTR|Deneme Lojistik uluslararası bankalarla 5 yıl vadeli kredi anlaşması yaptı
gelistirme|BORC_FINANSMAN|OLUMSUZ|Kredi derecelendirme kuruluşu Örnek Holding'in notunu düşürdü
gelistirme|RISK_ACIKLAMASI|OLUMSUZ|Deneme Kimya'nın fabrikasında çıkan yangın nedeniyle üretim durdu
gelistirme|RISK_ACIKLAMASI|OLUMSUZ|Örnek Maden'de grev nedeniyle faaliyetlere ara verildi
gelistirme|RISK_ACIKLAMASI|OLUMSUZ|Deneme Yazılım siber saldırı sonucu hizmetlerinde kesinti yaşandığını duyurdu
gelistirme|RISK_ACIKLAMASI|OLUMSUZ|Bağımsız denetçi Örnek Tekstil'in sürekliliğine ilişkin önemli belirsizlik bildirdi
gelistirme|DIGER|NOTR|Örnek Holding olağan genel kurul toplantısının tarihini açıkladı
gelistirme|DIGER|NOTR|Deneme Perakende'nin internet sitesi yenilendi
gelistirme|DIGER|NOTR|Örnek Spor sponsorluk etkinliğinin programını duyurdu
gelistirme|DIGER|NOTR|Merkez Bankası toplantı takvimini yayımladı
test|FINANSAL_SONUC|OLUMLU|Örnek Bankası yılın dokuz ayında kârını ikiye katladı
test|FINANSAL_SONUC|OLUMSUZ|Deneme Havayolu kârdan zarara geçti
test|FINANSAL_SONUC|OLUMSUZ|Satış gelirleri daralan Örnek Mobilya'nın FAVÖK marjı 4 puan düştü
test|FINANSAL_SONUC|OLUMLU|Deneme Beyaz Eşya'dan rekor bilanço: tüm zamanların en yüksek çeyrek kârı
test|FINANSAL_SONUC|NOTR|Örnek Sigorta'nın yıllık faaliyet raporu ve bilançosu kamuya açıklandı
test|FINANSAL_SONUC|OLUMSUZ|Deneme Demir çelik fiyatlarındaki düşüşle beklentilerin altında kâr etti
test|TEMETTU|OLUMLU|Genel kurul, hisse başına 1,20 TL temettü ödenmesini kabul etti
test|TEMETTU|OLUMSUZ|Örnek Kimya bu yıl temettü vermeyecek
test|TEMETTU|NOTR|Deneme Bankası'nın kâr payı hak kullanım tarihi 15 Mayıs olarak belirlendi
test|TEMETTU|OLUMSUZ|Örnek Lojistik temettü ödemesini gelecek yıla bıraktı
test|SERMAYE_ARTIRIMI|OLUMLU|Deneme Gıda'nın bedelsiz pay dağıtımı SPK'dan geçti
test|SERMAYE_ARTIRIMI|OLUMSUZ|Örnek Otelcilik ortaklarından bedelli yoluyla 2 milyar TL toplayacak
test|SERMAYE_ARTIRIMI|NOTR|Deneme Faktoring'in çıkarılmış sermayesinin artırılmasına ilişkin esas sözleşme değişikliği tescil edildi
test|SERMAYE_ARTIRIMI|NOTR|Örnek Tarım tahsisli sermaye artırımı başvurusunu geri çekti
test|PAY_GERI_ALIM|OLUMLU|Deneme Çimento hisselerini geri almaya devam ediyor
test|PAY_GERI_ALIM|OLUMLU|Yönetim kurulu, hisse geri alımı için ayrılan fonu 1 milyar TL'ye çıkardı
test|PAY_GERI_ALIM|NOTR|Örnek Bilişim'in geri aldığı payların oranı yüzde 2'ye ulaştı
test|PAY_GERI_ALIM|OLUMSUZ|Deneme Turizm hisse geri alımlarını durdurdu
test|YENI_SOZLESME|OLUMLU|Örnek Raylı Sistemler Mısır'a 30 tren satacak
test|YENI_SOZLESME|OLUMLU|Deneme Savunma ile bakanlık arasında 3 yıllık tedarik anlaşması yapıldı
test|YENI_SOZLESME|OLUMSUZ|Örnek Yazılım'ın en büyük müşterisi sözleşmeyi feshetti
test|YENI_SOZLESME|OLUMLU|Havalimanı ihalesinde en iyi teklif Deneme İnşaat'tan geldi
test|YENI_SOZLESME|OLUMSUZ|Deneme Kablo ihaleyi rakibine kaptırdı
test|YATIRIM|OLUMLU|Örnek Kağıt 2 milyar TL'ye yeni üretim hattı kuracak
test|YATIRIM|OLUMLU|Deneme Lojistik'in Mersin'deki deposu açıldı
test|YATIRIM|OLUMSUZ|Örnek Petrokimya rafineri projesinden vazgeçti
test|YATIRIM|OLUMLU|Rüzgâr santrali kurulumunu tamamlayan Deneme Enerji üretime geçti
test|BIRLESME_DEVRALMA|NOTR|Örnek Perakende rakibi Deneme Market'i satın alıyor
test|BIRLESME_DEVRALMA|NOTR|Deneme Holding iştirakindeki yüzde 30 hissesini elden çıkardı
test|BIRLESME_DEVRALMA|OLUMSUZ|Rekabet Kurulu'nun itirazı sonrası satın alma anlaşması bozuldu
test|BIRLESME_DEVRALMA|NOTR|İki şirketin tek çatı altında birleşmesi için uzman kuruluş raporu hazırlandı
test|YONETIM_DEGISIKLIGI|NOTR|Örnek Cam'da CEO koltuğuna eski finans müdürü oturdu
test|YONETIM_DEGISIKLIGI|NOTR|Deneme Elektronik'in yönetim kurulu başkanı görevi bıraktı
test|YONETIM_DEGISIKLIGI|NOTR|Bağımsız yönetim kurulu üyeliğine aday gösterilen isimler belli oldu
test|DUZENLEYICI_KARAR|OLUMSUZ|Örnek Elektrik'in lisansı EPDK tarafından askıya alındı
test|DUZENLEYICI_KARAR|OLUMSUZ|BDDK Deneme Finansman'ın faaliyet iznini kaldırdı
test|DUZENLEYICI_KARAR|OLUMLU|Örnek İlaç'ın yeni ürününe Sağlık Bakanlığı'ndan ruhsat çıktı
test|DUZENLEYICI_KARAR|NOTR|Borsa İstanbul Deneme Tekstil paylarında brüt takas uygulamasını sona erdirdi
test|DUZENLEYICI_KARAR|NOTR|Faiz Oranlarına İlişkin Basın Duyurusu: politika faizi sabit tutuldu
test|HUKUKI_SUREC|OLUMSUZ|Eski çalışanların açtığı dava Örnek Madencilik aleyhine sonuçlandı
test|HUKUKI_SUREC|OLUMLU|Yargıtay Deneme Çimento lehine karar verdi
test|HUKUKI_SUREC|OLUMSUZ|Örnek Yapı'nın hesaplarına ihtiyati haciz kondu
test|HUKUKI_SUREC|NOTR|Deneme Sigorta'nın patent davasında duruşma eylüle ertelendi
test|BORC_FINANSMAN|OLUMSUZ|Örnek Tekstil banka borçlarını yeniden yapılandırmak istiyor
test|BORC_FINANSMAN|OLUMLU|Uluslararası derecelendirme kuruluşu Deneme Bankası'nın kredi notunu yükseltti
test|BORC_FINANSMAN|NOTR|Örnek Leasing kira sertifikası ihraç edecek
test|BORC_FINANSMAN|NOTR|Deneme Enerji santral projesi için 200 milyon dolar finansman sağladı
test|RISK_ACIKLAMASI|OLUMSUZ|Sel baskını Deneme Gıda'nın tesisini kullanılamaz hale getirdi
test|RISK_ACIKLAMASI|OLUMSUZ|Örnek Otomotiv çip sıkıntısı yüzünden iki hafta üretim yapamayacak
test|RISK_ACIKLAMASI|OLUMSUZ|Deneme Kargo müşteri verilerinin sızdırıldığını doğruladı
test|RISK_ACIKLAMASI|OLUMSUZ|Örnek Çelik'in işçileri iş bırakma eylemine başladı
test|DIGER|NOTR|Deneme Holding çalışanları için gönüllülük günü düzenledi
test|DIGER|NOTR|Örnek Bankası şube çalışma saatlerini değiştirdi
test|DIGER|NOTR|Deneme Medya'nın yeni logosu tanıtıldı
test|DIGER|NOTR|Olağanüstü genel kurula çağrı yapıldı
"""
