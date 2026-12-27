# SkinPulse: Türkçe ayrıntılar

[README'ye dön](../README.md#türkçe)

## Özellikler

**SkinPulse** (piyasanın nabzı), CS2 skin fiyatlarını Steam'den takip eden, geçmiş fiyatları analiz eden ve geri testle seçilen modellerle fiyat tahmini yapan bir web uygulaması. Arka uç FastAPI ve SQLite, ön yüz HTML, CSS, JavaScript ve Chart.js ile yazıldı. Kurulum adımları [README](../README.md#yerelde-çalıştırma) dosyasında.

Market sekmesindeki **Tüm Skinler** tablosu takip listesinden bağımsız olarak bütün skinleri (16 binden fazla eşya) fiyat, değişim, hacim, 30 günlük tahmin ve sinyal ile gösterir; veri Skinport'tan tek istekte gelir ve 15 dakikada bir yenilenir. Arama çubuğu resimli otomatik tamamlama, yazım hatası toleransı ve "ak redline ft", "st awp", "kelebek fade" gibi kısaltmalarla çalışır. İlk kurulumda `pip install -r requirements.txt` (yeni: `brotli`) çalıştırın.

Genel Bakış'ın yan sütununda favoriler, son bakılan skinler, piyasa ruh hali, takip listesinin özeti, alarmlar, tek tıkla fiyat alarmı ve piyasa takvimi vardır. Her skin favorilere eklenebilir, `?` tuşu klavye kısayollarını gösterir, tablolar CSV olarak indirilebilir.

Diğer özellikler: **Kasalar** sekmesi (kasa fiyatları ve kasa açmanın beklenen değeri), **E-sporcular** sekmesi (HLTV ilk 10 takımın skinleri) ve herhangi bir herkese açık Steam envanterinin derin analizi (float, desen, çıkartma, risk, çeşitlilik, tut/sat/izle önerileri), yedi modelli ve geri testle seçilen **tahmin** (senaryolar, geçmiş karnesi, riskler), yazım hatası ve argoyu anlayan **CS2 AI**, `Ctrl+K` komut paleti, satış hesaplayıcı, her skine hedef fiyat ve not, "son ziyaretinden beri" özeti, hazır/kayıtlı filtreler, karşılaştırma sepeti, Genel Bakış'ta **piyasa ısı haritası** (kutu = işlem hacmi, renk = değişim) ve 0-100 **piyasa ruh hali** göstergesi, her skin için indirilebilir/paylaşılabilir **skin kartı** görseli ve Google/yapay zeka aramaları için JavaScript'siz `/skins` ve `/skin/<ad>` sayfaları.

**Trade-up** sekmesi kontratın olası sonuçlarını, ihtimallerini ve beklenen değerini hesaplar, o anki fiyatlarla kârlı görünen kontratları listeler. Keşfet sekmesindeki **loadout kurucu** girilen bütçeye sığan bıçak, eldiven, tüfek ve tabanca takımı önerir.

**Takas** sekmesi iki tarafın güncel değerini karşılaştırır, **Kasa aç** sekmesi gerçek oranlarla kasa açmayı dener, **Renge göre** sekmesi seçilen renge ya da elindeki skine uyan skinleri bulur. Oyuna yeni skinler gelince renkleri eklemek için kendi bilgisayarında `python tools/make_colors.py` çalıştır (`pillow` ve `numpy` gerekir) ve `seed/renkler.json` dosyasını GitHub'a gönder.

## Telegram ve Discord botu

Skin fiyatı sorma (`/fiyat ak redline ft`), fiyat alarmı (`/alarm awp asiimov ft 95`, `/alarm redline 1200 tl`) ve her gün piyasa özeti (ruh hali, en çok yükselen/düşen, en çok işlem gören; pazartesi haftanın skinleri). Kurulum:

1. Telegram'da [@BotFather](https://t.me/BotFather)'a `/newbot` yaz, bota ad ver, verdiği anahtarı Render'da `TELEGRAM_BOT_TOKEN` olarak ekle. Servis yeniden başlayınca bot kendini kurar.
2. Bota `/id` yaz, çıkan sayıyı `TELEGRAM_ADMIN_CHAT_ID` olarak ekle (alarmların yedeği burada sabit mesaj olarak durur, silme).
3. İstersen bir Telegram kanalı aç, botu kanala yönetici yap, kanal adını (`@kanal_adi`) `TELEGRAM_CHANNEL_ID` olarak ekle: günlük özet oraya düşer.
4. Discord için en kolayı: kanal ayarları > Entegrasyonlar > Webhook oluştur, adresi `DISCORD_WEBHOOK_URL` olarak ekle. Eğik çizgi komutları için [Discord Developer Portal](https://discord.com/developers/applications)'da uygulama aç; `DISCORD_APP_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_BOT_TOKEN` değerlerini ekle, *Interactions Endpoint URL* alanına `https://<site>/bot/discord` yaz, sitenin alt bilgisindeki "Discord botu" bağlantısıyla botu sunucuna ekle.

## Telefona uygulama olarak yükleme

Android'de Chrome/Edge/Opera ile siteyi açınca üstte ve altta "Uygulamayı yükle" çıkar; iPhone'da Safari'de Paylaş > Ana Ekrana Ekle. Uygulama tam ekran açılır, son görülen sayfalar ve fiyatlar internet yokken de açılır. Bildirim zili açılınca fiyat alarmları uygulama kapalıyken de telefona bildirim olarak gelir (iPhone'da iOS 16.4+ ve ana ekrandan açılmış olmalı). Sunucu alarmları birkaç dakikada bir kontrol eder. Render'da sabit anahtar için bir kez `python tools/make_vapid.py` çalıştırıp çıkan `CS2_VAPID_PUBLIC_KEY` ve `CS2_VAPID_PRIVATE_KEY` değerlerini *Environment*'a ekle (zorunlu değil; eklenmezse her yeni yayından sonra telefonlar siteyi bir kez açınca kendiliğinden yeniden abone olur).

## Dil

Sağ üstteki TR/EN düğmesi tüm siteyi (grafikler, bildirimler ve CS2 AI cevapları dahil) Türkçe ya da İngilizce yapar. Yeni bir metin eklerken Türkçe ve İngilizce karşılığını `i18n-dict.js` dosyasına bir satır olarak yazmak yeterli.

## Yayına alma (ücretsiz, Render)

1. [render.com](https://render.com)'a GitHub hesabınla gir (ücretsiz plan kart istemez).
2. **New > Blueprint** ile bu repoyu seç. Render `render.yaml` dosyasını okuyup servisi kendisi kurar (ücretsiz plan, Frankfurt).
3. İstersen `ANTHROPIC_API_KEY` yapıştır; boş bırakırsan CS2 AI kural motoruyla çalışır.
4. İlk kurulum birkaç dakika sürer, site `https://cs2-market-analytics.onrender.com` gibi bir adreste açılır.

Yayındaki sitede ziyaretçiler takip listesini değiştiremez; alarm, bildirim ve envanter her ziyaretçinin kendi tarayıcısında saklanır; hesap açan ya da bildirimleri açan ziyaretçinin ilgili verisi sunucuda da tutulur (alt bilgideki "Verilerimi indir / Yedeği yükle" ile taşınır). Yönetici olarak skin eklemek için siteyi bir kez `market.html?admin=ANAHTAR` ile aç (anahtar Render'da *Environment* altındaki `CS2_ADMIN_TOKEN`). Ücretsiz planda sunucu 15 dakika ziyaretçi olmazsa uyur, ilk açılış yaklaşık bir dakika sürer ve disk her yeniden başlatmada sıfırlanır; veritabanı her açılışta `seed/seed.db.gz` dosyasından kurulur. `DATABASE_URL` ayarlıysa takip listesi, fiyat kayıtları ve günlük piyasa kayıtları saatte bir ve sunucu kapanırken aynı Postgres'e yazılır, açılışta geri yüklenir (`server/history_store.py`, günde yaklaşık 70 KB). Çalıştığını `/site-info` adresindeki `history` bölümünden görebilirsin: `enabled` true, `saved_at` son kayıt zamanı. Ayarlı değilse daha yeni geçmiş yayınlamak için kendi bilgisayarında `python tools/make_seed.py` çalıştırıp GitHub'a gönder. Steam çerezini (`STEAM_LOGIN_SECURE`) asla sunucuya koyma.

## Kullanıcı hesabı

Ziyaretçiler kullanıcı adı ve şifreyle (e-posta gerekmez) hesap açınca favoriler, alarmlar, hedef fiyat ve notlar, filtreler, envanter ve ayarlar tüm cihazlarında aynı olur. Render'ın diski her yayında sıfırlandığı için hesaplar ücretsiz bir Postgres'te durur: [neon.com](https://neon.com)'da kartsız proje aç (bölge Frankfurt), bağlantı adresini Render'da `DATABASE_URL` olarak ekle. Şifreni unutursan hesap açarken verilen kurtarma koduyla yeni şifre belirlenir.

Bütün ortam değişkenleri: [deployment.md](deployment.md#environment-variables)
