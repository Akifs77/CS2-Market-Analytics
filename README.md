<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/skinpulse-logo-dark.svg">
    <img src="images/skinpulse-logo-light.svg" alt="SkinPulse - CS2 Skin Market Analytics" width="440">
  </picture>
</p>

# SkinPulse: CS2 Skin Market Analytics

**SkinPulse** (formerly "CS2 Market Analytics") is a full-stack web app that tracks Counter-Strike 2 skin prices from the Steam Community Market and Skinport, analyzes their price history and forecasts future prices with models that are evaluated by a walk-forward backtest.

**🔗 Live demo: [cs2-market-analytics.onrender.com](https://cs2-market-analytics.onrender.com)** (free hosting: the first visit after a quiet period can take about a minute to wake up)

<!-- ![Market overview](docs/screenshots/market.png) -->

## Features

- **Live prices:** fetches current prices from the Steam Community Market (USD), caches them for 15 minutes and refreshes them in the background. When Steam can't be reached (as on the hosted demo), the price is estimated from Skinport sales scaled to the skin's usual Steam/Skinport ratio and labelled as such.
- **Long price history:** imports each skin's full daily median sale price and volume from Steam's price history and merges it with the prices the app collects itself.
- **Analysis:** returns, volatility, max drawdown, RSI, moving averages, 1-year range and liquidity for every skin.
- **Forecasting with a backtest:** seven models (naive, drift, 30-day moving average, Holt exponential smoothing, 60-day linear regression, return to the 90-day median, and a blend of four of them) are compared on a 240-day walk-forward backtest. A model only replaces "price stays the same" if it beats it by at least 3%, and the 90% interval is calibrated on the model's own past errors. Each forecast shows scenarios (bad / expected / good case for 7, 14 and 30 days), the model's track record, a model table, the data used and the risks.
- **Buy/sell signal:** combines RSI, distance to the 90-day average, 1-year range, trend and the forecast into a simple "looks cheap / neutral / looks expensive" score.
- **Wear comparison:** compares Factory New, Minimal Wear, Field-Tested, Well-Worn and Battle-Scarred prices of the same skin.
- **Inventory:** tracks the skins you own with buy price, profit/loss and the net amount after the Steam fee.
- **Price alerts and notifications:** "above / below" alerts that are checked every 5 minutes.
- **USD / TRY:** switch all prices to Turkish lira with a live exchange rate.
- **Market events:** marks major CS2 updates and events on the charts.
- **All skins, not just the watchlist:** the Market tab lists every CS2 weapon, knife and glove skin (about 14,000 items with wears, StatTrak and Souvenir) with price, 24h / 7d / 30d change, sales volume, liquidity, a 30-day forecast and a signal. Data comes from Skinport's free API in one request and is refreshed every 15 minutes; the app also stores a daily price for every skin so its own history grows over time. Click any skin for a detail window with a deep analysis (Steam price history on demand, cached for 12 hours). The overview shows market-wide breadth, top gainers / losers (thinly traded outliers filtered out) and the most traded skins.
- **Skins of the Week:** the overview opens with automatically picked cards (star of the week, biggest drop, most popular, possible deal, knife and gloves of the week, hype spike, priciest sale) and a strip of featured skins. Tables and search rank important skins (popular and valuable) first.
- **Cases:** a Cases tab analyses every CS2 weapon case (plus sticker/autograph capsules and souvenir packages) like the skins: price, 24h / 7d / 30d change, volume, a 30-day forecast, a signal and a volume-weighted case index. Each weapon case also gets a case-opening analysis: the expected value of one opening from the current prices of the skins inside and Valve's published drop odds, compared with the case + key cost, and the chance to get back more than the cost.
- **Pro inventories:** a Pros tab lists every player of the top 10 HLTV teams, grouped by team, with the skins they use in matches (hand-curated in `server/pro_data.py`) and each team's total value, each valued at current Skinport prices (Doppler phases included); click a skin for its full analysis.
- **Steam inventory analysis:** paste any public Steam profile (link, custom URL or SteamID64) for a full report: per-item float and pattern, StatTrak/Souvenir, stickers and charms, name tags, trade lock, 24h / 7d / 30d change, 30-day forecast, liquidity and estimated days to sell; a portfolio summary (value after Steam and Skinport fees, risk, diversification, concentration), a past and forecast value chart, the saved value history, top gainers and losers, breakdowns by weapon, rarity, wear and collection, and hold / sell / watch ideas. Results are cached for 30 minutes, with friendly messages for private inventories and Steam rate limits.
- **Smart search:** autocomplete with images and prices, typo tolerance, Turkish and short aliases ("kelebek", "deagle", "ak"), wear and StatTrak shortcuts ("ak redline ft", "st awp"), recent searches and keyboard navigation (press `/` to focus).
- **Tracked skin index:** the overview chart shows the tracked skins as one equal-weighted index (100 = start of the period) with highs, lows and a summary strip. Skins with a long gap in their data are left out so an old price can't fake a jump.
- **CS2 AI assistant:** a chat panel on every page that explains the forecasts, backtests and signals in the selected language (Turkish or English). It answers with Claude (Anthropic API) when a key is set, grounded only in the site's own data, and falls back to a free rule-based engine otherwise. It answers daily questions ("what happened in the market today?", "what did this skin do yesterday?") from the last 24 hours of sales and the site's own daily records, and "detailed analysis" gives a sectioned report (price, trend, forecast, reliability, signal, risk, wears, events) with a one-line verdict. It understands typos, Turkish suffixes and slang, Turkish skin nicknames and short forms ("asimov", "kaplan dişi", "bfk"), follow-up questions, budgets in dollars or lira, "why did it drop?" and case-opening questions, and answers repeat questions in milliseconds thanks to context caches.
  The free engine builds dozens of skin-specific facts (wear and StatTrak price gaps, float range and missing wears, Steam vs Skinport gap, supply, peers, collection, backtest details), picks the ones that match the question, remembers what it already said so it doesn't repeat itself, and works for any skin: name one on the market page ("AK Redline vs AWP Asiimov", "I bought at $80", "what can I get for $100?").
- **Command palette and sell calculator:** `Ctrl+K` (or `⌘K`) searches skins, recent views, tabs and settings from anywhere; skin pages have a sell calculator (what you get after Steam's 5% + 10% fee or a Skinport fee) and a sticky name / price strip.
- **Targets, notes and "since your last visit":** set a target price ("tell me when it drops below / rises above") and a private note on any skin; the Overview shows which targets were reached and how your favorites moved since your last visit. All stored in the browser, no sign-in. The All Skins table has one-click preset filters and lets you save your own; a compare tray takes two skins from anywhere straight into Compare.
- **Market heatmap, market mood and skin cards:** the Overview has a heatmap of the whole market (boxes sized by trading volume in $, coloured by 24h / 7d / 30d price change, grouped by category; zoom into a category, hover for details, click to open the skin) and a 0-100 "fear / greed" market mood gauge built from rising vs falling skins, median momentum, sales pace, knife and glove demand and how many skins look expensive, with 24h / 7d / 30d readings. Any skin can be shared as a 1200x630 image card (price, changes, mini chart with the 30-day forecast, signal) to download, copy or share.
- **User accounts and sync across devices:** sign in with a username and password (no email) and your favourites, recently viewed skins, alerts and notifications, target prices and notes, saved filters, inventory, theme, language and currency follow you to every device. The first sign-in on a device merges both sides (nothing is lost), after that the most recent change wins per item; changes sync a few seconds after you make them. Passwords and the one-time recovery code are stored as scrypt hashes, sessions as SHA-256 hashes, and login/sign-up are rate limited per IP.
- **Telegram and Discord bots:** ask for a skin's price, set price alerts ("tell me when the AWP Asiimov drops below $95") and get a daily market summary (market mood, top gainers / losers, most traded, Skins of the Week on Mondays) in a Telegram chat, a Telegram channel or a Discord channel. Both run inside the same web service through webhooks, so no extra server is needed (details below).
- **Quality-of-life tools:** a three-column overview (personal sidebar with favorites, recently viewed skins and quick actions; quick-info sidebar with key stats, market sentiment, your alerts, a one-click price alert and the event calendar), favorites for any skin, keyboard shortcuts (press `?`), shareable tab links (`market.html#alerts`), CSV export of the tables and copy-link buttons.
- **Ready to deploy:** one Docker container serves pages and API (`render.yaml` for a free Render deploy), public mode keeps every visitor's alerts and inventory in their own browser with export/import, a footer shows the data source and last update, plus favicon, link previews and a 404 page.
- **Search engines and AI search:** server-rendered, JavaScript-free pages for every skin (`/skins`, `/skin/<slug>`, English under `/en/`) with structured data, a dynamic `sitemap.xml`, `robots.txt` and `/llms.txt` (details below).
- **Fast and safe in public:** gzip, versioned asset caching, WebP images and response caches; rate limits for the AI chat and Steam lookups, security headers, and no API docs or private data on the public site.
- **Installable app (PWA) with push notifications:** add SkinPulse to your phone's home screen or install it on a desktop (Android/Chrome/Edge one-tap install button, step-by-step help on iPhone). It opens full screen like an app, keeps the last seen pages and prices for offline use, and once notifications are on, price alerts arrive as phone/desktop notifications even when the app is closed (Web Push with VAPID, no extra service or account; the server checks the alerts every few minutes and the browser learns about alerts that fired while it was closed).
- **Turkish / English:** a TR/EN switch in the header translates every page, the charts, notifications and the assistant's answers. The choice is saved in the browser.
- Light and dark theme, mobile layout.

<!-- ![Skin detail and forecast](docs/screenshots/detail.png) -->

## Tech stack

| Part | Tools |
|---|---|
| Backend | Python, FastAPI, SQLite, requests |
| Analysis | Pure Python (no NumPy or pandas): time series, indicators, forecasting, backtesting |
| Frontend | HTML, CSS, vanilla JavaScript, Chart.js |
| Tests | pytest, FastAPI TestClient |

## How the forecast works

1. **Building the series:** Steam's daily median sale prices are used where they exist. Days after that come from the prices this app records. Days without sales are filled with the previous price (no sale = no price change). A gap longer than 60 days is not bridged for period changes and the buy/sell signal: they use only the data after the gap, so a price from two years ago can't show up as "+77% this month".
2. **Walk-forward backtest:** for each of the last 240 days, every model sees only the data up to that day and predicts 1 to N days ahead. The prediction is then compared with the real price. This gives MAE, MAPE, RMSE, directional accuracy and the win rate against the naive baseline for every model without looking into the future.
3. **Model choice:** the model with the lowest MAE wins, but only if it beats "price stays the same" by at least 3%; otherwise the naive forecast is used and the page says so, because for many skins prices behave like a random walk.
4. **Interval:** the 90% band comes from the winning model's own backtest errors, widened slightly for longer horizons and checked on newer data than it was built on, so it covers about 90% of real outcomes.
5. **Events (Majors, cases, updates, Steam sales):** `market_events.py` holds a calendar of past and announced events. For each event type the app measures how this skin reacted in its own history (price change in the event window minus its normal trend) and blends that with a small, cautious default for the item type (e.g. souvenirs soften during a Major, prices dip during Steam sales). Events inside the forecast horizon shift the forecast; game updates only widen the interval because their direction can't be known.
6. **Explanation:** every forecast comes with a "what is this based on?" panel: the factors and their weights, a 0–100 confidence score (history length, backtest gain, direction accuracy, forecast error, event uncertainty), the events included, the skin's past event reactions and the full reasoning, in Turkish or English.

The signal and the forecast are statistical estimates, not financial advice.

## Project structure

```
main.py                  FastAPI app: CORS, routers, background tasks
analysis.py              series building, indicators, backtest, forecast, signal, forecast explanation
market_events.py         event calendar (Majors, cases, updates, Steam sales) and event effects
steam_history.py         Steam price history importer (also a CLI)
server/
  config.py              settings and constants
  db.py                  SQLite connection and tables
  schemas.py             request models (Pydantic)
  pricing.py             Steam price fetch, cache, alert checks
  tasks.py               background price updater, history importer, alert watcher
  assistant.py           CS2 AI: context builder, Claude call, rule-based fallback
  ai_engine.py           CS2 AI rule engine: intent detection and answer building
  nlu.py                 question understanding: typos, Turkish suffixes, skin nicknames
  skin_profile.py        per-skin facts used by the assistant
  i18n.py                English labels for the assistant's answers
  market_all.py          all skins: Skinport summary, catalog, smart search, per-skin analysis
  skinport_fallback.py   Skinport-based price when Steam can't be reached
  cases.py               case prices and case-opening expected value
  pros.py, pro_data.py   pro player skins and Steam inventory lookup
  inventory_insights.py  deep Steam inventory analysis (float, stickers, risk, advice)
  seo.py, site.py        /skins and /skin pages, llms.txt, sitemap, robots, analytics snippet
  bots.py                Telegram and Discord bots: prices, alerts, daily summary
  speed.py               gzip and caching helpers
  deploy.py              public mode, admin key, CORS from env, rate limits, security headers, serves the pages
  routes/                API endpoints: items, analytics, forecast, alerts, wear, inventory, fx, assistant, market, catalog, cases, pros, public, bots
tests/                   pytest tests (temporary database, no network)
index.html, intro.*      landing page (hero, live ticker, features) -> "Piyasaya gir"
market.html, script.js   dashboard (overview, market, inventory, compare, history, prediction, alerts, explorer)
item.html, item.js       skin detail page (tabs: overview, analysis, forecast, wear, skin info)
layout.js, layout.css    detail page tabs and the tidier layout
i18n.js, i18n-dict.js    TR/EN switch; every UI text pair lives in i18n-dict.js
config.js                API address (auto: local / same server / <meta name="cs2-api">) and skin images
public-store.js          public site: alerts, notifications, inventory kept in the visitor's browser
yayin.js, yayin.css      footer (data source, last update), export/import my data
seed/seed.db.gz          database seed for the server (built by tools/make_seed.py)
Dockerfile, render.yaml  one-container deploy (Render Blueprint)
extras.js, *-extras.js   currency, theme, notifications, signals, wear comparison, events
ai.js, ai.css            CS2 AI chat panel
market-all.js/.css       smart search, All Skins table, skin analysis window, market pulse
forecast-explain.*       "what is this based on?" forecast panel
cases.*, pros.*          Cases and Pros tabs; pros-inv.* = Steam inventory report
rahat.*, kolaylik.*      command palette, sell calculator, favorites, shortcuts, CSV
pratik.*                 targets/notes, since-last-visit, preset filters, compare tray
vitrin.*                 market heatmap, market mood gauge, shareable skin card
hesap.*                  sign in / create account panel and device sync (server/accounts.py)
skin-picker.*            all-skins picker on Price History and Compare
bg-pattern.*, endeks.css CS-themed backgrounds, index chart
sp-ui.css, sp-intro.css  current visual layer on top of style.css / intro.css
style.css, theme.css, extras.css
tools/                   make_seed.py (seed database), make_bg.py (background patterns)
```

## Running it locally

Requirements: Python 3.11 or newer.

```bash
# 1. Install the dependencies
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt

# 2. Start the API (creates market.db on first run)
python -m uvicorn main:app --reload
```

The API runs at `http://127.0.0.1:8000` and its interactive docs are at `http://127.0.0.1:8000/docs`.

3. Open `index.html` with a static server on port 5500, for example the VS Code **Live Server** extension, or:

```bash
python -m http.server 5500
```

Then go to `http://127.0.0.1:5500/index.html`.

You can also skip the static server: the API serves the site itself, so `http://127.0.0.1:8000` works too.

## Deploying (free, Render)

The repo is ready for a one-service deploy: one Docker container serves both the pages and the API, so there is no CORS setup.

1. Sign in to [render.com](https://render.com) with GitHub (no credit card needed for the free plan).
2. **New > Blueprint**, pick this repository. Render reads `render.yaml` and creates the `cs2-market-analytics` web service (free plan, Frankfurt).
3. Optional: paste an `ANTHROPIC_API_KEY` when asked. Without it CS2 AI uses its built-in rule engine.
4. Wait for the first build (a few minutes). The site is live at `https://cs2-market-analytics.onrender.com` (or the name Render shows). This project's own deploy: https://cs2-market-analytics.onrender.com

How the public version behaves:

- **Public mode** (`CS2_PUBLIC_MODE=1`): visitors can browse, search, analyse and ask CS2 AI, but cannot change the tracked list. Each visitor's alerts, notifications and inventory are kept in their own browser (`public-store.js`); the server only calculates with current prices and stores nothing. Footer buttons export/import that data as a JSON file.
- **Admin**: open the site once as `https://…/market.html?admin=YOUR_TOKEN` (the `CS2_ADMIN_TOKEN` value Render generated, under *Environment*). That browser can then add skins to the tracked list.
- **Data**: Render's free disk is wiped on every restart and the service sleeps after 15 minutes without visitors (the first visit then takes about a minute). On start the database is rebuilt from `seed/seed.db.gz` (tracked skins, Steam history, daily market snapshots), then Skinport data refreshes in the background. To publish newer history, run `python tools/make_seed.py` on your machine and push. The seed never contains alerts, inventory or your Steam cookie.
- **Steam cookie**: never put `STEAM_LOGIN_SECURE` on a public server. The site works without it (Skinport + Steam's public price endpoint); long Steam history comes from the seed.
- **Accounts**: Render's free disk is wiped on redeploy, so accounts need a free external Postgres. Create a free project at [neon.com](https://neon.com) (no card, pick Frankfurt), copy its connection string and add it to the Render service as `DATABASE_URL`. Without it accounts go to a local SQLite file (`accounts.db`), which is fine on your own machine.
- **CS2 AI**: `CS2_AI_DAILY_LIMIT` caps Claude calls per day (default 100) and `CS2_CHAT_LIMIT` caps questions per visitor per 10 minutes (default 20).

Other hosts: the `Dockerfile` runs anywhere that runs containers (Koyeb, Fly.io, a VPS). If you host the pages separately (Netlify, GitHub Pages), add `<meta name="cs2-api" content="https://your-api">` to the HTML pages and set `CS2_CORS_ORIGINS=https://your-site` on the API.

| Variable | Default | Meaning |
|---|---|---|
| `CS2_PUBLIC_MODE` | off (on in Docker) | Public mode as described above |
| `CS2_ADMIN_TOKEN` | empty | Key that unlocks admin actions |
| `CS2_CORS_ORIGINS` | – | Extra allowed origins, comma separated |
| `CS2_DB_PATH` | `market.db` | Database file |
| `CS2_SEED_DB` | `seed/seed.db.gz` | Seed used when the database is missing |
| `DATABASE_URL` | – | Postgres connection string for user accounts (e.g. Neon). Empty = SQLite `accounts.db` |
| `CS2_ACCOUNTS_DB` | `accounts.db` | SQLite file for accounts when `DATABASE_URL` is empty |
| `CS2_SESSION_DAYS` | 90 | A session unused this many days expires |
| `ANTHROPIC_API_KEY` | – | Optional, enables Claude in CS2 AI |
| `CS2_AI_DAILY_LIMIT` | 100 | Claude calls per day |
| `CS2_CHAT_LIMIT` | 20 | Questions per visitor per 10 min (public mode) |
| `CS2_CHAT_GLOBAL_LIMIT` | 300 | Questions for the whole site per 10 min (public mode) |
| `CS2_STEAM_LOOKUP_LIMIT` | 15 | Steam inventory lookups per visitor per 10 min |
| `CS2_SITE_URL` | Render address | Your own domain, e.g. `https://skinpulse.gg`. Used in og:url, canonical, `sitemap.xml`, `robots.txt` |
| `CS2_FORCE_SITE_URL` | off | `1` = 301-redirect page requests from other hosts (e.g. onrender.com) to `CS2_SITE_URL`. Turn on only after the domain works |
| `CS2_GOATCOUNTER` | – | GoatCounter site code (free, cookieless visitor stats) |
| `CS2_UMAMI_ID` / `CS2_UMAMI_SRC` | – | Umami website id (and script URL if self-hosted) |
| `CS2_CF_BEACON` | – | Cloudflare Web Analytics token |
| `CS2_PLAUSIBLE_DOMAIN` | – | Plausible domain |
| `CS2_GOOGLE_VERIFY` | – | Google Search Console "HTML tag" verification code (only the `content` value) |
| `CS2_BING_VERIFY` | – | Bing Webmaster Tools verification code (`msvalidate.01`) |
| `CS2_YANDEX_VERIFY` | – | Yandex Webmaster verification code |
| `CS2_INDEXNOW_KEY` | – | IndexNow key (8-128 letters/digits). Serves `/<key>.txt` and submits all page URLs to Bing/Yandex once at startup |

**Search engines and AI search (server/seo.py).** Every skin has a server-rendered page that needs no JavaScript, so Google and AI crawlers (ChatGPT, Claude, Perplexity) can read it: `/skins` (all skins by weapon, with `?q=` search), `/skin/<slug>` (prices by wear/StatTrak/Souvenir, 7/30 day change, volume, forecast, FAQ, JSON-LD Product + Breadcrumb + FAQPage) and the English versions under `/en/` (linked with hreflang). `/llms.txt` describes the site for LLMs. `robots.txt` explicitly allows the AI crawlers. The landing page has WebSite/Organization/FAQPage structured data and a visible FAQ.

`/sitemap.xml` (home, market, both skin hubs and ~3,900 skin pages, `lastmod` = last data refresh) and `/robots.txt` are generated by the server. Skin pages (`item.html?id=N`) get the skin's name and image in their title and share preview, so links shared on Discord/Reddit show the skin. Pages call `window.spTrack("name")` for a few events (AI question, Steam inventory lookup); it does nothing when no counter is set.

### Optional: long price history from Steam

Steam's price history endpoint only works for a logged-in account. To use it:

1. Copy `.env.ornek` to `.env`.
2. Put the value of your own `steamLoginSecure` browser cookie after `STEAM_LOGIN_SECURE=`.
3. Restart the API, or run `python steam_history.py` once to import all skins.

The cookie is your Steam session: keep it private. `.env` is listed in `.gitignore` and is never committed.

### Optional: CS2 AI with Claude

Without a key the assistant uses its rule-based engine, which is free and always works. For real chat answers:

1. Create an API key at [console.anthropic.com](https://console.anthropic.com) (usage is billed per request).
2. Add it to `.env`: `ANTHROPIC_API_KEY=sk-ant-...`
3. Optional settings in `.env`: `CS2_AI_MODEL` (default `claude-opus-5-5`), `CS2_AI_EFFORT` (`low` / `medium` / `high`, default `low`), `CS2_AI_DAILY_LIMIT` (default 100 requests per day).
4. `pip install -r requirements.txt` and restart the API.

The key is read only by the backend and is never sent to the browser.

### Optional: Telegram and Discord bots

Everything is switched on by environment variables (Render: *Environment*). Unset = off.

| Variable | What it does |
|---|---|
| `TELEGRAM_BOT_TOKEN` | token from [@BotFather](https://t.me/BotFather); the webhook (`/bot/telegram`) and command menu are set up on start |
| `TELEGRAM_CHANNEL_ID` | optional `@channel` that gets the daily summary (add the bot to the channel as an admin) |
| `TELEGRAM_ADMIN_CHAT_ID` | your own chat id (send `/id` to the bot). Subscriptions and alerts are backed up as a pinned file in this chat and restored after a restart, because Render's free disk is wiped |
| `DISCORD_WEBHOOK_URL` | channel webhook: the daily summary is posted there (simplest option) |
| `DISCORD_APP_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_BOT_TOKEN` | slash commands (`/fiyat`, `/alarm`, `/alarmlar`, `/sil`, `/ozet`, `/gunluk`, `/yardim`); set the app's *Interactions Endpoint URL* to `https://<site>/bot/discord` |
| `DISCORD_SERVER_INVITE` | optional invite link of your Discord server, shown in the site footer |
| `CS2_BOT_DAILY_HOUR` | hour of the daily summary, Turkey time (default 10) |
| `CS2_BOT_ALERT_MINUTES` | alert check interval (default 10) |

Telegram commands: `/fiyat` (`/price`), `/alarm` (`/alert`), `/alarmlar`, `/sil`, `/ozet`, `/gunluk`, `/dil en`, `/id`; in a private chat a plain skin name also works. Prices are Skinport prices. Requests are checked with Telegram's secret header and Discord's Ed25519 signature.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests use a temporary database and block all network calls, so they never touch your real data or Steam.

## Main API endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/items` | tracked skins with current prices |
| POST | `/watchlist` | add a skin from the catalog |
| GET | `/items/{id}/analytics` | metrics and indicators |
| GET | `/items/{id}/prediction` | forecast with a 90% interval and an explanation (`lang` = tr or en) |
| GET | `/events` | event calendar and upcoming events (`lang` = tr or en) |
| GET | `/items/{id}/prediction/models` | backtest results of all models |
| GET | `/items/{id}/signal` | buy/sell signal |
| GET | `/items/{id}/wear-compare` | prices by wear |
| GET | `/analytics/overview` | market overview |
| GET | `/market/all` | every skin with analysis (filter, sort, paging) |
| GET | `/market/search` | smart autocomplete search |
| GET | `/market/heatmap` | market heatmap data by category (`period` = 24h, 7d or 30d; optional `category`) |
| GET | `/market/mood` | market mood (fear / greed) score, components and 24h / 7d / 30d readings |
| GET | `/market/prices` | current price of up to 60 skins in one call (`name=` repeated) |
| GET | `/market/skin` | one skin in detail (`history=1` adds Steam history and model forecast) |
| GET | `/market/movers` | market-wide breadth, gainers, losers, most traded |
| GET | `/market/weekly` | Skins of the Week cards and featured skins |
| GET, POST | `/market/status`, `/market/refresh` | data status / manual refresh |
| GET, POST, DELETE | `/alerts` | price alerts |
| GET, POST, PUT, DELETE | `/inventory` | inventory with profit/loss |
| GET | `/fx/usdtry` | USD/TRY rate |
| GET | `/cases`, `/cases/detail` | all cases with analysis / one case with opening EV |
| GET | `/pros` | pro players and their skins |
| GET | `/pros/inventory` | value and analyse a public Steam inventory (`profile` = link, custom URL or SteamID64) |
| GET | `/catalog/skin` | catalog info for one skin (float range, rarity, collection) |
| GET | `/skins`, `/skin/{slug}`, `/en/...` | server-rendered skin pages for search engines |
| GET | `/push/config` | Web Push on/off and the public VAPID key |
| POST | `/push/sync`, `/push/unsubscribe`, `/push/test` | register a push subscription with its active alerts / remove it / send a test notification |
| GET | `/sitemap.xml`, `/robots.txt`, `/llms.txt`, `/healthz` | site files and health check |
| POST | `/assistant/chat` | ask CS2 AI (Claude or rule-based) |
| POST | `/account/register`, `/account/login`, `/account/recover`, `/account/logout` | user accounts (bearer token sessions) |
| GET, PUT | `/account/data` | synced browser data with version check (409 when another device wrote first) |
| GET, POST | `/account/me`, `/account/password`, `/account/delete` | account info, change password, delete account |
| GET | `/assistant/explain` | instant rule-based summary of a skin or the market |
| GET | `/bot/status` | which bots are on, with their links |
| POST | `/bot/telegram`, `/bot/discord` | bot webhooks (secret header / signature checked) |

## Data sources

- Prices: Steam Community Market (`priceoverview` and `pricehistory`)
- All-skin market data: [Skinport API](https://docs.skinport.com/) (`/v1/sales/history`, `/v1/items`; needs the `brotli` package)
- Skin and case catalog, images: [ByMykel/CSGO-API](https://github.com/ByMykel/CSGO-API)
- Exchange rate: frankfurter.app, with open.er-api.com as a fallback

This project is not affiliated with Valve or Steam.

## Türkçe özet

**🔗 Canlı site: [cs2-market-analytics.onrender.com](https://cs2-market-analytics.onrender.com)** (ücretsiz sunucu: bir süre kimse girmezse ilk açılış yaklaşık bir dakika sürer)

**SkinPulse** (piyasanın nabzı), CS2 skin fiyatlarını Steam'den takip eden, geçmiş fiyatları analiz eden ve geri testle seçilen modellerle fiyat tahmini yapan bir web uygulaması. Arka uç FastAPI ve SQLite, ön yüz HTML, CSS, JavaScript ve Chart.js ile yazıldı. Kurulum için yukarıdaki "Running it locally" adımlarını izleyin.

Market sekmesindeki **Tüm Skinler** tablosu takip listesinden bağımsız olarak bütün skinleri (yaklaşık 14 bin eşya) fiyat, değişim, hacim, 30 günlük tahmin ve sinyal ile gösterir; veri Skinport'tan tek istekte gelir ve 15 dakikada bir yenilenir. Arama çubuğu resimli otomatik tamamlama, yazım hatası toleransı ve "ak redline ft", "st awp", "kelebek fade" gibi kısaltmalarla çalışır. İlk kurulumda `pip install -r requirements.txt` (yeni: `brotli`) çalıştırın.

Genel Bakış üç sütunludur: solda favoriler, son bakılan skinler ve hızlı işlemler; sağda hızlı bilgi, piyasa duyarlılığı, alarmlar, tek tıkla fiyat alarmı ve piyasa takvimi. Her skin favorilere eklenebilir, `?` tuşu klavye kısayollarını gösterir, tablolar CSV olarak indirilebilir.

Diğer özellikler: **Kasalar** sekmesi (kasa fiyatları ve kasa açmanın beklenen değeri), **E-sporcular** sekmesi (HLTV ilk 10 takımın skinleri) ve herhangi bir herkese açık Steam envanterinin derin analizi (float, desen, çıkartma, risk, çeşitlilik, tut/sat/izle önerileri), yedi modelli ve geri testle seçilen **tahmin** (senaryolar, geçmiş karnesi, riskler), yazım hatası ve argoyu anlayan **CS2 AI**, `Ctrl+K` komut paleti, satış hesaplayıcı, her skine hedef fiyat ve not, "son ziyaretinden beri" özeti, hazır/kayıtlı filtreler, karşılaştırma sepeti, Genel Bakış'ta **piyasa ısı haritası** (kutu = işlem hacmi, renk = değişim) ve 0-100 **piyasa ruh hali** göstergesi, her skin için indirilebilir/paylaşılabilir **skin kartı** görseli ve Google/yapay zeka aramaları için JavaScript'siz `/skins` ve `/skin/<ad>` sayfaları.

**Telegram ve Discord botu:** skin fiyatı sorma (`/fiyat ak redline ft`), fiyat alarmı (`/alarm awp asiimov ft 95`, `/alarm redline 1200 tl`) ve her gün piyasa özeti (ruh hali, en çok yükselen/düşen, en çok işlem gören; pazartesi haftanın skinleri). Kurulum:

1. Telegram'da [@BotFather](https://t.me/BotFather)'a `/newbot` yaz, bota ad ver, verdiği anahtarı Render'da `TELEGRAM_BOT_TOKEN` olarak ekle. Servis yeniden başlayınca bot kendini kurar.
2. Bota `/id` yaz, çıkan sayıyı `TELEGRAM_ADMIN_CHAT_ID` olarak ekle (alarmların yedeği burada sabit mesaj olarak durur, silme).
3. İstersen bir Telegram kanalı aç, botu kanala yönetici yap, kanal adını (`@kanal_adi`) `TELEGRAM_CHANNEL_ID` olarak ekle: günlük özet oraya düşer.
4. Discord için en kolayı: kanal ayarları > Entegrasyonlar > Webhook oluştur, adresi `DISCORD_WEBHOOK_URL` olarak ekle. Eğik çizgi komutları için [Discord Developer Portal](https://discord.com/developers/applications)'da uygulama aç; `DISCORD_APP_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_BOT_TOKEN` değerlerini ekle, *Interactions Endpoint URL* alanına `https://<site>/bot/discord` yaz, sitenin alt bilgisindeki "Discord botu" bağlantısıyla botu sunucuna ekle.

**Telefona uygulama olarak yükleme:** Android'de Chrome/Edge/Opera ile siteyi açınca üstte ve altta "Uygulamayı yükle" çıkar; iPhone'da Safari'de Paylaş > Ana Ekrana Ekle. Uygulama tam ekran açılır, son görülen sayfalar ve fiyatlar internet yokken de açılır. Bildirim zili açılınca fiyat alarmları uygulama kapalıyken de telefona bildirim olarak gelir (iPhone'da iOS 16.4+ ve ana ekrandan açılmış olmalı). Sunucu alarmları birkaç dakikada bir kontrol eder. Render'da sabit anahtar için bir kez `python tools/make_vapid.py` çalıştırıp çıkan `CS2_VAPID_PUBLIC_KEY` ve `CS2_VAPID_PRIVATE_KEY` değerlerini *Environment*'a ekle (zorunlu değil; eklenmezse her yeni yayından sonra telefonlar siteyi bir kez açınca kendiliğinden yeniden abone olur).

Sağ üstteki TR/EN düğmesi tüm siteyi (grafikler, bildirimler ve CS2 AI cevapları dahil) Türkçe ya da İngilizce yapar. Yeni bir metin eklerken Türkçe ve İngilizce karşılığını `i18n-dict.js` dosyasına bir satır olarak yazmak yeterli.

### Yayına alma (ücretsiz, Render)

1. [render.com](https://render.com)'a GitHub hesabınla gir (ücretsiz plan kart istemez).
2. **New > Blueprint** ile bu repoyu seç. Render `render.yaml` dosyasını okuyup servisi kendisi kurar (ücretsiz plan, Frankfurt).
3. İstersen `ANTHROPIC_API_KEY` yapıştır; boş bırakırsan CS2 AI kural motoruyla çalışır.
4. İlk kurulum birkaç dakika sürer, site `https://cs2-market-analytics.onrender.com` gibi bir adreste açılır.

Yayındaki sitede ziyaretçiler takip listesini değiştiremez; alarm, bildirim ve envanter her ziyaretçinin kendi tarayıcısında saklanır (alt bilgideki "Verilerimi indir / Yedeği yükle" ile taşınır). Yönetici olarak skin eklemek için siteyi bir kez `market.html?admin=ANAHTAR` ile aç (anahtar Render'da *Environment* altındaki `CS2_ADMIN_TOKEN`). Ücretsiz planda sunucu 15 dakika ziyaretçi olmazsa uyur, ilk açılış yaklaşık bir dakika sürer ve disk her yeniden başlatmada sıfırlanır; veritabanı her açılışta `seed/seed.db.gz` dosyasından kurulur. Daha yeni geçmiş yayınlamak için kendi bilgisayarında `python tools/make_seed.py` çalıştırıp GitHub'a gönder. Steam çerezini (`STEAM_LOGIN_SECURE`) asla sunucuya koyma.

**Kullanıcı hesabı:** Ziyaretçiler kullanıcı adı ve şifreyle (e-posta gerekmez) hesap açınca favoriler, alarmlar, hedef fiyat ve notlar, filtreler, envanter ve ayarlar tüm cihazlarında aynı olur. Render'ın diski her yayında sıfırlandığı için hesaplar ücretsiz bir Postgres'te durur: [neon.com](https://neon.com)'da kartsız proje aç (bölge Frankfurt), bağlantı adresini Render'da `DATABASE_URL` olarak ekle. Şifreni unutursan hesap açarken verilen kurtarma koduyla yeni şifre belirlenir.
