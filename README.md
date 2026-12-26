# ElFare

**Control your Linux desktop and driving games with nothing but your hands and a webcam.** ElFare is a hobby project: hand gestures move the mouse, and two fists on an imaginary wheel drive a virtual Xbox 360 controller. You can also steer with an object such as a pillow, use your feet as pedals, and use an Android phone as a second camera over Wi-Fi. Video is processed on your own computer. The app and the guide below are in Turkish. Tested only on Debian 13, GNOME, X11.

```bash
./Kur.sh       # install into .venv
./Baslat.sh    # run
```

---

Tek elinle imleci taşıyabilir, nesne sürükleyebilir, sol veya sağ tıklayabilir, sayfayı kaydırabilir ve fare kontrolüne ara verebilirsin. **Oyun modunda** iki elinle hayali bir direksiyon tutarak Forza Horizon 5 ve 6'yı sürebilirsin. İstersen yastık gibi bir cismi direksiyon yapıp gaz ve frene ayaklarınla basabilirsin. Android telefonun kamerası da Wi-Fi üzerinden ikinci kamera olur. ElFare Debian 13 ve GNOME X11 üzerinde geliştirildi ve yalnızca orada denendi.

## Kurulum

Sistem paketlerini kur:

```bash
sudo apt install python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 libgl1 libx11-6 libxtst6
```

Sonra bu klasörde `./Kur.sh` çalıştır. Python paketlerini PyPI'den indirip klasöre özel bir `.venv` oluşturur. Klasörü taşırsan yeniden çalıştır. Uygulamayı `./Baslat.sh` ile başlat.

**Uygulamalar menüsü (isteğe bağlı)** — ElFare klasöründe:

```bash
mkdir -p ~/.local/share/applications && sed "s|@ELFARE_DIR@|$PWD|g" gnome/local.elfare.GestureMouse.desktop > ~/.local/share/applications/local.elfare.GestureMouse.desktop
```

GNOME üst çubuğu eklentisinin kaynağı `gnome/elfare@local.elfare/` klasöründedir.

**Bilinen sorun** — Telefon kamerası, zayıf Wi-Fi bağlantısında takılabilir.

## İlk deneme

1. `Baslat.sh` dosyasına sağ tıklayıp **Program olarak çalıştır** seçeneğini kullan. Terminalden de bu klasörde `./Baslat.sh` çalışır.
2. Kameraya tek elini göster. Bileğin ve parmak uçların görünsün. Görüntü ayna gibi davranır. İlk açılışta yalnızca görüntüdeki beyaz imleç hareket eder.
3. Hareketleri dene. Tanınan hareketin satırı yeşil yanar. Gerçek fare için pencere açık ve odaktayken **F8** tuşuna bas veya **Fareyi etkinleştir** düğmesini kullan.
4. **Esc** tuşu başka bir uygulamadayken de fare kontrolünü durdurur ve sürüklemeyi bırakır. Kamera önizlemesi açık kalır. Kamerayı da kapatmak için **Kamerayı kapat** düğmesini kullan veya pencereyi kapat.

| Hareket | Nasıl yapılır? | Sonuç |
| --- | --- | --- |
| İmleci taşı | Avucunu kameraya çevir. Başparmağın dahil beş parmağını aç ve elini hareket ettir. | İmleç elinle aynı yönde ilerler. Elinin tersi kameraya bakarken imleç hareket etmez. |
| Tut ve sürükle | İmleci hedefe getir. Başparmak ve işaret parmağının uçlarını birleştir. Diğer üç parmağını rahatça açık tut. | İmleç önizlemede sarıya dönünce elini taşı. Bırakmak için parmak uçlarını ayır. |
| Sol tık | İmleci hedefe getir. Elin açık kalsın; yalnızca işaret parmağının ucunu fare tuşuna basar gibi hafifçe (yaklaşık 30°) öne indir ve hemen kaldır. | Parmak inince imleç durur, parmağı kaldırınca bir kez tıklar. Arka arkaya iki kez yaparsan çift tıklar. Parmağı 0,7 saniyeden uzun tutarsan ya da elini oynatırsan tıklamaz. Eski yöntem de çalışır: yalnızca işaret parmağını kaldırıp 0,22 saniye sabit tut. |
| Sağ tık | Sadece başparmağını yukarı kaldırıp yaklaşık 0,4 saniye sabit tut. | Bir kez sağ tıklar. Önizlemede mavi halka çıkar. Yeniden tıklamak için önce elini aç. |
| Sayfayı kaydır | Başparmağını avucunun içine katla, diğer dört parmağın açık kalsın. Elini yukarı veya aşağı hareket ettir. | İmleç yerinde kalır. Elin durduğunda kaydırma da durur. İmleci tekrar taşımak için başparmağını aç. |
| Videoyu sar | "Hadi git" hareketi, parmaklar açık. **Dışa:** el sırtın kameraya bakıyor, parmakların yana yatık; elini çevir, avuç içi kameraya dönsün ve parmaklar dikleşsin. **İçe:** avuç içinden başla, el sırtına çevir. Başlangıç duruşuna dön, bir an bekle, bir kez daha çevir. Avuç tarafında elin bir an açık görünmeli. | Parmak uçların sağa dönüyorsa 5 saniye ileri, sola dönüyorsa 5 saniye geri: sağ elle dışa ileri, içe geri; sol elde tersi. Duruşu bozmadan iki kez daha çevirirsen bir kez daha sarar. El sallamak videoyu sarmaz. Fareden gelip dışa çevireceksen el sırtı duruşunda bir an (~0,2 sn) dur, yoksa içe çevirme sayılabilir. |
| Video değiştir | Yumruk yap, başparmağını sağa veya sola uzat (yukarı doğru 50°'ye kadar eğik olabilir). Elini (ya da başparmağını) o yöne iki kez ileri geri it. | Sağa: sonraki video. Sola: önceki video. Her başparmak gösterişinde bir video atlar; bir sonrakine geçmek için başparmağını indirip yeniden göster. |
| Duraklat ve devam et | Yumruğunu 1 saniye sabit tut. Devam etmek için elini açıp tekrar 1 saniye yumruk yap. | Masaüstü kontrolü geçici olarak durur. Önizlemede yalnızca denemeyi duraklatır. |

**Sürükleme ipucu** — Küçük bir nesneyi iki parmağınla alır gibi yap. Yumrukla karışmaması için diğer üç parmaktan en az biri açık olmalı. Parmaklarını ayırırken elini bir an sabit tut. Eski iki parmak işareti artık sürüklemeyi başlatmaz.

**Tıklama ipucu** — Avucunu açıp imleci hedefe getir. İşaret parmağının ucunu fare tuşuna basar gibi hafifçe öne indir; diğer parmakların açık kalsın. Yeşil halka işaret parmağını gösterir, imleç durur. Parmağı kaldırınca tıklar. Tıklama parmak kalkınca olduğu için, sürüklemek için işaret parmağını başparmağa indirmek tıklamaz. Elin öne eğilirse (bütün parmaklar birlikte kısalırsa) tıklamaz. **Tık bekleme süresi** ayarı yalnızca eski yöntemi (yalnızca işaret parmağı açık, sabit tut) etkiler. Elin kaybolursa bekleyen tıklama iptal edilir.

**İmleci yeniden konumlandırma** — Hareket elinin konumundaki değişimi izler. Hareket alanın biterse elini kısaca yumruk yap, rahat bir yere getir ve tekrar aç. Hızı önizlemenin altındaki kaydırıcıyla ayarlayabilirsin.

**Kontrolü kapatma** — Yumrukla duraklatınca kameranın çalışması sürer. **Esc** ile fare kontrolünü kapatırsan hiçbir el hareketi masaüstü kontrolünü yeniden etkinleştiremez. Bunun için ElFare penceresinde **F8** veya **Fareyi etkinleştir** düğmesini kullan.

## Oyun modu: Forza Horizon 5/6

İki elinle hayali bir direksiyon tutarak Forza Horizon 5 ve 6'yı sürebilirsin. GeForce NOW'da da çalışır. ElFare bilgisayarda sanal bir Xbox 360 kumandası oluşturur: sol çubuk direksiyon, sağ tetik gaz, sol tetik fren. Oyun ve GeForce NOW bunu takılı gerçek bir kumanda gibi görür. Forza'nın varsayılan kumanda düzeni yeterlidir.

**Bir kerelik kurulum** — Sanal kumanda için Linux'un uinput aygıtına erişim izni gerekir. ElFare klasöründe terminal açıp `./KumandaIzni.sh` çalıştır, sudo parolanı ister. Bu, Steam'in kumanda desteğinin kullandığı kuralın aynısıdır. Geri almak için `sudo rm /etc/udev/rules.d/60-elfare-uinput.rules` yeterli. İzin yokken oyun modu yalnızca önizleme yapar, oyuna bir şey gitmez.

1. ElFare'yi aç. Kamera hazır olunca **Oyun modu** düğmesine veya **F9**'a bas. Kamera açıkken F9 her pencereden, GeForce NOW içinden de, oyun modunu açıp kapatır. Oyun modunda fare kontrolü kapalıdır, Esc oyuna kalır.
2. GeForce NOW'da Forza'yı başlat. Sanal kumanda ElFare kapanana kadar takılı kalır. Oyun onu görmezse oyunu yeniden başlat ya da oyun modunu GeForce NOW'ı açmadan önce aç.
3. İki elini kameraya göster, hayali bir direksiyonu tutar gibi. Dirseklerini masaya veya kolçağa dayayabilirsin. Direksiyonun yeri ve büyüklüğü önemli değil, yalnızca açısı.

| Hareket | Nasıl yapılır? | Oyunda |
| --- | --- | --- |
| Direksiyon | İki elinin arasındaki çizgiyi direksiyon gibi çevir: sağ elin aşağı inerse sağa, sol elin inerse sola. | Sol çubuk. Tepki ortada yumuşak, sona doğru sertleşir: varsayılan 60°'lik tam dönüşün dörtte biri direksiyonun yaklaşık sekizde birini, yarısı üçte birinden azını verir, gerisi son kısımda gelir. Böylece küçük düzeltmeler aracı savurmaz. Pencerede **Tam dönüş açısı** 30° (çevik) ile 120° (sakin) arasında ayarlanır, ayar saklanır. Ortadaki 4° boşluk titremeyi ve eğik tutulan elleri yutar. |
| Gaz | İki elin de yumruk, direksiyonu sıkıca kavrar gibi. | Sağ tetik. Yaklaşık 0,35 saniyede yumuşakça sonuna kadar basılır, tekerlekler bir anda patinaj yapmaz. Sert virajda gaz kendiliğinden azalır: direksiyon sonuna kadar dönükken **Virajda gaz** kadar (varsayılan %50, %30–100 arası) kalır. Azalma ve geri gelme yumuşaktır; ani gaz kesmek de arkayı savurur. %100 bu yardımı kapatır. |
| Fren / geri vites | İki avucunu kameraya aç, dur işareti gibi. | Sol tetik. Araç durmuşken avuçların açık kalırsa Forza geri gider. Avuçlar 1,5 saniyeden uzun açık kalınca direksiyon ters çevrilir: geri giderken de sağa çevirdiğinde aracın burnu ekranda sağa döner. Avuçlarını kapatınca normale döner. |
| Gazı bırak | Bir elini aç, diğeri yumruk kalsın. | İki pedal da bırakılır, direksiyon çalışmaya devam eder. |
| Ara ver | Ellerini indir ya da kadrajdan çıkar. | 0,25 saniye sonra direksiyon ortalanır, pedallar bırakılır. Kamera takılırsa da aynısı olur. |

Önizlemede iki elin arasında bir direksiyon halkası görünür. Üstteki sarı nokta direksiyonun ne kadar döndüğünü, alttaki çubuk direksiyon değerini, sağdaki çubuklar fren ve gazı gösterir. Yumruk okunan el yeşil, açık okunan el kırmızı çizilir.

- Direksiyonu yalnızca iki avuç merkezinin konumu çevirir. Parmaklar bulanıklaşsa ya da yanlış okunsa da araç yana kaymaz. Tek karede yanlış okunan el pedalı değiştirmez, değişiklik iki karede onaylanır.
- Yarı açık el son okunan durumunda kalır. Yumruğunu biraz gevşetmek gazı kesmez. Gazı bırakmak için bir elini belirgin şekilde aç.
- Kadrajda başka biri varsa en büyük (kameraya en yakın) iki el direksiyon sayılır.
- Araç hâlâ kayıyor ya da kendi etrafında dönüyorsa önce Forza'nın sürüş yardımlarını aç: **Çekiş kontrolü** (Traction Control) ve **Denge kontrolü** (Stability Control) açık, **Direksiyon** (Steering) *Normal* (Simülasyon değil), **ABS** açık. Sonra **Virajda gaz** değerini düşür ya da **Tam dönüş açısını** büyüt.
- Forza'nın Gelişmiş Kontroller ayarlarında direksiyon iç ölü bölgesini (Steering Axis Deadzone Inside) düşürmek küçük direksiyon hareketlerini daha belirgin yapar.
- `./Baslat.sh --kayit` ile başlatırsan oyun modunda da eklem noktaları ve kumandaya giden değerler kaydedilir.

### Cisimle direksiyon ve ayak pedalları

Elindeki bir cismi, örneğin bir yastığı, direksiyon gibi çevirirsin. Gaza ve frene ayaklarınla basarsın. Pedal yerine yere iki nesne koyabilirsin (bir kutu, bir terlik) ve herhangi bir ayağınla onlara basarsın. Ya da yalnızca sağ ayağını gaz, sol ayağını fren yaparsın. Hangisini seçeceğini ElFare'ye bir kez göstermen yeter.

1. Ayaklarını görecek bir kamera ayarla. En iyisi yere konan telefon (aşağıdaki **Telefon kamerası**). Laptop kamerası ayaklarını da görüyorsa o da olur.
2. Oyun moduna geç ve **Pedalları öğret**'e bas. Ekrandaki yönergeyi izle. Her adımda geri sayım biter, ElFare bir saniye bakar:
   - **Ayaklarını pedallardan çek, öyle bekle**
   - **Gaza bas ve basılı tut**
   - **Frene bas ve basılı tut**
3. Öğrenme bitince **Ayak pedalları** kendiliğinden açılır. Artık gaz ve fren ayaklardan gelir, eller yalnızca direksiyonu çevirir. Yumruk veya açık el bir şey değiştirmez. Ne kadar basarsan o kadar gaz verir, frende de öyle. Fren gaza üstün gelir. Fren basılı kalırsa araç durunca geri gider, 1,5 saniye sonra direksiyon geri viteste de ters çevrilir.

- Cisim ellerinin bir kısmını kapatsa da direksiyon çalışır. El görünmezse ElFare vücudunun duruşundan bileklerini bulur. Ellerin bir an kaybolursa direksiyon son açısında kalır, pedallar çalışmaya devam eder.
- Pedallar o kameranın o konumdaki görüntüsüne göre öğrenilir. Kamera kıpırdarsa pedallar hemen bırakılır, ekranda **Pedal kamerası kıpırdadı** uyarısı çıkar. Kamerayı yerine koy ya da pedalları yeniden öğret. Işık biraz değişirse sorun olmaz, çok değişirse pedalları yeniden öğret.
- Telefonla öğrettiğin pedallar telefonla, laptop kamerasıyla öğrettiklerin laptop kamerasıyla çalışır. Pedal kamerasını değiştirirsen yeniden öğret.
- Öğrenilen pedallar `~/.config/elfare/pedal.npz` dosyasında saklanır, ElFare'yi her açtığında yeniden öğretmen gerekmez.

## Telefon kamerası

Android telefonun kamerası, ElFare'ye aynı Wi-Fi üzerinden görüntü gönderir. **ElFare Kamera 1.7** ile pedal modunda bilgisayar her seferinde tek bir güncel JPEG karesi ister. Telefon 640×480 görüntüyü göndermeden önce 160×120'ye küçültür. Ana kamera modunda tam boy görüntü gönderir.

Önceki sürümden geçiyorsan bilgisayarda ElFare'yi tamamen kapatıp yeniden aç ve yeni APK'yı telefonda mevcut uygulamanın üzerine kur. Eşleştirme ve pedal ayarları korunur. Pedal görüntüsü 0,25 saniye kesilirse gaz ve fren bırakılır. Kesinti uzarsa bağlantı kendiliğinden yenilenir.

1. `android/ElFareKamera.apk` dosyasını telefona at ve kur. Android bilinmeyen kaynaktan kurulum için izin isteyebilir. Uygulama açılınca kamera izni ister.
2. ElFare'de üst çubuktaki **Telefon** düğmesine bas ve **Telefon kamerasını kullan**'ı aç.
3. Telefonda **ElFare Kamera**'yı aç. Uygulama bilgisayarı aynı Wi-Fi'de kendisi bulur. Bulamazsa uygulamadaki **Adres**'e, ElFare'nin Telefon menüsünde yazan adresi gir.
4. Bir telefon ilk kez bağlanınca ElFare sorar: **İzin ver** ya da **Reddet**. İzin verdiğin telefon hatırlanır ve sonra kendiliğinden bağlanır.
5. Telefonun görevini seç:
   - **Pedal kamerası (yerde, ayaklara bakar)**: telefonu yere, ayaklarını ve pedalları görecek şekilde koy.
   - **Ana kamera (laptop kamerası yerine)**: el takibi telefon görüntüsüyle yapılır. Telefon bağlantısı koparsa ElFare laptop kamerasına döner.

Telefon uygulamasında **Kamera** ön ve arka kamera arasında geçiş yapar. **Işık** fenerini açar. Görüntü gönderirken uygulamayı ön planda tut. Telefonu yatay koy. Ters çevirsen de görüntü doğru döner.

## Kamera ve gizlilik

- Görüntü bilgisayarda işlenir. Uygulama görüntü veya el koordinatlarını diske kaydetmez, internete göndermez. Çalışma sırasında ağ bağlantısı gerekmez. Tek istisna, pedalları öğrettiğinde saklanan pedal modelidir: içinde pedal kamerasının üç küçük, bulanık (128×96) gri görüntüsü bulunur (ayaklar serbest, gazda, frende). Silmek için `~/.config/elfare/pedal.npz` dosyasını sil.
- Telefon kamerası görüntüyü yalnızca yerel ağdan gönderir. ElFare yalnızca özel ağ adreslerinden (ev Wi-Fi'si gibi) gelen bağlantıları kabul eder ve yalnızca **Telefon kamerasını kullan** açıkken dinler. Daha önce izin vermediğin bir telefondan gelen görüntü sen **İzin ver**'e basmadan çözülmez. İzin verilen telefonlar `~/.config/elfare/telefon.json` dosyasındadır.
- Desteklenen kameralarda **Sabit kare hızı** otomatik pozlamanın kare hızını düşürmesini geçici olarak engeller. ElFare uygun kameralarda 60 FPS ister. Önizlemede işlenen gerçek kare hızı görünür. 30 FPS civarında ElFare, imleç hareketlerini iki adımda uygulayarak saniyede yaklaşık 60 konum güncellemesi yapabilir. Karanlıkta bu seçeneği kapatabilir veya elini önden aydınlatabilirsin. Kamera normal şekilde kapatıldığında önceki ayar geri yüklenir.
- El kısa süre kaybolduğunda sürükleme bırakılır. Görüntü akışı takılırsa fare kontrolü durur. Üç dakika boyunca el algılanmazsa kamera kapanır. Yeniden açmak için **Kamerayı aç** düğmesini kullan.
- Esc kontrolü için fare etkinken X11'in anlık tuş durumundaki Esc biti, kamera açıkken de oyun modu için F9 biti okunur. Uygulama tuş geçmişi tutmaz. Esc ve F9 açık olan diğer uygulamaya da ulaşabilir.
- Aynı anda yalnızca bir el göster. Başka bir kamera için önce açık pencereyi kapat, sonra örneğin `./Baslat.sh --kamera 2` komutunu kullan.

## Geliştirme ve test

Denendiği ortam Debian 13 x86-64, Python 3.13, GTK 3, GNOME X11 ve XTest. Sistem bileşenleri `python3-venv`, `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-3.0`, `libgl1`, `libx11-6` ve `libxtst6`. Wayland oturumunda masaüstü kontrolü kapalıdır.

Güncel APK'nın JPEG karelerini OpenCV çözer. H.264 gönderen eski sürümler için `gir1.2-gstreamer-1.0`, `gir1.2-gst-plugins-base-1.0`, `gstreamer1.0-plugins-bad` ve `gstreamer1.0-libav` kullanılır. Bunlar yoksa ElFare `ffmpeg` ile çözer, bu durumda görüntü bir kare geç gelir.

Telefon uygulamasının kaynağı `android/` klasöründedir. `android/derle.sh` APK'yı Gradle olmadan yeniden derler. Java ve Android araçları `android/.araclar/` klasöründe olmalıdır. İlk derlemede kendi imza anahtarın oluşur; bu yüzden kendi derlediğin APK'yı kurmadan önce hazır APK'yı kaldırman gerekir.

Kamera ve fareyi kullanmayan testleri bu dizinde `LC_ALL=C.UTF-8 .venv/bin/python -B -m unittest discover -s tests` ile çalıştırabilirsin.

El takibi için Google'ın [MediaPipe Hand Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker/python) modeli kullanılır. [Model dosyası](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task) ve bütünlük kontrolü için SHA-256 değeri `model/` klasöründedir.

**Hareket kaydı** — Bir hareket zor algılanıyorsa `./Baslat.sh --kayit` ile başlat. Uygulama yalnızca el eklem noktalarını (görüntü değil) `kayitlar/` klasörüne yazar. Bu kayıtla eşikler gerçek hareketlere göre ayarlanabilir.

## Üçüncü taraf bileşenler

`model/` klasöründeki `hand_landmarker.task` ve `pose_landmarker_lite.task` dosyaları Google MediaPipe modelleridir ve kendi lisanslarına (Apache 2.0) tabidir. ElFare; Google, Microsoft, Xbox, NVIDIA veya Forza ile bağlantılı değildir. Adları yalnızca uyumluluğu anlatmak için geçer.

## Lisans

ElFare [MIT lisansı](LICENSE) ile yayımlanır. `model/` klasöründeki modeller kendi lisanslarına tabidir.
