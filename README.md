# CS2 Market Analytics

A full-stack web app that tracks Counter-Strike 2 skin prices from the Steam Community Market, analyzes their price history and forecasts future prices with models that are evaluated by a walk-forward backtest.

<!-- ![Market overview](docs/screenshots/market.png) -->

## Features

- **Live prices:** fetches current prices from the Steam Community Market (USD), caches them for 15 minutes and refreshes them in the background.
- **Long price history:** imports each skin's full daily median sale price and volume from Steam's price history and merges it with the prices the app collects itself.
- **Analysis:** returns, volatility, max drawdown, RSI, moving averages, 1-year range and liquidity for every skin.
- **Forecasting with a backtest:** five models (naive, drift, 30-day moving average, Holt exponential smoothing, 60-day linear regression) are compared on a walk-forward backtest. The model with the lowest error is used for the forecast, with an empirical 90% interval built from its own past errors.
- **Buy/sell signal:** combines RSI, distance to the 90-day average, 1-year range, trend and the forecast into a simple "looks cheap / neutral / looks expensive" score.
- **Wear comparison:** compares Factory New, Minimal Wear, Field-Tested, Well-Worn and Battle-Scarred prices of the same skin.
- **Inventory:** tracks the skins you own with buy price, profit/loss and the net amount after the Steam fee.
- **Price alerts and notifications:** "above / below" alerts that are checked every 5 minutes.
- **USD / TRY:** switch all prices to Turkish lira with a live exchange rate.
- **Market events:** marks major CS2 updates and events on the charts.
- **CS2 AI assistant:** a chat panel on every page that explains the forecasts, backtests and signals in Turkish. It answers with Claude (Anthropic API) when a key is set, grounded only in the site's own data, and falls back to a free rule-based engine otherwise.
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

1. **Building the series:** Steam's daily median sale prices are used where they exist. Days after that come from the prices this app records. Days without sales are filled with the previous price (no sale = no price change).
2. **Walk-forward backtest:** for each of the last 120 days, every model sees only the data up to that day and predicts 1 to N days ahead. The prediction is then compared with the real price. This gives MAE, MAPE, RMSE and directional accuracy for every model without looking into the future.
3. **Model choice:** the model with the lowest MAE wins. The app also reports whether it beats the naive "price stays the same" baseline, because for many skins it does not.
4. **Interval:** the 90% band comes from the winning model's own backtest errors, so it widens when the model has been wrong before.

The signal and the forecast are statistical estimates, not financial advice.

## Project structure

```
main.py                  FastAPI app: CORS, routers, background tasks
analysis.py              series building, indicators, backtest, forecast, signal
steam_history.py         Steam price history importer (also a CLI)
server/
  config.py              settings and constants
  db.py                  SQLite connection and tables
  schemas.py             request models (Pydantic)
  pricing.py             Steam price fetch, cache, alert checks
  tasks.py               background price updater, history importer, alert watcher
  assistant.py           CS2 AI: context builder, Claude call, rule-based fallback
  routes/                API endpoints: items, analytics, forecast, alerts, wear, inventory, fx, assistant
tests/                   pytest tests (temporary database, no network)
index.html, intro.*      landing page (hero, live ticker, features) -> "Piyasaya gir"
market.html, script.js   dashboard (overview, market, inventory, compare, history, prediction, alerts, explorer)
item.html, item.js       skin detail page
config.js                API address and skin images
extras.js, *-extras.js   currency, theme, notifications, signals, wear comparison, events
ai.js, ai.css            CS2 AI chat panel
style.css, theme.css, extras.css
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
| GET | `/items/{id}/prediction` | forecast with a 90% interval |
| GET | `/items/{id}/prediction/models` | backtest results of all models |
| GET | `/items/{id}/signal` | buy/sell signal |
| GET | `/items/{id}/wear-compare` | prices by wear |
| GET | `/analytics/overview` | market overview |
| GET, POST, DELETE | `/alerts` | price alerts |
| GET, POST, PUT, DELETE | `/inventory` | inventory with profit/loss |
| GET | `/fx/usdtry` | USD/TRY rate |
| POST | `/assistant/chat` | ask CS2 AI (Claude or rule-based) |
| GET | `/assistant/explain` | instant rule-based summary of a skin or the market |

## Data sources

- Prices: Steam Community Market (`priceoverview` and `pricehistory`)
- Skin catalog and images: [ByMykel/CSGO-API](https://github.com/ByMykel/CSGO-API)
- Exchange rate: frankfurter.app, with open.er-api.com as a fallback

This project is not affiliated with Valve or Steam.

## Türkçe özet

CS2 skin fiyatlarını Steam'den takip eden, geçmiş fiyatları analiz eden ve geri testle seçilen modellerle fiyat tahmini yapan bir web uygulaması. Arka uç FastAPI ve SQLite, ön yüz HTML, CSS, JavaScript ve Chart.js ile yazıldı. Kurulum için yukarıdaki "Running it locally" adımlarını izleyin.
