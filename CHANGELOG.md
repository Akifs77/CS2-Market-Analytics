# Changelog

Notable changes to SkinPulse, newest first. The project has no version numbers yet, so entries are grouped by date.

Önemli değişiklikler, en yeni en üstte. Henüz sürüm numarası olmadığı için kayıtlar tarihe göre gruplanır.

## 2027-01-01

- Pages open faster: the market page sends about half as many requests, list pictures are three to nine times smaller, and the server does less than half the work per visit. / Sayfalar daha hızlı açılıyor: pazar sayfası yaklaşık yarısı kadar istek gönderiyor, listedeki resimler üç ile dokuz kat daha küçük, sunucu her ziyarette yarısından az iş yapıyor.
- Signals, price history and the market overview no longer make visitors wait for a recalculation; a new price only recalculates that skin. / Sinyaller, fiyat geçmişi ve piyasa özeti ziyaretçiyi yeniden hesap için bekletmiyor; yeni fiyat yalnızca o skini yeniden hesaplatıyor.
- The market and skin pages no longer jump while they load. / Pazar ve skin sayfaları açılırken kaymıyor.

## 2026-12-30

- Old copies of the price table are dropped as soon as a new one arrives, so the server stays under its memory limit. / Yeni fiyat tablosu gelince eskisinin kopyaları hemen siliniyor; sunucu bellek sınırının altında kalıyor.

## 2026-12-27

- The skin page shows the last known price at once, with its age, while the current one is being fetched. / Skin sayfası güncel fiyat gelene kadar son bilinen fiyatı, kaç saatlik olduğunu yazarak hemen gösterir.
- The server uses less memory after each market refresh. / Sunucu her piyasa yenilemesinden sonra daha az bellek kullanır.
- Trade check: add or paste both sides of a trade and see who gains, what it looked like a week and a month ago, and which skins would even it out. Shareable link. / Takas hesabı: iki tarafı ekle ya da listeyi yapıştır; kimin kazandığını, bir hafta ve bir ay önceki farkı ve takası denkleştirecek skinleri gör. Bağlantıyla paylaşılır.
- Case opening simulator with Valve's odds and today's prices, up to 1,000 cases at once, plus what 1,000 other people would end up with. / Valve oranları ve bugünkü fiyatlarla kasa açma simülatörü: tek seferde 1.000 kasaya kadar; aynısını 1.000 kişi yapsa ne olacağını da gösterir.
- Find skins by colour, or the knives and gloves that match a skin you own; the loadout builder can keep to a colour. / Renge göre ya da elindeki skine uyan bıçak ve eldivenleri bul; loadout kurucu da tek renkte set kurabilir.
- Loadout pictures are no longer cut off at the bottom. / Loadout resimleri alttan kesilmiyor.

## 2026-12-25

- Quieter design in every tab: comparison, wear and indicators are tables instead of cards, and charts share one plain style. / Bütün sekmelerde daha sade tasarım: karşılaştırma, aşınma ve göstergeler kart yerine tablo, grafikler tek ve sade biçimde.
- The forecast chart also shows the last 30 days of real prices; forecast accuracy lists the tested models. / Tahmin grafiği son 30 günün gerçek fiyatını da gösterir; tahmin isabeti denenen modelleri listeler.
- Shorter, plainer interface text and readable dates in both languages. / İki dilde daha kısa, daha sade metinler ve okunur tarihler.
- Removed sidebar cards that repeated other parts of the page (tips, quick actions, top movers). / Sayfanın başka yerini tekrarlayan yan kartlar kaldırıldı (ipuçları, hızlı işlemler, yükselen ve düşen).
- The assistant answers first and explains after: buy, sell, hold, when, where, "is $20 a good price" and colour questions get their own answers from the data. / Asistan önce cevabı verir, sonra açıklar: al, sat, bekle, ne zaman, nerede, "20 dolara alınır mı" ve renk soruları veriye dayalı kendi cevabını alır.
- Filler openings and closings removed from the assistant's answers; it remembers the skin in longer chats. / Asistanın kalıp giriş ve kapanış cümleleri kalktı; uzun sohbette konuşulan skini hatırlar.

## 2026-12-23

- Price alerts and the manual inventory work with every skin, not only the tracked ones. / Fiyat alarmı ve elle girilen envanter yalnızca takip edilenlerle değil, bütün skinlerle çalışır.
- Shorter README with screenshots; the details moved to `docs/`. / README kısaldı ve ekran görüntüleri eklendi, ayrıntılar `docs/` klasörüne taşındı.
- Tests run automatically on every pull request and every push to `main`. / Testler her pull request'te ve `main` dalına her gönderimde kendiliğinden çalışır.
- English home page and separate pages for weapons and cases. / İngilizce ana sayfa, silahlar ve kasalar için ayrı sayfalar.
- Doppler phases have their own prices; case-opening and trade-up calculations corrected. / Doppler fazlarının kendi fiyatı var; kasa açma ve trade-up hesapları düzeltildi.
- The assistant asks for your consent before a question is sent to Claude. / Asistan, soruyu Claude'a göndermeden önce iznini ister.
- Faster forecasts, and price history that survives server restarts. / Daha hızlı tahmin ve sunucu yeniden başlayınca kaybolmayan fiyat geçmişi.
- Contribution and security guides, issue and pull request templates. / Katkı ve güvenlik rehberleri, kayıt ve pull request şablonları.

## 2026-12-20

- Trade-up calculator with contract ideas and a collection browser. / Trade-up hesaplayıcı, kontrat önerileri ve koleksiyon tarayıcısı.
- Loadout builder for a budget. / Bütçeye göre loadout kurucu.
- Landing page with search and a live market board; faster page loads. / Aramalı ve canlı piyasa tahtalı tanıtım sayfası, daha hızlı açılış.
- Links to the Telegram bot across the site. / Sitede Telegram botu bağlantıları.

## 2026-12-16

- Market heatmap, market mood gauge and shareable skin cards. / Piyasa ısı haritası, ruh hali göstergesi ve paylaşılabilir skin kartları.
- Optional accounts that sync your data between devices. / Verileri cihazlar arasında eşitleyen isteğe bağlı hesaplar.
- Telegram and Discord bots. / Telegram ve Discord botları.
- Installable app with price alert notifications. / Yüklenebilir uygulama ve fiyat alarmı bildirimleri.

## 2026-12-15

- Target prices, notes, saved filters and a "since your last visit" summary. / Hedef fiyat, notlar, kayıtlı filtreler ve "son ziyaretinden beri" özeti.
- Richer skins of the week. / Zenginleşen haftanın skinleri.

## 2026-12-13 – 2026-12-14

- Seven forecast models with a 240-day backtest. / 240 günlük geri testle seçilen yedi tahmin modeli.
- Full Steam inventory analysis. / Ayrıntılı Steam envanter analizi.
- Pages for every skin that search engines can read. / Her skin için arama motorlarının okuyabildiği sayfa.
- Long gaps in price data no longer create false price jumps. / Fiyat verisindeki uzun boşluklar artık sahte sıçrama göstermiyor.

## 2026-12-10 – 2026-12-12

- First version: prices, analysis, forecasts, alerts, inventory and the CS2 AI assistant. / İlk sürüm: fiyatlar, analiz, tahmin, alarm, envanter ve CS2 AI asistanı.
- Turkish and English, all skins, cases and pro player inventories. / Türkçe ve İngilizce, bütün skinler, kasalar ve e-sporcu envanterleri.
- New name and logo: SkinPulse. Public site on Render. / Yeni ad ve logo: SkinPulse. Site Render'da yayında.
