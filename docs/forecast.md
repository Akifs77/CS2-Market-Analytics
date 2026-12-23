# How the forecast works

[Back to the README](../README.md)

1. **Building the series:** Steam's daily median sale prices are used where they exist. Days after that come from the prices this app records. Days without sales are filled with the previous price (no sale = no price change). A gap longer than 60 days is not bridged for period changes and the buy/sell signal: they use only the data after the gap, so a price from two years ago can't show up as "+77% this month".
2. **Walk-forward backtest:** for each of the last 240 days, every model sees only the data up to that day and predicts 1 to N days ahead. The prediction is then compared with the real price. This gives MAE, MAPE, RMSE, directional accuracy and the win rate against the naive baseline for every model without looking into the future.
3. **Model choice:** the model with the lowest MAE wins, but only if it beats "price stays the same" by at least 3%; otherwise the naive forecast is used and the page says so, because for many skins prices behave like a random walk.
4. **Interval:** the 90% band comes from the winning model's own backtest errors, widened slightly for longer horizons and checked on newer data than it was built on, so it covers about 90% of real outcomes.
5. **Events (Majors, cases, updates, Steam sales):** `market_events.py` holds a calendar of past and announced events. For each event type the app measures how this skin reacted in its own history (price change in the event window minus its normal trend) and blends that with a small, cautious default for the item type (e.g. souvenirs soften during a Major, prices dip during Steam sales). Events inside the forecast horizon shift the forecast; game updates only widen the interval because their direction can't be known.
6. **Explanation:** every forecast comes with a "what is this based on?" panel: the factors and their weights, a 0–100 confidence score (history length, backtest gain, direction accuracy, forecast error, event uncertainty), the events included, the skin's past event reactions and the full reasoning, in Turkish or English.

The signal and the forecast are statistical estimates, not financial advice.
