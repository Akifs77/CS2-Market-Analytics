"""Sunucu tarafı dil desteği (TR / EN).

analysis.py ve asistanın ürettiği Türkçe etiketlerin (model adı, trend,
likidite, sinyal notları...) İngilizce karşılıkları burada durur.
Tarayıcıdaki çeviriler i18n-dict.js içindedir; bu dosya yalnızca
asistanın (CS2 AI) cevaplarını seçili dilde üretmek için kullanılır.
"""

import re

SUPPORTED = ("tr", "en")


def norm_lang(lang: str | None) -> str:
    lang = (lang or "tr").strip().lower()[:2]
    return lang if lang in SUPPORTED else "tr"


def pick(lang: str, tr: str, en: str) -> str:
    """Seçili dile göre iki metinden birini döndürür."""
    return en if lang == "en" else tr


# analysis.py / assistant.py çıktılarındaki sabit Türkçe değerler
_EXACT_EN = {
    # modeller
    "Trend sürüklenmesi (drift)": "Trend continuation (drift)",
    "30 günlük ortalama": "30-day average",
    "Holt üstel düzeltme": "Holt exponential smoothing",
    "Doğrusal regresyon (60 gün)": "Linear regression (60 days)",
    "Sabit fiyat (naive)": "Constant price (naive)",
    "90 günlük medyana dönüş": "Return to the 90-day median",
    "Model karışımı (ensemble)": "Model blend (ensemble)",
    "Yetersiz veri": "Not enough data",
    # trend
    "Yükseliş": "Uptrend",
    "Düşüş": "Downtrend",
    "Yatay": "Flat",
    # likidite / güvenilirlik
    "Yüksek": "High",
    "Orta": "Medium",
    "Düşük": "Low",
    "Çok düşük": "Very low",
    "yüksek": "high",
    "orta": "medium",
    "düşük": "low",
    # sinyal
    "Ucuz görünüyor": "Looks cheap",
    "Pahalı görünüyor": "Looks expensive",
    "Nötr": "Neutral",
    "RSI (14)": "RSI (14)",
    "90G ortalamaya uzaklık": "Distance from 90D average",
    "1Y aralıktaki yeri": "Position in 1Y range",
    "Trend": "Trend",
    "Aşırı satım bölgesi": "Oversold zone",
    "Satış baskısı yüksek": "Strong selling pressure",
    "Aşırı alım bölgesi": "Overbought zone",
    "Alım baskısı yüksek": "Strong buying pressure",
    "Dengeli": "Balanced",
    "90 günlük ortalamanın belirgin altında": "Well below the 90-day average",
    "90 günlük ortalamanın altında": "Below the 90-day average",
    "90 günlük ortalamanın belirgin üstünde": "Well above the 90-day average",
    "90 günlük ortalamanın üstünde": "Above the 90-day average",
    "Ortalamaya yakın": "Close to the average",
    "1 yıllık aralığın dibine yakın": "Near the bottom of the 1-year range",
    "1 yıllık aralığın tepesine yakın": "Near the top of the 1-year range",
    "Aralığın ortasında": "In the middle of the range",
    "Kısa vadeli ivme yukarı": "Short-term momentum is up",
    "Kısa vadeli ivme aşağı, düşüş sürebilir": "Short-term momentum is down, the drop may continue",
    "Belirgin yön yok": "No clear direction",
    "Likidite düşük: az satış olan skinlerde fiyat sinyalleri yanıltıcı olabilir.":
        "Low liquidity: price signals can be misleading for skins with few sales.",
    "Son fiyat kaydı bir haftadan eski; sinyal güncel olmayabilir.":
        "The last price record is over a week old; the signal may be out of date.",
    # olay türleri
    "Kasa / Operasyon": "Case / Operation",
    "Oyun güncellemesi": "Game update",
    "Major turnuvası": "Major tournament",
    "Piyasa olayı": "Market event",
    # events.js başlıkları (Türkçe olanlar)
    "Arms Deal: ilk silah kasaları ve skinler": "Arms Deal: the first weapon cases and skins",
    "CS2 duyuruldu (sınırlı test)": "CS2 announced (limited test)",
    "Counter-Strike 2 çıktı": "Counter-Strike 2 released",
    "Danger Zone ve oyunun ücretsiz olması": "Danger Zone and the game going free-to-play",
    "Glove Case: eldivenler oyuna geldi": "Glove Case: gloves arrive in the game",
    "The Armory güncellemesi": "The Armory update",
    "Trade-up güncellemesi: bıçak/eldiven fiyatları çöktü": "Trade-up update: knife/glove prices crashed",
    "Valve kasa anahtarı takasını kısıtladı": "Valve restricted case key trading",
}

_PATTERNS_EN = [
    (re.compile(r"^(\d+) günlük tahmin$"), r"\1-day forecast"),
    (re.compile(r"^(\d+) günlük ortalama$"), r"\1-day average"),
    (re.compile(r"^Doğrusal regresyon \((\d+) gün\)$"), r"Linear regression (\1 days)"),
    (re.compile(r" · model sabit fiyatı geçemedi, puana katılmadı$"), " · model didn't beat constant price, not counted"),
    (re.compile(r" · güvenilirlik düşük, yarım ağırlık$"), " · low reliability, half weight"),
]


# Olay takvimi (market_events.py) başlıkları ve türleri.
try:
    import market_events as _me
    for _e in _me.EVENTS:
        _EXACT_EN.setdefault(_e["tr"], _e["en"])
    for _tr, _en in _me.TYPE_LABELS.values():
        _EXACT_EN.setdefault(_tr, _en)
except Exception:  # pragma: no cover
    pass


def tx(value, lang: str):
    """Bilinen Türkçe etiketi seçili dile çevirir; bilinmiyorsa aynen döndürür."""
    if lang != "en" or not isinstance(value, str):
        return value
    if value in _EXACT_EN:
        return _EXACT_EN[value]
    out = value
    # "Doğrusal regresyon (60 gün) · güvenilirlik düşük, yarım ağırlık" gibi birleşik notlar
    head, sep, tail = out.partition(" · ")
    if sep and head in _EXACT_EN:
        out = _EXACT_EN[head] + sep + tail
    for pattern, repl in _PATTERNS_EN:
        out = pattern.sub(repl, out)
    return out
