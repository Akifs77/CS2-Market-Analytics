# Project structure and data sources

[Back to the README](../README.md)

The pages are plain HTML, CSS and JavaScript without a build step. One FastAPI process serves both the pages and the API.

## Files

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
  ai_cevap.py            reads a question into a plan and writes the answer
  ai_danisman.py         advice answers: when, where and whether to buy, sell or hold
  ai_sozluk.py           glossary, safety and topic answers
  ai_renk.py             skin colours for questions such as "blue AWP"
  nlu.py                 question understanding: typos, Turkish suffixes, skin nicknames
  skin_profile.py        per-skin facts used by the assistant
  i18n.py                English labels for the assistant's answers
  market_all.py          all skins: Skinport summary, catalog, smart search, per-skin analysis
  skinport_fallback.py   Skinport-based price when Steam can't be reached
  cases.py               case prices and case-opening expected value
  pros.py, pro_data.py   pro player skins and Steam inventory lookup
  inventory_insights.py  deep Steam inventory analysis (float, stickers, risk, advice)
  history_store.py       keeps price history in Postgres across restarts
  seo_home.py, seo_landing.py   English home page, weapon and case pages
  seo.py, site.py        /skins and /skin pages, llms.txt, sitemap, robots, analytics snippet
  accounts.py            user accounts and device sync (Postgres or SQLite)
  push.py                Web Push notifications (VAPID)
  tradeup.py, loadout.py trade-up contracts, loadout by budget
  takas.py, renk.py      trade check, skins by colour (palettes in seed/renkler.json)
  vitrin.py              heatmap, market mood, share cards
  static_cache.py        compressed and versioned pages, CSS bundle
  bots.py                Telegram and Discord bots: prices, alerts, daily summary
  speed.py               gzip and caching helpers
  deploy.py              public mode, admin key, CORS from env, rate limits, security headers, serves the pages
  routes/                API endpoints: items, analytics, forecast, alerts, wear, inventory, fx, assistant, market, catalog, cases, pros, public, bots, account, push, tradeup, loadout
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
tradeup.*, loadout.*     Trade-up tab, loadout builder
takas.*, kasa-ac.*, renk.*   Trade check, case opening simulator, skins by colour (skin-ara.js = shared search box)
telegram.*               links to the Telegram bot
pwa.*, sw.js, offline.html, manifest.webmanifest   installable app, offline page, notifications
skin-picker.*            all-skins picker on Price History and Compare
bg-pattern.*, endeks.css CS-themed backgrounds, index chart
sp-ui.css, sp-intro.css  current visual layer on top of style.css / intro.css
style.css, theme.css, extras.css
tools/                   make_seed.py (seed database), make_bg.py (background patterns), make_vapid.py (push keys), make_colors.py (skin colours; rerun when new skins come out)
```

## Data sources

- Prices: Steam Community Market (`priceoverview` and `pricehistory`)
- All-skin market data: [Skinport API](https://docs.skinport.com/) (`/v1/sales/history`, `/v1/items`; needs the `brotli` package)
- Skin and case catalog, images: [ByMykel/CSGO-API](https://github.com/ByMykel/CSGO-API)
- Exchange rate: frankfurter.app, with open.er-api.com as a fallback

This project is not affiliated with Valve or Steam.
