"""
Fiyat serisi, analiz metrikleri ve geri testli tahmin modelleri.

Sadece standart kütüphane kullanır. main.py veriyi veritabanından okuyup
buradaki fonksiyonlara verir.

Seri kuralları:
  - Steam geçmişi (price_daily tablosu) olan günlerde o kullanılır:
    günlük medyan satış fiyatı ve satış adedi.
  - Steam geçmişinin bittiği günden sonrası için sitenin kendi topladığı
    canlı kayıtlar (price_history, en düşük ilan fiyatı) eklenir.
  - Modeller log-fiyat üzerinde çalışır; eksik günler bir önceki fiyatla
    doldurulur (satış olmayan gün = fiyat değişmedi varsayımı).
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

BAND_Z_90 = 1.6449
MIN_TRAIN_POINTS = 60
MAX_TRAIN_DAYS = 730
DEFAULT_TEST_ORIGINS = 120
MIN_TEST_ORIGINS = 20

MODEL_NAMES = {
    "naive": "Sabit fiyat (naive)",
    "drift": "Trend sürüklenmesi (drift)",
    "moving_average": "30 günlük ortalama",
    "holt": "Holt üstel düzeltme",
    "linear_regression": "Doğrusal regresyon (60 gün)",
}


# --------------------------------------------------
# SERİ OLUŞTURMA
# --------------------------------------------------

def _to_date(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value

    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        try:
            return date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None

    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)

    return moment.date()


def build_series(daily_rows, live_rows) -> list[dict]:
    """Steam günlük geçmişi ile canlı kayıtları tek bir günlük seride birleştirir.

    daily_rows: (date, price, volume) demetleri
    live_rows:  (recorded_at, price) demetleri
    """

    by_day: dict[date, dict] = {}

    for day_text, price, volume in daily_rows:
        day = _to_date(day_text)
        try:
            price = float(price)
        except (TypeError, ValueError):
            continue
        if day is None or not math.isfinite(price) or price <= 0:
            continue
        by_day[day] = {
            "date": day,
            "price": price,
            "volume": int(volume) if volume is not None else None,
            "source": "steam_history",
        }

    last_steam_day = max(by_day) if by_day else None

    for recorded_at, price in live_rows:
        day = _to_date(recorded_at)
        try:
            price = float(price)
        except (TypeError, ValueError):
            continue
        if day is None or not math.isfinite(price) or price <= 0:
            continue
        if last_steam_day is not None and day <= last_steam_day:
            continue
        # Aynı gün birden fazla canlı kayıt varsa sonuncusu kalır.
        by_day[day] = {
            "date": day,
            "price": price,
            "volume": None,
            "source": "live",
        }

    return [by_day[day] for day in sorted(by_day)]


def regularize(series: list[dict]) -> list[tuple[date, float]]:
    """Her takvim günü için bir fiyat üretir (eksik gün = önceki fiyat)."""

    if not series:
        return []

    result = []
    index = 0
    current = series[0]["date"]
    last_price = series[0]["price"]
    end = series[-1]["date"]

    while current <= end:
        while index < len(series) and series[index]["date"] <= current:
            last_price = series[index]["price"]
            index += 1
        result.append((current, last_price))
        current += timedelta(days=1)

    return result


# --------------------------------------------------
# YARDIMCI İSTATİSTİK
# --------------------------------------------------

def _mean(values):
    return sum(values) / len(values) if values else None


def _std(values):
    if len(values) < 2:
        return None
    mean = _mean(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def _quantile(values, q):
    ordered = sorted(values)
    if not ordered:
        return None
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _round(value, digits=2):
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def _sma_series(prices, period):
    result = []
    running = 0.0
    for index, price in enumerate(prices):
        running += price
        if index >= period:
            running -= prices[index - period]
        result.append(running / period if index >= period - 1 else None)
    return result


def _rsi(prices, period=14):
    if len(prices) <= period:
        return None

    gains = []
    losses = []
    for index in range(1, len(prices)):
        change = prices[index] - prices[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for index in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[index]) / period
        avg_loss = (avg_loss * (period - 1) + losses[index]) / period

    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0

    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def _max_drawdown(prices):
    peak = None
    worst = 0.0
    for price in prices:
        if peak is None or price > peak:
            peak = price
        if peak:
            worst = min(worst, (price - peak) / peak)
    return worst * 100


def _liquidity_label(avg_volume):
    if avg_volume is None:
        return "Bilinmiyor"
    if avg_volume >= 50:
        return "Yüksek"
    if avg_volume >= 10:
        return "Orta"
    if avg_volume >= 1:
        return "Düşük"
    return "Çok düşük"


# --------------------------------------------------
# ANALİZ
# --------------------------------------------------

def compute_metrics(series: list[dict], days: int, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    cutoff = today - timedelta(days=days - 1)

    window = [p for p in series if cutoff <= p["date"] <= today]

    steam_points = sum(1 for p in series if p["source"] == "steam_history")
    live_points = len(series) - steam_points

    quality = {
        "total_points": len(series),
        "steam_history_points": steam_points,
        "live_points": live_points,
        "history_start": series[0]["date"].isoformat() if series else None,
        "history_end": series[-1]["date"].isoformat() if series else None,
        "has_steam_history": steam_points > 0,
        "notes": [],
    }

    if steam_points == 0:
        quality["notes"].append(
            "Steam fiyat geçmişi henüz aktarılmadı; analiz yalnızca sitenin "
            f"kendi topladığı {live_points} kayda dayanıyor."
        )
    if series and (today - series[-1]["date"]).days > 3:
        quality["notes"].append(
            f"Son fiyat kaydı {series[-1]['date'].isoformat()} tarihli; "
            "veri güncel değil."
        )

    if not window:
        return {
            "period_days": days,
            "data_points": 0,
            "lowest_price": None,
            "highest_price": None,
            "average_price": None,
            "first_price": None,
            "last_price": None,
            "change_percent": None,
            "volatility_percent": None,
            "daily_prices": [],
            "indicators": None,
            "data_quality": quality,
            "message": "Seçilen dönem için fiyat geçmişi bulunamadı.",
        }

    prices = [p["price"] for p in window]
    first_price = prices[0]
    last_price = prices[-1]

    # Günlük log getiriler; kayıtlar arası boşluk varsa günlüğe ölçeklenir.
    daily_returns = []
    for prev, cur in zip(window, window[1:]):
        gap = (cur["date"] - prev["date"]).days
        if gap <= 0 or prev["price"] <= 0:
            continue
        daily_returns.append(
            math.log(cur["price"] / prev["price"]) / math.sqrt(gap)
        )

    daily_vol = _std(daily_returns)
    if daily_vol is None and len(daily_returns) == 1:
        daily_vol = 0.0

    regular = regularize(series)
    reg_dates = [d for d, _ in regular]
    reg_prices = [p for _, p in regular]
    sma7 = _sma_series(reg_prices, 7)
    sma30 = _sma_series(reg_prices, 30)
    sma90 = _sma_series(reg_prices, 90)
    sma_by_date = {
        d: (s7, s30) for d, s7, s30 in zip(reg_dates, sma7, sma30)
    }

    def change_since(days_back):
        if not regular:
            return None
        target = regular[-1][0] - timedelta(days=days_back)
        if target < regular[0][0]:
            return None
        past = reg_prices[(target - regular[0][0]).days]
        return (reg_prices[-1] / past - 1) * 100 if past else None

    # Hacim: yalnızca Steam geçmişi günlerinde var.
    volume_by_day = {
        p["date"]: p["volume"] for p in series
        if p["source"] == "steam_history" and p["volume"] is not None
    }
    avg_volume_7 = avg_volume_30 = volume_trend = None
    if volume_by_day:
        last_volume_day = max(volume_by_day)

        def avg_volume(n):
            total = sum(
                volume_by_day.get(last_volume_day - timedelta(days=i), 0)
                for i in range(n)
            )
            return total / n

        avg_volume_7 = avg_volume(7)
        avg_volume_30 = avg_volume(30)
        if avg_volume_30:
            volume_trend = (avg_volume_7 / avg_volume_30 - 1) * 100

    last_sma7 = sma7[-1] if sma7 else None
    last_sma30 = sma30[-1] if sma30 else None

    if last_sma7 and last_sma30:
        gap = last_sma7 / last_sma30 - 1
        if gap > 0.02:
            trend_signal = "Yükseliş"
        elif gap < -0.02:
            trend_signal = "Düşüş"
        else:
            trend_signal = "Yatay"
    else:
        trend_signal = "Yetersiz veri"

    all_prices = [p["price"] for p in series]
    ath_index = max(range(len(series)), key=lambda i: all_prices[i])
    atl_index = min(range(len(series)), key=lambda i: all_prices[i])

    rsi_value = _rsi(reg_prices[-200:]) if len(reg_prices) > 14 else None

    indicators = {
        "change_1d_percent": _round(change_since(1)),
        "change_7d_percent": _round(change_since(7)),
        "change_30d_percent": _round(change_since(30)),
        "change_90d_percent": _round(change_since(90)),
        "change_365d_percent": _round(change_since(365)),
        "sma_7": _round(last_sma7),
        "sma_30": _round(last_sma30),
        "sma_90": _round(sma90[-1] if sma90 else None),
        "price_vs_sma30_percent": _round(
            (reg_prices[-1] / last_sma30 - 1) * 100 if last_sma30 else None
        ),
        "rsi_14": _round(rsi_value, 1),
        "trend_signal": trend_signal,
        "daily_volatility_percent": _round(
            daily_vol * 100 if daily_vol is not None else None
        ),
        "annual_volatility_percent": _round(
            daily_vol * math.sqrt(365) * 100 if daily_vol is not None else None
        ),
        "max_drawdown_percent": _round(_max_drawdown(prices)),
        "all_time_high": _round(all_prices[ath_index]),
        "all_time_high_date": series[ath_index]["date"].isoformat(),
        "all_time_low": _round(all_prices[atl_index]),
        "all_time_low_date": series[atl_index]["date"].isoformat(),
        "avg_daily_volume_7d": _round(avg_volume_7, 1),
        "avg_daily_volume_30d": _round(avg_volume_30, 1),
        "volume_trend_percent": _round(volume_trend, 1),
        "liquidity": _liquidity_label(avg_volume_30),
    }

    daily_prices = []
    for point in window:
        s7, s30 = sma_by_date.get(point["date"], (None, None))
        daily_prices.append({
            "date": point["date"].isoformat(),
            "price": _round(point["price"], 2),
            "volume": point["volume"],
            "source": point["source"],
            "sma_7": _round(s7),
            "sma_30": _round(s30),
        })

    return {
        "period_days": days,
        "data_points": len(window),
        "lowest_price": _round(min(prices)),
        "highest_price": _round(max(prices)),
        "average_price": _round(_mean(prices)),
        "first_price": _round(first_price),
        "last_price": _round(last_price),
        "change_percent": _round(
            (last_price / first_price - 1) * 100 if first_price else None
        ),
        # Günlük getirilerin standart sapması (%).
        "volatility_percent": _round(
            daily_vol * 100 if daily_vol is not None else None
        ),
        "daily_prices": daily_prices,
        "indicators": indicators,
        "data_quality": quality,
        "message": "Fiyat analizi başarıyla hesaplandı.",
    }


# --------------------------------------------------
# TAHMİN MODELLERİ (log-fiyat üzerinde)
# --------------------------------------------------

def _fit_holt(y, end):
    """Sönümlü Holt modelinin parametrelerini y[:end] üzerinde ızgara aramasıyla seçer."""

    best = None
    train = y[:end]
    if len(train) < 3:
        return (0.5, 0.05, 0.9)

    for alpha in (0.1, 0.2, 0.3, 0.5, 0.7, 0.9):
        for beta in (0.01, 0.05, 0.1, 0.2):
            for phi in (0.8, 0.9, 0.98):
                level = train[0]
                trend = train[1] - train[0]
                sse = 0.0
                for value in train[1:]:
                    forecast = level + phi * trend
                    error = value - forecast
                    sse += error * error
                    new_level = alpha * value + (1 - alpha) * forecast
                    trend = beta * (new_level - level) + (1 - beta) * phi * trend
                    level = new_level
                if best is None or sse < best[0]:
                    best = (sse, alpha, beta, phi)

    return best[1:]


def _holt_states(y, params):
    alpha, beta, phi = params
    level = y[0]
    trend = (y[1] - y[0]) if len(y) > 1 else 0.0
    states = [(level, trend)]
    for value in y[1:]:
        forecast = level + phi * trend
        new_level = alpha * value + (1 - alpha) * forecast
        trend = beta * (new_level - level) + (1 - beta) * phi * trend
        level = new_level
        states.append((level, trend))
    return states


class _Forecasters:
    """Her model için t anındaki bilgiyle h gün sonrası log-fiyat tahmini üretir."""

    def __init__(self, y, holt_fit_end):
        self.y = y
        self.prefix = [0.0]
        for value in y:
            self.prefix.append(self.prefix[-1] + value)
        self.holt_params = _fit_holt(y, holt_fit_end)
        self.holt = _holt_states(y, self.holt_params)

    def predict(self, model, t, horizon):
        y = self.y

        if model == "naive":
            return [y[t]] * horizon

        if model == "drift":
            window = min(90, t)
            slope = (y[t] - y[t - window]) / window if window > 0 else 0.0
            return [y[t] + slope * h for h in range(1, horizon + 1)]

        if model == "moving_average":
            start = max(0, t - 29)
            mean = (self.prefix[t + 1] - self.prefix[start]) / (t + 1 - start)
            return [mean] * horizon

        if model == "holt":
            level, trend = self.holt[t]
            phi = self.holt_params[2]
            result = []
            damp = 0.0
            for h in range(1, horizon + 1):
                damp += phi ** h
                result.append(level + damp * trend)
            return result

        if model == "linear_regression":
            start = max(0, t - 59)
            xs = list(range(start, t + 1))
            ys = y[start:t + 1]
            n = len(xs)
            mean_x = sum(xs) / n
            mean_y = sum(ys) / n
            denom = sum((x - mean_x) ** 2 for x in xs)
            slope = (
                sum((x - mean_x) * (v - mean_y) for x, v in zip(xs, ys)) / denom
                if denom else 0.0
            )
            intercept = mean_y - slope * mean_x
            return [intercept + slope * (t + h) for h in range(1, horizon + 1)]

        raise ValueError(model)


def _prepare_log_series(series):
    regular = regularize(series)[-MAX_TRAIN_DAYS:]
    dates = [d for d, _ in regular]
    y = [math.log(p) for _, p in regular]
    return dates, y


def required_points(horizon: int) -> int:
    return MIN_TRAIN_POINTS + horizon + MIN_TEST_ORIGINS


def backtest(series: list[dict], horizon: int,
             n_origins: int = DEFAULT_TEST_ORIGINS) -> dict:
    """Yürüyen pencere (walk-forward) geri testi.

    Her test gününde model yalnızca o güne kadarki veriyi görür ve
    1..horizon gün sonrasını tahmin eder. Holt parametreleri test dönemi
    başlamadan önceki veriyle seçilir.
    """

    dates, y = _prepare_log_series(series)
    n = len(y)
    needed = required_points(horizon)

    if n < needed:
        return {
            "success": False,
            "data_points": n,
            "required_points": needed,
        }

    last_origin = n - 1 - horizon
    first_origin = max(MIN_TRAIN_POINTS - 1, last_origin - n_origins + 1)
    origins = list(range(first_origin, last_origin + 1))

    forecasters = _Forecasters(y, holt_fit_end=first_origin + 1)
    errors = {model: {h: [] for h in range(1, horizon + 1)} for model in MODEL_NAMES}
    details = {model: [] for model in MODEL_NAMES}

    for t in origins:
        origin_price = math.exp(y[t])
        for model in MODEL_NAMES:
            preds = forecasters.predict(model, t, horizon)
            for h, pred in enumerate(preds, start=1):
                errors[model][h].append(y[t + h] - pred)
            pred_price = math.exp(preds[-1])
            actual_price = math.exp(y[t + horizon])
            details[model].append((pred_price, actual_price, origin_price))

    results = {}
    for model, rows in details.items():
        abs_errors = [abs(p - a) for p, a, _ in rows]
        pct_errors = [abs(p - a) / a * 100 for p, a, _ in rows if a > 0]
        sq_errors = [(p - a) ** 2 for p, a, _ in rows]

        directional = None
        if model != "naive":
            hits = total = 0
            for pred, actual, origin in rows:
                actual_move = actual - origin
                pred_move = pred - origin
                if abs(actual_move) < 1e-9 or abs(pred_move) < 1e-9:
                    continue
                total += 1
                hits += (actual_move > 0) == (pred_move > 0)
            directional = hits / total * 100 if total else None

        results[model] = {
            "name": MODEL_NAMES[model],
            "mae": _round(_mean(abs_errors)),
            "mape_percent": _round(_mean(pct_errors)),
            "rmse": _round(math.sqrt(_mean(sq_errors))),
            "directional_accuracy_percent": _round(directional),
        }

    order = list(MODEL_NAMES)
    best = min(order, key=lambda m: (results[m]["mae"], order.index(m)))

    return {
        "success": True,
        "horizon": horizon,
        "data_points": n,
        "required_points": needed,
        "test_points": len(origins),
        "test_start": dates[origins[0]].isoformat(),
        "test_end": dates[origins[-1]].isoformat(),
        "models": results,
        "best_model": best,
        "beats_naive": results[best]["mae"] < results["naive"]["mae"],
        "_errors": errors,
        "_forecasters": forecasters,
        "_dates": dates,
        "_y": y,
    }


def forecast(series: list[dict], horizon: int) -> dict:
    """Geri testte en iyi çıkan modelle tahmin + ampirik %90 aralık üretir."""

    distinct_days = len(series)

    if distinct_days < 5:
        return {
            "success": False,
            "message": "Tahmin için en az 5 farklı güne ait fiyat kaydı gerekli.",
            "data_points": distinct_days,
            "predictions": [],
        }

    bt = backtest(series, horizon)
    last_date = series[-1]["date"]
    current_price = series[-1]["price"]

    if not bt["success"]:
        # Veri az: sabit fiyat + oynaklığa dayalı geniş aralık.
        returns = []
        for prev, cur in zip(series, series[1:]):
            gap = (cur["date"] - prev["date"]).days
            if gap > 0:
                returns.append(math.log(cur["price"] / prev["price"]) / math.sqrt(gap))
        sigma = _std(returns) or 0.0
        predictions = []
        for h in range(1, horizon + 1):
            spread = BAND_Z_90 * sigma * math.sqrt(h)
            predictions.append({
                "date": (last_date + timedelta(days=h)).isoformat(),
                "predicted_price": _round(current_price),
                "lower_bound": _round(current_price * math.exp(-spread)),
                "upper_bound": _round(current_price * math.exp(spread)),
            })
        return {
            "success": True,
            "model": MODEL_NAMES["naive"] + " · veri az",
            "model_key": "naive",
            "reliability": "low",
            "current_price": _round(current_price),
            "last_date": last_date.isoformat(),
            "historical_points": distinct_days,
            "history_start": series[0]["date"].isoformat(),
            "forecast_days": horizon,
            "predictions": predictions,
            "band_level": "90%",
            "band_method": "Günlük oynaklık × √gün (veri az olduğu için kaba)",
            "trend_per_day": 0.0,
            "backtest": {
                "success": False,
                "data_points": bt["data_points"],
                "required_points": bt["required_points"],
            },
            "warning": (
                f"Yalnızca {distinct_days} günlük veri var; modeller geri "
                f"test edilemedi (gereken: {bt['required_points']} gün). "
                "Bu yüzden tahmin 'fiyat aynı kalır' varsayımı ve kaba bir "
                "aralıktır. Steam geçmişini aktarınca gerçek modeller devreye girer."
            ),
        }

    model = bt["best_model"]
    forecasters = bt["_forecasters"]
    y = bt["_y"]
    t = len(y) - 1
    preds = forecasters.predict(model, t, horizon)
    errors = bt["_errors"][model]

    one_step_sigma = _std(errors[1]) or 0.0
    predictions = []
    prev_low = prev_high = 0.0
    for h, pred in enumerate(preds, start=1):
        errs = errors[h]
        if len(errs) >= 30:
            low_q = _quantile(errs, 0.05)
            high_q = _quantile(errs, 0.95)
            method = "Geri test hatalarının %5–%95 dilimleri"
        else:
            low_q = -BAND_Z_90 * one_step_sigma * math.sqrt(h)
            high_q = -low_q
            method = "1 günlük geri test hatası × √gün"
        # Aralık zamanla daralmasın (örnek gürültüsünü düzelt).
        if predictions:
            low_q = min(low_q, prev_low)
            high_q = max(high_q, prev_high)
        prev_low, prev_high = low_q, high_q
        price = math.exp(pred)
        predictions.append({
            "date": (last_date + timedelta(days=h)).isoformat(),
            "predicted_price": _round(price),
            "lower_bound": _round(price * math.exp(low_q)),
            "upper_bound": _round(price * math.exp(high_q)),
        })

    metrics = bt["models"]
    best_mae = metrics[model]["mae"]
    naive_mae = metrics["naive"]["mae"]

    if model == "naive":
        warning = (
            f"Geri testte hiçbir model {horizon} günlük tahminde 'fiyat aynı "
            "kalır' varsayımını geçemedi. Bu skin için en dürüst tahmin "
            "bugünkü fiyat ve etrafındaki aralıktır."
        )
        reliability = "low"
    else:
        gain = (1 - best_mae / naive_mae) * 100 if naive_mae else 0.0
        warning = (
            f"{MODEL_NAMES[model]}, son {bt['test_points']} günlük geri testte "
            f"sabit fiyat varsayımından %{gain:.1f} daha az hata yaptı. "
            "Yine de kasa, güncelleme ve turnuva gibi olaylar fiyatı aniden "
            "oynatabilir; aralığın dışına çıkılabilir."
        )
        reliability = "medium" if gain >= 5 else "low"

    trend_per_day = (
        (math.exp(preds[-1]) - current_price) / horizon if horizon else 0.0
    )

    public_bt = {k: v for k, v in bt.items() if not k.startswith("_")}

    return {
        "success": True,
        "model": MODEL_NAMES[model],
        "model_key": model,
        "reliability": reliability,
        "current_price": _round(current_price),
        "last_date": last_date.isoformat(),
        "historical_points": len(y),
        "history_start": series[0]["date"].isoformat(),
        "forecast_days": horizon,
        "predictions": predictions,
        "band_level": "90%",
        "band_method": method,
        "trend_per_day": _round(trend_per_day, 4),
        "backtest": public_bt,
        "warning": warning,
    }


def accuracy(series: list[dict], horizon: int) -> dict:
    """Eski /prediction/accuracy yanıt biçimiyle uyumlu özet."""

    bt = backtest(series, horizon)

    if not bt["success"]:
        return {
            "success": False,
            "horizon": horizon,
            "data_points": bt["data_points"],
            "required_points": bt["required_points"],
            "message": "Geri test için yeterli günlük veri yok.",
        }

    model = bt["best_model"]
    best = bt["models"][model]

    return {
        "success": True,
        "model": best["name"],
        "model_key": model,
        "horizon": horizon,
        "validation_method": f"Walk-forward · {horizon} günlük ufuk",
        "test_points": bt["test_points"],
        "test_start": bt["test_start"],
        "test_end": bt["test_end"],
        "data_points": bt["data_points"],
        "metrics": {
            "mae": best["mae"],
            "mape_percent": best["mape_percent"],
            "rmse": best["rmse"],
            "directional_accuracy_percent": best["directional_accuracy_percent"],
            "naive_mae": bt["models"]["naive"]["mae"],
            "beats_naive_baseline": bt["beats_naive"],
        },
        "models": bt["models"],
        "best_model": model,
    }


def backtest_report(named_series: list[tuple[int, str, list[dict]]], horizon: int) -> dict:
    """Tüm skinlerin geri testini tek raporda toplar.

    named_series: [(item_id, ad, seri), ...]. Her skin için en iyi model,
    hatası ve naive'e göre iyileşme; altta da modellerin kaç skinde
    kazandığı ve ortalama hataları.
    """

    items = []
    model_stats = {m: {"wins": 0, "mape": [], "directional": []} for m in MODEL_NAMES}

    for item_id, name, series in named_series:
        bt = backtest(series, horizon)
        if not bt["success"]:
            items.append({
                "item_id": item_id,
                "name": name,
                "success": False,
                "data_points": bt["data_points"],
                "required_points": bt["required_points"],
            })
            continue

        best = bt["best_model"]
        best_row = bt["models"][best]
        naive_row = bt["models"]["naive"]
        improvement = None
        if naive_row["mae"]:
            improvement = _round((naive_row["mae"] - best_row["mae"]) / naive_row["mae"] * 100, 1)

        items.append({
            "item_id": item_id,
            "name": name,
            "success": True,
            "data_points": bt["data_points"],
            "test_points": bt["test_points"],
            "test_start": bt["test_start"],
            "test_end": bt["test_end"],
            "best_model": best,
            "best_model_name": best_row["name"],
            "mae": best_row["mae"],
            "mape_percent": best_row["mape_percent"],
            "rmse": best_row["rmse"],
            "directional_accuracy_percent": best_row["directional_accuracy_percent"],
            "naive_mae": naive_row["mae"],
            "naive_mape_percent": naive_row["mape_percent"],
            "improvement_vs_naive_percent": improvement,
            "beats_naive": bt["beats_naive"],
            "models": bt["models"],
        })

        model_stats[best]["wins"] += 1
        for model, row in bt["models"].items():
            if row["mape_percent"] is not None:
                model_stats[model]["mape"].append(row["mape_percent"])
            if row["directional_accuracy_percent"] is not None:
                model_stats[model]["directional"].append(row["directional_accuracy_percent"])

    evaluated = [row for row in items if row["success"]]
    beats = sum(1 for row in evaluated if row["beats_naive"])
    mapes = sorted(row["mape_percent"] for row in evaluated if row["mape_percent"] is not None)

    models = {}
    for model, st in model_stats.items():
        models[model] = {
            "name": MODEL_NAMES[model],
            "wins": st["wins"],
            "avg_mape_percent": _round(_mean(st["mape"])) if st["mape"] else None,
            "avg_directional_accuracy_percent": _round(_mean(st["directional"])) if st["directional"] else None,
        }

    # En iyi modeller önce, hatası düşük olan üstte; yetersiz verililer sonda.
    items.sort(key=lambda row: (not row["success"],
                                row.get("mape_percent") if row.get("mape_percent") is not None else 1e9,
                                row["name"]))

    return {
        "horizon": horizon,
        "items": items,
        "summary": {
            "total": len(items),
            "evaluated": len(evaluated),
            "skipped": len(items) - len(evaluated),
            "beats_naive": beats,
            "beats_naive_percent": _round(beats / len(evaluated) * 100, 1) if evaluated else None,
            "median_mape_percent": _round(_quantile(mapes, 0.5)) if mapes else None,
            "models": models,
        },
    }


# --------------------------------------------------
# AL / SAT SİNYALİ ÖZETİ (yatırım tavsiyesi değildir)
# --------------------------------------------------

SIGNAL_DISCLAIMER = (
    "Bu etiket yalnızca geçmiş fiyatlardan hesaplanan basit bir özettir; "
    "yatırım tavsiyesi değildir. Kasa, güncelleme ve turnuva gibi olaylar "
    "fiyatı bir anda değiştirebilir."
)


def signal(series: list[dict], horizon: int = 30) -> dict:
    """RSI, ortalamalara uzaklık, 1 yıllık aralık, trend ve tahmini
    birleştirip 'ucuz / nötr / pahalı görünüyor' etiketi üretir.

    Pozitif puan = ucuz görünüyor, negatif puan = pahalı görünüyor.
    """

    if len(series) < 30:
        return {
            "success": False,
            "label": "Yetersiz veri",
            "label_key": "unknown",
            "score": None,
            "factors": [],
            "message": "Sinyal için en az 30 günlük fiyat geçmişi gerekli.",
            "disclaimer": SIGNAL_DISCLAIMER,
        }

    metrics = compute_metrics(series, 365)
    ind = metrics.get("indicators") or {}
    price = series[-1]["price"]
    factors = []

    def add(name, value_text, points, note):
        factors.append({
            "name": name,
            "value": value_text,
            "points": round(points, 2),
            "note": note,
        })

    # 1) RSI: aşırı satım ucuz, aşırı alım pahalı.
    rsi = ind.get("rsi_14")
    if rsi is not None:
        if rsi < 30:
            pts, note = 1.0, "Aşırı satım bölgesi"
        elif rsi < 40:
            pts, note = 0.5, "Satış baskısı yüksek"
        elif rsi > 70:
            pts, note = -1.0, "Aşırı alım bölgesi"
        elif rsi > 60:
            pts, note = -0.5, "Alım baskısı yüksek"
        else:
            pts, note = 0.0, "Dengeli"
        add("RSI (14)", f"{rsi:.0f}", pts, note)

    # 2) 90 günlük ortalamaya uzaklık.
    sma90 = ind.get("sma_90")
    if sma90:
        gap = (price / sma90 - 1) * 100
        if gap < -10:
            pts, note = 1.0, "90 günlük ortalamanın belirgin altında"
        elif gap < -4:
            pts, note = 0.5, "90 günlük ortalamanın altında"
        elif gap > 10:
            pts, note = -1.0, "90 günlük ortalamanın belirgin üstünde"
        elif gap > 4:
            pts, note = -0.5, "90 günlük ortalamanın üstünde"
        else:
            pts, note = 0.0, "Ortalamaya yakın"
        add("90G ortalamaya uzaklık", f"{gap:+.1f}%", pts, note)

    # 3) Son 1 yılın fiyat aralığındaki konumu.
    low = metrics.get("lowest_price")
    high = metrics.get("highest_price")
    if low is not None and high is not None and high > low:
        pos = (price - low) / (high - low)
        if pos < 0.2:
            pts, note = 0.5, "1 yıllık aralığın dibine yakın"
        elif pos > 0.8:
            pts, note = -0.5, "1 yıllık aralığın tepesine yakın"
        else:
            pts, note = 0.0, "Aralığın ortasında"
        add("1Y aralıktaki yeri", f"%{pos * 100:.0f}", pts, note)

    # 4) Trend (7G ortalama / 30G ortalama). Momentum küçük ağırlıkla.
    trend = ind.get("trend_signal")
    if trend in ("Yükseliş", "Düşüş", "Yatay"):
        pts = {"Yükseliş": 0.5, "Düşüş": -0.5, "Yatay": 0.0}[trend]
        note = {
            "Yükseliş": "Kısa vadeli ivme yukarı",
            "Düşüş": "Kısa vadeli ivme aşağı, düşüş sürebilir",
            "Yatay": "Belirgin yön yok",
        }[trend]
        add("Trend", trend, pts, note)

    # 5) Tahmin: geri testi geçen modelin beklentisi; güvenilirliğe göre ağırlık.
    fc = forecast(series, horizon)
    if fc.get("success") and fc.get("predictions"):
        expected = fc["predictions"][-1]["predicted_price"]
        change = (expected / price - 1) * 100 if price else 0.0
        weight = 0.0 if fc.get("model_key") == "naive" else (
            1.0 if fc.get("reliability") == "medium" else 0.5
        )
        if change > 5:
            raw = 1.0
        elif change > 2:
            raw = 0.5
        elif change < -5:
            raw = -1.0
        elif change < -2:
            raw = -0.5
        else:
            raw = 0.0
        note = f"{fc.get('model')}"
        if weight == 0.0:
            note += " · model sabit fiyatı geçemedi, puana katılmadı"
        elif weight < 1:
            note += " · güvenilirlik düşük, yarım ağırlık"
        add(f"{horizon} günlük tahmin", f"{change:+.1f}%", raw * weight, note)

    score = round(sum(f["points"] for f in factors), 2)

    if score >= 1.5:
        label, key = "Ucuz görünüyor", "cheap"
    elif score <= -1.5:
        label, key = "Pahalı görünüyor", "expensive"
    else:
        label, key = "Nötr", "neutral"

    liquidity = ind.get("liquidity")
    caution = None
    if liquidity and "düşük" in str(liquidity).lower():
        caution = "Likidite düşük: az satış olan skinlerde fiyat sinyalleri yanıltıcı olabilir."
    if series and (datetime.now(timezone.utc).date() - series[-1]["date"]).days > 7:
        caution = "Son fiyat kaydı bir haftadan eski; sinyal güncel olmayabilir."

    return {
        "success": True,
        "label": label,
        "label_key": key,
        "score": score,
        "max_score": 4.0,
        "current_price": _round(price),
        "factors": factors,
        "caution": caution,
        "disclaimer": SIGNAL_DISCLAIMER,
    }
