# localgrab

[English](README.md)

Videoları [yt-dlp](https://github.com/yt-dlp/yt-dlp) ile kaydeden küçük bir Chrome eklentisi. Düğmeye basarsın, indirmeyi kendi bilgisayarındaki program yapar, dosya Chrome'un normal indirilenler listesine düşer.

<img src="docs/popup.tr.png" width="360" alt="localgrab penceresi: indirme düğmesi, kalite düğmesi, iki anahtar ve biten indirmelerin listesi">

- Tek tıkla en iyi kalite, istersen çözünürlük seçimi. Site izin verdiği sürece dosyalar mp4 iner.
- Sayfa adresiyle inmeyen videolarda, izin verirsen sayfadaki akışı bulur.
- Bir sitedeki oturumunu, yalnız o site için açarsan kullanır.
- İndirdiğin siteye giden istekler dışında bilgisayarından hiçbir şey çıkmaz. Hesap, istatistik ve kayıt yok.

## İndirme hakkın olan videolar için

Kendi yüklediklerin, lisansı izin verenler ya da izin aldıkların. Telif hukuku ve sitelerin kuralları geçerlidir, bunlara uymak sana aittir. localgrab DRM aşmaz.

## Kurulum

Chrome 123 ya da üstü (veya başka bir Chromium tarayıcı), [Python](https://www.python.org/downloads/) 3.10 ya da üstü ve [ffmpeg](https://ffmpeg.org/download.html) gerekir. Bazı siteler için [Deno](https://deno.com) da gerekir.

1. [Son sürümden](https://github.com/berkanaskin/localgrab/releases/latest) "Source code (zip)" dosyasını indir, aç ve klasörü kalıcı duracağı bir yere koy.
2. Klasörün içinden kurulumu çalıştır.

   Windows (PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```
   macOS ya da Linux:
   ```sh
   sh install.sh
   ```
   Klasörün içine bir Python ortamı kurar, yt-dlp'yi oraya yükler ve oturum açtığında localgrab'ı başlatır. Yönetici izni istemez.
3. `chrome://extensions` sayfasını aç, **Geliştirici modu**nu aç, **Paketlenmemiş öğe yükle** deyip `extension` klasörünü seç.

Elle Windows 11'de denendi. macOS ve Linux'ta testler ve kurulum betiği her değişiklikte otomatik koşuyor, ama orada günlük kullanan henüz olmadı. Deneyen yazarsa sevinirim.

Yeni sürüme geçerken yeni dosyaları klasörün üstüne kopyala, kurulumu yeniden çalıştır ve `chrome://extensions` sayfasında localgrab kartındaki yenile okuna bas.

## Bir şey çalışmazsa

- **Eskiden inen bir site artık inmiyor.** Kurulumu yeniden çalıştır. yt-dlp güncellenir, çoğu zaman sorun budur.
- **"localgrab çalışmıyor" yazıyor.** Kurulumu yeniden çalıştır ya da mesajı görmek için elle başlat: `.venv\Scripts\python server\localgrab.py` (macOS ve Linux'ta `.venv/bin/python server/localgrab.py`).
- **Site oturum açmanı istiyor.** Videonun sayfasını aç, "oturumumu kullan" anahtarını aç ve yeniden dene.
- **Sayfada birden çok video var.** İlki iner. İstediğin videonun kendi sayfasını aç ya da bağlantısını yapıştır.
- **Büyük bir siteden inmiyor, diğerlerinden iniyor.** [Deno](https://deno.com) kur, sonra kurulumu yeniden çalıştır.
- **Video sessiz ya da birleştirme hatası var.** ffmpeg kurulu değil ya da PATH içinde değil.

## Kaldırma

1. Klasörün içinden kaldırma betiğini çalıştır: `powershell -ExecutionPolicy Bypass -File uninstall.ps1` (macOS ve Linux'ta `sh install.sh uninstall`).
2. Eklentiyi Chrome'dan kaldır.
3. Klasörü sil.

## Nasıl çalışıyor

Eklenti, sayfa adresini `127.0.0.1:8791` üzerindeki Python sunucusuna verir. Sunucu küçüktür, yt-dlp dışında bağımlılığı yoktur. yt-dlp geçici bir klasörde çalışır, biten dosyayı eklenti Chrome'a teslim eder, geçici kopya silinir. Sunucuyla kimin konuşabildiği ve çerezlere ne olduğu [SECURITY.md](SECURITY.md) dosyasında (İngilizce). Bilgisayarı başkalarıyla paylaşıyorsan kullanmadan önce oku.

Kurulumdan sonra testler: `.venv\Scripts\python -m unittest discover -s tests` (macOS ve Linux'ta `.venv/bin/python`).

`extension/manifest.json` içindeki `key` değişirse eklentinin kimliği de değişir. Yeni kimliği `server/localgrab.py` içindeki `EXTENSION_IDS` listesine yaz.

## Lisans

[MIT](LICENSE). yt-dlp ve ffmpeg ayrı projelerdir, kendi lisansları vardır. localgrab'ın onlarla ya da herhangi bir video sitesiyle bağı yoktur.
