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
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone

BAND_Z_90 = 1.6449
MIN_TRAIN_POINTS = 60
MAX_TRAIN_DAYS = 730
DEFAULT_TEST_ORIGINS = 240
SELECT_MARGIN = 0.03
BAND_INFLATION_30 = 0.15
MIN_DAILY_SIGMA = 0.005        # fiyatı hiç oynamamış seride de aralık sıfır genişlikte olmasın
LONG_HORIZON_DAYS = 14         # daha uzak tahminde güven en fazla "orta"
# Tahmin her skinde model karışımıyla yapılır. Tek modeli son dönemin hatasına göre seçmek
# 2016-2026 Steam geçmişinde (14 seri, 865 deneme) 30 günde "fiyat değişmez"i geçemedi;
# karışım geçti. Seçim ayrıca bazen düz çizgiyi uzatıp -%26 gibi uç tahminler veriyordu.
FORECAST_MODEL = "ensemble"
MEAN_REVERSION_TAU = 45.0
ENSEMBLE_MEMBERS = ("naive", "holt", "moving_average", "mean_reversion")
MIN_TEST_ORIGINS = 20
# Bu kadar günden uzun kayıt boşluğunda eski fiyat "değişim" hesabına taşınmaz.
GAP_DAYS = 60
# "N günlük değişim": kıyas günündeki fiyat en fazla bu kadar gün eski bir kayıttan gelebilir.
CHANGE_TOLERANCE_DAYS = {1: 0, 7: 2, 30: 5, 90: 10, 365: 30}
# Kıyas fiyatının arkasında 30 günde en az bu kadar Steam satışı olmalı (bkz. thin_anchor).
MIN_ANCHOR_SALES = 5

# Satış adedi eşikleri (günlük). Aynı skin Steam'de Skinport'takinin yaklaşık 5 katı
# satılır; eşikler de 5 katıdır ki iki kaynak aynı skine aynı etiketi versin.
LIQUIDITY_STEPS = {"steam": (50, 5, 1), "skinport": (10, 1, 0)}

# Ucuz/pahalı puanında ortalamaya uzaklık sınırları (%): piyasa tablosu da bunu kullanır.
AVG_GAP_STRONG = 12
AVG_GAP_MILD = 5

# %90 aralığın üst/alt sınır oranı bunları aşarsa güven "yüksek" / "orta" olamaz.
BAND_RATIO_HIGH = 1.4
BAND_RATIO_MEDIUM = 2.0

LEVELS = ("low", "medium", "high")


def lowest_level(*levels):
    """'low' / 'medium' / 'high' etiketlerinden en temkinlisi."""
    return min(levels, key=LEVELS.index)


def band_level(low, high):
    """Tahmin aralığının genişliğinden çıkan en yüksek güven düzeyi."""
    if not low or not high or low <= 0:
        return "low"
    ratio = high / low
    if ratio <= BAND_RATIO_HIGH:
        return "high"
    return "medium" if ratio <= BAND_RATIO_MEDIUM else "low"


def band_score(low, high):
    """Aralık genişliğinin izin verdiği en yüksek güven puanı. Sınırlar band_level ile aynı
    (1,4 -> 65, 2,0 -> 40) ama arası kesintisiz: 1,39 ile 1,41 arasında puan sıçramaz."""
    if not low or not high or low <= 0:
        return 5
    ratio = high / low
    steps = ((1.2, 100), (BAND_RATIO_HIGH, 65), (BAND_RATIO_MEDIUM, 40), (3.0, 20), (6.0, 5))
    if ratio <= steps[0][0]:
        return 100
    for (r0, s0), (r1, s1) in zip(steps, steps[1:]):
        if ratio <= r1:
            return s0 + (s1 - s0) * (ratio - r0) / (r1 - r0)
    return 5


def cap_score(score, level):
    """Puanı güven düzeyinin üst sınırında tutar (65+ yüksek, 40+ orta)."""
    return min(score, {"high": 100, "medium": 64, "low": 39}[level])


MODEL_NAMES_EN = {
    "naive": "Constant price (naive)",
    "drift": "Trend continuation (drift)",
    "moving_average": "30-day average",
    "holt": "Holt exponential smoothing",
    "linear_regression": "Linear regression (60 days)",
    "mean_reversion": "Return to the 90-day median",
    "ensemble": "Model blend (ensemble)",
}

MODEL_NAMES = {
    "naive": "Sabit fiyat (naive)",
    "drift": "Trend sürüklenmesi (drift)",
    "moving_average": "30 günlük ortalama",
    "holt": "Holt üstel düzeltme",
    "linear_regression": "Doğrusal regresyon (60 gün)",
    "mean_reversion": "90 günlük medyana dönüş",
    "ensemble": "Model karışımı (ensemble)",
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

def thin_anchor(series: list[dict], day: date) -> bool:
    """day günündeki fiyat birkaç tek tük satıştan mı geliyor?

    Ayda bir iki kez satılan skinde (ör. nadir eldiven) tek ucuz satış kıyas fiyatı olunca
    sahte bir "+%120" çıkar; böyle durumda değişim gösterilmez. Satış adedi yalnızca Steam
    geçmişinde bilinir, adedi bilinmeyen kayıt az satış sayılmaz."""
    k = bisect_right(series, day, key=lambda p: p["date"])
    if not k or series[k - 1].get("source") != "steam_history" or series[k - 1].get("volume") is None:
        return False
    # Geçmiş o günden hemen önce başlıyorsa pencere ileri kayar, yine 30 gün kalır.
    start = max(day - timedelta(days=30), series[0]["date"] - timedelta(days=1))
    end = start + timedelta(days=30)
    sales = sum(p.get("volume") or 0 for p in series
                if start < p["date"] <= end and p.get("source") == "steam_history")
    return sales < MIN_ANCHOR_SALES


def _mean(values):
    return sum(values) / len(values) if values else None


def _std(values):
    if len(values) < 2:
        return None
    mean = _mean(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    if not n:
        return None
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2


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


def _round_price(value):
    """Kuruşluk skinlerde 0.00 yazmamak için 1 doların altında 4 basamak."""
    return _round(value, 4 if value is not None and abs(value) < 1 else 2)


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


def _liquidity_key(avg_volume, market="steam"):
    if avg_volume is None:
        return "unknown"
    high, medium, low = LIQUIDITY_STEPS[market]
    if avg_volume >= high:
        return "high"
    if avg_volume >= medium:
        return "medium"
    if avg_volume > 0 and avg_volume >= low:
        return "low"
    return "very_low"


def _market_of(data_source):
    """Satış adetlerinin hangi pazardan geldiği (sitenin günlük kayıtları Skinport'tandır)."""
    return "skinport" if data_source in ("snapshots", "skinport_avg", "skinport") else "steam"


# --------------------------------------------------
# ANALİZ
# --------------------------------------------------

def compute_metrics(series: list[dict], days: int, today: date | None = None,
                    data_source: str | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    # "30 günlük değişim" 30 gün önceki fiyata göredir (piyasa tablosuyla aynı kural).
    cutoff = today - timedelta(days=days)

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

    obs_dates = [p["date"] for p in series]

    def change_since(days_back):
        if not regular:
            return None
        target = regular[-1][0] - timedelta(days=days_back)
        if target < regular[0][0]:
            return None
        # Hedef güne yeterince yakın kayıt yoksa değişim bilinmiyordur: eski bir
        # satışla kıyaslayıp "1 günlük" diye sunmak yerine None.
        k = bisect_right(obs_dates, target)
        if (target - obs_dates[k - 1]).days > CHANGE_TOLERANCE_DAYS[days_back]:
            return None
        if thin_anchor(series, target):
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

    market = _market_of(data_source)
    liquidity_key = _liquidity_key(avg_volume_30, market)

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
        "liquidity": _LIQUIDITY[liquidity_key][0],
        "liquidity_key": liquidity_key,
        "liquidity_source": market,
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
            # Tek kayıtla değişim bilinmez; %0 "fiyat oynamadı" demek olurdu.
            (last_price / first_price - 1) * 100
            if first_price and len(window) > 1 and not thin_anchor(series, window[0]["date"]) else None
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

        if model == "mean_reversion":
            window = y[max(0, t - 89):t + 1]
            target = _median(window)
            gap = target - y[t]
            return [y[t] + gap * (1 - math.exp(-h / MEAN_REVERSION_TAU)) for h in range(1, horizon + 1)]

        if model == "ensemble":
            parts = [self.predict(m, t, horizon) for m in ENSEMBLE_MEMBERS]
            return [sum(vals) / len(vals) for vals in zip(*parts)]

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
            details[model].append((pred_price, actual_price, origin_price, t))

    results = {}
    raw_mae = {}      # seçim yuvarlanmamış hatayla: kuruşluk skinlerde 2 basamak hepsini eşitler
    for model, rows in details.items():
        abs_errors = [abs(p - a) for p, a, _, _ in rows]
        pct_errors = [abs(p - a) / a * 100 for p, a, _, _ in rows if a > 0]
        sq_errors = [(p - a) ** 2 for p, a, _, _ in rows]

        directional = None
        if model != "naive":
            hits = total = 0
            for pred, actual, origin, _ in rows:
                actual_move = actual - origin
                pred_move = pred - origin
                if abs(actual_move) < 1e-9 or abs(pred_move) < 1e-9:
                    continue
                total += 1
                hits += (actual_move > 0) == (pred_move > 0)
            directional = hits / total * 100 if total else None

        raw_mae[model] = _mean(abs_errors)
        results[model] = {
            "name": MODEL_NAMES[model],
            "mae": _round_price(raw_mae[model]),
            "mape_percent": _round(_mean(pct_errors)),
            "rmse": _round_price(math.sqrt(_mean(sq_errors))),
            "directional_accuracy_percent": _round(directional),
        }

    naive_rows = details["naive"]
    for model, rows in details.items():
        wins = total = 0
        if model != "naive":
            for (p, a, _, _), (pn, _, _, _) in zip(rows, naive_rows):
                diff = abs(pn - a) - abs(p - a)
                if abs(diff) < 1e-9:
                    continue
                total += 1
                wins += diff > 0
        results[model]["win_rate_vs_naive_percent"] = _round(wins / total * 100) if total else None

    order = list(MODEL_NAMES)
    # Kayan nokta gürültüsü kadar fark eşitlik sayılır; eşitlikte sade model (önce gelen) kazanır.
    limit = min(raw_mae.values()) + 1e-9 * math.exp(y[-1])
    best = next(m for m in order if raw_mae[m] <= limit)
    # Seçim gürültüsüne karşı: sabit fiyatı ancak belirgin farkla geçen model seçilir.
    naive_mae = raw_mae["naive"]
    if best != "naive" and raw_mae[best] > naive_mae * (1 - SELECT_MARGIN):
        best = "naive"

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
        "beats_naive": raw_mae[best] < naive_mae,
        "gain_vs_naive_percent": _round((1 - raw_mae[best] / naive_mae) * 100) if naive_mae else 0.0,
        "_errors": errors,
        "_details": details,
        "_origins": origins,
        "_forecasters": forecasters,
        "_dates": dates,
        "_y": y,
    }


def forecast(series: list[dict], horizon: int, item_name: str | None = None,
             lang: str = "tr", use_events: bool = True, data_source: str | None = None) -> dict:
    """Geri testte en iyi çıkan modelle tahmin + ampirik %90 aralık üretir.

    use_events=True: takvimdeki Major / kasa / güncelleme / Steam indirimi
    etkileri tahmine eklenir ve "explanation" alanında tahminin neye
    dayandığı (etkenler, ağırlıklar, güven puanı) açıklanır.
    """

    result = _base_forecast(series, horizon)
    if result.get("success"):
        result["data_depth"] = _data_depth(series, result)
        result["expected_change_percent"] = _round((result["_final"] / result["_current"] - 1) * 100)
    if result.get("success") and use_events:
        try:
            _apply_events_and_explain(result, series, horizon, item_name, lang, data_source)
        except Exception as error:  # açıklama hatası tahmini bozmasın
            result["explanation_error"] = str(error)
    result.pop("_final", None)
    result.pop("_current", None)
    return result


def _data_depth(series, result):
    """Yalnızca veri miktarı: modelin kullandığı dönemde satış kaydı olan gün sayısı.
    Tahminin ne kadar kesin olduğunu söylemez (o, güven puanı ve aralıktır)."""
    days = result.get("historical_points") or len(series)
    start = series[-1]["date"] - timedelta(days=max(days - 1, 0))
    real = sum(1 for p in series if p["date"] >= start)
    return "high" if real >= 300 else "medium" if real >= 90 else "low"


def _sale_sigma(series):
    """Gerçek kayıtlar arasındaki günlük oynaklık (boşluklar √gün ile ölçeklenir)."""
    returns = []
    for prev, cur in zip(series, series[1:]):
        gap = (cur["date"] - prev["date"]).days
        if gap > 0:
            returns.append(math.log(cur["price"] / prev["price"]) / math.sqrt(gap))
    return _std(returns) or 0.0


def _base_forecast(series: list[dict], horizon: int) -> dict:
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
        sigma = max(_sale_sigma(series), MIN_DAILY_SIGMA)
        predictions = []
        for h in range(1, horizon + 1):
            spread = BAND_Z_90 * sigma * math.sqrt(h)
            predictions.append({
                "date": (last_date + timedelta(days=h)).isoformat(),
                "predicted_price": _round_price(current_price),
                "lower_bound": _round_price(current_price * math.exp(-spread)),
                "upper_bound": _round_price(current_price * math.exp(spread)),
            })
        return {
            "success": True,
            "model": MODEL_NAMES["naive"] + " · veri az",
            "model_key": "naive",
            "reliability": "low",
            "current_price": _round(current_price),
            "_current": current_price,
            "_final": current_price,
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

    # Test döneminde neredeyse hiç satış yoksa (M4A4 Howl) taşınan fiyat kendisiyle karşılaştırılır:
    # hata 0 çıkar ve hiçbir model sınanmış olmaz. O zaman bugünkü fiyat korunur, aralık gerçek
    # satışların oynaklığından kurulur.
    untested = all(abs(_quantile(bt["_errors"]["naive"][horizon], q)) < 1e-9 for q in (0.05, 0.95))
    model = "naive" if untested else FORECAST_MODEL
    gain, beats_naive = _gain_vs_naive(bt, model)
    forecasters = bt["_forecasters"]
    y = bt["_y"]
    t = len(y) - 1
    preds = forecasters.predict(model, t, horizon)
    errors = bt["_errors"][model]
    one_step_sigma = _std(errors[1]) or 0.0
    sale_sigma = max(_sale_sigma(series[-21:]), MIN_DAILY_SIGMA) if untested else 0.0      # son 20 satış aralığı
    predictions = []
    prev_low = prev_high = 0.0
    for h, pred in enumerate(preds, start=1):
        errs = errors[h]
        if untested:
            high_q = BAND_Z_90 * sale_sigma * math.sqrt(h)
            low_q = -high_q
            method = "Günlük oynaklık × √gün (veri az olduğu için kaba)"
        elif len(errs) >= 30:
            low_q = _quantile(errs, 0.05)
            high_q = _quantile(errs, 0.95)
            method = "Geri test hatalarının %5–%95 dilimleri"
        else:
            low_q = -BAND_Z_90 * one_step_sigma * math.sqrt(h)
            high_q = -low_q
            method = "1 günlük geri test hatası × √gün"
        # Geri test penceresi sakin dönemlere denk gelince aralık dar kalıyor;
        # 9 skinin 2014-2026 Steam geçmişindeki ölçümle uzun ufuklarda hafif genişletilir.
        k = 1 + BAND_INFLATION_30 * min(h, 30) / 30
        low_q *= k
        high_q *= k
        # Aralık zamanla daralmasın (örnek gürültüsünü düzelt).
        if predictions:
            low_q = min(low_q, prev_low)
            high_q = max(high_q, prev_high)
        prev_low, prev_high = low_q, high_q
        price = math.exp(pred)
        predictions.append({
            "date": (last_date + timedelta(days=h)).isoformat(),
            "predicted_price": _round_price(price),
            "lower_bound": _round_price(price * math.exp(low_q)),
            "upper_bound": _round_price(price * math.exp(high_q)),
        })

    extras = _forecast_extras(bt, model, horizon)
    if untested:
        extras["band_check"] = None      # "%100 isabet" gerçek bir sınama değil

    if not beats_naive:
        warning = (
            f"Son {bt['test_points']} günlük geri testte {horizon} günlük tahmin 'fiyat aynı "
            "kalır' varsayımını geçemedi. Bu skinde yöne değil aralığa bak."
        )
        reliability = "low"
    else:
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
    public_bt.update(used_model=model, beats_naive=beats_naive, gain_vs_naive_percent=gain)

    return {
        "success": True,
        "model": MODEL_NAMES[model],
        "model_key": model,
        "reliability": reliability,
        "current_price": _round(current_price),
        "_current": current_price,
        "_final": math.exp(preds[-1]) if preds else current_price,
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
        **extras,
    }


def _gain_vs_naive(bt, model):
    """Kullanılan modelin geri testte sabit fiyata göre kazancı (%) ve onu geçip geçmediği."""
    mae = {m: _mean([abs(p - a) for p, a, _, _ in bt["_details"][m]]) for m in ("naive", model)}
    if not mae["naive"]:
        return 0.0, False
    return _round((1 - mae[model] / mae["naive"]) * 100), mae[model] < mae["naive"]


def _forecast_extras(bt, model, horizon):
    """Geçmiş karnesi, aralık isabeti ve modelin dayandığı sayılar."""

    dates = bt["_dates"]
    y = bt["_y"]
    rows = bt["_details"][model]
    t_last = len(y) - 1

    # 1) Karne: modelin geçmişte verdiği, üst üste binmeyen son tahminler
    track = []
    i = len(rows) - 1
    while i >= 0 and len(track) < 6:
        pred, actual, origin, t = rows[i]
        track.append({
            "made_on": dates[t].isoformat(),
            "target_date": dates[t + horizon].isoformat(),
            "price_then": _round(origin),
            "predicted": _round(pred),
            "actual": _round(actual),
            "error_percent": _round((pred / actual - 1) * 100) if actual else None,
            "direction_hit": (None if abs(pred - origin) < 1e-9 or abs(actual - origin) < 1e-9
                              else (pred > origin) == (actual > origin)),
        })
        i -= horizon
    track.reverse()

    # 2) Aralık isabeti: eski test günlerinden aralık kur, yenilerde dene
    band_check = None
    errs = bt["_errors"][model][horizon]
    if len(errs) >= 50:
        cut = int(len(errs) * 0.6)
        k = 1 + BAND_INFLATION_30 * min(horizon, 30) / 30
        lo = _quantile(errs[:cut], 0.05) * k
        hi = _quantile(errs[:cut], 0.95) * k
        test = errs[cut:]
        inside = sum(1 for e in test if lo <= e <= hi)
        band_check = {
            "tested": len(test),
            "inside": inside,
            "coverage_percent": _round(inside / len(test) * 100, 0),
            "target_percent": 90,
        }

    # 3) Modelin kullandığı sayılar (açıklama için)
    detail = {"key": model}
    window90 = y[max(0, t_last - 89):]
    detail["median_90d"] = _round(math.exp(_median(window90)))
    window30 = y[max(0, t_last - 29):]
    detail["average_30d"] = _round(math.exp(sum(window30) / len(window30)))
    span = min(90, t_last)
    if span > 0:
        detail["drift_percent_per_month"] = _round((math.exp((y[t_last] - y[t_last - span]) / span * 30) - 1) * 100)
    if model == "holt":
        alpha, beta, phi = bt["_forecasters"].holt_params
        detail["holt"] = {"alpha": alpha, "beta": beta, "phi": phi}
    if model == "ensemble":
        detail["members"] = list(ENSEMBLE_MEMBERS)

    return {"track_record": track, "band_check": band_check, "model_detail": detail}


# --------------------------------------------------
# OLAY ETKİSİ + "BU TAHMİN NEYE DAYANIYOR?" AÇIKLAMASI
# --------------------------------------------------

_MODEL_DRIVER = {
    "naive": ("Mevcut fiyat (yön beklenmiyor)", "Current price (no direction expected)",
              "Geri testte hiçbir trend modeli 'fiyat aynı kalır' varsayımını geçemedi; bu yüzden fiyat yönü tahmin edilmiyor.",
              "No trend model beat the 'price stays the same' assumption in the backtest, so no price direction is predicted."),
    "drift": ("Son 90 günün trendi", "Trend of the last 90 days",
              "Son 90 günde ortalama günlük değişim neyse onun devam ettiği varsayılır.",
              "Assumes the average daily change of the last 90 days continues."),
    "moving_average": ("30 günlük ortalamaya dönüş", "Return to the 30-day average",
                       "Fiyatın son 30 günün ortalamasına doğru döneceği varsayılır.",
                       "Assumes the price moves back towards its 30-day average."),
    "holt": ("Sönümlenen trend (Holt)", "Damped trend (Holt)",
             "Güncel fiyat seviyesi ve trend birlikte izlenir; trendin zamanla yavaşladığı varsayılır.",
             "Tracks the current level and trend together, assuming the trend slows over time."),
    "mean_reversion": ("90 günlük medyana dönüş", "Return to the 90-day median",
                       "Fiyatın son 90 günün medyanına doğru yavaşça döneceği varsayılır (yarı yol ~1 ay).",
                       "Assumes the price slowly drifts back towards its 90-day median (halfway in ~1 month)."),
    "ensemble": ("Model karışımı", "Model blend",
                 "Sabit fiyat, Holt, 30 günlük ortalama ve medyana dönüş modellerinin ortalaması alınır; tek modelin hatası yumuşar.",
                 "Averages the constant-price, Holt, 30-day average and median-reversion models so no single model's mistake dominates."),
    "linear_regression": ("Son 60 günün doğrusal trendi", "Linear trend of the last 60 days",
                          "Son 60 günün fiyatlarına düz bir çizgi oturtulur ve uzatılır.",
                          "Fits a straight line to the last 60 days and extends it."),
}


def _confidence_label(score, lang):
    if score >= 65:
        return "high", ("Yüksek" if lang != "en" else "High")
    if score >= 40:
        return "medium", ("Orta" if lang != "en" else "Medium")
    return "low", ("Düşük" if lang != "en" else "Low")


def _fmt_pct(value, digits=1):
    return f"{value:+.{digits}f}%"


def _apply_events_and_explain(result, series, horizon, item_name, lang, data_source=None):
    import market_events as me

    en = lang == "en"
    L = (lambda tr, eng: eng if en else tr)

    regular = regularize(series)
    last_date = series[-1]["date"]
    # Yüzdeler yuvarlanmamış fiyatla: 3 sentlik skinde yuvarlama tek başına %15 oynatıyordu.
    current = result["_current"]
    category = me.item_category(item_name)
    history = me.measure_history(regular)
    upcoming = me.upcoming_effects(last_date, horizon, category, history, lang)

    preds = result["predictions"]
    base_final = result["_final"]
    # 1) olay etkisini uygula + aralığı genişlet
    sigma_mult = upcoming["sigma_mult"]
    for h, point in enumerate(preds, start=1):
        p0 = point["predicted_price"] or current
        lo0 = point["lower_bound"] or p0
        hi0 = point["upper_bound"] or p0
        mult = math.exp(upcoming["log_factors"][h - 1])
        p1 = p0 * mult
        lo_log = math.log(lo0 / p0) * sigma_mult if p0 and lo0 else 0.0
        hi_log = math.log(hi0 / p0) * sigma_mult if p0 and hi0 else 0.0
        point["predicted_price"] = _round(p1)
        point["lower_bound"] = _round(p1 * math.exp(lo_log))
        point["upper_bound"] = _round(p1 * math.exp(hi_log))
        point["event_effect_percent"] = _round((mult - 1) * 100)
    final = base_final * (math.exp(upcoming["log_factors"][-1]) if upcoming["log_factors"] else 1.0)
    result["expected_change_percent"] = _round((final / current - 1) * 100)
    if horizon:
        result["trend_per_day"] = _round((final - current) / horizon, 4)
    result["base_predicted_price"] = _round(base_final)

    # 2) etkenler (log katkıları)
    model_key = result.get("model_key", "naive")
    md = _MODEL_DRIVER.get(model_key, _MODEL_DRIVER["naive"])
    model_log = math.log(base_final / current) if current and base_final else 0.0
    drivers = [{
        "key": "model",
        "name": L(md[0], md[1]),
        "effect_percent": _round((math.exp(model_log) - 1) * 100),
        "_log": model_log,
        "note": L(md[2], md[3]),
        "source": "model",
    }]
    for ev in upcoming["events"]:
        if ev["type"] == "update":
            continue
        lg = math.log(1 + ev["applied_percent"] / 100)
        if ev["source"] == "prior":
            src_note = L("Bu skinin geçmişinde ölçülebilen benzer olay yok; skin türü için genel eğilim kullanıldı.",
                         "No similar event could be measured in this skin's history; the general trend for this item type was used.")
        else:
            src_note = L(f"Bu skin geçmişte {ev['n']} benzer olayda ortalama {_fmt_pct(ev['measured_percent'])} tepki verdi; genel eğilimle harmanlandı.",
                         f"This skin reacted {_fmt_pct(ev['measured_percent'])} on average in {ev['n']} similar past events; blended with the general trend.")
            if ev["prior_percent"] and ev["measured_percent"] and ev["prior_percent"] * ev["measured_percent"] < 0:
                src_note += " " + L("Bu skinde genel eğilimin tersi görülmüş; ölçülen değer ağır bastı.",
                                    "This skin has moved against the general trend; the measured value weighs more.")
        drivers.append({
            "key": "event",
            "name": ev["title"],
            "type": ev["type"],
            "effect_percent": ev["applied_percent"],
            "_log": lg,
            "note": (ev["reason"] + " " + src_note).strip(),
            "source": ev["source"],
        })
    total_abs = sum(abs(d["_log"]) for d in drivers)
    for d in drivers:
        d["share_percent"] = _round(abs(d["_log"]) / total_abs * 100, 0) if total_abs > 1e-9 else (
            100.0 if d["key"] == "model" else 0.0)
        del d["_log"]

    # 3) güven puanı
    bt = result.get("backtest") or {}
    n_points = result.get("historical_points") or len(series)
    parts = []

    # Satış olmayan (doldurulan) günler gerçek veri sayılmaz.
    window_start = last_date - timedelta(days=max(n_points - 1, 0))
    real_points = sum(1 for p in series if p["date"] >= window_start)
    data_pts = min(real_points / 365, 1.0) * 25
    if real_points < n_points:
        data_note = L(f"{n_points} günlük dönemde {real_points} gün gerçek satış verisi (tam puan için 365 gün)",
                      f"{real_points} days with real sales in a {n_points}-day period (365 for full marks)")
    else:
        data_note = L(f"{n_points} günlük geçmiş (tam puan için 365 gün)", f"{n_points} days of history (365 for full marks)")
    parts.append({"key": "data", "name": L("Veri uzunluğu", "History length"), "points": round(data_pts, 1), "max": 25,
                  "note": data_note})

    gain = None
    if bt.get("success"):
        gain = bt.get("gain_vs_naive_percent") or 0.0
        if model_key != "naive" and gain > 0:
            bt_pts = 10 + min(gain, 30) / 30 * 15
            bt_note = L(f"Model sabit fiyata göre %{gain:.1f} daha az hata yaptı",
                        f"The model made {gain:.1f}% less error than constant price")
        else:
            bt_pts = 8
            bt_note = L("Model bu dönemde sabit fiyatı geçemedi", "The model did not beat constant price in this period")
    else:
        bt_pts = 0
        bt_note = L(f"Geri test için en az {bt.get('required_points', '?')} gün gerekli",
                    f"Backtest needs at least {bt.get('required_points', '?')} days")
    parts.append({"key": "backtest", "name": L("Geri test başarısı", "Backtest result"), "points": round(bt_pts, 1),
                  "max": 25, "note": bt_note})

    direction = None
    if bt.get("success"):
        mm = (bt.get("models") or {}).get(model_key) or {}
        direction = mm.get("directional_accuracy_percent")
    if direction is not None:
        dir_pts = max(0.0, min((direction - 45) / 25, 1.0)) * 20
        dir_note = L(f"Geçmişte yönü %{direction:.0f} oranında doğru bildi", f"Got the direction right {direction:.0f}% of the time")
    else:
        dir_pts = 0.0
        dir_note = L("Yön tahmini yapılmadığı için ölçülemedi", "Not measurable (no direction predicted)")
    parts.append({"key": "direction", "name": L("Yön doğruluğu", "Direction accuracy"), "points": round(dir_pts, 1),
                  "max": 20, "note": dir_note})

    rets = []
    tail = regular[-91:]
    for (_, a), (_, b) in zip(tail, tail[1:]):
        if a > 0 and b > 0:
            rets.append(math.log(b / a))
    vol = _std(rets) or 0.0
    mape = ((bt.get("models") or {}).get(model_key) or {}).get("mape_percent") if bt.get("success") else None
    if mape is not None:
        # Ufuk uzadıkça hata doğal olarak büyür: 7 gün ~%10, 30 gün ~%25 sıfır puan sınırı.
        limit = 5 + 0.67 * horizon
        err_pts = 20 * (1 - min(mape / limit, 1.0))
        parts.append({"key": "error", "name": L("Tahmin hatası", "Forecast error"), "points": round(err_pts, 1),
                      "max": 20, "note": L(f"Geri testte ortalama %{mape:.1f} saptı (sıfır puan sınırı %{limit:.0f})",
                                           f"Missed by {mape:.1f}% on average in the backtest (zero-point limit {limit:.0f}%)")})
    else:
        vol_pts = 20 * (1 - min(vol / 0.10, 1.0))
        parts.append({"key": "volatility", "name": L("Fiyat sakinliği", "Price stability"), "points": round(vol_pts, 1),
                      "max": 20, "note": L(f"Günlük oynaklık %{vol * 100:.1f} (düşük oynaklık = daha öngörülebilir)",
                                           f"Daily volatility {vol * 100:.1f}% (lower = more predictable)")})

    risky = sum(1 for ev in upcoming["events"] if ev["type"] in ("major", "case", "update"))
    mild = sum(1 for ev in upcoming["events"] if ev["type"] == "sale")
    ev_pts = max(0.0, 10 - 3 * risky - 1 * mild)
    parts.append({"key": "events", "name": L("Olay belirsizliği", "Event uncertainty"), "points": round(ev_pts, 1),
                  "max": 10, "note": L(f"Ufukta {risky + mild} olay var" if risky + mild else "Ufukta bilinen olay yok",
                                       f"{risky + mild} event(s) within the horizon" if risky + mild else "No known events within the horizon")})

    score = int(round(max(5, min(95, sum(p["points"] for p in parts)))))
    # Aralık çok genişse parça puanları yüksek olsa da güven sınırlanır.
    capped = int(min(score, band_score(preds[-1]["lower_bound"], preds[-1]["upper_bound"]) if preds else 5))
    band_limited = capped < score
    score = capped
    if horizon > LONG_HORIZON_DAYS:
        # Dar aralık uzak ufukta kesinlik değildir: ölçümde "yüksek" güvenli 30 günlük
        # tahminlerin aralığı, orta güvenlilerden daha az tuttu.
        score = cap_score(score, "medium")
    conf_key, conf_label = _confidence_label(score, lang)

    # 4) "neye dayanıyor" maddeleri
    basis = []
    start_txt = regular[-min(n_points, len(regular))][0].isoformat() if regular else series[0]["date"].isoformat()
    mname = MODEL_NAMES_EN.get(model_key, model_key) if en else MODEL_NAMES.get(model_key, model_key)
    basis.append(L(f"Veri: {start_txt} – {last_date.isoformat()} arası {n_points} günlük fiyat geçmişi. Satış olmayan günler bir önceki fiyatla dolduruldu.",
                   f"Data: {n_points} days of price history from {start_txt} to {last_date.isoformat()}. Days without sales were filled with the previous price."))
    if bt.get("success"):
        models = bt.get("models") or {}
        best = models.get(model_key) or {}
        naive = models.get("naive") or {}
        basis.append(L(
            f"Model: {len(bt.get('models') or {})} farklı model son {bt.get('test_points')} günde geri test edildi ({bt.get('test_start')} – {bt.get('test_end')}). "
            f"Her test gününde modeller sadece o güne kadarki fiyatları görüp {horizon} gün sonrasını tahmin etti. "
            f"Tahmin her skinde “{mname}” ile yapılır; uzun geçmişte tek tek modellerden daha tutarlı çıktı. Bu dönemde ortalama hatası ${best.get('mae')} (%{best.get('mape_percent')}); "
            f"“fiyat aynı kalır” varsayımının hatası ${naive.get('mae')}.",
            f"Model: {len(bt.get('models') or {})} models were backtested over the last {bt.get('test_points')} days ({bt.get('test_start')} – {bt.get('test_end')}). "
            f"On each test day the models only saw prices up to that day and predicted {horizon} days ahead. "
            f"Every skin uses “{mname}”, which was steadier than any single model over the long history. Its average error in this period was ${best.get('mae')} ({best.get('mape_percent')}%); "
            f"the “price stays the same” assumption erred by ${naive.get('mae')}."))
    else:
        basis.append(L(
            f"Model seçimi: geri test için en az {bt.get('required_points')} gün gerekiyor, şu an {n_points} gün var. "
            "Bu yüzden temel tahmin “fiyat aynı kalır” varsayımı; aralık günlük oynaklıktan hesaplandı.",
            f"Model choice: backtesting needs at least {bt.get('required_points')} days, there are {n_points}. "
            "So the base forecast assumes the price stays the same; the range comes from daily volatility."))

    def change_back(days):
        if len(regular) <= days or thin_anchor(series, regular[-1 - days][0]):
            return None
        old = regular[-1 - days][1]
        return (regular[-1][1] / old - 1) * 100 if old else None

    c30, c90 = change_back(30), change_back(90)
    if c30 is not None or c90 is not None:
        parts_txt = []
        if c30 is not None:
            parts_txt.append(L(f"son 30 günde {_fmt_pct(c30)}", f"{_fmt_pct(c30)} in the last 30 days"))
        if c90 is not None:
            parts_txt.append(L(f"son 90 günde {_fmt_pct(c90)}", f"{_fmt_pct(c90)} in the last 90 days"))
        basis.append(L("Geçmiş hareket: fiyat " + ", ".join(parts_txt) + " değişti. "
                       f"Model bunu {horizon} gün için {_fmt_pct((math.exp(model_log) - 1) * 100)} olarak yansıtıyor.",
                       "Recent movement: the price changed " + ", ".join(parts_txt) + ". "
                       f"The model turns this into {_fmt_pct((math.exp(model_log) - 1) * 100)} over {horizon} days."))

    evs = upcoming["events"]
    if evs:
        names = ", ".join(f"{e['title']} ({e['type_label']})" for e in evs)
        basis.append(L(f"Olaylar: tahmin ufkuna giren {len(evs)} olay hesaba katıldı: {names}. Toplam olay etkisi {_fmt_pct((final / base_final - 1) * 100 if base_final else 0)}.",
                       f"Events: {len(evs)} event(s) within the horizon were included: {names}. Total event effect {_fmt_pct((final / base_final - 1) * 100 if base_final else 0)}."))
    else:
        basis.append(L(f"Olaylar: önümüzdeki {horizon} günde takvimde Major, yeni kasa ya da Steam indirimi yok; olay etkisi eklenmedi.",
                       f"Events: no Major, new case or Steam sale in the next {horizon} days; no event effect added."))

    method = result.get("band_method") or ""
    band_txt = L(f"Aralık: %90 olasılık aralığı ({method}). Fiyatın 10 seferden 9'unda bu aralıkta kalması beklenir.",
                 f"Range: 90% probability band ({_tx_band(method)}). The price is expected to stay inside it 9 times out of 10.")
    if sigma_mult > 1.001:
        band_txt += L(f" Olaylar yüzünden aralık %{(sigma_mult - 1) * 100:.0f} genişletildi.",
                      f" It was widened by {(sigma_mult - 1) * 100:.0f}% because of the events.")
    if band_limited:
        band_txt += L(" Aralık geniş olduğu için güven puanı sınırlandı.",
                      " The confidence score was capped because the range is wide.")
    basis.append(band_txt)
    basis.append(L(f"Skin türü: {me.category_label(category, lang)}. Olay etkileri bu türe göre seçildi.",
                   f"Item type: {me.category_label(category, 'en')}. Event effects were chosen for this type."))

    change_pct = (final / current - 1) * 100 if current else 0.0
    top = max(drivers, key=lambda d: d.get("share_percent") or 0)
    summary = L(
        f"{horizon} gün sonrası için beklenen değişim {_fmt_pct(change_pct)}. "
        f"En büyük etken: {top['name']} (ağırlık %{top['share_percent']:.0f}). Güven: {conf_label} ({score}/100).",
        f"Expected change over {horizon} days: {_fmt_pct(change_pct)}. "
        f"Biggest factor: {top['name']} (weight {top['share_percent']:.0f}%). Confidence: {conf_label} ({score}/100).")

    caveats = []
    if any(e["type"] == "update" for e in evs):
        caveats.append(L("Ufukta bir oyun güncellemesi var: yönü önceden bilinemediği için sadece aralık genişletildi.",
                         "A game update is within the horizon: its direction can't be known, so only the range was widened."))
    if category == "knife_glove":
        caveats.append(L("Bıçak/eldivenler Ekim 2025 trade-up güncellemesinde sert düştü; bu tür yapısal değişiklikler modellenemez.",
                         "Knives/gloves crashed after the October 2025 trade-up update; structural changes like that can't be modelled."))
    caveats.append(L("Yeni duyurulan olaylar takvime eklenene kadar hesaba katılmaz. Bu bir yatırım tavsiyesi değildir.",
                     "Newly announced events are only included once added to the calendar. This is not investment advice."))

    result["explanation"] = {
        "lang": "en" if en else "tr",
        "summary": summary,
        "expected_price": _round(final),
        "expected_change_percent": _round(change_pct),
        "base_change_percent": _round((base_final / current - 1) * 100 if current else 0.0),
        "event_change_percent": _round((final / base_final - 1) * 100 if base_final else 0.0),
        "confidence": {"score": score, "key": conf_key, "label": conf_label, "parts": parts,
                       "limited_by_range": band_limited,
                       "source": "backtest" if bt.get("success") else "price_history",
                       "source_label": L("günlük fiyat geçmişi", "daily price history")},
        "data_depth": result.get("data_depth"),
        "drivers": drivers,
        "basis": basis,
        "category": {"key": category, "label": me.category_label(category, lang)},
        "events_upcoming": evs,
        "events_next": me.next_events(last_date, lang),
        "event_history": me.history_summary(history, lang),
        "band_widening_percent": _round((sigma_mult - 1) * 100, 0),
        "caveats": caveats,
    }
    try:
        result["explanation"].update(_detail_sections(result, series, regular, horizon, lang, data_source))
    except Exception as error:  # ek bölümler ana açıklamayı bozmasın
        result["explanation"]["detail_error"] = str(error)


_SOURCE_LABELS = {
    "steam": ("Steam Topluluk Pazarı satış geçmişi (günlük medyan satış fiyatı)",
              "Steam Community Market sales history (daily median sale price)"),
    "snapshots": ("Sitenin her gün kaydettiği Skinport fiyatları",
                  "Skinport prices the site records every day"),
    "live": ("Sitenin kendi topladığı canlı fiyatlar", "Live prices collected by the site"),
}

_LIQUIDITY = {
    "high": ("Yüksek", "High"), "medium": ("Orta", "Medium"), "low": ("Düşük", "Low"),
    "very_low": ("Çok düşük", "Very low"), "unknown": ("Bilinmiyor", "Unknown"),
}


def _detail_sections(result, series, regular, horizon, lang, data_source=None):
    """Açıklamaya veri, senaryo, doğruluk karnesi, model tablosu ve risk bölümlerini ekler."""

    en = lang == "en"
    L = (lambda tr, eng: eng if en else tr)
    money = (lambda v: f"${v:,.2f}" if v is not None else "—")
    today = datetime.now(timezone.utc).date()
    last_date = series[-1]["date"]
    current = result.get("current_price") or series[-1]["price"]

    # ---- veri ----
    n_main = sum(1 for p in series if p.get("source") != "live")
    n_live = sum(1 for p in series if p.get("source") == "live")
    sources = []
    if n_main:
        key = "snapshots" if data_source == "snapshots" else "steam"
        sources.append({"key": key, "label": L(*_SOURCE_LABELS[key]), "days": n_main})
    if n_live:
        sources.append({"key": "live", "label": L(*_SOURCE_LABELS["live"]), "days": n_live})
    real_days = {p["date"] for p in series}
    recent = regular[-365:]
    filled = sum(1 for d, _ in recent if d not in real_days)
    cutoff = last_date - timedelta(days=30)
    vols = [p["volume"] for p in series if p.get("volume") is not None and p["date"] > cutoff]
    avg_vol = _mean(vols) if vols else None
    liq = _liquidity_key(avg_vol, _market_of(data_source))
    age = (today - last_date).days
    data_info = {
        "sources": sources,
        "first_date": series[0]["date"].isoformat(),
        "last_date": last_date.isoformat(),
        "age_days": age,
        "recorded_days": len(series),
        "calendar_days": len(regular),
        "used_days": result.get("historical_points"),
        "filled_days_last_year": filled,
        "filled_percent_last_year": _round(filled / len(recent) * 100, 0) if recent else None,
        "avg_daily_sales_30d": _round(avg_vol, 1),
        "liquidity": {"key": liq, "label": L(*_LIQUIDITY[liq]), "source": _market_of(data_source)},
    }

    # ---- senaryolar ----
    preds = result.get("predictions") or []
    marks = sorted({d for d in (7, 14, 30) if d <= horizon} | {horizon})
    scenarios = []
    for d in marks:
        p = preds[d - 1]
        row = {"days": d, "date": p["date"]}
        for name, field in (("low", "lower_bound"), ("expected", "predicted_price"), ("high", "upper_bound")):
            value = p.get(field)
            row[name] = value
            row[name + "_percent"] = _round((value / current - 1) * 100) if value and current else None
        scenarios.append(row)

    # ---- doğruluk + model tablosu ----
    bt = result.get("backtest") or {}
    mk = result.get("model_key", "naive")
    names = MODEL_NAMES_EN if en else MODEL_NAMES
    accuracy = None
    board = []
    if bt.get("success"):
        models = bt.get("models") or {}
        m = models.get(mk) or {}
        accuracy = {
            "test_points": bt.get("test_points"),
            "test_start": bt.get("test_start"),
            "test_end": bt.get("test_end"),
            "mape_percent": m.get("mape_percent"),
            "mae": m.get("mae"),
            "naive_mape_percent": (models.get("naive") or {}).get("mape_percent"),
            "direction_percent": m.get("directional_accuracy_percent"),
            "win_rate_percent": m.get("win_rate_vs_naive_percent"),
            "band": result.get("band_check"),
        }
        for key, val in sorted(models.items(), key=lambda kv: (kv[1].get("mae") or 0)):
            board.append({
                "key": key, "name": names.get(key, key), "chosen": key == mk,
                "mae": val.get("mae"), "mape_percent": val.get("mape_percent"),
                "direction_percent": val.get("directional_accuracy_percent"),
                "win_rate_percent": val.get("win_rate_vs_naive_percent"),
            })

    # ---- model neden bunu söylüyor ----
    det = result.get("model_detail") or {}
    why = []
    med90, avg30, drift = det.get("median_90d"), det.get("average_30d"), det.get("drift_percent_per_month")
    if mk == "naive":
        why.append(L(
            f"Geri testte hiçbir model “fiyat aynı kalır” varsayımını en az %{SELECT_MARGIN * 100:.0f} farkla geçemedi. "
            "Bu durumda en dürüst tahmin bugünkü fiyattır; yön iddia edilmez, sadece aralık verilir.",
            f"In the backtest no model beat “price stays the same” by at least {SELECT_MARGIN * 100:.0f}%. "
            "So the most honest forecast is today's price: no direction is claimed, only a range."))
    elif mk == "mean_reversion" and med90:
        gap = (current / med90 - 1) * 100
        why.append(L(
            f"Fiyat ({money(current)}) son 90 günün medyanının ({money(med90)}) {abs(gap):.1f}% {'üstünde' if gap > 0 else 'altında'}. "
            "Bu skinde geçmişte böyle farklar zamanla kapanmış; model farkın bir kısmının kapanmasını bekliyor.",
            f"The price ({money(current)}) is {abs(gap):.1f}% {'above' if gap > 0 else 'below'} its 90-day median ({money(med90)}). "
            "For this skin such gaps used to close over time, so the model expects part of it to close."))
    elif mk == "moving_average" and avg30:
        gap = (current / avg30 - 1) * 100
        why.append(L(
            f"Fiyat ({money(current)}) 30 günlük ortalamanın ({money(avg30)}) {abs(gap):.1f}% {'üstünde' if gap > 0 else 'altında'}; model ortalamaya dönüş bekliyor.",
            f"The price ({money(current)}) is {abs(gap):.1f}% {'above' if gap > 0 else 'below'} its 30-day average ({money(avg30)}); the model expects a return to the average."))
    elif mk in ("drift", "linear_regression", "holt") and drift is not None:
        why.append(L(
            f"Son 90 günde fiyat ayda ortalama {_fmt_pct(drift)} değişti. "
            + ("Model bu trendin sürdüğünü varsayıyor." if mk != "holt" else "Holt modeli bu trendin giderek yavaşlayacağını varsayıyor."),
            f"Over the last 90 days the price changed {_fmt_pct(drift)} per month on average. "
            + ("The model assumes this trend continues." if mk != "holt" else "The Holt model assumes this trend gradually slows down.")))
    elif mk == "ensemble":
        why.append(L(
            f"Dört modelin ortalaması alındı: sabit fiyat ({money(current)}), Holt trendi, 30 günlük ortalama ({money(avg30)}) ve 90 günlük medyana dönüş ({money(med90)}).",
            f"Four models were averaged: constant price ({money(current)}), Holt trend, 30-day average ({money(avg30)}) and return to the 90-day median ({money(med90)})."))
    if accuracy and mk != "naive" and accuracy.get("naive_mape_percent") is not None:
        txt = L(
            f"Geri test: model ortalama %{accuracy['mape_percent']} saptı, “fiyat aynı kalır” varsayımı %{accuracy['naive_mape_percent']} saptı.",
            f"Backtest: the model missed by {accuracy['mape_percent']}% on average in the backtest, versus {accuracy['naive_mape_percent']}% for “price stays the same”.")
        if accuracy.get("win_rate_percent") is not None:
            txt += L(f" Sabit fiyattan daha yakın tahmin verdiği test günü oranı: %{accuracy['win_rate_percent']:.0f}.",
                     f" It was closer than constant price on {accuracy['win_rate_percent']:.0f}% of test days.")
        why.append(txt)

    # ---- riskler ----
    risks = []
    rets = [math.log(b / a) for (_, a), (_, b) in zip(regular[-91:], regular[-90:]) if a > 0 and b > 0]
    vol = _std(rets) or 0.0
    if vol >= 0.04:
        risks.append(L(f"Fiyat çok oynak: günlük ortalama %{vol * 100:.1f} oynuyor.",
                       f"Very volatile: the price moves {vol * 100:.1f}% per day on average."))
    if liq in ("low", "very_low"):
        risks.append(L(f"Az satılıyor (günde ~{avg_vol:.1f} satış): tek bir satış fiyatı belirgin oynatabilir.",
                       f"Thinly traded (~{avg_vol:.1f} sales/day): a single sale can move the price noticeably."))
    if age > 3:
        risks.append(L(f"Son fiyat verisi {age} gün önce; tahmin o günden başlıyor.",
                       f"The last price data is {age} days old; the forecast starts from that day."))
    fp = data_info.get("filled_percent_last_year")
    if fp is not None and fp >= 50:
        risks.append(L(f"Son bir yılda satış kaydı olan gün oranı yalnızca %{100 - fp:.0f}; boş günler önceki fiyatla dolduruldu. Model sonuçlarını temkinli okuyun.",
                       f"No sales were recorded on {fp:.0f}% of days in the last year; empty days were filled with the previous price. Read model results with caution."))
    if len(regular) < 180:
        risks.append(L(f"Geçmiş kısa ({len(regular)} gün): modeller az dönem görerek seçildi.",
                       f"Short history ({len(regular)} days): models were chosen from few periods."))
    if scenarios:
        last = scenarios[-1]
        if last.get("low") and last.get("high") and last["low"] > 0 and last["high"] / last["low"] > 1.4:
            risks.append(L("Aralık geniş: belirsizlik yüksek, beklenen fiyattan çok aralığa bakın.",
                           "Wide range: uncertainty is high, look at the range more than the expected price."))
    if accuracy and accuracy.get("direction_percent") is not None and accuracy["direction_percent"] < 55:
        risks.append(L(f"Yön tahmini zayıf (geçmişte %{accuracy['direction_percent']:.0f}): yazı-turadan çok iyi değil.",
                       f"Direction is weak ({accuracy['direction_percent']:.0f}% in the past): not much better than a coin flip."))
    band = (accuracy or {}).get("band") or {}
    if band.get("coverage_percent") is not None and band["coverage_percent"] < 80:
        risks.append(L(f"Aralık geçmişte hedefin altında tuttu (%{band['coverage_percent']:.0f}, hedef %90).",
                       f"The range held less often than targeted in the past ({band['coverage_percent']:.0f}%, target 90%)."))

    return {
        "data_info": data_info,
        "scenarios": scenarios,
        "accuracy": accuracy,
        "model_board": board,
        "model_why": why,
        "track_record": result.get("track_record") or [],
        "risks": risks,
    }


def _tx_band(method):
    return {
        "Geri test hatalarının %5–%95 dilimleri": "5th–95th percentiles of backtest errors",
        "1 günlük geri test hatası × √gün": "1-day backtest error × √days",
        "Günlük oynaklık × √gün (veri az olduğu için kaba)": "daily volatility × √days (rough, little data)",
    }.get(method, method)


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

    model = FORECAST_MODEL          # sitedeki tahmin neyle yapılıyorsa onun karnesi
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
            "beats_naive_baseline": _gain_vs_naive(bt, model)[1],
        },
        "models": bt["models"],
        "best_model": model,
    }


# --------------------------------------------------
# AL / SAT SİNYALİ ÖZETİ (yatırım tavsiyesi değildir)
# --------------------------------------------------

SIGNAL_DISCLAIMER = (
    "Bu etiket yalnızca geçmiş fiyatlardan hesaplanan basit bir özettir; "
    "yatırım tavsiyesi değildir. Kasa, güncelleme ve turnuva gibi olaylar "
    "fiyatı bir anda değiştirebilir."
)


def recent_segment(series: list[dict], gap_days: int = GAP_DAYS) -> list[dict]:
    """Kayıtlar arasında gap_days'ten uzun boşluk varsa son boşluktan sonraki bölüm."""
    for i in range(len(series) - 1, 0, -1):
        if (series[i]["date"] - series[i - 1]["date"]).days > gap_days:
            return series[i:]
    return series


def signal(series: list[dict], horizon: int = 30, data_source: str | None = None) -> dict:
    """RSI, ortalamalara uzaklık, 1 yıllık aralık, trend ve tahmini
    birleştirip 'ucuz / nötr / pahalı görünüyor' etiketi üretir.

    Pozitif puan = ucuz görünüyor, negatif puan = pahalı görünüyor.
    """

    # Uzun veri boşluğundan önceki eski fiyatlar (ör. 2 yıl önce biten Steam
    # geçmişi) RSI ve ortalamaları bozmasın: yalnızca son kesintisiz bölüm.
    series = recent_segment(series)

    if len(series) < 30:
        return {
            "success": False,
            "label": "Yetersiz veri",
            "label_key": "unknown",
            "source": _market_of(data_source),
            "score": None,
            "factors": [],
            "message": "Sinyal için en az 30 günlük fiyat geçmişi gerekli.",
            "disclaimer": SIGNAL_DISCLAIMER,
        }

    metrics = compute_metrics(series, 365, data_source=data_source)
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
        if gap <= -AVG_GAP_STRONG:
            pts, note = 1.0, "90 günlük ortalamanın belirgin altında"
        elif gap <= -AVG_GAP_MILD:
            pts, note = 0.5, "90 günlük ortalamanın altında"
        elif gap >= AVG_GAP_STRONG:
            pts, note = -1.0, "90 günlük ortalamanın belirgin üstünde"
        elif gap >= AVG_GAP_MILD:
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
        change = fc.get("expected_change_percent") or 0.0
        weight = 0.0 if fc.get("model_key") == "naive" else (
            1.0 if fc.get("reliability") == "medium" else 0.5
        )
        if change >= 5:
            raw = 1.0
        elif change >= 2:
            raw = 0.5
        elif change <= -5:
            raw = -1.0
        elif change <= -2:
            raw = -0.5
        else:
            raw = 0.0
        note = f"{fc.get('model')}"
        if weight == 0.0:
            note += " · model sabit fiyatı geçemedi, puana katılmadı"
        elif weight < 1:
            note += " · güvenilirlik düşük, yarım ağırlık"
        add(f"{horizon} günlük tahmin", f"{change:+.1f}%", raw * weight, note)

    # Az satılan skinde tek satış fiyatı oynatır: puan yarıya iner (piyasa tablosuyla aynı kural).
    if ind.get("liquidity_key") in ("low", "very_low"):
        subtotal = sum(f["points"] for f in factors)
        if subtotal:
            add("Düşük likidite", ind.get("liquidity"), -subtotal / 2, "Az satış var: puan yarıya indirildi")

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
        "source": _market_of(data_source),
        "liquidity_key": ind.get("liquidity_key"),
        "current_price": _round(price),
        "factors": factors,
        "caution": caution,
        "disclaimer": SIGNAL_DISCLAIMER,
    }
