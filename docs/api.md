# Main API endpoints

[Back to the README](../README.md)

Run the app locally and open `http://127.0.0.1:8000/docs` for the full interactive list. In public mode that page is switched off.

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
| GET | `/tradeup/search`, `/tradeup/ideas`, `/tradeup/collections`, `/tradeup/collection` | trade-up inputs, contracts that look profitable, collections |
| POST | `/tradeup/calc` | outcomes and expected value of a contract |
| POST | `/trade/check` | value of both sides of a trade, difference, warnings and skins that even it out |
| POST | `/trade/parse` | turns a pasted list into skins (market names, Steam links, short names) |
| GET | `/colours/skins` | skins by colour (`hex` up to 3 times) or matching another skin (`like` = name) |
| GET | `/cases/drops` | every possible drop of a case with its chance and price (for the simulator) |
| GET | `/loadout` | loadout for a budget (`budget` = USD; `hex` = keep to a colour) |
| GET | `/market/card-image` | skin image for the share card |
| GET | `/cases`, `/cases/detail` | all cases with analysis / one case with opening EV |
| GET | `/pros` | pro players and their skins |
| GET | `/pros/inventory` | value and analyse a public Steam inventory (`profile` = link, custom URL or SteamID64) |
| GET | `/catalog/skin` | catalog info for one skin (float range, rarity, collection) |
| GET | `/skins`, `/skins/{slug}`, `/skin/{slug}`, `/kasalar`, `/kasa/{slug}` | server-rendered skin, weapon and case pages |
| GET | `/en/`, `/en/skins`, `/en/skins/{slug}`, `/en/skin/{slug}`, `/en/cases`, `/en/case/{slug}` | the same pages in English |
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
