# Contributing

[Türkçe](#türkçe)

1. Open an issue first for anything larger than a small fix.
2. Create a branch from `main`. Do not push to `main` directly: every push there is deployed to the live site.
3. Run the app and the tests as described in the [README](README.md#quick-start).
4. Open a pull request. Say what a visitor will notice and how you checked it.

A few rules keep the site working:

- Every visible text needs Turkish and English. Most pairs live in `i18n-dict.js`.
- Check visible changes at phone width (375 px) and on a desktop (1440 px).
- Keep API routes, JSON fields, element ids and `localStorage` keys. Add new ones instead of renaming.
- Tests must not use the network or your real database; `tests/conftest.py` takes care of both.
- Never commit `.env`, cookies, tokens or database files. If one slips in, revoke it at once: deleting the file does not remove it from the history.

## Türkçe

1. Küçük bir düzeltmeden büyük her iş için önce bir kayıt (issue) aç.
2. `main` dalından yeni bir dal aç. `main` dalına doğrudan gönderme: oraya giden her değişiklik canlı siteye çıkar.
3. Uygulamayı ve testleri [README](README.md#yerelde-çalıştırma) dosyasındaki gibi çalıştır.
4. Pull request aç. Ziyaretçinin neyi farklı göreceğini ve nasıl denediğini yaz.

Siteyi çalışır tutan kurallar:

- Görünen her metnin Türkçesi ve İngilizcesi olmalı. Çoğu `i18n-dict.js` dosyasındadır.
- Görünen değişiklikleri telefon (375 px) ve masaüstü (1440 px) genişliğinde dene.
- API adreslerini, JSON alanlarını, öğe kimliklerini ve `localStorage` anahtarlarını koru. Adını değiştirmek yerine yenisini ekle.
- Testler internete ve gerçek veritabanına dokunmamalı; bunu `tests/conftest.py` sağlar.
- `.env`, çerez, anahtar veya veritabanı dosyası gönderme. Yanlışlıkla giderse hemen iptal et: dosyayı silmek onu geçmişten silmez.
