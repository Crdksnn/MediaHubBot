# MediaHub Bot · Windows kurulumu

**Telegram’da bağlantı gönder → kaliteyi seç → videoyu kaydet.**

Kurulumu bilgisayarında bir kez yap. Sonrasında telefonundan da kullanabilirsin. **Bilgisayar açık, uyanık ve internete bağlı kalmalı.** Bot yalnızca eşleştirdiğin hesaba özel sohbette yanıt verir.

Daha önce kurduysan doğrudan **Güncelleme** bölümüne geç.

## 1. Telegram’da kendi botunu oluştur

[BotFather](https://t.me/BotFather) sohbetinde `/newbot` gönder. Botuna bir isim, ardından sonu `bot` ile biten bir kullanıcı adı ver. BotFather sana botun anahtarını (token) verir. Bu anahtarı sakla. Yalnızca PowerShell içindeki gizli kurulum alanına yapıştır.

## 2. Bilgisayarına kur

[Son sürümün](https://github.com/Crdksnn/MediaHubBot/releases/latest) **Assets** bölümünden **MediaHubBot-Windows.zip** dosyasını İndirilenler klasörüne kaydet. Paket sürümünü `VERSION` dosyasında görebilirsin.

Windows 10 veya 11’de Başlat menüsünden **PowerShell** aç. Python 3.12 ve FFmpeg eksikse aşağıdaki komutları sırayla çalıştır.

```powershell
winget install --id Python.Python.3.12 -e --source winget
winget install --id Gyan.FFmpeg -e --source winget
```

PowerShell’i kapatıp yeniden aç. ZIP’i elle açmadan bu satırları sırayla çalıştır.

```powershell
Expand-Archive ~\Downloads\MediaHubBot-Windows.zip -DestinationPath ~ -Force
cd ~\MediaHubBot
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe pair.py
```

## 3. Kendi Telegram hesabını eşleştir

1. **PowerShell** içinde token istendiğinde yapıştırıp Enter’a bas. Yazdıklarının görünmemesi normal.
2. Ekrandaki `@kullanıcıadı` senin botuna aitse `yes` yazıp Enter’a bas.
3. **Telegram** içinde kendi botunu aç, gerekirse **Başlat** düğmesine dokun. Beş dakika içinde PowerShell’daki `/pair` ile başlayan satırın tamamını bu özel sohbete gönder. Kodu BotFather’a veya başkasına iletme.
4. PowerShell’da **Paired** yazısını bekle. Süre dolarsa önceki kurulumun son komutunu tekrar çalıştırıp yeni kodu kullan.

Botu arka planda başlatmak ve her oturum açışında çalıştırmak için aynı PowerShell penceresinde şunu çalıştır.

```powershell
.venv\Scripts\python.exe scripts\windows_service.py install
```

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

PowerShell’de sırayla çalıştır.

```powershell
cd ~\MediaHubBot
.venv\Scripts\python.exe scripts\windows_service.py remove
Expand-Archive ~\Downloads\MediaHubBot-Windows.zip -DestinationPath ~ -Force
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\windows_service.py install
```

## Bot yanıt vermiyorsa

Önce bilgisayarın uyanık olduğunu ve eşleştirdiğin hesaptan doğru bota yazdığını kontrol et. Aşağıdaki ilk iki satırla servisin durumunu görebilirsin.

```powershell
cd ~\MediaHubBot
.venv\Scripts\python.exe scripts\windows_service.py status
```

Servis durduysa aynı pencerede `.venv\Scripts\python.exe scripts\windows_service.py install` çalıştır. Otomatik başlatmayı kaldırmak için son sözcüğü `remove` yap.

## Birden fazla öğeli Instagram gönderileri

Bir gönderide birden fazla video varsa bot her video için bir düğme gösterir, örneğin **🎬 Item 2 · 720 × 1280**. Birine dokununca o videonun kalite menüsü gelir. Gönderideki fotoğraflar atlanır. Instagram uygulamasından paylaşılan linkler açık olan öğeyi içermez. Tarayıcıda instagram.com'da gönderide ilerledikçe adres `…?img_index=3` gibi değişir. Bu adresi kopyalarsan bot doğrudan o öğeye gider.

## Instagram story'leri (isteğe bağlı)

Instagram story'leri yalnızca giriş yapmış hesaplara gösteriyor. İndirmek için botun çalıştığı bilgisayarda **kendi** Instagram hesabını bağlarsın. Bağlamadıkça bu özellik kapalı kalır.

**Önce bunu oku.** Instagram'ın koşulları izinsiz otomatik veri toplamaya izin vermiyor. Bu yüzden Instagram hesabını uyarabilir veya geçici olarak kısıtlayabilir. Kaydedilen oturum anahtarı, o oturum kapatılana kadar hesabına tam erişim sağlar. Anahtar bot klasöründeki gizli `.instagram_session` dosyasında durur ve yalnızca `www.instagram.com` adresine gönderilir. Git'e ve indirme ZIP'lerine hiçbir zaman eklenmez. Başlamadan önce Instagram'da iki adımlı doğrulamayı aç.

1. Bilgisayarında Chrome veya Edge'de **gizli pencere** aç, `https://www.instagram.com` adresine git ve kendi hesabınla giriş yap.
2. Geliştirici araçlarını F12 ile aç. **Application → Storage → Cookies → https://www.instagram.com** bölümüne git.
3. `sessionid` satırını seç, **Value** değerine çift tıkla ve kopyala.
4. Gizli pencereyi çıkış yapmadan kapat. Çıkış yaparsan botun kullandığı oturum da kapanır.
5. Aşağıdaki satırları çalıştır, istenince değeri yapıştır. Ekranda hiçbir şey görünmez, bu normal.

   ```powershell
   cd ~\MediaHubBot
   .venv\Scripts\python.exe instagram_session.py
   ```

6. Bota bir **video** story bağlantısı gönder ve kaliteyi seç. `/instagram` hesabın bağlı olup olmadığını gösterir.

**Oturum anahtarını asla Telegram'a, bir siteye veya mesaja yapıştırma.** Sızarsa o oturumu Instagram'dan kapat.

Bağlantıyı kaldırmak için bota `/instagram_off` gönder ya da aynı komutu sonuna `remove` ekleyerek çalıştır. Ardından oturumu Instagram'da **Hesaplar Merkezi → Şifre ve güvenlik → Giriş yaptığın yerler** bölümünden kapat.

Sınırlar: yalnızca kendi hesabının görebildiği video story'ler iner. Fotoğraf story'leri ve öne çıkanlar desteklenmez. Story'ler 24 saat sonra kalkar. Hesap bağlıysa bot onu gönderiler için de kullanır, ama yalnızca Instagram oturumsuz ziyaretçilere video göstermediğinde.

Ana hesabın yerine bot için açtığın ayrı bir Instagram hesabını da bağlayabilirsin. Bot o zaman yalnızca o hesabın gördüklerini görür: herkese açık hesaplar ve hesabın takip ettiği gizli hesaplar.

Bir story inmezse şunu çalıştır ve son satıra bak. `200 status=ok, items=1` görürsen Instagram story'yi döndürmüş demektir. Çıktıda oturum anahtarı hiçbir zaman görünmez.

```powershell
cd ~\MediaHubBot
.venv\Scripts\python.exe scripts\story_check.py "STORY_LINKİ"
```
