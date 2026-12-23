<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/skinpulse-logo-dark.svg">
    <img src="images/skinpulse-logo-light.svg" alt="SkinPulse - CS2 Skin Market Analytics" width="440">
  </picture>
</p>

# SkinPulse: CS2 Skin Market Analytics

See what any Counter-Strike 2 skin costs, how its price has moved and where it may go next. SkinPulse covers 16,000+ skin listings, in Turkish and English, with no sign-up needed.

**[Open the live site](https://cs2-market-analytics.onrender.com)** · [Türkçe](#türkçe) · [Documentation](#documentation) · [Changelog](CHANGELOG.md)

The site runs on free hosting, so the first visit after a quiet period can take about a minute.

![Market overview with the skins of the week](docs/screenshots/overview.webp)

| Market heatmap | Price forecast |
|---|---|
| ![Heatmap of the skin market by category](docs/screenshots/heatmap.webp) | ![Seven-day forecast for the AK-47 Redline with its 90% range](docs/screenshots/forecast.webp) |

## Features

- **Every skin:** price, 24-hour / 7-day / 30-day change, sales volume and a cheap-or-expensive signal, with a search that forgives typos.
- **Forecasts that show their track record:** seven models are tested on past prices, and one is used only if it beats "the price stays the same".
- **Market overview:** heatmap, fear/greed gauge and the skins of the week.
- **Calculators:** case-opening value, trade-up contracts, a loadout for your budget and what you keep after fees.
- **Your skins:** Steam inventory analysis, profit and loss, favourites, target prices and notes, with an optional account to sync devices.
- **Price alerts:** on your phone or desktop, or through the Telegram bot.
- **CS2 AI:** answers questions about prices and forecasts from the site's own data. It works without an API key.

[All features in detail](docs/features.md)

## Quick start

You need Python 3.11 or newer.

```bash
git clone https://github.com/Akifs77/CS2-Market-Analytics.git
cd CS2-Market-Analytics
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
python -m uvicorn main:app --reload
```

Open <http://127.0.0.1:8000>. The first start creates `market.db` from the bundled price history, so there is data right away. The API docs are at <http://127.0.0.1:8000/docs>.

No keys are required. Optional settings (Claude answers, long Steam history, accounts, bots) are in [docs/deployment.md](docs/deployment.md).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests use a temporary database and block network calls. GitHub Actions runs them on every pull request and every push to `main`.

## How it is built

| Part | Tools |
|---|---|
| Backend | Python, FastAPI, SQLite (optional Postgres for accounts and price history) |
| Analysis | Pure Python: time series, indicators, forecasting, backtesting |
| Frontend | HTML, CSS, vanilla JavaScript, Chart.js; no build step |
| Hosting | One Docker container on Render |

```
main.py          starts the app
analysis.py      indicators, backtest, forecast, signal
server/          prices, accounts, bots, AI assistant and API routes
*.html *.js *.css   the pages
seed/            starting database
tests/           pytest tests
tools/           maintenance scripts
docs/            documentation
```

## Documentation

| Page | What is in it |
|---|---|
| [Features](docs/features.md) | Everything the site does |
| [Forecast](docs/forecast.md) | How forecasts are made and tested |
| [Architecture](docs/architecture.md) | What each file does, data sources |
| [Deployment](docs/deployment.md) | Render setup, all settings, Steam history, Claude |
| [Bots](docs/bots.md) | Telegram and Discord setup |
| [API](docs/api.md) | Main endpoints |
| [Türkçe ayrıntılar](docs/turkce.md) | Özellikler, yayına alma, botlar, hesaplar |

Want to help? Read [CONTRIBUTING.md](CONTRIBUTING.md). Found a security problem? See [SECURITY.md](SECURITY.md).

Prices come from the [Steam Community Market](https://steamcommunity.com/market/) and [Skinport](https://docs.skinport.com/); skin data comes from [ByMykel/CSGO-API](https://github.com/ByMykel/CSGO-API). SkinPulse is not affiliated with Valve or Steam. Signals and forecasts are statistical estimates, not financial advice.

## Türkçe

SkinPulse, Counter-Strike 2 skinlerinin fiyatını, geçmişini ve olası yönünü gösterir. 16 binden fazla eşyayı kapsar, Türkçe ve İngilizce çalışır, üyelik gerektirmez.

**[Siteyi aç](https://cs2-market-analytics.onrender.com)** (ücretsiz sunucu: bir süre kimse girmediyse ilk açılış yaklaşık bir dakika sürer)

- **Bütün skinler:** fiyat, 24 saat / 7 gün / 30 gün değişimi, satış sayısı ve ucuz mu pahalı mı sinyali. Arama yazım hatalarını anlar.
- **Karnesi açık tahmin:** yedi model geçmiş fiyatlarla sınanır. Bir model ancak "fiyat aynı kalır" demekten iyiyse kullanılır.
- **Piyasa özeti:** ısı haritası, korku/coşku göstergesi ve haftanın skinleri.
- **Hesaplayıcılar:** kasa açmanın değeri, trade-up kontratı, bütçeye göre loadout ve komisyondan sonra eline geçen tutar.
- **Kendi skinlerin:** Steam envanter analizi, kâr/zarar, favoriler, hedef fiyat ve notlar. İstersen hesap açıp cihazların arasında eşitlersin.
- **Fiyat alarmı:** telefonuna, bilgisayarına ya da Telegram botundan gelir.
- **CS2 AI:** fiyat ve tahmin sorularını sitenin kendi verisiyle yanıtlar. API anahtarı olmadan da çalışır.

### Yerelde çalıştırma

Python 3.11 veya daha yenisi gerekir.

```bash
git clone https://github.com/Akifs77/CS2-Market-Analytics.git
cd CS2-Market-Analytics
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
python -m uvicorn main:app --reload
```

Sonra <http://127.0.0.1:8000> adresini aç. İlk açılışta `market.db`, depodaki fiyat geçmişinden kurulur. Anahtar gerekmez.

Testler: `pip install -r requirements-dev.txt`, ardından `python -m pytest`.

Yayına alma, botlar, hesaplar ve telefona yükleme: [docs/turkce.md](docs/turkce.md). Katkı: [CONTRIBUTING.md](CONTRIBUTING.md#türkçe). Güvenlik: [SECURITY.md](SECURITY.md#türkçe).

Sinyaller ve tahminler istatistiksel hesaptır, yatırım tavsiyesi değildir. SkinPulse'ın Valve veya Steam ile bağlantısı yoktur.
