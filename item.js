/* ==========================================
   SKINPULSE - ITEM DETAIL
   ========================================== */

const params = new URLSearchParams(window.location.search);
const itemId = params.get("id");

let allPriceHistory = [];
let priceChart = null;
let returnsChart = null;
let forecastChart = null;
let currentDays = 7;
let currentForecastDays = 7;

let analyticsRequestId = 0;
let chartRequestId = 0;
let forecastRequestId = 0;

/* ==========================================
   HELPERS
   ========================================== */

// "$111.33", "+0.00%" gibi metinleri sayıya çevirir; çeviremezse NaN döner.
function toNumber(value) {
    if (value === null || value === undefined || value === "") return NaN;
    if (typeof value === "number") return value;
    return Number(String(value).replace(/[^0-9.\-]/g, ""));
}

function formatPrice(value) {
    const number = toNumber(value);

    if (isNaN(number)) {
        return "--";
    }

    return "$" + number.toFixed(2);
}

function formatPercent(value) {
    const number = toNumber(value);

    if (isNaN(number)) {
        return "--";
    }

    const sign = number > 0 ? "+" : "";

    return sign + number.toFixed(2) + "%";
}

function getElement(id) {
    return document.getElementById(id);
}

function setText(id, value) {
    const element = getElement(id);

    if (element) {
        element.textContent = value;
    }
}

function parseDate(value) {
    if (!value) return null;

    const date = new Date(value);

    return isNaN(date.getTime()) ? null : date;
}

function formatDate(value) {
    const date = parseDate(value);

    if (!date) return "--";

    return date.toLocaleDateString(window.I18N ? I18N.locale : "tr-TR", {
        day: "2-digit",
        month: "2-digit"
    });
}

function getSortedHistory(records) {
    return [...records]
        .filter(record =>
            record &&
            record.price !== null &&
            record.price !== undefined &&
            !isNaN(Number(record.price)) &&
            parseDate(record.recorded_at)
        )
        .sort((a, b) =>
            parseDate(a.recorded_at) - parseDate(b.recorded_at)
        );
}

/* ==========================================
   CHART INITIALIZATION
   ========================================== */

function initializeCharts() {
    const priceCanvas = getElement("priceChart");
    const returnsCanvas = getElement("returnsChart");

    if (typeof Chart === "undefined") {
        console.error("Chart.js yüklenemedi.");
        return;
    }

    // PRICE CHART
    if (priceCanvas) {
        priceChart = new Chart(priceCanvas, {
            type: "line",

            data: {
                labels: [],
                datasets: [
                    {
                        label: "Steam Market Price",
                        data: [],
                        borderColor: "#f5c518",
                        backgroundColor: "rgba(245, 197, 24, 0.12)",
                        borderWidth: 2,
                        fill: true,
                        tension: 0.35,
                        pointRadius: 3,
                        pointHoverRadius: 6
                    },
                    {
                        label: "7 Günlük Ort.",
                        data: [],
                        borderColor: "#ffffff",
                        borderWidth: 1.5,
                        borderDash: [6, 5],
                        pointRadius: 0,
                        fill: false,
                        tension: 0.3
                    },
                    {
                        label: "30 Günlük Ort.",
                        data: [],
                        borderColor: "#4aa3ff",
                        borderWidth: 1.5,
                        pointRadius: 0,
                        fill: false,
                        tension: 0.3,
                        spanGaps: true
                    }
                ]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,

                interaction: {
                    intersect: false,
                    mode: "index"
                },

                plugins: {
                    legend: {
                        labels: {
                            color: "#ffffff"
                        }
                    },

                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                return context.dataset.label + ": " +
                                    formatPrice(context.raw);
                            }
                        }
                    }
                },

                scales: {
                    x: {
                        ticks: {
                            color: "#a0a0a0"
                        },
                        grid: {
                            color: "rgba(255,255,255,0.05)"
                        }
                    },

                    y: {
                        ticks: {
                            color: "#a0a0a0",
                            callback: function (value) {
                                return formatPrice(value);
                            }
                        },
                        grid: {
                            color: "rgba(255,255,255,0.05)"
                        }
                    }
                }
            }
        });
    }

    // RETURNS CHART
    if (returnsCanvas) {
        returnsChart = new Chart(returnsCanvas, {
            type: "bar",

            data: {
                labels: [],
                datasets: [
                    {
                        label: "Price Change (%)",
                        data: [],
                        backgroundColor: [],
                        borderRadius: 5
                    }
                ]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,

                plugins: {
                    legend: {
                        labels: {
                            color: "#ffffff"
                        }
                    },

                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                return "%" + Number(context.raw).toFixed(2);
                            }
                        }
                    }
                },

                scales: {
                    x: {
                        ticks: {
                            color: "#a0a0a0"
                        },
                        grid: {
                            display: false
                        }
                    },

                    y: {
                        ticks: {
                            color: "#a0a0a0",
                            callback: value => "%" + value
                        },
                        grid: {
                            color: "rgba(255,255,255,0.05)"
                        }
                    }
                }
            }
        });
    }

    // FORECAST CHART
    const forecastCanvas = getElement("forecastChart");

    if (forecastCanvas) {
        forecastChart = new Chart(forecastCanvas, {
            type: "line",

            data: {
                labels: [],
                datasets: [
                    {
                        label: "Alt tahmin aralığı",
                        data: [],
                        borderColor: "rgba(245, 197, 24, 0)",
                        backgroundColor: "rgba(245, 197, 24, 0)",
                        pointRadius: 0,
                        borderWidth: 0
                    },
                    {
                        label: "Üst tahmin aralığı",
                        data: [],
                        borderColor: "rgba(245, 197, 24, 0)",
                        backgroundColor: "rgba(245, 197, 24, 0.12)",
                        pointRadius: 0,
                        borderWidth: 0,
                        fill: "-1"
                    },
                    {
                        label: "Tahmini fiyat",
                        data: [],
                        borderColor: "#f5c518",
                        backgroundColor: "rgba(245, 197, 24, 0.08)",
                        borderWidth: 2,
                        borderDash: [7, 5],
                        pointRadius: 2,
                        pointHoverRadius: 6,
                        tension: 0.25,
                        fill: false
                    },
                    {
                        label: "Gerçek fiyat (son 60 gün)",
                        data: [],
                        borderColor: "#e9edf2",
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2,
                        fill: false
                    }
                ]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,

                interaction: {
                    intersect: false,
                    mode: "index"
                },

                plugins: {
                    legend: {
                        labels: {
                            color: "#ffffff",
                            filter: function (item) {
                                return item.text !== "Alt tahmin aralığı" &&
                                    item.text !== "Üst tahmin aralığı";
                            }
                        }
                    },

                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                if (context.raw === null || context.raw === undefined) return null;
                                if (context.datasetIndex === 3) {
                                    return "Gerçek fiyat: " + formatPrice(context.raw);
                                }
                                if (context.datasetIndex !== 2) return null;
                                const lower = context.chart.data.datasets[0].data[context.dataIndex];
                                const upper = context.chart.data.datasets[1].data[context.dataIndex];
                                return "Tahmini fiyat: " + formatPrice(context.raw) +
                                    (lower !== upper ? `  (%90 aralık ${formatPrice(lower)} – ${formatPrice(upper)})` : "");
                            }
                        }
                    }
                },

                scales: {
                    x: {
                        ticks: {
                            color: "#a0a0a0"
                        },
                        grid: {
                            color: "rgba(255,255,255,0.05)"
                        }
                    },

                    y: {
                        ticks: {
                            color: "#a0a0a0",
                            callback: function (value) {
                                return formatPrice(value);
                            }
                        },
                        grid: {
                            color: "rgba(255,255,255,0.05)"
                        }
                    }
                }
            }
        });
    }
}

/* ==========================================
   LOAD ITEM DETAILS
   ========================================== */

async function loadItemDetails() {
    try {
        if (!itemId) {
            throw new Error("Ürün ID bulunamadı.");
        }

        const response = await fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}`
        );

        if (!response.ok) {
            throw new Error("Ürün bilgileri alınamadı.");
        }

        let item = await response.json();

        // Listedeki Steam fiyat bilgilerini de al
        try {
            const itemsResponse = await fetch(`${API_URL}/items`);

            if (itemsResponse.ok) {
                const items = await itemsResponse.json();

                const listedItem = items.find(
                    product => String(product.id) === String(itemId)
                );

                if (listedItem) {
                    item = { ...item, ...listedItem };
                }
            }
        } catch (error) {
            console.warn("Ürün listesi alınamadı:", error);
        }

        // Güncel Steam fiyatını ayrıca kontrol et
        try {
            const steamData = await fetchSteamPriceOnce();

            if (steamData) {
                item = { ...item, ...steamData };
            }
        } catch (error) {
            console.warn("Steam fiyatı alınamadı:", error);
        }

        // Ürün adı
        setText("itemName", item.name || "Unknown Item");
        if (item.name) document.title = `${item.name} | SkinPulse`;
        setText(
    "itemWear",
    item.wear ? item.wear + " durumunda" : "STANDARD ITEM"
);

        // Görsel
        const image = getElement("itemImage");

        if (image) {
            const imageUrl = getSkinImage(item);

            if (imageUrl) {
                image.src = imageUrl;
                image.style.display = "";
            }
        }

        // Fiyat
        const currentPrice =
            item.steam_price ??
            item.price;

        setText("itemPrice", formatPrice(currentPrice));

        // Değişim
        setText("itemChange", formatPercent(item.change));

        updatePriceStatus(item);

    } catch (error) {
        console.error("Item details error:", error);
        showItemError(error.message);
    }
}/* ==========================================
   SKIN SPECIFICATIONS
========================================== */

async function loadSkinSpecifications(item) {
    const unavailable = "Unavailable";

    function getName(value) {
        if (!value) return unavailable;

        if (typeof value === "string") {
            return value;
        }

        return value.name || unavailable;
    }

    function getList(values) {
        if (!Array.isArray(values) || values.length === 0) {
            return unavailable;
        }

        return values
            .map(value => getName(value))
            .filter(value => value !== unavailable)
            .join(", ") || unavailable;
    }

    try {
        // Hız: önce sunucudan sadece bu skinin bilgisi (~1 KB). Sunucu
        // cevap veremezse eski yol: tüm katalog (~650 KB) GitHub'dan.
        let skin = null;
        let catalogResponse = null;

        try {
            catalogResponse = await fetch(
                `${API_URL}/catalog/skin?name=${encodeURIComponent(item.name || "")}`
            );
        } catch (error) {
            catalogResponse = null;
        }

        if (catalogResponse && catalogResponse.ok) {
            skin = await catalogResponse.json();
        } else if (!catalogResponse || catalogResponse.status !== 404) {
            const response = await fetch(
                "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"
            );

            if (!response.ok) {
                throw new Error("Skin catalog could not be loaded.");
            }

            const catalog = await response.json();

            skin = catalog.find(entry =>
                entry.name?.toLowerCase() === item.name?.toLowerCase()
            );
        }

        if (!skin) {
            setText("detailFloatRange", unavailable);
            setText("detailRarity", unavailable);
            setText("detailCollections", unavailable);
            setText("detailCases", unavailable);
            setText("detailWears", unavailable);
            setText("detailPaintIndex", unavailable);
            return;
        }

        // Float aralığı
        const minFloat = skin.min_float;
        const maxFloat = skin.max_float;

        const floatRange =
            minFloat != null && maxFloat != null
                ? `${Number(minFloat).toFixed(4)} – ${Number(maxFloat).toFixed(4)}`
                : unavailable;

        setText("detailFloatRange", floatRange);

        // Nadirlik
        setText(
            "detailRarity",
            getName(skin.rarity)
        );

        // Koleksiyon
        setText(
            "detailCollections",
            getList(skin.collections)
        );

        // Kasalar
        setText(
            "detailCases",
            getList(skin.crates)
        );

        // Wear seçenekleri
        setText(
            "detailWears",
            getList(skin.wears)
        );

        // Paint index
        setText(
            "detailPaintIndex",
            skin.paint_index ?? unavailable
        );

    } catch (error) {
        console.error("Skin specifications error:", error);

        [
            "detailFloatRange",
            "detailRarity",
            "detailCollections",
            "detailCases",
            "detailWears",
            "detailPaintIndex"
        ].forEach(id => setText(id, unavailable));
    }
}


/* ==========================================
   MARKET SNAPSHOT
========================================== */

// Hız: sayfa açılırken Steam fiyatı iki yerde lazım (başlık + piyasa
// özeti). Aynı istek iki kez gitmesin; ilk cevabı ikisi de kullanır.
let steamPricePromise = null;

function fetchSteamPriceOnce() {
    if (!steamPricePromise) {
        steamPricePromise = fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}/steam-price`
        )
            .then(response => (response.ok ? response.json() : null))
            .catch(() => null)
            .finally(() => {
                // Sonraki yenilemeler (ör. 15 dk sonra) yeni istek atsın.
                setTimeout(() => { steamPricePromise = null; }, 5000);
            });
    }

    return steamPricePromise;
}

async function loadMarketSnapshot() {
    try {
        const data = await fetchSteamPriceOnce();

        if (!data) {
            throw new Error("Market data could not be loaded.");
        }

        const lowest = data.lowest_price;
        const median = data.median_price;
        const volume = data.volume;

        setText(
            "detailLowestPrice",
            lowest ? formatPrice(
                typeof lowest === "number"
                    ? lowest
                    : parseMarketPrice(lowest)
            ) : "--"
        );

        const medianLabel = document.querySelector("#detailMedianPrice")?.previousElementSibling;
        if (data.source === "skinport_estimate" && data.skinport_price) {
            if (medianLabel) medianLabel.textContent = window.t ? window.t("SKINPORT FİYATI") : "SKINPORT FİYATI";
            setText("detailMedianPrice", formatPrice(Number(data.skinport_price)));
        } else setText(
            "detailMedianPrice",
            median ? formatPrice(
                typeof median === "number"
                    ? median
                    : parseMarketPrice(median)
            ) : "--"
        );

        setText(
            "detailMarketVolume",
            volume ?? "--"
        );

        setText(
            "detailMarketUpdated",
            data.fetched_at
                ? new Date(data.fetched_at).toLocaleString(window.I18N ? I18N.locale : "tr-TR")
                : "--"
        );

        setText(
            "marketSnapshotMessage",
            data.message || "Market data loaded."
        );

    } catch (error) {
        console.error("Market snapshot error:", error);

        setText("detailLowestPrice", "--");
        setText("detailMedianPrice", "--");
        setText("detailMarketVolume", "--");
        setText("detailMarketUpdated", "--");

        setText(
            "marketSnapshotMessage",
            "Steam market statistics are currently unavailable."
        );
    }
}


/* ==========================================
   PRICE PARSER
========================================== */

function parseMarketPrice(value) {
    if (value === null || value === undefined) {
        return NaN;
    }

    if (typeof value === "number") {
        return value;
    }

    const cleaned = String(value)
        .replace(/[^0-9.,]/g, "")
        .replace(/,/g, "");

    return Number(cleaned);
}

/* ==========================================
   PRICE STATUS
   ========================================== */

function updatePriceStatus(item) {
    const T = text => (window.t ? window.t(text) : text);
    const statusElement = getElement("priceStatus");
    const messageElement = getElement("priceMessage");

    if (!statusElement) return;

    // steam-price uç noktasının "source" bilgisi en günceli; yoksa /items durumu.
    const source = item.source || item.price_source || "";
    const status = item.price_status || "";
    let label, cls, message;

    if (source === "skinport_estimate" || status === "skinport") {
        label = "SKİNPORT'TAN";
        cls = "status-live";
        const sp = Number(item.skinport_price);
        message = T("Steam'e ulaşılamadığı için fiyat Skinport'tan hesaplandı ve Steam fiyat düzeyine göre ayarlandı.")
            + (Number.isFinite(sp) && sp > 0 ? ` (Skinport: ${formatPrice(sp)})` : "");
    } else if (source === "steam_cache" || status === "fresh") {
        label = "CANLI STEAM";
        cls = "status-live";
        message = T("Steam Market'ten alınan güncel fiyat.");
    } else {
        label = "ESKİ STEAM VERİSİ";
        cls = "status-warning";
        message = T("Gösterilen fiyat güncel olmayabilir.");
    }

    statusElement.textContent = T(label);
    statusElement.className = cls;
    if (messageElement) messageElement.textContent = message;
}

/* ==========================================
   LOAD PRICE HISTORY
   ========================================== */

async function loadPriceHistory() {
    try {
        const response = await fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}/history`
        );

        if (!response.ok) {
            throw new Error("Fiyat geçmişi alınamadı.");
        }

        const history = await response.json();

        allPriceHistory = getSortedHistory(
            Array.isArray(history) ? history : []
        );

        await changeChart(currentDays);

        // Tahmin geçmişten önce yüklendiyse "Gerçek fiyat (son 60 gün)" çizgisi boş kalıyordu.
        if (lastPredictionResult) {
            try { renderPrediction(lastPredictionResult); } catch (error) { /* tahmin kendi mesajını gösterir */ }
        }

    } catch (error) {
        console.error("Price history error:", error);

        allPriceHistory = [];

        updateLocalStats([]);
        updateChartMessage("Fiyat geçmişi yüklenemedi.");
    }
}

/* ==========================================
   CHANGE CHART PERIOD
   ========================================== */

async function changeChart(days) {
    currentDays = Number(days);

    const requestId = ++chartRequestId;

    const now = new Date();
    const startDate = new Date();

    startDate.setDate(now.getDate() - currentDays);

    const filteredHistory = allPriceHistory.filter(record => {
        const date = parseDate(record.recorded_at);

        return date &&
            date >= startDate &&
            date <= now;
    });

    const labels = filteredHistory.map(record =>
        formatDate(record.recorded_at)
    );

    const prices = filteredHistory.map(record =>
        Number(record.price)
    );

    // Ortalamaları tüm geçmiş üzerinden hesapla ki dönem başında da doğru olsun.
    const allPrices = allPriceHistory.map(record => Number(record.price));
    const offset = allPriceHistory.length - filteredHistory.length;
    const sma7 = calculateMovingAverage(allPrices, 7, true).slice(offset);
    const sma30 = calculateMovingAverage(allPrices, 30, true).slice(offset);

    // Fiyat grafiği
    if (priceChart) {
        const dense = prices.length > 90;
        priceChart.data.labels = labels;
        priceChart.data.datasets[0].data = prices;
        priceChart.data.datasets[0].pointRadius = dense ? 0 : 3;
        priceChart.data.datasets[0].tension = dense ? 0.1 : 0.35;
        priceChart.data.datasets[1].data = sma7;
        priceChart.data.datasets[2].data = sma30;
        // Olay işaretleri (extras.js) için her noktanın tarihi.
        priceChart.$eventDates = filteredHistory.map(record =>
            String(record.recorded_at).slice(0, 10)
        );
        priceChart.update();
    }

    // Getiri grafiği
    updateReturnsChart(filteredHistory);

    // Yerel istatistikler
    updateLocalStats(filteredHistory);

    setText("chartPeriodLabel", `${currentDays} Gün`);
    setText("chartRecordCount", `${filteredHistory.length} kayıt`);

    if (filteredHistory.length === 0) {
        updateChartMessage(
            `${currentDays} günlük dönemde fiyat verisi bulunamadı.`
        );
    } else {
        updateChartMessage("");
    }

    // Eski isteklerin sonuçlarını dikkate alma
    await loadAnalytics(currentDays, requestId);
}

/* ==========================================
   MOVING AVERAGE
   ========================================== */

function calculateMovingAverage(data, period = 3, strict = false) {
    return data.map((value, index) => {
        if (strict && index < period - 1) return null;
        const start = Math.max(0, index - period + 1);
        const section = data.slice(start, index + 1);

        const average =
            section.reduce((sum, price) => sum + price, 0) /
            section.length;

        return Number(average.toFixed(2));
    });
}

/* ==========================================
   RETURNS CHART
   ========================================== */

function updateReturnsChart(history) {
    if (!returnsChart) return;

    const labels = [];
    const returns = [];

    for (let i = 1; i < history.length; i++) {
        const previousPrice = Number(history[i - 1].price);
        const currentPrice = Number(history[i].price);

        if (previousPrice === 0) continue;

        const change =
            ((currentPrice - previousPrice) / previousPrice) * 100;

        labels.push(formatDate(history[i].recorded_at));
        returns.push(Number(change.toFixed(2)));
    }

    returnsChart.data.labels = labels;
    returnsChart.data.datasets[0].data = returns;

    returnsChart.data.datasets[0].backgroundColor = returns.map(
        value => value >= 0
            ? "rgba(46, 204, 113, 0.75)"
            : "rgba(231, 76, 60, 0.75)"
    );

    returnsChart.update();

    if (returns.length === 0) {
        setText("returnsMessage", "Getiri hesaplamak için yeterli veri yok.");
    } else {
        setText("returnsMessage", "");
    }
}

/* ==========================================
   LOCAL STATISTICS
   ========================================== */

function updateLocalStats(history) {
    if (!history || history.length === 0) {
        setText("lowestPrice", "--");
        setText("highestPrice", "--");
        setText("averagePrice", "--");
        setText("firstPrice", "--");
        setText("lastPrice", "--");
        setText("periodChange", "--");
        setText("volatility", "--");
        setText("dataPoints", "0");
        setText("insightPoints", "0");
        setText("priceRange", "--");
        setText("trendDirection", "Veri Yok");
        setText("trendDescription", "Bu dönem için yeterli fiyat verisi bulunamadı.");
        return;
    }

    const prices = history.map(record => Number(record.price));

    const lowest = Math.min(...prices);
    const highest = Math.max(...prices);

    const average =
        prices.reduce((sum, price) => sum + price, 0) /
        prices.length;

    const firstPrice = prices[0];
    const lastPrice = prices[prices.length - 1];

    const change = firstPrice !== 0
        ? ((lastPrice - firstPrice) / firstPrice) * 100
        : 0;

    setText("lowestPrice", formatPrice(lowest));
    setText("highestPrice", formatPrice(highest));
    setText("averagePrice", formatPrice(average));
    setText("firstPrice", formatPrice(firstPrice));
    setText("lastPrice", formatPrice(lastPrice));
    setText("periodChange", formatPercent(change));
    setText("dataPoints", prices.length);
    setText("insightPoints", prices.length);
    setText("priceRange", formatPrice(highest - lowest));

    // Volatilite: fiyat değişimlerinin standart sapması
    if (prices.length > 1 && average !== 0) {
        const variance =
            prices.reduce(
                (sum, price) => sum + Math.pow(price - average, 2),
                0
            ) / prices.length;

        const standardDeviation = Math.sqrt(variance);
        const volatility = (standardDeviation / average) * 100;

        setText("volatility", "%" + volatility.toFixed(2));
    } else {
        setText("volatility", "--");
    }

    updateTrend(change);
}

/* ==========================================
   TREND
   ========================================== */

function updateTrend(change) {
    const direction = getElement("trendDirection");
    const description = getElement("trendDescription");

    if (!direction || !description) return;

    if (change > 2) {
        direction.textContent = "Yükseliş";
        description.textContent =
            "Seçilen dönemde fiyat genel olarak yükseliş gösteriyor.";
    } else if (change < -2) {
        direction.textContent = "Düşüş";
        description.textContent =
            "Seçilen dönemde fiyat genel olarak düşüş gösteriyor.";
    } else {
        direction.textContent = "Yatay";
        description.textContent =
            "Seçilen dönemde belirgin bir fiyat değişimi görülmüyor.";
    }
}

/* ==========================================
   BACKEND ANALYTICS
   ========================================== */

async function loadAnalytics(days, chartId = chartRequestId) {
    const requestId = ++analyticsRequestId;

    try {
        const response = await fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}/analytics?days=${days}`
        );

        if (!response.ok) {
            throw new Error("Analiz verileri alınamadı.");
        }

        const analytics = await response.json();

        // Daha yeni bir dönem isteği geldiyse eski sonucu kullanma
        if (
            requestId !== analyticsRequestId ||
            chartId !== chartRequestId
        ) {
            return;
        }

        // Backend verileri
        if (analytics.lowest_price !== null &&
            analytics.lowest_price !== undefined) {
            setText("lowestPrice", formatPrice(analytics.lowest_price));
        }

        if (analytics.highest_price !== null &&
            analytics.highest_price !== undefined) {
            setText("highestPrice", formatPrice(analytics.highest_price));
        }

        if (analytics.average_price !== null &&
            analytics.average_price !== undefined) {
            setText("averagePrice", formatPrice(analytics.average_price));
        }

        if (analytics.first_price !== null &&
            analytics.first_price !== undefined) {
            setText("firstPrice", formatPrice(analytics.first_price));
        }

        if (analytics.last_price !== null &&
            analytics.last_price !== undefined) {
            setText("lastPrice", formatPrice(analytics.last_price));
        }

        if (analytics.change_percent !== null &&
            analytics.change_percent !== undefined) {
            setText(
                "periodChange",
                formatPercent(analytics.change_percent)
            );

            updateTrend(Number(analytics.change_percent));
        }

        if (analytics.volatility_percent !== null &&
            analytics.volatility_percent !== undefined) {
            setText(
                "volatility",
                "%" + Number(analytics.volatility_percent).toFixed(2)
            );
        }

        if (analytics.data_points !== undefined) {
            setText("dataPoints", analytics.data_points);
            setText("insightPoints", analytics.data_points);
        }

        if (
            analytics.lowest_price !== null &&
            analytics.lowest_price !== undefined &&
            analytics.highest_price !== null &&
            analytics.highest_price !== undefined
        ) {
            const range =
                Number(analytics.highest_price) -
                Number(analytics.lowest_price);

            setText("priceRange", formatPrice(range));
        }

        renderIndicators(analytics);

    } catch (error) {
        console.error("Analytics error:", error);
    }
}

/* ==========================================
   GELİŞMİŞ ANALİZ GÖSTERGELERİ
   ========================================== */

function setSignedText(id, value) {
    const element = getElement(id);
    if (!element) return;

    element.classList.remove("positive", "negative");

    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
        element.textContent = "--";
        return;
    }

    element.textContent = formatPercent(Number(value));
    element.classList.add(Number(value) >= 0 ? "positive" : "negative");
}

function renderIndicators(analytics) {
    const ind = analytics.indicators;
    const quality = analytics.data_quality || {};
    const importButton = getElement("importHistoryButton");

    // Veri kaynağı özeti
    if (quality.has_steam_history) {
        setText(
            "dqSummary",
            `Steam geçmişi: ${quality.history_start} → ${quality.history_end} ` +
            `(${quality.steam_history_points} gün` +
            (quality.live_points ? ` + ${quality.live_points} canlı kayıt)` : ")")
        );
        if (importButton) importButton.hidden = true;
    } else {
        setText(
            "dqSummary",
            `Sadece sitenin kendi kayıtları: ${quality.total_points || 0} gün`
        );
        if (importButton) importButton.hidden = false;
    }

    setText("dqNotes", (quality.notes || []).join(" "));

    if (!ind) {
        [
            "indChange1d", "indChange7d", "indChange30d", "indChange90d",
            "indChange365d", "indSma7", "indSma30", "indSma90", "indRsi",
            "indAnnualVol", "indDrawdown", "indAthAtl", "indVolume",
            "indLiquidity", "indTrendBadge"
        ].forEach(id => setText(id, "--"));
        return;
    }

    setSignedText("indChange1d", ind.change_1d_percent);
    setSignedText("indChange7d", ind.change_7d_percent);
    setSignedText("indChange30d", ind.change_30d_percent);
    setSignedText("indChange90d", ind.change_90d_percent);
    setSignedText("indChange365d", ind.change_365d_percent);

    setText("indSma7", ind.sma_7 != null ? formatPrice(ind.sma_7) : "--");
    setText("indSma30", ind.sma_30 != null ? formatPrice(ind.sma_30) : "--");
    setText("indSma90", ind.sma_90 != null ? formatPrice(ind.sma_90) : "--");

    setText(
        "indVsSma30",
        ind.price_vs_sma30_percent != null
            ? `Fiyat bu ortalamanın ${formatPercent(Math.abs(ind.price_vs_sma30_percent)).replace("+", "")} ${ind.price_vs_sma30_percent >= 0 ? "üstünde" : "altında"}`
            : "Fiyatın 30 günlük ortalamaya uzaklığı"
    );

    if (ind.rsi_14 != null) {
        setText("indRsi", Number(ind.rsi_14).toFixed(1));
        setText(
            "indRsiNote",
            ind.rsi_14 >= 70
                ? "Aşırı alım bölgesi: son yükseliş hızlı, geri çekilme görülebilir"
                : ind.rsi_14 <= 30
                    ? "Aşırı satım bölgesi: son düşüş hızlı, tepki gelebilir"
                    : "Nötr bölge (70 üstü aşırı alım, 30 altı aşırı satım)"
        );
    } else {
        setText("indRsi", "--");
    }

    setText(
        "indAnnualVol",
        ind.annual_volatility_percent != null
            ? "%" + Number(ind.annual_volatility_percent).toFixed(1)
            : "--"
    );

    setText(
        "indDrawdown",
        ind.max_drawdown_percent != null
            ? "-%" + Math.abs(Number(ind.max_drawdown_percent)).toFixed(1)
            : "--"
    );

    setText(
        "indAthAtl",
        `${formatPrice(ind.all_time_high)} / ${formatPrice(ind.all_time_low)}`
    );
    setText(
        "indAthAtlDates",
        `Zirve ${ind.all_time_high_date} · Dip ${ind.all_time_low_date}`
    );

    if (ind.avg_daily_volume_30d != null) {
        setText("indVolume", Number(ind.avg_daily_volume_30d).toFixed(1));
        setText(
            "indVolumeTrend",
            ind.volume_trend_percent != null
                ? `Son 7 gün, 30 günlük ortalamaya göre ${formatPercent(ind.volume_trend_percent)}`
                : "Steam'de günde ortalama satış adedi"
        );
    } else {
        setText("indVolume", "--");
        setText("indVolumeTrend", "Satış adedi için Steam geçmişi gerekli");
    }

    setText("indLiquidity", ind.liquidity || "--");

    const badge = getElement("indTrendBadge");
    if (badge) {
        badge.textContent = "TREND: " + (ind.trend_signal || "--").toLocaleUpperCase("tr-TR");
        badge.classList.remove("up", "down");
        if (ind.trend_signal === "Yükseliş") badge.classList.add("up");
        if (ind.trend_signal === "Düşüş") badge.classList.add("down");
    }
}

async function importSteamHistory() {
    const button = getElement("importHistoryButton");

    if (button) {
        button.disabled = true;
        button.textContent = "AKTARILIYOR...";
    }

    try {
        const response = await fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}/import-history`,
            { method: "POST" }
        );
        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.detail || "Aktarım başarısız.");
        }

        await loadPriceHistory();
        await loadPrediction(currentForecastDays);

        setText("dqNotes", `${result.days} günlük Steam geçmişi aktarıldı.`);

    } catch (error) {
        setText("dqNotes", error.message);
    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = "STEAM GEÇMİŞİNİ AKTAR";
        }
    }
}

/* ==========================================
   PRICE FORECAST
   ========================================== */

async function loadPrediction(forecastDays = 7) {
    currentForecastDays = Number(forecastDays);

    const requestId = ++forecastRequestId;
    const message = getElement("forecastMessage");

    if (message) {
        message.textContent = "Tahmin verileri hesaplanıyor...";
    }

    // Seçili tahmin süresini görsel olarak belirt.
    document.querySelectorAll(".forecast-section .chart-buttons button")
        .forEach(button => {
            button.classList.toggle(
                "active",
                Number(button.getAttribute("onclick").match(/\d+/)?.[0]) === currentForecastDays
            );
        });

    try {
        const response = await fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}/prediction?days=30&forecast_days=${currentForecastDays}&lang=${window.ForecastExplain ? ForecastExplain.lang() : "tr"}`
        );

        const result = await response.json();

        if (!response.ok) {
            throw new Error(
                result.detail || result.message || "Tahmin oluşturulamadı."
            );
        }

        // Daha yeni bir tahmin isteği geldiyse eski sonucu ekrana basma.
        if (requestId !== forecastRequestId) return;

        renderPrediction(result);

        // Tahmin ufku değişince doğruluk tablosu da o ufka göre yenilensin.
        if (allPriceHistory.length) {
            loadPredictionAccuracy();
        }

    } catch (error) {
        if (requestId !== forecastRequestId) return;

        console.error("Prediction error:", error);

        setText("forecastCurrentPrice", "--");
        setText("forecastExpectedPrice", "--");
        setText("forecastChange", "--");
        setText("forecastModel", "--");
        setText("forecastConfidence", "Tahmin aralığı hesaplanamadı");

        if (message) {
            message.textContent = error.message ||
                "Tahmin verileri alınamadı.";
        }

        if (forecastChart) {
            forecastChart.data.labels = [];

            forecastChart.data.datasets.forEach(dataset => {
                dataset.data = [];
            });

            forecastChart.update();
        }
    }
}

let lastPredictionResult = null;

function renderPrediction(result) {
    lastPredictionResult = result;
    const rawPredictions = Array.isArray(result.predictions)
        ? result.predictions
        : [];

    const predictions = rawPredictions.map(point => {
        const predictedPrice = Number(
            point.predicted_price ??
            point.predictedPrice ??
            point.price ??
            point.prediction
        );

        return {
            date: point.date || point.forecast_date || point.recorded_at || "",

            price: predictedPrice,

            lower: Number(
                point.lower_bound ??
                point.lower ??
                point.confidence_lower ??
                predictedPrice
            ),

            upper: Number(
                point.upper_bound ??
                point.upper ??
                point.confidence_upper ??
                predictedPrice
            )
        };
    }).filter(point =>
        Number.isFinite(point.price) &&
        Number.isFinite(point.lower) &&
        Number.isFinite(point.upper)
    );

    const currentPrice = Number(
        result.current_price ??
        result.currentPrice
    );

    if (!Number.isFinite(currentPrice) || predictions.length === 0) {
        throw new Error("Tahmin için yeterli ve geçerli veri bulunamadı.");
    }

    const lastPrediction = predictions[predictions.length - 1];

    const expectedChange = currentPrice !== 0
        ? ((lastPrediction.price - currentPrice) / currentPrice) * 100
        : 0;

    setText("forecastCurrentPrice", formatPrice(currentPrice));
    setText("forecastExpectedPrice", formatPrice(lastPrediction.price));
    setText("forecastChange", formatPercent(expectedChange));
    setText("forecastModel", result.model || "Linear Regression");
    setText("forecastPeriod", `${currentForecastDays} GÜNLÜK TAHMİN`);

    const warning = result.warning ||
        "Tahminler geçmiş fiyat gözlemlerine dayalı istatistiksel tahminlerdir; gelecekteki fiyatları garanti etmez.";

    setText("forecastWarning", warning);

    // "Bu tahmin neye dayanıyor?" paneli (forecast-explain.js)
    if (window.ForecastExplain) {
        ForecastExplain.render("forecastExplain", result.explanation || null);
    }

    const hasConfidenceRange =
        lastPrediction.lower !== lastPrediction.price ||
        lastPrediction.upper !== lastPrediction.price;

    if (hasConfidenceRange) {
        setText(
            "forecastConfidence",
            `Son gün için %90 olasılıkla: ${formatPrice(lastPrediction.lower)} – ${formatPrice(lastPrediction.upper)}`
        );
    } else {
        setText(
            "forecastConfidence",
            "Belirsizlik aralığı sağlanmadı"
        );
    }

    if (forecastChart) {
        // Son 60 günlük gerçek fiyatı tahminin önüne ekle.
        const recent = allPriceHistory.slice(-61, -1);
        const labels = recent.map(record => formatDate(record.recorded_at));
        const actualLine = recent.map(record => Number(record.price));
        const lowerLine = recent.map(() => null);
        const upperLine = recent.map(() => null);
        const predictedLine = recent.map(() => null);

        labels.push("Bugün");
        actualLine.push(currentPrice);
        predictedLine.push(currentPrice);
        lowerLine.push(currentPrice);
        upperLine.push(currentPrice);

        predictions.forEach(point => {
            labels.push(
                formatDate(point.date) !== "--"
                    ? formatDate(point.date)
                    : point.date || `Gün ${labels.length}`
            );

            predictedLine.push(point.price);
            lowerLine.push(point.lower);
            upperLine.push(point.upper);
        });

        forecastChart.data.labels = labels;

        forecastChart.data.datasets[0].data = lowerLine;
        forecastChart.data.datasets[1].data = upperLine;
        forecastChart.data.datasets[2].data = predictedLine;
        forecastChart.data.datasets[3].data = actualLine.concat(
            predictions.map(() => null)
        );

        forecastChart.update();
    }

    renderModelTable(result);

    setText("forecastMessage", "");
}function renderModelTable(result) {
    const wrapper = getElement("forecastModels");
    const body = getElement("forecastModelsBody");
    const backtest = result.backtest;

    if (!wrapper || !body) return;

    if (!backtest || !backtest.success || !backtest.models) {
        wrapper.hidden = true;
        return;
    }

    const rows = Object.entries(backtest.models)
        .sort((a, b) => a[1].mae - b[1].mae)
        .map(([key, metrics]) => {
            const chosen = key === result.model_key;
            const direction = metrics.directional_accuracy_percent == null
                ? "—"
                : "%" + Number(metrics.directional_accuracy_percent).toFixed(0);

            return `<tr class="${chosen ? "chosen" : ""}">
                <td>${chosen ? "▶ " : ""}${metrics.name}</td>
                <td>${formatPrice(metrics.mae)}</td>
                <td>%${Number(metrics.mape_percent).toFixed(2)}</td>
                <td>${direction}</td>
            </tr>`;
        });

    body.innerHTML = rows.join("");
    setText(
        "forecastBacktestInfo",
        `${backtest.test_points} test günü · ${backtest.test_start} → ${backtest.test_end} · ${backtest.horizon} günlük ufuk`
    );
    wrapper.hidden = false;
}

/* ==========================================
   MODEL ACCURACY DASHBOARD
   ========================================== */

async function loadPredictionAccuracy() {
    // Ayrı "Model Accuracy" bölümü kaldırıldı; model hataları tahmin
    // sekmesindeki karşılaştırma tablosunda gösteriliyor.
    if (!getElement("accuracyStatus")) return;

    const button = getElement("accuracyRefresh");
    const status = getElement("accuracyStatus");
    const warning = getElement("accuracyWarning");

    if (button) button.disabled = true;
    if (status) status.textContent = "Backtesting hesaplanıyor...";

    try {
        const response = await fetch(
            `${API_URL}/items/${encodeURIComponent(itemId)}/prediction/accuracy?horizon=${currentForecastDays}`
        );

        const result = await response.json();

        if (!response.ok) {
            throw new Error(
                result.detail || "Backtesting verisi alınamadı."
            );
        }

        if (!result.success) {
            // Veri henüz yeterli değil
            setText("accuracyMAE", "--");
            setText("accuracyMAPE", "--");
            setText("accuracyRMSE", "--");
            setText("accuracyDirection", "--");
            setText("accuracyModelMAE", "--");
            setText("accuracyNaiveMAE", "--");
            setText("accuracyTestPoints", "0");

            if (status) {
                status.textContent = "INSUFFICIENT HISTORICAL DATA";
            }

            if (warning) {
                warning.textContent =
                    `${result.data_points} / ${result.required_points} günlük gözlem mevcut. ` +
                    "Doğruluk metrikleri için daha fazla geçmiş fiyat verisi gerekiyor.";
            }

            return;
        }

        const metrics = result.metrics;

        if (!metrics) {
            throw new Error("Model metrikleri bulunamadı.");
        }

        // Başarıyla hesaplanan metrikler
        setText("accuracyMAE", formatPrice(metrics.mae));
        setText(
            "accuracyMAPE",
            metrics.mape_percent == null
                ? "--"
                : "%" + Number(metrics.mape_percent).toFixed(2)
        );
        setText("accuracyRMSE", formatPrice(metrics.rmse));

        setText(
            "accuracyDirection",
            metrics.directional_accuracy_percent == null
                ? "— (sabit model)"
                : "%" + Number(metrics.directional_accuracy_percent).toFixed(2)
        );

        setText("accuracyModelMAE", formatPrice(metrics.mae));
        setText("accuracyNaiveMAE", formatPrice(metrics.naive_mae));
        setText("accuracyTestPoints", result.test_points);

        if (status) {
            status.textContent =
                "BACKTESTING COMPLETED · " +
                (result.validation_method || "Walk-Forward Validation") +
                " · Seçilen model: " + (result.model || "--");
        }

        if (warning) {
            warning.textContent = metrics.beats_naive_baseline
                ? "Model, son fiyatı tahmin olarak kullanan basit baseline yönteminden daha düşük MAE elde etti. Bu sonuç yalnızca mevcut test dönemini temsil eder."
                : "Model, bu test döneminde basit baseline yönteminden daha iyi sonuç vermedi. Model geliştirme ve daha fazla veri toplama gerekiyor.";
        }

    } catch (error) {
        console.error("Accuracy dashboard error:", error);

        if (status) {
            status.textContent = "ACCURACY DATA UNAVAILABLE";
        }

        if (warning) {
            warning.textContent = error.message;
        }

    } finally {
        if (button) button.disabled = false;
    }
}

/* ==========================================
   CHART MESSAGE
   ========================================== */

function updateChartMessage(message) {
    setText("chartMessage", message);
}

/* ==========================================
   ERROR HANDLING
   ========================================== */

function showItemError(message) {
    console.error(message);

    setText("itemName", "Ürün yüklenemedi");
    setText("priceMessage", message || "Bir hata oluştu.");
}

/* ==========================================
   INITIALIZATION
   ========================================== */

async function initializeItemPage() {
    if (!itemId) {
        showItemError("URL içerisinde ürün ID bulunamadı.");
        return;
    }

    initializeCharts();

    await Promise.all([
    loadItemDetails(),
    loadPriceHistory(),
    loadPrediction(7),
    loadSkinSpecifications(
        await fetch(`${API_URL}/items/${encodeURIComponent(itemId)}`)
            .then(response => response.json())
    ),
    loadMarketSnapshot()
]);

    // Doğruluk tablosu, seçili tahmin ufkuna göre hesaplanır.
    loadPredictionAccuracy();
}

document.addEventListener("DOMContentLoaded", initializeItemPage);