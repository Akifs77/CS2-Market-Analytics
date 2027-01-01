# Deployment and settings

[Back to the README](../README.md)

Türkçe: [turkce.md](turkce.md#yayına-alma-ücretsiz-render)

## Render (free)

The repo is ready for a one-service deploy: one Docker container serves both the pages and the API, so there is no CORS setup.

Every push to `main` is deployed automatically (`autoDeploy: true` in `render.yaml`).

1. Sign in to [render.com](https://render.com) with GitHub (no credit card needed for the free plan).
2. **New > Blueprint**, pick this repository. Render reads `render.yaml` and creates the `cs2-market-analytics` web service (free plan, Frankfurt).
3. Optional: paste an `ANTHROPIC_API_KEY` when asked. Without it CS2 AI uses its built-in rule engine.
4. Wait for the first build (a few minutes). The site is live at `https://cs2-market-analytics.onrender.com` (or the name Render shows).

## How the public version behaves

- **Public mode** (`CS2_PUBLIC_MODE=1`): visitors can browse, search, analyse and ask CS2 AI, but cannot change the tracked list. Each visitor's alerts, notifications and inventory are kept in their own browser (`public-store.js`); the server only calculates with current prices. It stores visitor data only when someone signs in (synced data), turns on notifications (the push subscription and its active alerts), analyses a Steam inventory (the result and its daily value) or uses the bots (chat ID and alerts). Footer buttons export/import that data as a JSON file.
- **Admin**: open the site once as `https://…/market.html?admin=YOUR_TOKEN` (the `CS2_ADMIN_TOKEN` value Render generated, under *Environment*). That browser can then add skins to the tracked list.
- **Data**: Render's free disk is wiped on every restart and the service sleeps after 15 minutes without visitors (the first visit then takes about a minute). The `Keep site awake` workflow pings the site to reduce this, but GitHub often runs scheduled jobs late, so the site can still fall asleep. On start the database is rebuilt from `seed/seed.db.gz` (tracked skins, Steam history, daily market snapshots), then Skinport data refreshes in the background. With `DATABASE_URL` set (see *Accounts*), the tracked list, live price history and daily market snapshots are also saved to Postgres every hour and on shutdown, and restored on start (`server/history_store.py`, about 70 KB per day), so nothing is lost on a restart. `/site-info` shows `history.enabled` and the last save time. A skin deleted by the admin stays deleted even if a newer seed contains it; add it again on the site to bring it back. Without `DATABASE_URL`, history falls back to the seed: run `python tools/make_seed.py` on your machine and push. The seed never contains alerts, inventory or your Steam cookie.
- **Steam cookie**: never put `STEAM_LOGIN_SECURE` on a public server. The site works without it (Skinport + Steam's public price endpoint); long Steam history comes from the seed.
- **Accounts**: Render's free disk is wiped on redeploy, so accounts need a free external Postgres. Create a free project at [neon.com](https://neon.com) (no card, pick Frankfurt), copy its connection string and add it to the Render service as `DATABASE_URL`. Without it accounts go to a local SQLite file (`accounts.db`), which is fine on your own machine.
- **CS2 AI**: `CS2_AI_DAILY_LIMIT` caps Claude calls per day (default 100) and `CS2_CHAT_LIMIT` caps questions per visitor per 10 minutes (default 20).

Other hosts: the `Dockerfile` runs anywhere that runs containers (Koyeb, Fly.io, a VPS). If you host the pages separately (Netlify, GitHub Pages), add `<meta name="cs2-api" content="https://your-api">` to the HTML pages and set `CS2_CORS_ORIGINS=https://your-site` on the API.

## Environment variables

The Telegram and Discord variables are in [bots.md](bots.md).

| Variable | Default | Meaning |
|---|---|---|
| `CS2_PUBLIC_MODE` | off (on in Docker) | Public mode as described above |
| `CS2_ADMIN_TOKEN` | empty | Key that unlocks admin actions |
| `CS2_CORS_ORIGINS` | – | Extra allowed origins, comma separated |
| `CS2_DB_PATH` | `market.db` | Database file |
| `CS2_SEED_DB` | `seed/seed.db.gz` | Seed used when the database is missing |
| `CS2_HISTORY_DAYS` | 365 | Days of market snapshots restored from Postgres on start (older days stay stored) |
| `CS2_HISTORY_SYNC` | on with `DATABASE_URL` | `0` = do not save price history to Postgres |
| `DATABASE_URL` | – | Postgres connection string for user accounts and price history (e.g. Neon). Empty = SQLite `accounts.db` |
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
| `CS2_VAPID_PUBLIC_KEY` / `CS2_VAPID_PRIVATE_KEY` | generated | Fixed keys for phone notifications; create them once with `python tools/make_vapid.py`. Without them browsers have to subscribe again after every deploy |
| `CS2_VAPID_SUBJECT` | – | Contact address sent to push services |
| `CS2_PUSH_INTERVAL` | 180 | Seconds between push alert checks (minimum 30) |
| `CS2_PUSH_DISABLED` | off | `1` = turn push notifications off |
| `CS2_SYNC_MAX_BYTES` | 524288 | Largest synced data per account |
| `CS2_NO_CSS_BUNDLE` | off | `1` = serve the CSS files separately (debugging) |
| `CS2_NO_JS_BUNDLE` | off | `1` = serve the script files separately (debugging) |
| `CS2_INDEXNOW_KEY` | – | IndexNow key (8-128 letters/digits). Serves `/<key>.txt` and submits all page URLs to Bing/Yandex once at startup |

## Search engines and AI search

The code is in `server/seo.py`. Every skin has a server-rendered page that needs no JavaScript, so Google and AI crawlers (ChatGPT, Claude, Perplexity) can read it: `/skins` (all skins by weapon, with `?q=` search), `/skin/<slug>` (prices by wear/StatTrak/Souvenir, 7/30 day change, volume, forecast, FAQ, JSON-LD Product + Breadcrumb + FAQPage) `/skins/<weapon or category>`, `/kasalar` (all cases) and `/kasa/<name>`. English versions, linked with hreflang, are under `/en/`: the home page `/en/`, `/en/skins/...`, `/en/skin/<slug>`, `/en/cases` and `/en/case/<name>`. `/llms.txt` describes the site for LLMs. `robots.txt` explicitly allows the AI crawlers. The landing page has WebSite/Organization/FAQPage structured data and a visible FAQ.

`/sitemap.xml` (home, market, skin, weapon and case pages, about 4,100 addresses, `lastmod` = last data refresh) and `/robots.txt` are generated by the server. Skin pages (`item.html?id=N`) get the skin's name and image in their title and share preview, so links shared on Discord/Reddit show the skin. Pages call `window.spTrack("name")` for a few events (AI question, Steam inventory lookup); it does nothing when no counter is set.

## Separate page server for development

Uvicorn serves the pages as well, so this is optional. To use VS Code **Live Server** or another static server on port 5500, keep the API running on port 8000 and start:

```bash
python -m http.server 5500
```

Then open `http://127.0.0.1:5500/index.html`.

## Optional: long price history from Steam

Steam's price history endpoint only works for a logged-in account. To use it:

1. Copy `.env.ornek` to `.env`.
2. Put the value of your own `steamLoginSecure` browser cookie after `STEAM_LOGIN_SECURE=`.
3. Restart the API, or run `python steam_history.py` once to import all skins.

The cookie is your Steam session: keep it private. `.env` is listed in `.gitignore` and is never committed.

## Optional: CS2 AI with Claude

Without a key the assistant uses its rule-based engine, which is free and always works. For real chat answers:

1. Create an API key at [console.anthropic.com](https://console.anthropic.com) (usage is billed per request).
2. Add it to `.env`: `ANTHROPIC_API_KEY=sk-ant-...`
3. Optional settings in `.env`: `CS2_AI_MODEL` (default `claude-opus-5-5`), `CS2_AI_EFFORT` (`low` / `medium` / `high`, default `low`), `CS2_AI_DAILY_LIMIT` (default 100 requests per day).
4. `pip install -r requirements.txt` and restart the API.

The key is read only by the backend and is never sent to the browser.
