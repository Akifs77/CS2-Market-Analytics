"""Sitenin yapay zeka asistanı (CS2 AI).

İki katmanlı çalışır:
  1) Claude API: .env dosyasında ANTHROPIC_API_KEY varsa sorular Claude'a,
     sitenin kendi verileriyle (fiyat geçmişi, göstergeler, geri test,
     tahmin, sinyal, aşınma, olaylar) birlikte gönderilir.
  2) Kural motoru: anahtar yoksa, paket kurulu değilse, günlük sınır
     dolduysa ya da API hata verirse cevaplar doğrudan metriklerden
     Türkçe olarak üretilir. Ücretsizdir ve her zaman çalışır.

.env ayarları (hepsi isteğe bağlı, anahtar hariç):
    ANTHROPIC_API_KEY=sk-ant-...
    CS2_AI_MODEL=claude-opus-5-5
    CS2_AI_EFFORT=low            # low | medium | high
    CS2_AI_DAILY_LIMIT=100       # günde en fazla kaç Claude isteği

Anahtar yalnızca sunucuda okunur; tarayıcıya hiçbir zaman gönderilmez.
"""

import json
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone

import analysis

from .config import BASE_DIR, WEAR_ORDER, WEAR_SHORT, STEAM_SELLER_FEE_DIVISOR
from .db import get_connection, load_item_series

ENV_PATH = BASE_DIR / ".env"
EVENTS_PATH = BASE_DIR / "events.js"

DEFAULT_MODEL = "claude-opus-5-5"
MAX_MESSAGE_CHARS = 1000
MAX_HISTORY_TURNS = 10

DISCLAIMER = (
    "Bu yorumlar geçmiş fiyatlardan hesaplanan istatistiklere dayanır; "
    "yatırım tavsiyesi değildir."
)


# --------------------------------------------------
# AYARLAR
# --------------------------------------------------

def _read_env_file() -> dict:
    values = {}
    if not ENV_PATH.exists():
        return values
    try:
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def setting(name: str, default: str | None = None) -> str | None:
    """Önce ortam değişkeni, sonra .env dosyası."""
    value = os.environ.get(name)
    if not value:
        value = _read_env_file().get(name)
    return value or default


def _api_key() -> str | None:
    return setting("ANTHROPIC_API_KEY")


def _model() -> str:
    return setting("CS2_AI_MODEL", DEFAULT_MODEL)


def _effort() -> str:
    effort = (setting("CS2_AI_EFFORT", "low") or "low").lower()
    return effort if effort in ("low", "medium", "high") else "low"


def _daily_limit() -> int:
    try:
        return max(0, int(setting("CS2_AI_DAILY_LIMIT", "100")))
    except ValueError:
        return 100


def _sdk_available() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


# Günlük Claude istek sayacı (sunucu yeniden başlayınca sıfırlanır).
_usage_lock = threading.Lock()
_usage = {"day": None, "count": 0}


def _used_today() -> int:
    with _usage_lock:
        if _usage["day"] != date.today():
            return 0
        return _usage["count"]


def _take_quota() -> bool:
    limit = _daily_limit()
    with _usage_lock:
        today = date.today()
        if _usage["day"] != today:
            _usage["day"], _usage["count"] = today, 0
        if _usage["count"] >= limit:
            return False
        _usage["count"] += 1
        return True


def status() -> dict:
    key = bool(_api_key())
    sdk = _sdk_available()
    used, limit = _used_today(), _daily_limit()

    if not key:
        reason = ".env dosyasında ANTHROPIC_API_KEY yok: kural motoru kullanılıyor."
    elif not sdk:
        reason = "anthropic paketi kurulu değil (pip install anthropic): kural motoru kullanılıyor."
    elif used >= limit:
        reason = f"Günlük Claude sınırı ({limit}) doldu: yarına kadar kural motoru kullanılıyor."
    else:
        reason = None

    return {
        "claude_enabled": key and sdk and used < limit,
        "model": _model() if key and sdk else None,
        "used_today": used,
        "daily_limit": limit,
        "reason": reason,
    }


# --------------------------------------------------
# OLAYLAR (events.js dosyasından okunur, tek kaynak orası)
# --------------------------------------------------

_EVENT_RE = re.compile(
    r'\{\s*date:\s*"(?P<date>\d{4}-\d{2}-\d{2})"\s*,'
    r'(?:\s*end:\s*"(?P<end>\d{4}-\d{2}-\d{2})"\s*,)?'
    r'\s*type:\s*"(?P<type>\w+)"\s*,'
    r'\s*title:\s*"(?P<title>[^"]*)"'
)

EVENT_TYPE_NAMES = {
    "case": "Kasa / Operasyon",
    "update": "Oyun güncellemesi",
    "major": "Major turnuvası",
    "market": "Piyasa olayı",
}


def load_events() -> list[dict]:
    try:
        text = EVENTS_PATH.read_text(encoding="utf-8")
    except OSError:
        return []
    events = []
    for match in _EVENT_RE.finditer(text):
        start = date.fromisoformat(match["date"])
        end = date.fromisoformat(match["end"]) if match["end"] else start
        events.append({
            "date": start, "end": end, "type": match["type"],
            "type_name": EVENT_TYPE_NAMES.get(match["type"], match["type"]),
            "title": match["title"],
        })
    return events


def _events_near(events, day: date, before=10, after=10):
    return [
        e for e in events
        if e["date"] - timedelta(days=after) <= day <= e["end"] + timedelta(days=before)
    ]


def _event_public(e):
    out = {"date": e["date"].isoformat(), "type": e["type_name"], "title": e["title"]}
    if e["end"] != e["date"]:
        out["end"] = e["end"].isoformat()
    return out


# --------------------------------------------------
# BAĞLAM: tek skin
# --------------------------------------------------

def _pct(a, b):
    if a is None or b in (None, 0):
        return None
    return round((a / b - 1) * 100, 1)


def _forecast_summary(series, horizon):
    fc = analysis.forecast(series, horizon)
    if not fc.get("success"):
        return {"success": False, "message": fc.get("message") or fc.get("warning")}
    last = (fc.get("predictions") or [{}])[-1]
    bt = fc.get("backtest") or {}
    models = bt.get("models") or {}
    return {
        "success": True,
        "horizon_days": horizon,
        "model": fc.get("model"),
        "reliability": fc.get("reliability"),
        "current_price": fc.get("current_price"),
        "target_date": last.get("date"),
        "predicted_price": last.get("predicted_price"),
        "predicted_change_percent": _pct(last.get("predicted_price"), fc.get("current_price")),
        "band_90": [last.get("lower_bound"), last.get("upper_bound")],
        "trend_per_day_usd": fc.get("trend_per_day"),
        "backtest": {
            "test_window": [bt.get("test_start"), bt.get("test_end")],
            "test_points": bt.get("test_points"),
            "best_model": models.get(bt.get("best_model"), {}).get("name"),
            "beats_naive": bt.get("beats_naive"),
            "models": {
                m.get("name"): {
                    "mae": m.get("mae"),
                    "mape_percent": m.get("mape_percent"),
                    "directional_accuracy_percent": m.get("directional_accuracy_percent"),
                }
                for m in models.values()
            },
        },
        "warning": fc.get("warning"),
    }


def _notable_moves(series, events, window_days=365, top=4):
    """Son bir yıldaki en sert 7 günlük hareketler ve yakınlarındaki olaylar."""
    if len(series) < 10:
        return []
    cutoff = series[-1]["date"] - timedelta(days=window_days)
    pts = [p for p in series if p["date"] >= cutoff]
    by_date = {p["date"]: p["price"] for p in pts}
    moves = []
    for p in pts:
        prev = by_date.get(p["date"] - timedelta(days=7))
        if prev:
            moves.append((p["date"], (p["price"] / prev - 1) * 100, prev, p["price"]))
    moves.sort(key=lambda m: abs(m[1]), reverse=True)
    chosen = []
    for m in moves:
        if all(abs((m[0] - c[0]).days) > 14 for c in chosen):
            chosen.append(m)
        if len(chosen) >= top:
            break
    return [
        {
            "week_ending": d.isoformat(),
            "change_7d_percent": round(ch, 1),
            "from_price": round(a, 2),
            "to_price": round(b, 2),
            "events_nearby": [_event_public(e) for e in _events_near(events, d)],
        }
        for d, ch, a, b in sorted(chosen)
    ]


def _wear_cache(item_name: str):
    base = re.sub(
        r"\s*\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$",
        "", item_name or "").strip()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT wear, current_price, volume, status, fetched_at FROM wear_meta WHERE base_name = ?",
            (base,)
        ).fetchall()
    if not rows:
        return None
    data = {r["wear"]: r for r in rows}
    out = []
    for wear in WEAR_ORDER:
        r = data.get(wear)
        if r is None:
            continue
        out.append({
            "wear": f"{wear} ({WEAR_SHORT[wear]})",
            "price": r["current_price"],
            "volume": r["volume"],
            "status": r["status"],
        })
    return out or None


def _inventory_for(item_id, price):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT quantity, buy_price FROM inventory WHERE item_id = ?", (item_id,)
            ).fetchall()
    except Exception:
        return None
    if not rows or price is None:
        return None
    qty = sum(r["quantity"] or 0 for r in rows)
    cost = sum((r["quantity"] or 0) * (r["buy_price"] or 0) for r in rows)
    if qty <= 0:
        return None
    value = qty * price
    net = value / STEAM_SELLER_FEE_DIVISOR
    return {
        "quantity": qty,
        "avg_buy_price": round(cost / qty, 2),
        "market_value": round(value, 2),
        "profit_after_steam_fee": round(net - cost, 2),
    }


def _live_listing(item_id):
    """Sayfada gösterilen canlı Steam fiyatı (en ucuz ilan, 15 dk önbellek)."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT fetched_at, lowest_price, median_price, volume FROM steam_cache WHERE item_id = ?",
            (item_id,)
        ).fetchone()
    if row is None or not row["lowest_price"]:
        return None

    def num(text):
        try:
            return float(re.sub(r"[^0-9.]", "", str(text).replace(",", "")))
        except ValueError:
            return None

    return {
        "lowest_listing": num(row["lowest_price"]),
        "median_sale_24h": num(row["median_price"]) if row["median_price"] else None,
        "volume_24h": row["volume"],
        "fetched_at": row["fetched_at"],
    }


def item_context(item_id: int) -> dict:
    item, series = load_item_series(item_id)
    with get_connection() as conn:
        row = conn.execute("SELECT name, wear FROM items WHERE id = ?", (item_id,)).fetchone()
    name, wear = row["name"], row["wear"]

    if not series:
        return {"type": "item", "item_id": item_id, "name": name, "wear": wear,
                "no_data": True}

    events = load_events()
    today = datetime.now(timezone.utc).date()
    # Son kayıt eskiyse (ör. Steam'de artık satılmayan skin) pencereyi son kayda kadar uzat.
    stale_days = max(0, (today - series[-1]["date"]).days)
    m30 = analysis.compute_metrics(series, 30 + stale_days)
    m365 = analysis.compute_metrics(series, 365 + stale_days)
    ind = m30.get("indicators") or {}
    sig = analysis.signal(series, 30)
    price = series[-1]["price"]

    return {
        "type": "item",
        "item_id": item_id,
        "name": name,
        "wear": wear,
        "currency": "USD (Steam Community Market)",
        "today": today.isoformat(),
        "note_prices": "last_price = günlük medyan satış fiyatı (analizler buna dayanır); "
                       "live_steam = sayfada görünen anlık en ucuz ilan.",
        "live_steam": _live_listing(item_id),
        "last_price": round(price, 2),
        "last_price_date": series[-1]["date"].isoformat(),
        "days_since_last_price": stale_days,
        "data_quality": m30.get("data_quality"),
        "last_30d": {k: m30.get(k) for k in (
            "lowest_price", "highest_price", "average_price", "change_percent",
            "volatility_percent")},
        "last_365d": {k: m365.get(k) for k in (
            "lowest_price", "highest_price", "average_price", "change_percent")},
        "indicators": ind,
        "forecast_7d": _forecast_summary(series, 7),
        "forecast_30d": _forecast_summary(series, 30),
        "signal": {
            "label": sig.get("label"),
            "score": sig.get("score"),
            "max_score": sig.get("max_score"),
            "factors": sig.get("factors"),
            "caution": sig.get("caution"),
        },
        "notable_moves_last_year": _notable_moves(series, events),
        "recent_events": [_event_public(e) for e in events
                          if today - timedelta(days=90) <= e["end"] and e["date"] <= today],
        "upcoming_events": [_event_public(e) for e in events if e["date"] > today],
        "wear_compare_cached": _wear_cache(name),
        "my_inventory": _inventory_for(item_id, price),
    }


# --------------------------------------------------
# BAĞLAM: tüm piyasa (ana sayfa)
# --------------------------------------------------

def market_context() -> dict:
    with get_connection() as conn:
        rows = conn.execute("SELECT id, name, wear FROM items ORDER BY id").fetchall()

    items = []
    for row in rows:
        try:
            _, series = load_item_series(row["id"])
        except Exception:
            continue
        if not series:
            items.append({"item_id": row["id"], "name": row["name"], "wear": row["wear"],
                          "no_data": True})
            continue
        m = analysis.compute_metrics(series, 30)
        ind = m.get("indicators") or {}
        sig = analysis.signal(series, 30)
        fc = _forecast_summary(series, 30)
        items.append({
            "item_id": row["id"],
            "name": row["name"],
            "wear": row["wear"],
            "price": round(series[-1]["price"], 2),
            "live_lowest_listing": (_live_listing(row["id"]) or {}).get("lowest_listing"),
            "last_price_date": series[-1]["date"].isoformat(),
            "change_7d_percent": ind.get("change_7d_percent"),
            "change_30d_percent": ind.get("change_30d_percent"),
            "change_365d_percent": ind.get("change_365d_percent"),
            "rsi_14": ind.get("rsi_14"),
            "trend": ind.get("trend_signal"),
            "daily_volatility_percent": ind.get("daily_volatility_percent"),
            "max_drawdown_percent": ind.get("max_drawdown_percent"),
            "liquidity": ind.get("liquidity"),
            "avg_daily_volume_30d": ind.get("avg_daily_volume_30d"),
            "signal": sig.get("label"),
            "signal_score": sig.get("score"),
            "forecast_30d_change_percent": fc.get("predicted_change_percent"),
            "forecast_model": fc.get("model"),
            "forecast_reliability": fc.get("reliability"),
            "forecast_beats_naive": (fc.get("backtest") or {}).get("beats_naive"),
        })

    today = datetime.now(timezone.utc).date()
    events = load_events()
    return {
        "type": "market",
        "today": today.isoformat(),
        "currency": "USD (Steam Community Market)",
        "items": items,
        "recent_events": [_event_public(e) for e in events
                          if today - timedelta(days=90) <= e["end"] and e["date"] <= today],
        "upcoming_events": [_event_public(e) for e in events if e["date"] > today],
    }


# --------------------------------------------------
# KURAL MOTORU (ücretsiz, her zaman çalışır)
# --------------------------------------------------

RELIABILITY_TR = {"high": "yüksek", "medium": "orta", "low": "düşük"}

INTENTS = {
    "forecast": r"tahmin|forecast|gelecek|ileride|olacak|ne olur|yüksel|düşer|artar|azalır|model|hedef",
    "reliability": r"güven|doğru|isabet|hata|backtest|geri test|mae|mape|tutar",
    "signal": r"\b(al|alayım|alınır|almalı|alsam|sat|satayım|satmalı|satsam|tut)\b|ucuz|pahalı|sinyal|yatırım|mantıklı|fırsat",
    "risk": r"risk|volatil|oynak|dalgalan|drawdown|kayıp|zarar|tehlike",
    "wear": r"wear|aşınma|factory|minimal|field|battle|well|\b(fn|mw|ft|ww|bs)\b",
    "events": r"neden|niye|niçin|olay|major|kasa|güncelleme|turnuva|sebep",
    "liquidity": r"likidite|hacim|satış adedi|kaç tane satıl|volume",
}


def _detect(message: str) -> list[str]:
    text = (message or "").lower()
    return [name for name, pattern in INTENTS.items() if re.search(pattern, text)]


def _usd(v):
    return "--" if v is None else f"${v:,.2f}"


def _sgn(v, suffix="%"):
    return "--" if v is None else f"{v:+.1f}{suffix}"


def _num(v):
    return "--" if v is None else v


def _rule_forecast(ctx):
    lines = []
    for key in ("forecast_7d", "forecast_30d"):
        fc = ctx.get(key) or {}
        if not fc.get("success"):
            lines.append(f"- {key[9:-1]} günlük tahmin üretilemedi: {fc.get('message') or 'yeterli veri yok'}.")
            continue
        lo, hi = fc["band_90"]
        lines.append(
            f"- **{fc['horizon_days']} gün** sonra ({fc['target_date']}) beklenen fiyat "
            f"**{_usd(fc['predicted_price'])}** ({_sgn(fc['predicted_change_percent'])}). "
            f"%90 aralık: {_usd(lo)} – {_usd(hi)}. Model: {fc['model']}, "
            f"güvenilirlik: {RELIABILITY_TR.get(fc['reliability'], fc['reliability'])}."
        )
    fc = ctx.get("forecast_30d") or {}
    text = "**Tahmin**\n" + "\n".join(lines)
    if fc.get("success"):
        text += (
            "\n\nBu tahmin, sitedeki 5 modelin geçmiş veride yarıştırılmasıyla seçildi: "
            f"geri testte en az hatayı **{fc['model']}** yaptı. Aralığın genişliği, "
            "modelin geçmişte ne kadar yanıldığından hesaplanır; aralık genişse belirsizlik yüksektir."
        )
        if not fc["backtest"].get("beats_naive"):
            text += (
                "\n\n⚠️ Ancak bu skinde hiçbir model 'fiyat aynı kalır' varsayımından belirgin şekilde "
                "iyi değil. Yani tahmin, bugünkü fiyattan çok farklı bir bilgi taşımıyor."
            )
    return text


def _rule_reliability(ctx):
    fc = ctx.get("forecast_30d") or ctx.get("forecast_7d") or {}
    if not fc.get("success"):
        return "**Güvenilirlik**\nGeri test için yeterli günlük veri yok."
    bt = fc["backtest"]
    models = bt.get("models") or {}
    naive = next((v for k, v in models.items() if "naive" in (k or "").lower()), None)
    best = models.get(bt.get("best_model")) or {}
    lines = [f"**Güvenilirlik ({fc['horizon_days']} günlük ufuk)**"]
    lines.append(
        f"Model {bt['test_window'][0]} – {bt['test_window'][1]} arasında {bt['test_points']} kez "
        "geçmişe dönük denendi (walk-forward geri test)."
    )
    if best:
        lines.append(
            f"- En iyi model **{bt['best_model']}**: ortalama hata {_usd(best.get('mae'))} "
            f"(%{best.get('mape_percent')}), yön isabeti "
            f"{'%' + str(best.get('directional_accuracy_percent')) if best.get('directional_accuracy_percent') is not None else '--'}."
        )
    if naive:
        lines.append(f"- Kıyas: 'fiyat aynı kalır' varsayımının hatası {_usd(naive.get('mae'))} (%{naive.get('mape_percent')}).")
    if bt.get("beats_naive"):
        lines.append("Model basit varsayımdan daha iyi; yani tahminde gerçek bir bilgi var.")
    else:
        lines.append("Model 'fiyat aynı kalır' varsayımını geçemedi; bu tahmini zayıf kabul et.")
    return "\n".join(lines)


def _rule_signal(ctx):
    sig = ctx.get("signal") or {}
    lines = [f"**Sinyal: {sig.get('label', '--')}** (puan {sig.get('score')} / ±{sig.get('max_score')})"]
    for f in sig.get("factors") or []:
        pts = f.get("points") or 0
        mark = "🟢" if pts > 0 else ("🔴" if pts < 0 else "⚪")
        lines.append(f"- {mark} {f['name']}: {f['value']} — {f.get('note', '')}")
    if sig.get("caution"):
        lines.append(f"\n⚠️ {sig['caution']}")
    lines.append(
        "\nPuan, ucuzluk göstergelerini (RSI, 90 günlük ortalamaya uzaklık, 1 yıllık aralıktaki yer) "
        "trend ve tahminle toplar. +1.5 üstü 'ucuz', -1.5 altı 'pahalı' sayılır."
    )
    return "\n".join(lines)


def _rule_risk(ctx):
    ind = ctx.get("indicators") or {}
    vol = ind.get("daily_volatility_percent")
    level = "düşük" if vol is not None and vol < 2 else ("orta" if vol is not None and vol < 4 else "yüksek")
    lines = ["**Risk**"]
    if vol is None:
        lines.append(f"- Son 30 günde fiyat kaydı yok (son kayıt {ctx.get('last_price_date')}), oynaklık hesaplanamadı.")
    else:
        lines.append(f"- Günlük oynaklık %{vol} (yıllık %{_num(ind.get('annual_volatility_percent'))}): {level}.")
    lines.append(f"- Son dönem en büyük düşüş: %{_num(ind.get('max_drawdown_percent'))}.")
    lines.append(
        f"- Tüm zamanların zirvesi {_usd(ind.get('all_time_high'))} ({ind.get('all_time_high_date')}), "
        f"dibi {_usd(ind.get('all_time_low'))} ({ind.get('all_time_low_date')})."
    )
    lines.append(f"- Likidite: {_num(ind.get('liquidity'))} (30 günlük ortalama {_num(ind.get('avg_daily_volume_30d'))} satış/gün).")
    lines.append("Steam satışta yaklaşık %15 kesinti alır; kâr için fiyatın en az bu kadar yükselmesi gerekir.")
    return "\n".join(lines)


def _rule_wear(ctx):
    wears = ctx.get("wear_compare_cached")
    if not wears:
        return ("**Aşınma karşılaştırması**\nBu skin için kayıtlı aşınma verisi yok. "
                "Detay sayfasındaki 'Wear karşılaştırması' bölümü açılınca veriler çekilir, sonra tekrar sor.")
    lines = ["**Aşınma karşılaştırması**"]
    priced = [w for w in wears if w.get("price")]
    for w in wears:
        lines.append(f"- {w['wear']}: {_usd(w.get('price'))}" + (f", hacim {w['volume']}" if w.get("volume") else ""))
    if len(priced) >= 2:
        cheap = min(priced, key=lambda w: w["price"])
        dear = max(priced, key=lambda w: w["price"])
        lines.append(f"En ucuz {cheap['wear']}, en pahalı {dear['wear']} (fark x{dear['price'] / cheap['price']:.1f}).")
    return "\n".join(lines)


def _rule_events(ctx):
    lines = ["**Fiyatı oynatan dönemler (son 1 yıl)**"]
    moves = ctx.get("notable_moves_last_year") or []
    if not moves:
        lines.append("Belirgin bir hareket bulunamadı.")
    for m in moves:
        ev = ", ".join(e["title"] for e in m["events_nearby"]) or "yakınında kayıtlı olay yok"
        lines.append(f"- {m['week_ending']} haftası: {_sgn(m['change_7d_percent'])} "
                     f"({_usd(m['from_price'])} → {_usd(m['to_price'])}). Olay: {ev}.")
    up = ctx.get("upcoming_events") or []
    if up:
        lines.append("Yaklaşan: " + ", ".join(f"{e['title']} ({e['date']})" for e in up[:3]) + ".")
    lines.append("Olay eşleşmesi zaman yakınlığına dayanır; nedensellik kanıtı değildir.")
    return "\n".join(lines)


def _rule_liquidity(ctx):
    ind = ctx.get("indicators") or {}
    return (
        "**Likidite**\n"
        f"- Seviye: {ind.get('liquidity')}\n"
        f"- Son 7 gün ortalama {ind.get('avg_daily_volume_7d')} satış/gün, 30 gün {ind.get('avg_daily_volume_30d')}.\n"
        f"- Hacim trendi {_sgn(ind.get('volume_trend_percent'))}.\n"
        "Likidite düşükse hem alırken hem satarken fiyat beklediğinden kötü olabilir."
    )


def _rule_summary(ctx):
    ind = ctx.get("indicators") or {}
    fc = ctx.get("forecast_30d") or {}
    sig = ctx.get("signal") or {}
    name = ctx["name"] + (f" ({ctx['wear']})" if ctx.get("wear") else "")
    stale = ctx.get("days_since_last_price") or 0
    parts = [
        f"**{name}** son günlük satış fiyatı **{_usd(ctx['last_price'])}** ({ctx['last_price_date']})."
        + (f" ⚠️ Son fiyat {stale} gün önce; değişimler o tarihe göredir." if stale > 7 else ""),
    ]
    live = ctx.get("live_steam") or {}
    if live.get("lowest_listing"):
        parts.append(
            f"(Steam'deki anlık en ucuz ilan {_usd(live['lowest_listing'])}; analizler günlük satış fiyatına dayanır.)"
        )
    parts += [
        f"Değişim: 7 gün {_sgn(ind.get('change_7d_percent'))}, 30 gün {_sgn(ind.get('change_30d_percent'))}, "
        f"1 yıl {_sgn(ind.get('change_365d_percent'))}. Trend: {ind.get('trend_signal', '--')}, RSI {ind.get('rsi_14', '--')}.",
    ]
    if fc.get("success"):
        parts.append(
            f"30 günlük tahmin {_usd(fc['predicted_price'])} ({_sgn(fc['predicted_change_percent'])}), "
            f"model {fc['model']}, güvenilirlik {RELIABILITY_TR.get(fc['reliability'], fc['reliability'])}"
            + ("." if fc["backtest"].get("beats_naive") else ", ama model basit 'sabit fiyat' varsayımını geçemedi.")
        )
    parts.append(f"Sinyal: **{sig.get('label', '--')}** (puan {sig.get('score')}).")
    if sig.get("caution"):
        parts.append(f"⚠️ {sig['caution']}")
    inv = ctx.get("my_inventory")
    if inv:
        parts.append(f"Envanterinde {inv['quantity']} adet var; Steam kesintisi sonrası kâr/zarar {_usd(inv['profit_after_steam_fee'])}.")
    return "\n".join(parts)


def _rule_market(ctx, intents):
    items = [i for i in ctx["items"] if not i.get("no_data")]
    if not items:
        return "Henüz fiyat verisi olan skin yok."

    def row(i, extra):
        return f"- **{i['name']}** ({i.get('wear') or '-'}) {_usd(i['price'])}: {extra}"

    if "signal" in intents:
        ranked = sorted(items, key=lambda i: i.get("signal_score") or 0, reverse=True)
        lines = ["**Sinyal sıralaması (ucuzdan pahalıya)**"]
        lines += [row(i, f"{i['signal']} (puan {i['signal_score']})") for i in ranked]
    elif "risk" in intents:
        ranked = sorted(items, key=lambda i: i.get("daily_volatility_percent") or -1, reverse=True)
        lines = ["**Risk sıralaması (en oynaktan sakine)**"]
        lines += [row(i, f"günlük oynaklık %{i['daily_volatility_percent']}, likidite {i['liquidity']}"
                         if i.get("daily_volatility_percent") is not None
                         else f"son 30 günde satış yok (son kayıt {i['last_price_date']}), oynaklık hesaplanamadı")
                  for i in ranked]
    elif "forecast" in intents or "reliability" in intents:
        ranked = sorted(items, key=lambda i: i.get("forecast_30d_change_percent") or 0, reverse=True)
        lines = ["**30 günlük tahminler**"]
        lines += [row(i, f"{_sgn(i['forecast_30d_change_percent'])} ({i['forecast_model']}, "
                         f"güvenilirlik {RELIABILITY_TR.get(i['forecast_reliability'], i['forecast_reliability'])}"
                         f"{'' if i['forecast_beats_naive'] else ', sabit fiyatı geçemedi'})") for i in ranked]
    else:
        up = max(items, key=lambda i: i.get("change_30d_percent") or -999)
        down = min(items, key=lambda i: i.get("change_30d_percent") or 999)
        cheap = [i for i in items if i.get("signal") == "Ucuz görünüyor"]
        dear = [i for i in items if i.get("signal") == "Pahalı görünüyor"]
        lines = [f"**Piyasa özeti** ({len(items)} skin takipte)"]
        lines.append(f"- 30 günde en çok yükselen: {up['name']} {_sgn(up['change_30d_percent'])}")
        lines.append(f"- 30 günde en çok düşen: {down['name']} {_sgn(down['change_30d_percent'])}")
        lines.append("- Ucuz görünenler: " + (", ".join(i["name"] for i in cheap) or "yok"))
        lines.append("- Pahalı görünenler: " + (", ".join(i["name"] for i in dear) or "yok"))
        up_ev = ctx.get("upcoming_events") or []
        if up_ev:
            lines.append("- Yaklaşan olay: " + ", ".join(f"{e['title']} ({e['date']})" for e in up_ev[:2]))
        lines.append("\nBir skin hakkında ayrıntı için o skinin detay sayfasında bana sor.")
    return "\n".join(lines)


def rule_reply(ctx: dict, message: str = "") -> str:
    intents = _detect(message)

    if ctx.get("type") == "market":
        return _rule_market(ctx, intents) + f"\n\n_{DISCLAIMER}_"

    if ctx.get("no_data"):
        return f"**{ctx['name']}** için henüz fiyat verisi yok. Önce Steam geçmişini içe aktar."

    builders = {
        "forecast": _rule_forecast,
        "reliability": _rule_reliability,
        "signal": _rule_signal,
        "risk": _rule_risk,
        "wear": _rule_wear,
        "events": _rule_events,
        "liquidity": _rule_liquidity,
    }
    sections = [builders[i](ctx) for i in intents if i in builders]
    if not sections:
        sections = [_rule_summary(ctx), _rule_forecast(ctx)]
    return "\n\n".join(sections) + f"\n\n_{DISCLAIMER}_"


# --------------------------------------------------
# CLAUDE
# --------------------------------------------------

SYSTEM_PROMPT = """Sen "CS2 AI"sın: CS2 Market Analytics sitesinin kendi analiz asistanı. \
Kullanıcı Counter-Strike 2 skinlerinin Steam pazarı fiyatlarını takip ediyor. \
Görevin sitenin ürettiği analizleri ve tahminleri açıklamak, skinleri yorumlamak.

Kurallar:
- Her zaman Türkçe, samimi ama net yaz. Kısa tut: genelde 3-8 cümle ya da kısa maddeler. \
Kullanıcı ayrıntı isterse uzat.
- Yalnızca aşağıdaki SİTE VERİSİ'ne dayan. Veride olmayan bir fiyatı, olayı ya da sayıyı uydurma; \
bilmiyorsan "sitede bu veri yok" de. Sayıları veriden aynen kullan, para birimi USD.
- Tahmini açıklarken: hangi modelin neden seçildiğini (walk-forward geri testte en düşük hata), \
geri test hatasını (MAE / MAPE), "sabit fiyat" (naive) varsayımını geçip geçmediğini ve %90 aralığın \
ne anlama geldiğini sade dille anlat. Model naive'i geçemiyorsa bunu açıkça söyle.
- Sinyal puanını faktörleriyle açıkla (RSI, 90 günlük ortalamaya uzaklık, 1 yıllık aralıktaki yer, trend, tahmin).
- Olay-fiyat ilişkisi kurarken bunun zaman yakınlığına dayandığını, kesin neden olmadığını belirt.
- Kesin "al" ya da "sat" emri verme; veri ne gösteriyor onu söyle, riskleri (oynaklık, likidite, \
Steam'in ~%15 satış kesintisi, kasa/güncelleme/major etkisi) hatırlat. Gerekirse bunun yatırım \
tavsiyesi olmadığını tek cümleyle ekle, her cevapta tekrarlama.
- Konu CS2 skinleri ve bu sitenin dışına çıkarsa kibarca konuya geri dön.
- Biçim: düz metin, gerekirse **kalın** ve "- " ile başlayan maddeler. Tablo ve başlık kullanma."""


def _clean_history(history) -> list[dict]:
    """İstemciden gelen geçmişi doğrular: sırayla user/assistant, düz metin."""
    out = []
    for turn in (history or [])[-MAX_HISTORY_TURNS * 2:]:
        role = turn.get("role") if isinstance(turn, dict) else None
        text = turn.get("content") if isinstance(turn, dict) else None
        if role not in ("user", "assistant") or not isinstance(text, str) or not text.strip():
            continue
        text = text.strip()[:4000]
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    while out and out[-1]["role"] != "assistant":
        out.pop()
    return out


def _call_claude(ctx: dict, message: str, history: list[dict]) -> tuple[str | None, str | None]:
    """(cevap, hata_notu) döndürür. Cevap None ise kural motoruna düşülür."""
    import anthropic

    client = anthropic.Anthropic(api_key=_api_key(), timeout=90, max_retries=2)
    data = json.dumps(ctx, ensure_ascii=False, default=str)
    system = [
        {"type": "text", "text": SYSTEM_PROMPT},
        {"type": "text", "text": "SİTE VERİSİ (JSON):\n" + data},
    ]
    messages = _clean_history(history) + [{"role": "user", "content": message}]
    model = _model()

    kwargs = dict(
        model=model,
        max_tokens=8000,
        system=system,
        messages=messages,
        output_config={"effort": _effort()},
    )

    try:
        if model.startswith(("claude-opus-5", "claude-fable-5", "claude-sonnet-5-5")):
            # Güvenlik filtresi yanlışlıkla reddederse sunucu tarafında yedek modele geç.
            response = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **kwargs,
            )
        else:
            response = client.messages.create(**kwargs)
    except anthropic.AuthenticationError:
        return None, "API anahtarı geçersiz (.env içindeki ANTHROPIC_API_KEY'i kontrol et)."
    except anthropic.PermissionDeniedError:
        return None, "API anahtarının bu modele izni yok."
    except anthropic.NotFoundError:
        return None, f"Model bulunamadı: {model}. .env içindeki CS2_AI_MODEL'i kontrol et."
    except anthropic.RateLimitError:
        return None, "Claude API hız sınırına takıldı, biraz sonra tekrar dene."
    except anthropic.BadRequestError as error:
        text = str(getattr(error, "message", error))
        if "credit" in text.lower() or "billing" in text.lower():
            return None, "Anthropic hesabında kredi yok (console.anthropic.com > Billing)."
        return None, f"Claude isteği reddetti: {text[:200]}"
    except anthropic.APIStatusError as error:
        return None, f"Claude API hatası ({error.status_code})."
    except anthropic.APIConnectionError:
        return None, "Claude API'ye bağlanılamadı (internet bağlantısını kontrol et)."

    if response.stop_reason == "refusal":
        return None, "Claude bu soruyu yanıtlamadı."

    text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text").strip()
    if not text:
        return None, "Claude boş cevap döndürdü."
    if response.stop_reason == "max_tokens":
        text += "\n\n(Cevap uzunluk sınırında kesildi.)"
    return text, None


# --------------------------------------------------
# ANA GİRİŞ
# --------------------------------------------------

def build_context(item_id: int | None) -> dict:
    return item_context(item_id) if item_id is not None else market_context()


def chat(message: str, item_id: int | None = None, history=None, mode: str = "auto") -> dict:
    message = (message or "").strip()[:MAX_MESSAGE_CHARS]
    ctx = build_context(item_id)

    if not message:
        return {"reply": rule_reply(ctx, ""), "source": "rules", "notice": None}

    notice = None
    if mode != "rules":
        st = status()
        if st["claude_enabled"] and _take_quota():
            reply, notice = _call_claude(ctx, message, history)
            if reply:
                return {"reply": reply, "source": "claude", "model": _model(), "notice": None}
        elif _api_key() and _sdk_available():
            notice = st["reason"] or f"Günlük Claude sınırı ({_daily_limit()}) doldu."
        elif _api_key():
            notice = st["reason"]

    return {"reply": rule_reply(ctx, message), "source": "rules", "notice": notice}
