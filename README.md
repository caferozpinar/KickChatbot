# kick-bot

Kick chatinde **kendi hesabınla** çalışan moderasyon botu. Ayrı bir bot hesabı yoktur: mesajı silen, timeout atan ya da
duyuru yazan sen görünürsün. Bot senin bilgisayarında çalışır, yönetim paneli tarayıcıda açılır.

## Ne yapar

- **Birden çok kanal aynı anda:** kendi kanalların ve moderatör olduğun kanallar birlikte çalışır. Her kanalın kendi
  ayarları (yasaklı kelimeler, duyurular, komutlar, reklam botları…), kayıtları ve Başlat/Durdur düğmesi vardır; panel
  üstteki listeden seçilen kanalı gösterir. Yeni eklenen kanal yazdırma modunda ve boş listelerle başlar.
- **Chat penceresi:** paneldeki **Chat** düğmesi bütün kanalların chatini yan yana açar, her sütunun tepesinde kanal
  adı. Kick'teki gibi her mesajın solunda sil, timeout ve ban; rozetler ve kullanıcı renkleri; her sütunun altında
  emote seçicili mesaj yazma alanı. Kullanıcı adına tıklayınca o kanaldaki olayları ve mesajları açılır.

- **Yasaklı kelime:** mesajı siler. Her kelime için eşleşme türünü (birebir, türevleriyle, her yerde) ve cezayı
  (standart, yalnızca sil, doğrudan timeout, doğrudan ban; kelimeye özel süreyle) ayrı seçebilirsin. Standart ceza
  ayarladığın ihlalde timeout, sonrakinde ban atar. `şeftali` yazman yeterli:
  `seftali`, `ŞEFTAAALİ`, `ş e f t a l i`, `seftal1` de yakalanır. Birden çok kelimelik kalıplar da türevleriyle
  kelime kelime eşleşir: `yarrak kafalı` yasaksa `yarrrrak kafalı` yakalanır, tek başına `yarrak` yakalanmaz.
- **Serbest kelimeler:** `oc` yasakken `ooc` gibi yazıldığı gibi serbest bıraktığın kelimeler yakalanmaz.
- **Sayaç azalması:** ihlal sayacı her kullanıcıda 30 dakikada (ayarlanır) 1 azalır.
- **Geçici moderatörler:** yazdığın kişiler bir mesajı `!sil`, `!to` gibi komutla cevaplayınca bot o işlemi yapar ve
  "kim istedi" diye kaydeder.
- **Başka moderatörler:** onların sildiği mesajlar ihlal sayacına eklenir, timeout ve ban'leri kayda geçer.
- **Hedefliyse yasak kelime:** kelime tek başına serbesttir, birine yöneltilmişse inceleme listesine düşer.
- **Reklam botları:** bet reklamı, "izleyici artışı" gibi bot mesajları yakalanınca mesaj silinir ve kullanıcı
  doğrudan kalıcı ban yer. Chatte gördüğün bot mesajını yapıştırman yeterli: ona benzeyen mesajlar yakalanır.
  `deneme bonus` gibi kelime grupları da ekleyebilirsin (hepsi geçerse yakalar). Panel, bot mesajlarından bir prompt
  oluşturur; bunu ChatGPT/Claude gibi bir yapay zekâya verip cevabını yapıştırınca kalıplar listeye eklenir. Her kalıp
  görünür, tek tek açılıp kapatılabilir. Kapalı gelir.
- **Spam:** art arda benzer mesaj yazana timeout atar.
- **Caps:** art arda tamamı büyük harf yazana timeout atar.
- **Etiket:** biri seni `@nick` ile etiketlerse son mesajlar inceleme listesine düşer.
- **!clip:** biri `!clip` ya da `!clip 45 başlık` yazınca bot senin hesabınla canlı yayından clip alır ve linkini
  chate yazar. Süre 10–180 saniye (yazılmazsa varsayılan süre), başlık yazılmazsa yayın başlığı. Kick hesap başına
  60 saniyede bir clip'e izin verir. Komutlar sayfasından kanal başına açılır; Kick'in kendi `/clip` komutunun yaptığını
  yapar. Resmi API'de clip olmadığı için sitenin uç noktalarını kullanır, Kick değiştirirse bozulabilir.
- **Kick'e bağlan:** `!clip` ve sahip olduğun emoteler senin Kick oturumunla çalışır. Panelde **Kick'e bağlan**'a
  basınca Chrome, Edge ya da Brave ile ayrı bir pencere açılır; kick.com'a bir kez giriş yaparsın, oturum alınır ve
  pencere kapanır. Pencerenin kendi profili vardır, normal tarayıcına dokunulmaz; giriş hatırlandığı için sonraki
  bağlanmalarda pencere kendiliğinden kapanır. Oturum yalnızca bu bilgisayarda saklanır.
- **Komutlar:** biri `!abone` gibi bir komut yazınca bot onu etiketleyerek ayarladığın cevabı yazar.
- **Duyurular:** yalnızca yayın açıkken, rastgele sırayla, ayarladığın aralıklarla chate yazılır; istediğin duyuruyu kutusunu kaldırıp kapatabilirsin.
- **Cross ban:** reklam botu gibi her yerden atılması gerekenler için. "Cross ban'e katıl" açık olan kanallarda chat
  penceresindeki ban menüsünden ya da İnceleme'den **Cross ban** seçilince kullanıcı katılan bütün kanallarda kalıcı
  banlanır. Normal ban, timeout ve silme yalnızca o kanalda kalır.
- **Ayar aktarma:** ayarları başlık başlık seçip metin olarak kopyala, başkasıyla paylaş. Gelen metinden hangi
  ayarların alınacağını seçersin; çakışanlar için birleştir, üstüne yaz ya da eskiyi tut sorulur. Kick girişin ve
  uygulama anahtarın metne girmez; kişisel ayarlar (nick, geçici moderatörler, Ollama adresi) başta seçili gelmez.
- **Kullanıcılar:** kimin kaç mesajı silindi, kaç kez timeout ve ban aldı, şu an banlı ya da timeout'ta mı; Detay'a
  basınca olayları ve bütün mesajları altında açılır. **Kayıtlar** sayfasında kanaldaki bütün işlemler aranabilir.
- **İnceleme:** botun yaptığı her şey kanıt mesajlarıyla kayıtlıdır; oradan mesaj silebilir, timeout ya da ban atabilir,
  cezayı kaldırabilirsin.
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
- Tarayıcı sekmesini kapatmak botu durdurmaz. Tamamen kapatmak için Genel → **Uygulamayı kapat**.
- Güncellemek için yeni sürümü indirip eskisinin yerine koy; ayarların silinmez.

Ayarların ve kayıtların durduğu yer: Windows'ta `%APPDATA%\kick-bot`, Linux'ta `~/.local/share/kick-bot`.

### Chat penceresini her zaman üstte tutmak

- **Windows (Chrome, Edge, Brave):** chat penceresindeki **📌 Daima üstte tut** düğmesine bas. Pencere, başka
  uygulamaya geçsen de en üstte kalır.
- **Linux KDE (Wayland):** tarayıcının üstte tutma özelliği Wayland'da çalışmaz. KDE'ye bir pencere kuralı ekle:
  ```sh
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key title "kick-bot chat"
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key titlematch 2
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key above true
  kwriteconfig6 --file kwinrulesrc --group kickbot-chat --key aboverule 2
  kwriteconfig6 --file kwinrulesrc --group General --key count 1
  kwriteconfig6 --file kwinrulesrc --group General --key rules kickbot-chat
  qdbus6 org.kde.KWin /KWin reconfigure
  ```
  (Varsa başka kuralların, `rules` satırına virgülle eklenmeli.) Sonra normal chat penceresi hep üstte kalır.

## Bilinmesi gerekenler

- Eski tek kanallı sürümden geçerken ayarlar yalnızca o sürümde seçili olan kanala taşınır ve açılışta yalnızca o
  kanal başlar; diğer kanallar boş başlar. Eski ayar dosyasının yedeği `config.json.bak` olarak alınır.
- Chat, Kick sitesinin kendi bağlantısından okunur; bu resmi bir yol değildir. Kick değiştirirse okuma durur ve
  düzeltme yeni sürümle gelir. Silme, timeout, ban ve duyurular resmi Kick API'sinden gider.
- Client Secret, giriş bilgin ve Kick oturumun yalnızca kendi bilgisayarında saklanır. Kimseyle paylaşma; kick.com
  çerezlerini (session_token) bir yere yapıştırdıysan Kick'ten çıkış yapıp tekrar gir, eski oturum geçersiz olur.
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
