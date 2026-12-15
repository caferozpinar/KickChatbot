# kick-bot

Kick chatinde **kendi hesabınla** çalışan moderasyon botu. Ayrı bir bot hesabı yoktur: mesajı silen, timeout atan ya da
duyuru yazan sen görünürsün. Bot senin bilgisayarında çalışır, yönetim paneli tarayıcıda açılır.

## Ne yapar

- **Birden çok kanal aynı anda:** kendi kanalların ve moderatör olduğun kanallar birlikte çalışır. Her kanalın kendi
  ayarları (yasaklı kelimeler, duyurular, komutlar, reklam botları…), kayıtları ve Başlat/Durdur düğmesi vardır; panel
  üstteki listeden seçilen kanalı gösterir. Yeni eklenen kanal yazdırma modunda ve boş listelerle başlar.
- **Modüller:** Genel sayfasındaki **Modüller** kartından her kanal için yasaklı kelime, büyük harf, spam, reklam
  botları, yapay zekâ, duyurular, komutlar ve geçici moderatörler ayrı ayrı açılıp kapatılır; her birinin yanında
  ayar sayfasına giden düğme var. **Yalnızca takip** hepsini kapatır, chat, kullanıcı geçmişi ve cross ban açık kalır.
  Aynı chatte botu birden çok moderatör çalıştırıyorsa kural ve duyuruları yalnızca birinde açık bırak; yoksa duyurular
  iki kez gider, cezalar iki kez sayılır. Sol menü gruplu (Ana, Kurallar, Kanal botu, Takip, Kayıt, Diğer); kapalı
  modülün sekmesi soluk görünür.
- **Chat:** panelin **Chat** sekmesi bütün kanalların chatini yan yana gösterir, her sütunun tepesinde kanal adı;
  **📌 Üstte aç** ile chat, başka uygulamaya geçsen de en üstte kalan bir pencerede açılır. Kick'teki gibi her mesajın solunda sil, timeout ve ban; rozetler ve kullanıcı renkleri; her sütunun altında
  emote seçicili mesaj yazma alanı. Kullanıcı adına tıklayınca o kanaldaki olayları ve mesajları açılır. Üstteki kanal listesinde
  bir kanalı sürükleyip başka bir kanalın üstüne bırakınca sütunların sırası değişir; sıra bu tarayıcıda hatırlanır. Sağ üstteki **Otomatik kaydır** tiki kaldırılınca yeni mesaj gelse de
  sütunlar yerinde durur, eski mesajlar da kaybolmaz; tik tekrar konunca en alta iner.
  Cevap mesajlarının üstünde cevaplanan mesaj küçük yazıyla görünür (Kayıtlar, İnceleme ve kullanıcı geçmişinde de);
  mesajın yanındaki ↪ ile o mesaja cevap yazılır (× ya da Esc iptal eder). Mesajdaki `@ad` etiketine tıklayınca
  etiketlenen kişinin geçmişi açılır (ör. karşılama botunun karşıladığı yeni takipçi).

- **Yasaklı kelime:** mesajı siler. Her kelime için eşleşme türünü (birebir, türevleriyle, her yerde, hassas) ve cezayı
  (standart, yalnızca sil, doğrudan timeout, doğrudan ban; kelimeye özel süreyle) ayrı seçebilirsin. Standart ceza
  ayarladığın ihlalde timeout, sonrakinde ban atar. Hassas, boşluk, rakam ve işaretleri atıp arar (`ornek bet`,
  `o-r-n-ek|bet` -> `ornekbet`), bir sözcüğün başından başlar (`inleme` yasaksa `dinleme` serbest); yalnızca uzun, özel kelimeler için. `şeftali` yazman yeterli:
  `seftali`, `ŞEFTAAALİ`, `ş e f t a l i`, `seftal1` de yakalanır. Benzer harfle yazım da yakalanır: aksanlı
  (`ø`, `ó`), Kiril/Yunan benzerleri (`о`, `α`) ve süslü yazı tipleri (`ｏ`, `𝐨`) düz harf sayılır; Türkçe harfler olduğu gibi kalır. Birden çok kelimelik kalıplar da türevleriyle
  kelime kelime eşleşir: `yarrak kafalı` yasaksa `yarrrrak kafalı` yakalanır, tek başına `yarrak` yakalanmaz.
- **Serbest kelimeler:** `oc` yasakken `ooc` gibi yazıldığı gibi serbest bıraktığın kelimeler yakalanmaz.
- **Sayaç azalması:** ihlal sayacı her kullanıcıda 30 dakikada (ayarlanır) 1 azalır.
- **Geçici moderatörler:** yazdığın kişiler bir mesajı `!sil`, `!to` gibi komutla cevaplayınca bot o işlemi yapar ve
  "kim istedi" diye kaydeder.
- **Başka moderatörler:** onların sildiği mesajlar ihlal sayacına eklenir, timeout ve ban'leri kayda geçer. Aynı chatte
  başka bir bot da çalışıyorsa **Başka moderatörlerin silmelerini ihlal sayacına ekle** ayarını kapat; yoksa aynı ihlal
  iki kez sayılır.
- **Hedefliyse yasak kelime:** kelime tek başına serbesttir, birine yöneltilmişse inceleme listesine düşer.
- **Reklam botları:** bet reklamı, "izleyici artışı" gibi bot mesajları yakalanınca mesaj silinir ve kullanıcı
  doğrudan kalıcı ban yer. Chatte gördüğün bot mesajını yapıştırman yeterli: ona benzeyen mesajlar yakalanır.
  `deneme bonus` gibi kelime grupları da ekleyebilirsin (hepsi geçerse yakalar). Panel, bot mesajlarından bir prompt
  oluşturur; bunu ChatGPT/Claude gibi bir yapay zekâya verip cevabını yapıştırınca kalıplar listeye eklenir. Her kalıp
  görünür, tek tek açılıp kapatılabilir. Kapalı gelir. "İlk mesajda geçmişi tara" açıksa kanalda ilk kez yazan kişinin
  başka kanallardaki son 100 mesajına [kicklog.com](https://kicklog.com)'dan bakılır; kalıplara uyan varsa ban atılır ve
  bulunan mesajlar kanıt olarak kaydedilir. "Takip karşılaması" açıksa bir karşılama botunun yeni takipçiye yazdığı
  karşılama mesajından (`@{kullanıcı} hoş geldin!` gibi) takipçinin adı alınır ve geçmişi aynı şekilde taranır.
  "Şüpheli hesapların ilk mesajını sil ve incele" açıksa Kick seviyesi eşikte ya da altında (varsayılan 3) olan yeni
  takipçi banlanmaz, takibe alınır (Kayıtlar, **Şüpheli takip**). Takip anında Kicklog'a bakılır: başka kanallarda
  reklamsız mesajı var ve ban kaydı yoksa temiz sayılır, ilk mesajı silinmez. Değilse moderasyon kanallarından birine ilk mesajını yazınca
  mesaj önce silinir, sonra bakılır: mesajı ya da başka kanallardaki mesajları reklam kalıbına uyuyorsa veya bilinen
  reklam botlarının hazır mesajıyla aynıysa ban, değilse İnceleme. **Temiz, kapat** denen hesap listeden çıkar. Kanala
  ilk kez yazan, rozeti olmayan düşük seviyeli hesaplara da uygulanır. Kicklog'un mesaj araması çalışmıyorsa panelin
  üstünde uyarı çıkar, taranacak takipçiler sırada bekler (uygulama kapansa da) ve kicklog düzelince taranır.
  "Reklam botu ağına katıl" açıksa izlenen kanallarda kalıplara uyan ya da o kanalın moderatörünce banlanan reklam
  botları burada önceden banlanır. Banlanıp kalıba uymayanlar **Cross ban** sayfasına düşer.
- **İzleme modu:** moderatör olmadığın kanallar için. Chat ve o kanalın moderatörlerinin işlemleri kaydedilir; bot
  silme, timeout, ban ya da duyuru yapmaz.
- **Cross ban:** izlenen kanallarda kalıcı ban yiyenlerin listesi (timeout ve silmeler gelmez). Bot açıkken atılan
  banlar kendiliğinden düşer. **Kicklog'dan geçmiş banları çek** izlenen kanalların kicklog'daki bütün kalıcı banlarını
  getirir ve her kişinin o kanaldaki mesajlarını reklam botu kalıplarından geçirir: uyanlar **Reklam botları**
  sekmesine (tek tek ya da **Hepsini cross banla**), diğerleri mesajlarıyla birlikte **İncelenecek** sekmesine gider.
  Banlandığı kanalda mesajı olmayanların diğer kanallardaki son 10 mesajına da bakılır (İncelenecek'teki **Mesajı olmayanların
  geçmişine bak** aynısını elle yapar): en az üçte biri reklamsa Reklam botları'na geçer, değilse mesajlarıyla İncelenecek'te kalır.
  Yayıncıya hakaret gibi ciddi olanları **Cross ban**, gerisini **Geç** ile kapatırsın. Cross ban, Genel sayfasında
  cross ban'e katılan moderasyon kanallarında banlar (yazdırma modundaki kanalda yalnızca kaydedilir). Birden fazla
  kanalda banlanan kişi tek satırda görünür: banlandığı kanallar ve bütün kanallardaki mesajları birlikte; düğmeler
  kişinin hepsine uygulanır ve ban sebebine bütün kanallar yazılır. Bota yeni kalıp tanıttıktan sonra **Yeniden
  değerlendir** açıktaki kayıtları yeni kalıplarla tekrar sınıflar; uyanlar **Reklam botları**'na geçer; sürerken düğme kilitlenir ve "Değerlendiriliyor…" yazar, bitince kaç kaydın taşındığı gösterilir.
  Kalıba uymayan bir botu **Reklam botu** düğmesi elle Reklam botları'na taşır (yeniden değerlendirme geri almaz; banı
  "reklam botu" olarak kaydedilir). **Kapananlar**'da kişinin yerini şu anki
  durumu belirler: **Banlı**, **Banı açılan**, **Reklam botu**, **Geçildi**, **Geçildi, mesajı yok**. Ok, kişinin bilgisayarda
  kayıtlı mesajlarını açar (webden çekilmez). Banını açtığın kişi yeniden listeye düşmez, toplu cross ban da onu banlamaz.
  Liste panelde seçili kanala göre gösterilir: o kanalda banlı olmayanlar açık, banlı olanlar Kapananlar'da durur;
  başka kanallarda banlanıp seçili kanalda banlı olmayanlar (ör. cross ban'e sonradan katılan kanal) yeniden incelemeye
  gelir. Başka moderatörün elle attığı ya da bot kapalıyken atılan banları **Kicklog'dan geçmiş banları çek** kendi
  kanallarının kicklog'daki ban listesinden eşitler (kanal başına biraz sürer). İncelenecek satırlarında **Banla**
  yalnızca seçili kanalda, **Cross ban** bütün katılan kanallarda banlar; reklam botlarında yalnızca Cross ban vardır.
- **Spam:** son birkaç dakikada (ayarlanır, 5 dk) benzer mesajı tekrar tekrar yazana timeout atar. Arada farklı bir şey
  yazmak, sona kelime eklemek ya da boşluk oynatmak seriyi bozmaz. Açılıp kapatılabilir.
- **Caps:** art arda tamamı büyük harf yazana timeout atar. Açılıp kapatılabilir.
- **Etiket:** biri seni `@nick` ile etiketlerse son mesajlar inceleme listesine düşer.
- **Komutlar:** biri `!abone` gibi bir komut yazınca bot onu etiketleyerek ayarladığın cevabı yazar.
- **Duyurular:** yalnızca yayın açıkken, rastgele sırayla, ayarladığın aralıklarla chate yazılır; istediğin duyuruyu kutusunu kaldırıp kapatabilirsin.
  **Chat yoğunluğu** açıksa son 5 dakikadaki mesaj sayısına göre sıklaşır: chat sessizken normal aralık, ayarladığın
  dakikadaki mesaj sayısında ve üstünde yoğun aralık, arasında orantılı.
- **Cross ban:** reklam botu gibi her yerden atılması gerekenler için. "Cross ban'e katıl" açık olan kanallarda chat
  penceresindeki ban menüsünden ya da İnceleme'den **Cross ban** seçilince kullanıcı katılan bütün kanallarda kalıcı
  banlanır. Normal ban, timeout ve silme yalnızca o kanalda kalır. Reklam botları ayarındaki **Reklam botu banlarını otomatik cross
  banla** açıksa, o kanalda reklam botu diye banlanan kişi katılan diğer kanallarda da hemen banlanır (kanal başına
  açılıp kapatılır, varsayılan kapalı).
- **Ayar aktarma:** ayarları başlık başlık seçip tek satırlık bir kod (`KB2-…-`) olarak kopyala, başkasıyla paylaş. Kod yalnızca
  harf ve rakamdan oluşur, sohbet uygulamaları bozmaz; v1.0.55 ve öncesi bu kodu okuyamaz, yeni sürüm eski kodu (`KB1-…`) okur.
  Modüllerin açık/kapalı durumu da paylaşılır. Daha eski sürümlerin JSON metni de okunur. Gelen koddan hangi
  ayarların alınacağını seçersin; çakışanlar için birleştir, üstüne yaz ya da eskiyi tut sorulur. Kick girişin ve
  uygulama anahtarın metne girmez; kişisel ayarlar (nick, geçici moderatörler, Ollama adresi) başta seçili gelmez.
- **Kullanıcılar:** kimin kaç mesajı silindi, kaç kez timeout ve ban aldı, şu an banlı ya da timeout'ta mı. Filtre
  düğmelerine bir kez basınca olanlar (✓), iki kez basınca olmayanlar (✗) listelenir; seçilenlerin hepsi birden
  sağlanmalı (ör. ✓ Şu an banlı ✓ Mesajı silinmiş ✗ Timeout yemiş). **Banı açılmış**: banlandıktan sonra chate yazmış,
  panelden banı açılmış ya da kicklog'da banı açılmış görünen. **Kicklog'dan açılan banları çek** seçili kanalda
  açılan kalıcı banları kicklog'dan alıp kaydeder.
- **Reklam botları sekmesi:** Kayıtlar ve Kullanıcılar'da reklam botu kayıtları (botun yakaladıkları ve reklam botu
  diye atılan cross banlar) ayrı sekmededir; normal moderasyon takibini boğmaz. Başka sebeple atılan cross banlar
  normal sekmede kalır. Kullanıcı, bütün kayıtları reklam botuysa bot sekmesinde görünür.
- **Kullanıcı notu:** kullanıcı geçmişinde kişiye not yazılır (ör. neden banlandı). Not bütün kanallar için tektir;
  Kullanıcılar, Kayıtlar ve Cross ban listelerinde kişinin yanında görünür. Boş kaydedilirse silinir. Kick'teki ban
  sebebinden ayrıdır. **Not gir** sayfası, moderasyon kanallarında banlı olup notu olmayanları listeler (reklam botu ve
  şüpheli takip banları hariç); not yazılınca ya da ban açılınca kişi listeden çıkar.
  Sayfa açılınca reklam botu olduğu belli olanlara (reklam kalıbı, birden çok hesabın yazdığı aynı hazır mesaj ya da hiç
  mesajı olmayan düşük seviyeli eski hesap) "Reklam botu (otomatik)" notu yazılır; en çok 10 mesajı olanlara bakılır.
- **Kara liste:** takip etmek istediğin kullanıcı adlarını ekle; isme ait oka basınca bütün kanallardaki son 10 mesajı açılır.
  Yalnızca takip, ceza yok. Botun açık olmadığı kanallar için **Kicklog'dan yenile**. Liste yalnızca bu bilgisayardadır.
- **Kullanıcı geçmişi:** bir kullanıcı adı yaz (ya da Kullanıcılar'da Detay'a bas): bütün kanallardaki mesajları,
  silinen mesajları ve hangi kanalda kimden ban/timeout yediği görünür. Mesaj geçmişi bulunan her kanalın altında iki
  düğme var: **Mesaj geçmişi** o kanaldaki mesajlarını, **Moderasyon geçmişi** ban, timeout ve silmeleri ilgili
  mesajlarıyla açar. Chat penceresinde bir kullanıcıya basınca da aynı ekran açılır. Veriler
  botun kendi kayıtlarından ve [kicklog.com](https://kicklog.com)'dan gelir. Kicklog'dan bir kez yüklenen her mesaj ve
  ceza `kicklog.db` arşivine yazılır (bütün kanallar); sonraki açılışta kayıtlı olanlar hemen gösterilir, kicklog arkadan
  yenilerini ekler. Genel aramadan sonra
  panele ekli kanalların her biri kicklog'da ayrıca, kanal filtresiyle sorulur. Böylece senin kanallarındaki mesajlar
  genel aramada az çıksa da eksiksiz gelir. Bir cezanın öncesindeki
  mesajlar yüklü değilse kicklog'da o tarihten geriye 2023 başına kadar aranır. Kicklog'un resmi bir API'si yok, site değişirse yalnızca botun kendi kayıtları görünür. **Kayıtlar** sayfası seçili kanalda işlem görenleri kişi kişi listeler: yanında son işlem yazar, oka basınca diğer kayıtları açılır. Banlılar, banı açılanlar, timeout'lar ve silinen mesajlar ayrı ayrı süzülebilir. Sekmeyi kişinin güncel durumu belirler (başka moderatörün banladığı bot da notuna ya da Cross ban'deki işaretine göre Reklam botları'ndadır): banı açılan, Reklam botları ve Şüpheli takip'ten çıkıp Normal'e geçer. Şüpheli takip'te kişi takipte, inceleme bekliyor, banlı ya da temiz görünür.
- **İnceleme:** botun yaptığı her şey kanıt mesajlarıyla kayıtlıdır; oradan mesaj silebilir, timeout ya da ban atabilir,
  cezayı kaldırabilirsin.
- **Dikkat (deneysel):** kanal başına açılıp kapatılır, varsayılan kapalı. Hızlı akan chatte riskli görünen mesajları
  (kişiye hakaret, meta, yönlendirme, chat içi kavga) ayrı bir listede gösterir; bot aksiyon almaz. Eşik chat hızına göre
  yükselir, 5 dakikada yaklaşık ayarlanan sayıda mesaj düşer. Bir ad kısa sürede birçok kişinin riskli mesajında geçerse
  "toplu yüklenme" kartı açılır. Mesajın yanındaki **✗ risksiz** / **⚠ riskli** ile modele öğretirsin, model hemen
  yeniden eğitilir. Model, veri klasöründeki `dikkat-etiketler.json` dosyasından öğrenir; dosya yoksa Dikkat çalışmaz.
- Moderatörler, VIP'ler ve yayın sahibi kurallardan muaftır.

## Kurulum

### Windows

1. [Releases](../../releases/latest) sayfasından `kick-bot.exe` dosyasını indir.
2. Çift tıkla. İlk açılışta Windows "Windows kişisel bilgisayarınızı korudu" uyarısı gösterebilir:
   **Ek bilgi → Yine de çalıştır**.
3. Tarayıcıda panel açılır. **Kurulum** sayfasındaki üç adımı izle.

### Linux

```sh
curl -fsSL https://raw.githubusercontent.com/caferozpinar/KickChatbot/main/install.sh | sh
```

Sonra uygulama menüsünden **kick-bot**'u aç.

## Kullanım

- Uygulamayı açınca panel `http://localhost:8765` adresinde açılır. Panele yalnızca bu bilgisayardan ulaşılır.
- Sağ üstteki **Başlat / Durdur** düğmesi botu çalıştırır ya da bekletir.
- Bot **Yazdırma modu**nda başlar: hiçbir şeyi silmez, yalnızca ne yapacağını kaydeder. Sonuçlardan emin olunca
  Genel sayfasından kapat.
- Panel sekmesini kapatırsan bot da kapanır (tarayıcı önce sorar); üstte açtığın chat penceresi açıksa bot onunla
  çalışmaya devam eder. Kapatmak için üstteki **Kapat** düğmesi. Bot kapanınca chat penceresi de kendiliğinden kapanır.
- **Genel → Otomatik başlat** açıksa bot bilgisayar açılınca arka planda başlar (panel açılmaz; görmek için
  uygulamayı her zamanki gibi aç). Windows'ta kullanıcının başlangıç kaydına, Linux'ta `~/.config/autostart`'a yazılır.
- **Güncelleme:** uygulama her açılışta GitHub'daki son sürüme bakar; yenisi varsa panel "İndirip güncelleyeyim mi?"
  diye sorar. Onaylarsan yeni sürüm indirilir, eskisinin yerine konur ve bot yeniden başlar; ayarların silinmez.

Ayarların, kayıtların ve kicklog arşivinin (`kicklog.db`) durduğu yer: Windows'ta `%APPDATA%\kick-bot`, Linux'ta `~/.local/share/kick-bot`.

Chat penceresinde bir kanal açılınca, bot o sırada çalışmıyorduysa kaçırdığı son mesajlar (en çok 200)
[kicklog.com](https://kicklog.com)'dan çekilip kanalın kaydına eklenir; chat boş başlamaz.

### Chat penceresini her zaman üstte tutmak

- **Windows (Chrome, Edge, Brave):** Chat sekmesindeki **📌 Üstte aç** chati tarayıcının her zaman üstte duran
  penceresinde açar. Bu pencere panel sekmesine bağlıdır; panel kapanırsa o da kapanır.
- **Linux KDE (Wayland):** tarayıcının üstte tutma özelliği Wayland'da çalışmaz. KDE'ye bir pencere kuralı ekle:
  ```sh
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key title "kick-bot chat (üstte)"
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key titlematch 2
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key above true
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key aboverule 2
  kwriteconfig6 --file kwinrulesrc --group General --key count 1
  kwriteconfig6 --file kwinrulesrc --group General --key rules kickbot-chat
  qdbus6 org.kde.KWin /KWin reconfigure
  ```
  (Varsa başka kuralların, `rules` satırına virgülle eklenmeli.) Sonra **📌 Üstte aç** chati başlığı
  "kick-bot chat (üstte)" olan ayrı bir pencerede açar, kural onu üstte tutar. Üstte istemiyorsan Chat sekmesini kullan.

## Bilinmesi gerekenler

- Eski tek kanallı sürümden geçerken ayarlar yalnızca o sürümde seçili olan kanala taşınır ve açılışta yalnızca o
  kanal başlar; diğer kanallar boş başlar. Eski ayar dosyasının yedeği `config.json.bak` olarak alınır.
- Chat, Kick sitesinin kendi bağlantısından okunur; bu resmi bir yol değildir. Kick değiştirirse okuma durur ve
  düzeltme yeni sürümle gelir. Silme, timeout, ban ve duyurular resmi Kick API'sinden gider.
- Client Secret ve giriş bilgin yalnızca kendi bilgisayarında saklanır. Kimseyle paylaşma.
- **Model** sayfası isteğe bağlıdır ve kapalı gelir. Açmak için bilgisayarında [Ollama](https://ollama.com) kurulu
  olmalıdır.

## Geliştirme

```sh
pip install -r requirements.txt
python -m bot                        # panel: http://localhost:8765
python -m unittest discover tests
```

Yeni sürüm: `git tag v1.0.0 && git push --tags`. GitHub Actions Windows ve Linux dosyalarını derleyip Releases
sayfasına koyar.

| Dosya | İş |
|---|---|
| `bot/listener.py` | Chat okuma: bütün kanallar tek websocket bağlantısından |
| `bot/kick.py` | Resmi API: giriş, mesaj, silme, timeout, ban |
| `bot/rules.py` | Kurallar: yasaklı kelime, reklam botu, spam, caps, muafiyet |
| `bot/moderation.py` | Her mesaja kuralları uygular |
| `bot/announcer.py` | Duyurular |
| `bot/llm.py` | İsteğe bağlı yerel model |
| `bot/db.py` | Kayıtlar ve sayaçlar (SQLite) |
| `bot/panel.py`, `bot/panel.html` | Yönetim paneli |
| `bot/chat.html` | Çoklu kanal chat penceresi |

Lisans: MIT
