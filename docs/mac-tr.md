# MediaHub Bot · Mac kurulumu

**Telegram’da bağlantı gönder → kaliteyi seç → videoyu kaydet.**

Kurulumu bilgisayarında bir kez yap. Sonrasında telefonundan da kullanabilirsin. **Bilgisayar açık, uyanık ve internete bağlı kalmalı.** Bot yalnızca eşleştirdiğin hesaba özel sohbette yanıt verir.

45 MB üzerindeki videolar için en altta **İsteğe bağlı 2 GB modu** var. Önce standart kurulumu bitir.

Daha önce kurduysan doğrudan **Güncelleme** bölümüne geç.

## 1. Telegram’da kendi botunu oluştur

[BotFather](https://t.me/BotFather) sohbetinde `/newbot` gönder. Botuna bir isim, ardından sonu `bot` ile biten bir kullanıcı adı ver. BotFather sana botun anahtarını (token) verir. Bu anahtarı sakla. Yalnızca Terminal içindeki gizli kurulum alanına yapıştır.

## 2. Bilgisayarına kur

[Son sürümün](https://github.com/Crdksnn/MediaHubBot/releases/latest) **Assets** bölümünden **MediaHubBot-Mac.zip** dosyasını İndirilenler klasörüne kaydet. Paket sürümünü `VERSION` dosyasında görebilirsin.

ZIP otomatik açılmadıysa çift tıkla. İndirilenler’de `MediaHubBot` klasörü görünmeli. **⌘ + Boşluk** ile Terminal’i aç. Aşağıdaki satırı yapıştırıp Enter’a bas.

```sh
cp -R ~/Downloads/MediaHubBot/. ~/MediaHubBot/ && bash ~/MediaHubBot/install.sh
```

Kurulum Python 3.12 ve FFmpeg’i kontrol eder. Eksikler için [Homebrew](https://brew.sh) gerekirse önce onu kurup aynı komutu yinele. Eksik araçların kurulması için sorulduğunda `yes` yaz. Bot, ana klasöründeki `~/MediaHubBot` dizinine kurulur.

## 3. Kendi Telegram hesabını eşleştir

1. **Terminal** içinde token istendiğinde yapıştırıp Enter’a bas. Yazdıklarının görünmemesi normal.
2. Ekrandaki `@kullanıcıadı` senin botuna aitse `yes` yazıp Enter’a bas.
3. **Telegram** içinde kendi botunu aç, gerekirse **Başlat** düğmesine dokun. Beş dakika içinde Terminal’daki `/pair` ile başlayan satırın tamamını bu özel sohbete gönder. Kodu BotFather’a veya başkasına iletme.
4. Terminal’da **Paired** yazısını bekle. Süre dolarsa önceki kurulumun son komutunu tekrar çalıştırıp yeni kodu kullan.

Oturum açtığında otomatik başlatma sorusuna **yes** yaz. Kurulum tamamlanınca Terminal’i kapatabilirsin.

## 4. İlk videonu indir

1. Botuna `/status` gönder. **Ready** yazıyorsa hazırsın. Uyku modundaysa `/restart` gönder.
2. İndirme iznin olan kısa ve herkese açık bir YouTube, Instagram veya X videosunun bağlantısını gönder. Tek seferde bir video işlenir.
3. On dakika içinde istediğin çözünürlüğün yanındaki **Download** düğmesine dokun. Standart sınır video başına **45 MB**. Gerekirse daha düşük bir kalite seç.
4. **✅ Video sent.** yazınca botun gönderdiği ayrı video mesajını aç. Videonun menüsünden cihazına kaydet. Kendi bağlantının altındaki oynatıcı yalnızca önizlemedir.

### İlerleme çubuğunu nasıl okurum?

| Ekranda gördüğün | Anlamı |
|---|---|
| 📥 Downloading | İndirme sürüyor. YouTube’da ses ve görüntü birlikte iniyor. |
| ██████░░░░ 60% | Toplam verinin %60’ı indi. Boyut bilinmiyorsa yalnızca indirilen miktar ve hız gösterilir. |
| Download ETA ≈ 01:30 | İndirme için yaklaşık 1 dakika 30 saniye kaldı. Hazırlama ve yükleme ayrıca zaman alır. |
| 📤 Sending to Telegram | Dosya hazır. Hareketli iki blok gönderimin sürdüğünü gösterir. Bu aşamada yüzde ölçülmez. **Elapsed** yükleme başlayalı geçen süredir. |

İndirme ve gönderim sırasında mesaj yaklaşık 5 saniyede bir güncellenir. Kısa videolarda bazı aşamalar görünmeden bitebilir.

**Komutlar** · `/status` durumu gösterir · `/cancel` işlemi iptal eder · `/stop` botu uyutur · `/restart` uyandırır veya yeniden başlatır.

## Güncelleme

Devam eden işi bitir. Yeni ZIP’i indir. Ayarlarının bulunduğu `.env` dosyasını sakla ve paylaşma. Token yanlışlıkla paylaşıldıysa BotFather’da `/revoke` ile iptal et.

İndirilenler’deki eski açılmış kopyayı başka yere taşı. Yeni ZIP’i açıp 2. adımdaki komutu tekrarla. Otomatik başlatmaya `yes` de. Kurulu `~/MediaHubBot` klasörünü koru.

## Bot yanıt vermiyorsa

Önce bilgisayarın uyanık olduğunu ve eşleştirdiğin hesaptan doğru bota yazdığını kontrol et. Aşağıdaki ilk iki satırla servisin durumunu görebilirsin.

```sh
cd ~/MediaHubBot
.venv/bin/python scripts/service.py status
```

Servis durduysa aynı pencerede `.venv/bin/python scripts/service.py install` çalıştır. Otomatik başlatmayı kaldırmak için son sözcüğü `remove` yap.

## Birden fazla öğeli Instagram gönderileri

Bir gönderide birden fazla video varsa bot her video için bir düğme gösterir, örneğin **🎬 Item 2 · 720 × 1280**. Birine dokununca o videonun kalite menüsü gelir. Gönderideki fotoğraflar atlanır. Instagram uygulamasından paylaşılan linkler açık olan öğeyi içermez. Tarayıcıda instagram.com'da gönderide ilerledikçe adres `…?img_index=3` gibi değişir. Bu adresi kopyalarsan bot doğrudan o öğeye gider.

## Instagram story'leri (isteğe bağlı)

Instagram story'leri yalnızca giriş yapmış hesaplara gösteriyor. İndirmek için botun çalıştığı bilgisayarda **kendi** Instagram hesabını bağlarsın. Bağlamadıkça bu özellik kapalı kalır.

**Önce bunu oku.** Instagram'ın koşulları izinsiz otomatik veri toplamaya izin vermiyor. Bu yüzden Instagram hesabını uyarabilir veya geçici olarak kısıtlayabilir. Kaydedilen oturum anahtarı, o oturum kapatılana kadar hesabına tam erişim sağlar. Anahtar bot klasöründeki gizli `.instagram_session` dosyasında durur ve yalnızca `www.instagram.com` adresine gönderilir. Git'e ve indirme ZIP'lerine hiçbir zaman eklenmez. Başlamadan önce Instagram'da iki adımlı doğrulamayı aç.

1. Bilgisayarında Chrome veya Edge'de **gizli pencere** aç, `https://www.instagram.com` adresine git ve kendi hesabınla giriş yap.
2. Geliştirici araçlarını Cmd+Option+I ile aç. **Application → Storage → Cookies → https://www.instagram.com** bölümüne git.
3. `sessionid` satırını seç, **Value** değerine çift tıkla ve kopyala.
4. Gizli pencereyi çıkış yapmadan kapat. Çıkış yaparsan botun kullandığı oturum da kapanır.
5. Aşağıdaki satırları çalıştır, istenince değeri yapıştır. Ekranda hiçbir şey görünmez, bu normal.

   ```sh
   cd ~/MediaHubBot
   .venv/bin/python instagram_session.py
   ```

6. Bota bir **video** story bağlantısı gönder ve kaliteyi seç. `/instagram` hesabın bağlı olup olmadığını gösterir.

**Oturum anahtarını asla Telegram'a, bir siteye veya mesaja yapıştırma.** Sızarsa o oturumu Instagram'dan kapat.

Bağlantıyı kaldırmak için bota `/instagram_off` gönder ya da aynı komutu sonuna `remove` ekleyerek çalıştır. Ardından oturumu Instagram'da **Hesaplar Merkezi → Şifre ve güvenlik → Giriş yaptığın yerler** bölümünden kapat.

Sınırlar: yalnızca kendi hesabının görebildiği video story'ler iner. Fotoğraf story'leri ve öne çıkanlar desteklenmez. Story'ler 24 saat sonra kalkar. Hesap bağlıysa bot onu gönderiler için de kullanır, ama yalnızca Instagram oturumsuz ziyaretçilere video göstermediğinde.

Ana hesabın yerine bot için açtığın ayrı bir Instagram hesabını da bağlayabilirsin. Bot o zaman yalnızca o hesabın gördüklerini görür: herkese açık hesaplar ve hesabın takip ettiği gizli hesaplar.

Bir story inmezse şunu çalıştır ve son satıra bak. `200 status=ok, items=1` görürsen Instagram story'yi döndürmüş demektir. Çıktıda oturum anahtarı hiçbir zaman görünmez.

```sh
cd ~/MediaHubBot
.venv/bin/python scripts/story_check.py "STORY_LINKİ"
```

## İsteğe bağlı 2 GB modu

**Sadece 45 MB üzerindeki dosyalar için gerekli.** Bu modda sınır video başına 2000 MB. Geçici kopyalar için birkaç GB boş alan bırak. `/status` zaten **Local API · 2000 MB** gösteriyorsa bu bölümü atla.

### A. Sunucuyu bir kez kur

ZIP, [Telegram’ın resmî sunucusunu](https://github.com/tdlib/telegram-bot-api) içermez. Aşağıdaki adımlar Homebrew, Git ve Apple komut satırı araçlarını kullanır. Mac’te otomatik başlatma açık olmalı. Terminal’de satırları sırayla çalıştır. Derleme birkaç dakika sürebilir. Bir satır hata verirse orada dur.

```sh
cd ~/MediaHubBot
brew install cmake gperf openssl@3
mkdir -p -m 700 .local-api
git clone https://github.com/tdlib/telegram-bot-api.git .local-api/source
git -C .local-api/source checkout 5df614c91dab8662cfbb24a501ec89949fdcfebb
git -C .local-api/source submodule update --init --recursive
cmake -S .local-api/source -B .local-api/build -DCMAKE_BUILD_TYPE=Release -DOPENSSL_ROOT_DIR="$(brew --prefix openssl@3)"
cmake --build .local-api/build --target telegram-bot-api -j 4
install -m 700 .local-api/build/telegram-bot-api .local-api/telegram-bot-api
.local-api/telegram-bot-api --version
```

Son satırda **Bot API 10.5** görünmeli.

### B. Botu bağla

1. [my.telegram.org](https://my.telegram.org) sitesinde **API development tools** bölümünü aç. Gerekirse yeni uygulama oluşturup **Bot / Server** seç. Buradaki `api_id` ve `api_hash` bilgilerini gizli tut.
2. Devam eden iş bitince Telegram’da kendi botuna `/stop` yaz. Uyku mesajını bekle.
3. Terminal’de şu iki satırı çalıştır.

```sh
cd ~/MediaHubBot
.venv/bin/python local_api.py
```

4. Önce `api_id`, ardından `api_hash` değerini gir. Her seferinde Enter’a bas. Geçiş için `evet` yaz. Telegram bulut moduna dönüşü 10 dakika engelleyebilir.
5. Servis yeniden başlayınca botuna `/restart`, ardından `/status` gönder. **Local API · 2000 MB** görünmeli. Bundan sonra videoları eskisi gibi bağlantı göndererek indirebilirsin.

**Geri dönüş** için en az 10 dakika bekle. B bölümündeki 2. ve 3. adımları yinele. Bulut moduna dönüşü onayla. Botu uyandırıp `/status` ile kontrol et.

`.local-api` dizininde kimlik bilgileri ve sunucu verileri şifrelenmeden saklanır. Bu klasörü ve `.env` dosyasını paylaşma. Sunucunun 18081 bağlantı noktasını internete açma.
