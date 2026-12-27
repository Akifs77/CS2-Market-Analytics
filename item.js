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
let currentForecastDays = 30;   // ana tahmin 30 günlüktür; sinyal de bunu kullanır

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

    // Piyasa sayfasıyla (script.js) aynı biçim: $3,695.51
    return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(number);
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

// Yeni metinler iki dilde burada yazılır; gösterildikleri öğelerde data-no-i18n vardır.
function ipText(tr, en) {
    return window.I18N && I18N.lang === "en" ? en : tr;
}

const IP_DAY = 86400000;

// Kayıt tarihleri UTC gününü gösterir ("2026-12-13T00:00:00+00:00"); yerel saate
// çevrilirse batıdaki ziyaretçi her noktayı bir gün önce görür.
function dayKey(value) {
    const date = value instanceof Date ? value : parseDate(value);
    return date ? date.toISOString().slice(0, 10) : "";
}

function shiftDay(key, days) {
    return new Date(Date.parse(key + "T00:00:00Z") + days * IP_DAY).toISOString().slice(0, 10);
}

function dayDiff(from, to) {
    return Math.round((Date.parse(to + "T00:00:00Z") - Date.parse(from + "T00:00:00Z")) / IP_DAY);
}

function formatDay(key, style = "short") {
    const options = style === "full" ? { day: "numeric", month: "long", year: "numeric" }
        : style === "month" ? { month: "short", year: "numeric" }
            : { day: "numeric", month: "short" };
    return new Date(key + "T00:00:00Z").toLocaleDateString(
        window.I18N ? I18N.locale : "tr-TR", { ...options, timeZone: "UTC" });
}

function percentText(value, digits = 1) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "--";
    const body = Math.abs(n).toFixed(digits);
    return (Number(body) === 0 ? "" : n > 0 ? "+" : "-") + body + "%";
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

// Arka arkaya en az bu kadar gün kayıt yoksa çizgi kesik çizilir: kayıt yokken
// düz çizgi, o günlerde fiyat biliniyormuş gibi görünür.
const IP_GAP_DAYS = 3;

function isLightTheme() {
    return document.documentElement.dataset.theme === "light";
}

// Çizgi renkleri temaya göre okunur (beyaz ortalama çizgisi açık temada görünmüyordu).
function chartColor(name) {
    const light = isLightTheme();
    return {
        price: light ? "#8a6a00" : "#f5c518",
        actual: light ? "#2b3038" : "#e9edf2",
        average7: light ? "#5a6069" : "#c9d0d9",
        average30: light ? "#1f6fc4" : "#4aa3ff",
        band: light ? "rgba(138, 106, 0, 0.16)" : "rgba(245, 197, 24, 0.16)",
        bandEdge: light ? "rgba(138, 106, 0, 0.55)" : "rgba(245, 197, 24, 0.5)",
        up: light ? "#15814e" : "#2ecc71",
        down: light ? "#c4372e" : "#e74c3c",
        surface: light ? "#fbfbf9" : "#15171b"
    }[name];
}

// Kayıt olmayan günlerin üstünden geçen parça kesik çizilir.
const gapSegment = {
    borderDash: context => {
        if (!context.p0.skip && !context.p1.skip) return undefined;
        const data = context.chart.data.datasets[context.datasetIndex].data;
        const empty = index => index >= 0 && index < data.length && data[index] === null;
        let from = context.p0.skip ? context.p0DataIndex : context.p1DataIndex;
        let to = from;
        while (empty(from - 1)) from--;
        while (empty(to + 1)) to++;
        return to - from + 1 >= IP_GAP_DAYS ? [2, 5] : undefined;
    }
};

// Bu skinin aktif alarmları (item-extras.js doldurur). Eksen alarma göre değişmez:
// hedef görünen aralığın dışındaysa çizilmez, grafiğin altında yazılır.
function alarmTargets() {
    return [...new Set((window.SP_ITEM_ALERTS || []).map(alert => Number(alert.target_price)))]
        .filter(target => target > 0).sort((a, b) => b - a);
}

function targetFits(target, scale) {
    return target >= scale.min && target <= scale.max;
}

const alarmLines = {
    id: "ipAlarmLines",
    afterDatasetsDraw(chart) {
        const { ctx, chartArea: area, scales } = chart;
        if (!area || !chart.data.labels.length) return;
        ctx.save();
        ctx.font = "600 12px 'IBM Plex Sans', sans-serif";
        ctx.textBaseline = "middle";
        ctx.textAlign = "left";
        ctx.lineWidth = 1;
        let lastLabel = -Infinity;
        alarmTargets().filter(target => targetFits(target, scales.y)).forEach(target => {
            const y = Math.round(scales.y.getPixelForValue(target)) + 0.5;
            ctx.strokeStyle = chartColor("actual");
            ctx.beginPath();
            ctx.moveTo(area.left, y);
            ctx.lineTo(area.right, y);
            ctx.stroke();

            const labelY = y - area.top < 34 ? y + 11 : y - 11;   // üstte olay rozetleri var
            if (labelY - lastLabel < 16) return;                  // yazılar üst üste binmesin
            lastLabel = labelY;
            const text = ipText("Alarm ", "Alert ") + formatPrice(target);
            ctx.fillStyle = chartColor("surface");
            ctx.fillRect(area.left + 4, labelY - 8, ctx.measureText(text).width + 8, 16);
            ctx.fillStyle = chartColor("actual");
            ctx.fillText(text, area.left + 8, labelY);
        });
        ctx.restore();
    }
};

// Alarm eklenince ya da silinince: veri aynı, yalnız çizgi ve açıklama yenilenir.
function refreshAlarmLines() {
    if (!priceChart || !dailySeries) return;
    priceChart.update("none");
    describePriceChart(periodRecords(currentDays), priceChart.$eventDates || []);
}

function chartAxes(formatTick) {
    return {
        x: {
            ticks: { color: "#a0a0a0", maxTicksLimit: 8, maxRotation: 0, autoSkipPadding: 12 },
            grid: { display: false }
        },
        y: {
            ticks: { color: "#a0a0a0", maxTicksLimit: 7, callback: formatTick },
            grid: { color: "rgba(255,255,255,0.07)" }
        }
    };
}

function chartOptions(formatTick, tooltip) {
    return {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { intersect: false, mode: "index" },
        plugins: { legend: { display: false }, tooltip },
        scales: chartAxes(formatTick)
    };
}

function tooltipTitle(items) {
    const first = items[0];
    const day = first && first.chart.$eventDates && first.chart.$eventDates[first.dataIndex];
    return day ? formatDay(day, "full") : first ? first.label : "";
}

function newChart(canvas, config) {
    const old = Chart.getChart(canvas);
    if (old) old.destroy();
    return new Chart(canvas, config);
}

function initializeCharts() {
    if (typeof Chart === "undefined") {
        console.error("Chart.js yüklenemedi.");
        const text = ipText("Grafik çizilemedi (grafik dosyası yüklenemedi). Sayılar aşağıda.",
            "The chart could not be drawn (the chart file did not load). The numbers are below.");
        ["chartMessage", "returnsMessage", "forecastMessage"].forEach(id => setChartMessage(id, text));
        return;
    }

    const priceCanvas = getElement("priceChart");
    const returnsCanvas = getElement("returnsChart");
    const forecastCanvas = getElement("forecastChart");

    if (priceCanvas) {
        const line = (label, color, extra) => ({
            label, data: [], fill: false, tension: 0, spanGaps: true, segment: gapSegment,
            borderColor: () => chartColor(color), backgroundColor: () => chartColor(color),
            borderWidth: 1.5, pointRadius: 0, ...extra
        });

        priceChart = newChart(priceCanvas, {
            type: "line",
            data: {
                labels: [],
                datasets: [
                    line(ipText("Steam fiyatı", "Steam price"), "price", { borderWidth: 2.25, pointHoverRadius: 6 }),
                    line(ipText("7 günlük ortalama", "7-day average"), "average7", { borderDash: [6, 5] }),
                    line(ipText("30 günlük ortalama", "30-day average"), "average30"),
                    line(ipText("Tahmini (Skinport'tan)", "Estimated (from Skinport)"), "price",
                        { borderWidth: 2, borderDash: [3, 4], spanGaps: false, segment: undefined, pointHoverRadius: 6 })
                ]
            },
            options: chartOptions(value => formatPrice(value), {
                // Tahmin çizgisi komşu gerçek günden başlar; o günün balonunda tahmin yazmasın.
                filter: entry => entry.datasetIndex !== 3 || entry.chart.data.datasets[0].data[entry.dataIndex] === null,
                callbacks: {
                    title: tooltipTitle,
                    label: context => `${context.dataset.label}: ${formatPrice(context.raw)}`
                }
            }),
            plugins: [alarmLines]
        });

        renderChartLegend("priceChartLegend", priceChart);
        makeChartReadable(priceChart);
    }

    if (returnsCanvas) {
        returnsChart = newChart(returnsCanvas, {
            type: "bar",
            data: { labels: [], datasets: [{ label: ipText("Değişim", "Change"), data: [], borderRadius: 2, borderWidth: 1.5 }] },
            options: chartOptions(value => percentText(value, 0), {
                callbacks: {
                    title: tooltipTitle,
                    label: context => {
                        const days = context.chart.$gaps?.[context.dataIndex] || 1;
                        return percentText(context.raw, 2) + (days > 1
                            ? ipText(` (${days} günde, arada kayıt yok)`, ` (over ${days} days, no records between)`) : "");
                    }
                }
            })
        });

        makeChartReadable(returnsChart);
    }

    if (forecastCanvas) {
        const edge = extra => ({
            data: [], pointRadius: 0, pointHoverRadius: 0, borderWidth: 1, tension: 0,
            borderColor: () => chartColor("bandEdge"), backgroundColor: () => chartColor("band"), ...extra
        });

        forecastChart = newChart(forecastCanvas, {
            type: "line",
            data: {
                labels: [],
                datasets: [
                    edge({ label: ipText("Aralığın altı", "Low end"), fill: false }),
                    edge({ label: ipText("Aralığın üstü", "High end"), fill: "-1" }),
                    {
                        label: ipText("Orta tahmin", "Middle estimate"), data: [], fill: false, tension: 0,
                        borderColor: () => chartColor("price"), backgroundColor: () => chartColor("price"),
                        borderWidth: 2, borderDash: [7, 5], pointRadius: 0, pointHoverRadius: 6
                    },
                    {
                        label: ipText("Gerçek fiyat", "Actual price"), data: [], fill: false, tension: 0,
                        spanGaps: true, segment: gapSegment,
                        borderColor: () => chartColor("actual"), backgroundColor: () => chartColor("actual"),
                        borderWidth: 1.75, pointRadius: 0, pointHoverRadius: 5
                    }
                ]
            },
            options: chartOptions(value => formatPrice(value), {
                filter: item => item.raw !== null && item.raw !== undefined && item.datasetIndex >= 2,
                callbacks: {
                    title: tooltipTitle,
                    label: context => {
                        const text = `${context.dataset.label}: ${formatPrice(context.raw)}`;
                        if (context.datasetIndex !== 2) return text;
                        const low = context.chart.data.datasets[0].data[context.dataIndex];
                        const high = context.chart.data.datasets[1].data[context.dataIndex];
                        return low !== high
                            ? [text, ipText("Olası aralık", "Likely range") + `: ${formatPrice(low)} – ${formatPrice(high)}`]
                            : text;
                    }
                }
            })
        });

        makeChartReadable(forecastChart);
    }
}

/* ==========================================
   GRAFİK: AÇIKLAMA DÜĞMELERİ, KLAVYE, MESAJ
   ========================================== */

// Tuval içindeki lejant yerine düğmeler: klavyeyle ve ekran okuyucuyla da kullanılır.
function renderChartLegend(containerId, chart) {
    const box = getElement(containerId);
    if (!box) return;
    box.textContent = "";

    chart.data.datasets.forEach((dataset, index) => {
        const button = document.createElement("button");
        const swatch = document.createElement("i");
        const paint = () => {
            const color = typeof dataset.borderColor === "function" ? dataset.borderColor() : dataset.borderColor;
            swatch.style.borderTop = `3px ${dataset.borderDash ? "dashed" : "solid"} ${color}`;
        };
        paint();
        document.addEventListener("cs2:theme", paint);
        button.type = "button";
        button.setAttribute("aria-pressed", String(chart.isDatasetVisible(index)));
        button.append(swatch, dataset.label);
        button.addEventListener("click", () => {
            const visible = !chart.isDatasetVisible(index);
            chart.setDatasetVisibility(index, visible);
            button.setAttribute("aria-pressed", String(visible));
            chart.update();
        });
        box.appendChild(button);
    });
}

// Tema düğmesi (extras.js) data-theme değiştirir: açıklama renkleri de yenilensin.
new MutationObserver(() => document.dispatchEvent(new CustomEvent("cs2:theme")))
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

// Grafiğe klavyeyle gelinir; sol/sağ ok gün gün gezer, değer ekran okuyucuya da söylenir.
function makeChartReadable(chart) {
    const canvas = chart.canvas;
    canvas.tabIndex = 0;
    canvas.setAttribute("role", "img");
    if (!canvas.dataset.ipReady) {
        canvas.dataset.ipReady = "1";
        const live = document.createElement("p");
        live.className = "ip-sr";
        live.setAttribute("aria-live", "polite");
        live.setAttribute("data-no-i18n", "");
        canvas.insertAdjacentElement("afterend", live);

        const current = () => Chart.getChart(canvas);
        const pointsAt = (c, index) => c.data.datasets
            .map((dataset, datasetIndex) => ({ datasetIndex, index, value: dataset.data[index] }))
            .filter(p => p.value !== null && p.value !== undefined && c.isDatasetVisible(p.datasetIndex));

        const select = (c, index) => {
            const points = index < 0 ? [] : pointsAt(c, index);
            const active = points.map(({ datasetIndex }) => ({ datasetIndex, index }));
            const element = points.length ? c.getDatasetMeta(points[0].datasetIndex).data[index] : null;
            c.setActiveElements(active);
            c.tooltip.setActiveElements(active, element ? { x: element.x, y: element.y } : { x: 0, y: 0 });
            c.update("none");
            c.$keyIndex = index;
            live.textContent = points.length
                ? [].concat(c.tooltip.title || [], (c.tooltip.body || []).flatMap(b => b.lines)).join(", ")
                : "";
        };

        canvas.addEventListener("keydown", event => {
            const c = current();
            if (!c || event.ctrlKey || event.metaKey || event.altKey) return;
            const last = c.data.labels.length - 1;
            const step = { ArrowLeft: -1, ArrowRight: 1, Home: 1, End: -1 }[event.key];
            if (event.key === "Escape") { select(c, -1); return; }
            if (!step || last < 0) return;
            event.preventDefault();
            let index = event.key === "Home" ? 0 : event.key === "End" ? last
                : (c.$keyIndex ?? -1) < 0 ? last : c.$keyIndex + step;
            const direction = (c.$keyIndex ?? -1) < 0 && event.key.startsWith("Arrow") ? -1 : step;
            while (index >= 0 && index <= last && !pointsAt(c, index).length) index += direction;
            if (index >= 0 && index <= last) select(c, index);
        });
        canvas.addEventListener("blur", () => { const c = current(); if (c && (c.$keyIndex ?? -1) >= 0) select(c, -1); });
    }
}

// Yükleniyor / boş / hata yazısı; retry verilirse "Tekrar dene" düğmesiyle.
function setChartMessage(id, text, retry) {
    const box = getElement(id);
    if (!box) return;
    box.setAttribute("data-no-i18n", "");
    box.hidden = !text;
    box.textContent = text || "";
    if (text && retry) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = ipText("Tekrar dene", "Try again");
        button.addEventListener("click", () => retry());
        box.append(" ", button);
    }
}

/* ==========================================
   GÜNLÜK SERİ (takvime göre)
   ========================================== */

let dailySeries = null;

// Kayıtları takvim günlerine yerleştirir. Kayıt olmayan gün null kalır; ortalamalar
// Analiz sekmesiyle aynı yöntemle (son bilinen fiyat taşınarak) hesaplanır.
function buildDailySeries(records) {
    if (!records.length) return null;

    const byDay = new Map(records.map(record => [dayKey(record.recorded_at), Number(record.price)]));
    const first = dayKey(records[0].recorded_at);
    const last = dayKey(records[records.length - 1].recorded_at);
    const today = dayKey(new Date());
    // Son kayıt eskiyse eksen bugüne kadar sürsün: boşluk görünür kalır.
    const end = dayDiff(last, today) > 2 ? today : last;
    const dates = [];
    const prices = [];
    const carried = [];
    let known = null;

    for (let day = first; day <= end; day = shiftDay(day, 1)) {
        const price = byDay.has(day) ? byDay.get(day) : null;
        if (price !== null) known = price;
        dates.push(day);
        prices.push(price);
        carried.push(known);
    }

    const averages = period => calculateMovingAverage(carried, period, true)
        .map((value, index) => (prices[index] === null ? null : value));

    return { dates, prices, sma7: averages(7), sma30: averages(30), last };
}

// Skinport tahminlerini gerçek Steam çizgisinden ayırır. Hesaplar (prices) aynı kalır.
function splitEstimates(records) {
    if (!dailySeries) return;
    const byDay = new Map(records.map(record => [dayKey(record.recorded_at), Number(record.price)]));
    const { dates, prices } = dailySeries;
    const real = dates.map((day, i) => (byDay.has(day) ? null : prices[i]));
    const estimated = dates.map(day => (byDay.has(day) ? byDay.get(day) : null));
    // Yan yana duran gerçek gün ile tahmin günü birleşsin; uzun boşluk boş kalsın.
    dailySeries.estimated = estimated.map((price, i) =>
        price === null && (byDay.has(dates[i - 1]) || byDay.has(dates[i + 1])) ? real[i] : price);
    dailySeries.real = real;
    dailySeries.estimateDays = [...byDay.keys()].sort();
}

// Son kayıt gerçek Steam satışı değil, Skinport'tan tahmin mi?
function lastIsEstimate() {
    return Boolean(dailySeries?.estimateDays?.includes(dailySeries.last));
}

// Dönemin başı: son kayıt tazeyse ondan, eskiyse bugünden geriye sayılır.
function periodStart(days) {
    if (!dailySeries) return "";
    const today = dayKey(new Date());
    const anchor = dayDiff(dailySeries.last, today) <= 10 ? dailySeries.last : today;
    const start = shiftDay(anchor, -days);
    return start > dailySeries.dates[0] ? start : dailySeries.dates[0];
}

function periodRecords(days) {
    if (!dailySeries) return [];
    const start = periodStart(days);
    return allPriceHistory.filter(record => dayKey(record.recorded_at) >= start);
}

// Son kaydın "days" gün öncesine göre değişimi. O güne yakın kayıt yoksa null.
function changeOver(days) {
    if (!dailySeries) return null;
    const { dates, prices, last } = dailySeries;
    const target = dates.indexOf(shiftDay(last, -days));
    if (target < 0) return null;
    const slack = days <= 1 ? 0 : days <= 7 ? 2 : days <= 30 ? 4 : 10;
    for (let i = target; i >= Math.max(0, target - slack); i--) {
        if (prices[i]) return (prices[dates.indexOf(last)] / prices[i] - 1) * 100;
    }
    return null;
}

/* ==========================================
   LOAD ITEM DETAILS
   ========================================== */

function showItemHead(item) {
    setText("itemName", item.name || "Unknown Item");
    if (item.name) document.title = `${item.name} | SkinPulse`;
    setText("itemWear", item.wear ? item.wear + " durumunda" : "STANDARD ITEM");

    const image = getElement("itemImage");
    const url = getSkinImage(item);
    if (!image || !url) return;
    image.style.display = "";
    // Sunucunun verdiği görsel sayfa açılırken konduysa ikinci kez indirme; o yüklenemezse yedeğe geç.
    if (window.SP_EARLY_IMAGE && image.src === window.SP_EARLY_IMAGE && url !== image.src) {
        if (!image.complete) {
            image.addEventListener("error", () => { image.src = url; }, { once: true });
            return;
        }
        if (image.naturalWidth) return;
    }
    if (image.src !== new URL(url, document.baseURI).href) image.src = url;
}

function itemPriceOf(item) {
    return toNumber(item.lowest_price ?? item.steam_price ?? item.price);
}

// Sunucu uykudan yeni uyandıysa güncel fiyat 10-15 saniye sürebiliyor:
// o gelene kadar son kayıtlı fiyat, yaşı belirtilerek gösterilir.
function showLastKnownPrice(item) {
    const price = itemPriceOf(item);
    if (!(price > 0)) return;

    setText("itemPrice", formatPrice(price));
    updatePriceStatus(item);
    if (item.price_is_stale === false) return;   // kayıt zaten güncel

    // Kayıt gerçek fiyat da tahmin de olabilir: "Steam fiyatı" denmez.
    setText("itemPriceLabel", ipText("Son bilinen fiyat", "Last known price"));
    const statusElement = getElement("priceStatus");
    if (statusElement) {
        statusElement.textContent = ipText("Güncelleniyor", "Updating");
        statusElement.className = "status-warning";
    }
    const age = item.price_updated_at ? ` (${ageText(item.price_updated_at)})` : "";
    setText("priceMessage", ipText(`Son kayıtlı fiyat${age}. Güncel fiyat alınıyor.`,
        `Last saved price${age}. Getting the current one.`));
}

async function loadItemDetails() {
    try {
        let item = await window.SP_ITEM;

        if (!item) return;   // "bulunamadı" ekranı gösteriliyor

        showItemHead(item);   // ad ve görsel, yavaş olan canlı fiyatı beklemesin
        showLastKnownPrice(item);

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

        // Fiyat
        const currentPrice = itemPriceOf(item);
        const known = currentPrice > 0;   // 0 "fiyat yok" demektir; "$0.00" gösterme

        setText("itemPrice", known ? formatPrice(currentPrice) : "--");
        livePrice = known ? currentPrice : null;
        refreshStaleForecast();
        updatePriceStatus(item, known);
        window.SP_ITEM_PRICE = known ? currentPrice : null;

    } catch (error) {
        console.error("Item details error:", error);
        setText("priceMessage", ipText("Fiyat bilgisi yüklenemedi.", "The price could not be loaded."));
        window.SP_ITEM_PRICE = null;
    }
    document.dispatchEvent(new CustomEvent("cs2:item-price"));   // alarm formu (item-extras.js)
}

/* ==========================================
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
            volume || "--"
        );

        renderPriceAge(data.fetched_at);

        setText(
            "marketSnapshotMessage",
            data.message || "Market data loaded."
        );

    } catch (error) {
        console.error("Market snapshot error:", error);

        setText("detailLowestPrice", "--");
        setText("detailMedianPrice", "--");
        setText("detailMarketVolume", "--");
        renderPriceAge(null);

        setText(
            "marketSnapshotMessage",
            "Steam market statistics are currently unavailable."
        );
    }
}


/* ==========================================
   BAŞLIK: DEĞİŞİM VE VERİNİN YAŞI
========================================== */

let priceFetchedAt = null;

function setChange(id, value) {
    const element = getElement(id);
    if (!element) return;
    element.classList.remove("positive", "negative");
    element.textContent = value === null ? "--" : percentText(value);
    const wrap = element.closest("[data-ip-change]");
    if (wrap) wrap.hidden = value === null;
    if (value !== null && Math.abs(value) >= 0.05) element.classList.add(value > 0 ? "positive" : "negative");
}

function renderHeroChanges() {
    // items.change elle girilmiş eski bir metindir ("+0%"); değişim geçmişten hesaplanır.
    setChange("itemChange", changeOver(7));
    setChange("itemChange30", changeOver(30));
    setChange("itemChange365", changeOver(365));
}

function ageText(value) {
    const date = parseDate(value);
    if (!date) return "--";
    const minutes = Math.max(0, Math.round((Date.now() - date.getTime()) / 60000));
    if (minutes < 1) return ipText("az önce", "just now");
    const format = new Intl.RelativeTimeFormat(window.I18N ? I18N.locale : "tr-TR", { numeric: "always" });
    if (minutes < 60) return format.format(-minutes, "minute");
    if (minutes < 48 * 60) return format.format(-Math.round(minutes / 60), "hour");
    return format.format(-Math.round(minutes / 1440), "day");
}

function renderPriceAge(fetchedAt) {
    priceFetchedAt = fetchedAt || null;
    const element = getElement("detailMarketUpdated");
    if (!element) return;
    element.textContent = ageText(priceFetchedAt);
    const date = parseDate(priceFetchedAt);
    element.title = date ? date.toLocaleString(window.I18N ? I18N.locale : "tr-TR") : "";
}

setInterval(() => { if (priceFetchedAt) renderPriceAge(priceFetchedAt); }, 60000);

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

function updatePriceStatus(item, known = true) {
    const T = text => (window.t ? window.t(text) : text);
    const statusElement = getElement("priceStatus");
    const estimated = (item.source || item.price_source) === "skinport_estimate" || item.price_status === "skinport";
    setText("itemPriceLabel", estimated
        ? ipText("Tahmini Steam fiyatı", "Estimated Steam price")
        : ipText("Steam fiyatı", "Steam price"));
    const messageElement = getElement("priceMessage");

    if (!statusElement) return;

    // steam-price uç noktasının "source" bilgisi en günceli; yoksa /items durumu.
    const source = item.source || item.price_source || "";
    const status = item.price_status || "";
    let label, cls, message;
    // Canlı istek cevap verdiyse "source" doludur; yoksa listedeki kaydın yaşına bakılır:
    // eski bir kayıt "canlı" diye gösterilmesin.
    const fresh = item.source ? !item.stale : status === "fresh";

    if (!known) {
        statusElement.textContent = ipText("Fiyat yok", "No price");
        statusElement.className = "status-warning";
        setText("priceMessage", ipText("Bu skinin fiyatı şu an alınamıyor. Biraz sonra tekrar bak.",
            "This skin's price is not available right now. Check again shortly."));
        return;
    }

    if (source === "skinport_estimate" || status === "skinport") {
        label = "TAHMİNİ (SKINPORT)";
        cls = "status-warning";
        const sp = Number(item.skinport_price);
        message = T("Steam fiyatı alınamadı. Bu, Skinport verisinden hesaplanan bir tahmindir; gerçek Steam fiyatından farklı olabilir.")
            + (Number.isFinite(sp) && sp > 0 ? ` (Skinport: ${formatPrice(sp)})` : "");
    } else if (fresh && ["steam_live", "steam_cache", ""].includes(source)) {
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

        const sorted = getSortedHistory(Array.isArray(history) ? history : []);
        allPriceHistory = sorted.filter(record => record.in_series !== false);

        dailySeries = buildDailySeries(allPriceHistory);
        splitEstimates(sorted.filter(record => record.source === "estimate"));
        renderHeroChanges();

        // 7 günde çizilecek kadar kayıt yoksa boş grafik yerine ilk dolu dönemi aç.
        await changeChart([currentDays, 30, 90, 365, 9999].find(days => periodRecords(days).length >= 4) || currentDays);

        // Tahmin geçmişten önce yüklendiyse "Gerçek fiyat (son 60 gün)" çizgisi boş kalıyordu.
        if (lastPredictionResult) {
            try { renderPrediction(lastPredictionResult); } catch (error) { /* tahmin kendi mesajını gösterir */ }
        }

    } catch (error) {
        console.error("Price history error:", error);

        allPriceHistory = [];
        dailySeries = null;

        updateLocalStats([]);
        const failed = ipText("Fiyat geçmişi yüklenemedi.", "The price history could not be loaded.");
        setChartMessage("chartMessage", failed, loadPriceHistory);
        setChartMessage("returnsMessage", failed, loadPriceHistory);
    }
}

/* ==========================================
   CHANGE CHART PERIOD
   ========================================== */

async function changeChart(days) {
    currentDays = Number(days);

    const requestId = ++chartRequestId;

    document.querySelectorAll(".chart-buttons [data-days]").forEach(button => {
        const on = Number(button.dataset.days) === currentDays;
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", String(on));
    });

    const records = periodRecords(currentDays);
    const from = dailySeries ? dailySeries.dates.indexOf(periodStart(currentDays)) : 0;
    const part = name => (dailySeries && records.length ? dailySeries[name].slice(from) : []);
    const dates = part("dates");
    const long = dates.length > 400;

    if (priceChart) {
        const datasets = priceChart.data.datasets;
        priceChart.data.labels = dates.map(day => formatDay(day, long ? "month" : "short"));
        datasets[0].data = part("real");
        datasets[0].pointRadius = dates.length > 100 ? 0 : 2.5;
        datasets[1].data = part("sma7");
        datasets[2].data = part("sma30");
        datasets[3].data = part("estimated");
        datasets[3].pointRadius = dates.length > 100 ? 1.5 : 2.5;
        // Bu dönemde tahmin yoksa açıklamada da yer tutmasın.
        const estimateKey = getElement("priceChartLegend")?.children[3];
        if (estimateKey) estimateKey.hidden = !(dailySeries && records.length && dailySeries.estimateDays.some(day => day >= dates[0]));
        // Olay işaretleri (extras.js) için her noktanın tarihi.
        priceChart.$eventDates = dates;
        priceChart.update();
    }

    updateReturnsChart(records);
    updateLocalStats(records);
    describePriceChart(records, dates);

    const all = currentDays >= 9999;
    setText("chartPeriodLabel", all ? ipText("Tüm geçmiş", "Full history") : ipText(`Son ${currentDays} gün`, `Last ${currentDays} days`));
    setText("analysisPeriod", (all ? ipText("Tüm geçmiş", "Full history") : ipText(`Son ${currentDays} gün`, `Last ${currentDays} days`))
        + (dates.length ? ` · ${formatDay(dates[0], "full")} – ${formatDay(dates[dates.length - 1], "full")}` : ""));
    setText("chartRecordCount", ipText(`${records.length} günde kayıt var`, `${records.length} days with records`));

    if (typeof Chart !== "undefined") {
        setChartMessage("chartMessage", records.length ? "" : ipText(
            "Bu dönemde fiyat kaydı yok. Daha uzun bir dönem seç.",
            "No price records in this period. Pick a longer one."));
    }

    // Eski isteklerin sonuçlarını dikkate alma
    await loadAnalytics(currentDays, requestId);
}

// Grafiğin söylediğini yazıyla da ver: ekran okuyucu, küçük ekran ve grafik açılmadığında.
function describePriceChart(records, dates) {
    const canvas = getElement("priceChart");
    if (!records.length) {
        setText("priceChartSummary", "");
        setText("priceChartNote", "");
        if (canvas) canvas.setAttribute("aria-label", ipText("Fiyat grafiği: kayıt yok", "Price chart: no records"));
        return;
    }

    const prices = records.map(record => Number(record.price));
    const low = Math.min(...prices);
    const high = Math.max(...prices);
    const lowDay = formatDay(dayKey(records[prices.indexOf(low)].recorded_at), dates.length > 330 ? "full" : "short");
    const highDay = formatDay(dayKey(records[prices.indexOf(high)].recorded_at), dates.length > 330 ? "full" : "short");
    const first = prices[0];
    const last = prices[prices.length - 1];
    const change = percentText((last / first - 1) * 100);

    const estimatedEnd = lastIsEstimate() ? ipText(", tahmini", ", estimated") : "";
    const summary = records.length === 1 ? ipText(
        `Bu dönemde tek kayıt var: ${formatPrice(last)} (${lowDay}${estimatedEnd}). Değişim hesaplanamaz.`,
        `Only one record in this period: ${formatPrice(last)} (${lowDay}${estimatedEnd}). No change can be calculated.`)
        : ipText(
        `${formatPrice(first)} → ${formatPrice(last)} (${change}${estimatedEnd}). En düşük ${formatPrice(low)} (${lowDay}), en yüksek ${formatPrice(high)} (${highDay}).`,
        `${formatPrice(first)} → ${formatPrice(last)} (${change}${estimatedEnd}). Low ${formatPrice(low)} (${lowDay}), high ${formatPrice(high)} (${highDay}).`);
    setText("priceChartSummary", summary);
    if (canvas) canvas.setAttribute("aria-label", ipText("Fiyat grafiği. ", "Price chart. ") + summary);

    const notes = [];
    const axisStart = priceChart ? priceChart.scales.y.min : 0;
    if (axisStart > 0) notes.push(ipText(`Dikey eksen sıfırdan değil ${formatPrice(axisStart)} değerinden başlar.`,
        `The vertical axis starts at ${formatPrice(axisStart)}, not at zero.`));

    // En uzun kayıtsız bölüm
    let gap = { days: 0 };
    const estimates = dailySeries.estimateDays.filter(day => day >= dates[0]);
    const days = [...new Set([...records.map(record => dayKey(record.recorded_at)), ...estimates])].sort();
    const lastDay = dates[dates.length - 1];
    if (lastDay > days[days.length - 1]) days.push(shiftDay(lastDay, 1));
    for (let i = 1; i < days.length; i++) {
        const missing = dayDiff(days[i - 1], days[i]) - 1;
        if (missing > gap.days) gap = { days: missing, from: shiftDay(days[i - 1], 1), to: shiftDay(days[i], -1) };
    }
    if (gap.days >= IP_GAP_DAYS) notes.push(ipText(
        `Kesik çizgi: kayıt olmayan günler (en uzunu ${formatDay(gap.from)} – ${formatDay(gap.to)}, ${gap.days} gün).`,
        `Dashed line: days without records (longest ${formatDay(gap.from)} – ${formatDay(gap.to)}, ${gap.days} days).`));
    if (estimates.length) notes.push(ipText(
        `Tahmini çizgi: Steam fiyatı alınamayan ${estimates.length} gün, Skinport fiyatından hesaplandı.`,
        `Estimated line: ${estimates.length} ${estimates.length === 1 ? "day" : "days"} without a Steam price, worked out from Skinport.`));
    if (priceChart) {
        const targets = alarmTargets();
        const listed = values => values.map(value => formatPrice(value)).join(", ");
        const drawn = targets.filter(target => targetFits(target, priceChart.scales.y));
        const outside = targets.filter(target => !targetFits(target, priceChart.scales.y));
        if (drawn.length) notes.push(ipText(`Yatay düz çizgi: alarm hedefin (${listed(drawn)}).`,
            `Solid horizontal line: your alert target (${listed(drawn)}).`));
        if (outside.length) notes.push(ipText(`Alarm hedefin (${listed(outside)}) bu grafiğin aralığı dışında, o yüzden çizilmedi.`,
            `Your alert target (${listed(outside)}) is outside this chart's range, so it is not drawn.`));
    }
    setText("priceChartNote", notes.join(" "));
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
    const dates = [];
    const returns = [];
    const gaps = [];

    for (let i = 1; i < history.length; i++) {
        const previousPrice = Number(history[i - 1].price);
        const currentPrice = Number(history[i].price);

        if (previousPrice === 0) continue;

        const day = dayKey(history[i].recorded_at);
        dates.push(day);
        gaps.push(dayDiff(dayKey(history[i - 1].recorded_at), day));
        returns.push(Number((((currentPrice - previousPrice) / previousPrice) * 100).toFixed(2)));
    }

    if (returnsChart) {
        const dataset = returnsChart.data.datasets[0];
        const color = context => chartColor(Number(context.raw) >= 0 ? "up" : "down");
        returnsChart.data.labels = dates.map(day => formatDay(day, dates.length > 330 ? "month" : "short"));
        returnsChart.$eventDates = dates;
        returnsChart.$gaps = gaps;
        dataset.data = returns;
        // Birden çok günü kapsayan değişim içi boş çizilir: günlük değişimle karışmasın.
        dataset.borderColor = color;
        dataset.backgroundColor = context => (gaps[context.dataIndex] > 1 ? "transparent" : color(context));
        dataset.borderWidth = dates.length > 120 ? 0.5 : 1.5;
        returnsChart.update();
    }

    if (typeof Chart !== "undefined") {
        setChartMessage("returnsMessage", returns.length ? "" : ipText(
            "Değişim hesaplamak için en az iki günlük kayıt gerekiyor.",
            "At least two days of records are needed to calculate changes."));
    }

    let summary = "";
    if (returns.length) {
        const best = Math.max(...returns);
        const worst = Math.min(...returns);
        const up = returns.filter(value => value > 0).length;
        const down = returns.filter(value => value < 0).length;
        summary = ipText(
            `${up} gün yukarı, ${down} gün aşağı. En sert yükseliş ${percentText(best)} (${formatDay(dates[returns.indexOf(best)])}), en sert düşüş ${percentText(worst)} (${formatDay(dates[returns.indexOf(worst)])}).`,
            `${up} days up, ${down} days down. Biggest rise ${percentText(best)} (${formatDay(dates[returns.indexOf(best)])}), biggest fall ${percentText(worst)} (${formatDay(dates[returns.indexOf(worst)])}).`)
            + (gaps.some(days => days > 1) ? ipText(" İçi boş çubuk: arada kayıt olmayan günler var.", " Hollow bar: there are days without records in between.") : "");
    }
    setText("returnsSummary", summary);
    getElement("returnsChart")?.setAttribute("aria-label", ipText("Günlük değişim grafiği. ", "Daily change chart. ") + summary);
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
    setText("periodChange", prices.length > 1 ? formatPercent(change) : "--");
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

    if (prices.length > 1) {
        updateTrend(change);
    } else {
        setText("trendDirection", "Veri Yok");
        setText("trendDescription", "Bu dönem için yeterli fiyat verisi bulunamadı.");
    }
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

        // En düşük, en yüksek, değişim vb. updateLocalStats'ta, grafikte çizilen
        // kayıtlardan hesaplanır. Sunucunun dönemi bir gün kaydığı için aynı 30 gün
        // iki sekmede iki farklı değişim gösteriyordu.
        if (analytics.volatility_percent !== null &&
            analytics.volatility_percent !== undefined) {
            setText(
                "volatility",
                "%" + Number(analytics.volatility_percent).toFixed(2)
            );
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
        // Aktarma yalnızca site sahibinin kendi bilgisayarında işe yarar.
        if (importButton) importButton.hidden = !IS_LOCAL_SITE;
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

    // O güne yakın kayıt yoksa sunucu daha eski bir fiyatla karşılaştırıyor (1 gün ile
    // 7 gün aynı sayıyı gösteriyordu); yanlış sayı yerine boş bırak.
    [1, 7, 30, 90, 365].forEach(days => setSignedText(`indChange${days}d`,
        dailySeries && changeOver(days) === null ? null : ind[`change_${days}d_percent`]));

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
    const place = ind.liquidity_source === "skinport" ? "Skinport" : "Steam";
    setText("indLiquidityNote", ipText(`${place}'de ne kadar kolay alınıp satıldığı`, `How easily it is bought and sold on ${place}`)
        .replace("Skinport'de", "Skinport'ta"));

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
        setText("dqNotes", errorText(error));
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

const predictionCache = new Map();

// Tahmin, canlı Steam fiyatı gelmeden hesaplanmış olabilir: aynı sayfada iki ayrı
// "şu anki fiyat" kalmasın diye fiyat farklıysa tahmin bir kez yeniden istenir.
let livePrice = null;
let forecastRefreshed = false;

function refreshStaleForecast() {
    const used = Number(lastPredictionResult && lastPredictionResult.current_price);
    if (forecastRefreshed || !livePrice || !used || Math.abs(used / livePrice - 1) < 0.001) return;
    forecastRefreshed = true;
    predictionCache.clear();
    loadPrediction(currentForecastDays);
}

async function fetchPrediction(days) {
    const cached = predictionCache.get(days);
    if (cached && Date.now() - cached.at < 10 * 60000) return cached.result;

    const response = await fetch(
        `${API_URL}/items/${encodeURIComponent(itemId)}/prediction?days=30&forecast_days=${days}&lang=${ipText("tr", "en")}`
    ).catch(() => null);
    const result = response && response.ok ? await response.json().catch(() => null) : null;

    if (!result) {
        throw new Error(ipText("Tahmin şu an alınamadı.", "The forecast is not available right now."));
    }

    predictionCache.set(days, { at: Date.now(), result });
    return result;
}

async function loadPrediction(forecastDays = 30) {
    currentForecastDays = Number(forecastDays);

    const requestId = ++forecastRequestId;

    if (typeof Chart !== "undefined") {
        setChartMessage("forecastMessage", ipText("Tahmin hesaplanıyor...", "Calculating the forecast..."));
    }

    document.querySelectorAll(".forecast-section .chart-buttons button").forEach(button => {
        const on = Number(button.dataset.forecastDays) === currentForecastDays;
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", String(on));
    });

    try {
        const result = await fetchPrediction(currentForecastDays);

        // Daha yeni bir tahmin isteği geldiyse eski sonucu ekrana basma.
        if (requestId !== forecastRequestId) return;

        renderPrediction(result);
        refreshStaleForecast();

        // Tahmin ufku değişince doğruluk tablosu da o ufka göre yenilensin.
        if (allPriceHistory.length) {
            loadPredictionAccuracy();
        }

    } catch (error) {
        if (requestId !== forecastRequestId) return;

        console.error("Prediction error:", error);
        lastPredictionResult = null;

        ["forecastCurrentPrice", "forecastExpectedPrice", "forecastChange", "forecastModel", "forecastRange"]
            .forEach(id => setText(id, "--"));
        setText("forecastConfidence", "");
        setText("forecastChartSummary", "");
        if (window.ForecastExplain) ForecastExplain.render("forecastExplain", null);
        const models = getElement("forecastModels");
        if (models) models.hidden = true;

        // Yetersiz veri kalıcıdır; bağlantı hatası için tekrar denenebilir.
        const retry = error.noData ? null : () => loadPrediction(currentForecastDays);
        setChartMessage("forecastMessage", errorText(error), retry);
        if (currentForecastDays === 30) renderMainForecast(null, errorText(error));

        if (forecastChart) {
            forecastChart.data.labels = [];
            forecastChart.$eventDates = [];
            forecastChart.data.datasets.forEach(dataset => {
                dataset.data = [];
            });
            forecastChart.update();
        }
    }
}

let lastPredictionResult = null;

// Sunucu cevabından ekranda kullanılan sayılar; sayfadaki bütün tahmin yazıları buradan okur.
function readPrediction(result) {
    const predictions = (Array.isArray(result.predictions) ? result.predictions : []).map(point => {
        const price = Number(point.predicted_price ?? point.price);
        return {
            date: String(point.date || "").slice(0, 10),
            price,
            lower: Number(point.lower_bound ?? price),
            upper: Number(point.upper_bound ?? price)
        };
    }).filter(point => point.date && [point.price, point.lower, point.upper].every(Number.isFinite));
    const current = Number(result.current_price);

    if (result.success === false || !Number.isFinite(current) || !predictions.length) {
        const error = new Error(ipText(
            "Bu skin için tahmin yapılamıyor: yeterli fiyat kaydı yok.",
            "No forecast for this skin: there are not enough price records."));
        error.noData = true;
        throw error;
    }

    const end = predictions[predictions.length - 1];
    const hasRange = end.upper > end.lower;
    return {
        predictions, current, end, hasRange,
        change: current ? (end.price / current - 1) * 100 : 0,
        assessment: window.ForecastExplain
            ? ForecastExplain.assess(result.explanation, {
                low: hasRange ? end.lower : null, high: hasRange ? end.upper : null, dataDepth: result.data_depth
            })
            : null
    };
}

function renderPrediction(result) {
    const view = readPrediction(result);
    const { predictions, current, end, hasRange, change } = view;
    lastPredictionResult = result;

    setText("forecastCurrentPrice", formatPrice(current));
    setText("forecastCurrentLabel", lastIsEstimate()
        ? ipText("Tahmini Steam fiyatı", "Estimated Steam price")
        : ipText("Şu anki Steam fiyatı", "Steam price now"));
    setText("forecastExpectedPrice", formatPrice(end.price));
    setText("forecastChange", percentText(change));
    setText("forecastRange", hasRange
        ? `${formatPrice(end.lower)} – ${formatPrice(end.upper)}`
        : ipText("hesaplanamadı", "not available"));
    setText("forecastModel", result.model ? (window.t ? window.t(result.model) : result.model) : "--");
    setText("forecastPeriod", ipText(`${currentForecastDays} günlük tahmin`, `${currentForecastDays}-day forecast`)
        + (currentForecastDays === 30 ? "" : ipText(" (sayfanın ana tahmini 30 günlüktür)", " (the page's main forecast is the 30-day one)")));
    setText("forecastWarning", result.warning ||
        "Tahminler geçmiş fiyat gözlemlerine dayalı istatistiksel tahminlerdir; gelecekteki fiyatları garanti etmez.");
    setText("forecastConfidence", view.assessment ? view.assessment.text : "");

    // "Bu tahmin neye dayanıyor?" paneli (forecast-explain.js)
    if (window.ForecastExplain) {
        ForecastExplain.render("forecastExplain", result.explanation || null, {
            low: hasRange ? end.lower : null, high: hasRange ? end.upper : null, dataDepth: result.data_depth
        });
    }

    if (forecastChart) {
        // Son 60 günün gerçek fiyatı, takvim günleriyle.
        const base = String(result.last_date || "").slice(0, 10) || shiftDay(predictions[0].date, -1);
        const start = shiftDay(base, -60);
        const known = new Map(allPriceHistory.map(record => [dayKey(record.recorded_at), Number(record.price)]));
        const past = [];
        for (let day = start; day < base; day = shiftDay(day, 1)) past.push(day);
        while (past.length && !known.has(past[0])) past.shift();

        const blank = past.map(() => null);
        const ahead = predictions.map(() => null);
        const dates = [...past, base, ...predictions.map(point => point.date)];
        const sets = forecastChart.data.datasets;

        forecastChart.data.labels = dates.map(day =>
            day === dayKey(new Date()) ? ipText("Bugün", "Today") : formatDay(day));
        forecastChart.$eventDates = dates;
        sets[0].data = hasRange ? [...blank, current, ...predictions.map(point => point.lower)] : [];
        sets[1].data = hasRange ? [...blank, current, ...predictions.map(point => point.upper)] : [];
        sets[2].data = [...blank, current, ...predictions.map(point => point.price)];
        sets[3].data = [...past.map(day => known.get(day) ?? null), current, ...ahead];
        forecastChart.update();
    }

    const summary = ipText(
        `${formatDay(end.date, "full")} için orta tahmin ${formatPrice(end.price)} (${percentText(change)})`,
        `Middle estimate for ${formatDay(end.date, "full")}: ${formatPrice(end.price)} (${percentText(change)})`)
        + (hasRange ? ipText(`, olası aralık ${formatPrice(end.lower)} – ${formatPrice(end.upper)}.`,
            `, likely range ${formatPrice(end.lower)} – ${formatPrice(end.upper)}.`) : ".");
    setText("forecastChartSummary", summary);
    getElement("forecastChart")?.setAttribute("aria-label", ipText("Tahmin grafiği. ", "Forecast chart. ") + summary);

    renderModelTable(result);
    if (currentForecastDays === 30) renderMainForecast(view, "", result);
    if (typeof Chart !== "undefined") setChartMessage("forecastMessage", "");
}

// Genel Bakış'taki tek ana tahmin: önce aralık, sonra orta değer.
function renderMainForecast(view, message, result) {
    const box = getElement("mainForecastBody");
    if (!box) return;
    box.textContent = "";

    const add = (tag, className, text, parent = box) => {
        const node = document.createElement(tag);
        node.className = className;
        if (text) node.textContent = text;
        parent.appendChild(node);
        return node;
    };

    if (!view) {
        add("p", "ip-muted", message);
        return;
    }

    const { current, end, hasRange, change, assessment } = view;
    const flat = result.model_key === "naive";
    const lead = add("div", "ip-fc-lead");
    add("strong", "ip-fc-range", hasRange ? `${formatPrice(end.lower)} – ${formatPrice(end.upper)}` : formatPrice(end.price), lead);
    add("span", "ip-muted", hasRange
        ? ipText(`Orta tahmin ${formatPrice(end.price)}, bugüne göre ${percentText(change)}`,
            `Middle estimate ${formatPrice(end.price)}, ${percentText(change)} from today`)
        : ipText("Aralık hesaplanamadı; bu sayı tek başına güvenilir değil.",
            "No range could be calculated; this number is not reliable on its own."), lead);

    if (hasRange) {
        // Çubuk: aralık, orta tahmin ve bugünkü fiyat aynı ölçekte.
        const min = Math.min(end.lower, current);
        const max = Math.max(end.upper, current);
        const pad = (max - min) * 0.06;
        const at = value => `${((value - min + pad) / (max - min + 2 * pad)) * 100}%`;
        const bar = add("div", "ip-fc-bar");
        bar.setAttribute("aria-hidden", "true");
        const band = add("i", "ip-fc-band", "", bar);
        band.style.left = at(end.lower);
        band.style.right = `calc(100% - ${at(end.upper)})`;
        add("i", "ip-fc-mid", "", bar).style.left = at(end.price);
        add("i", "ip-fc-now", "", bar).style.left = at(current);
        const key = add("div", "ip-fc-key");
        key.setAttribute("aria-hidden", "true");
        add("span", "ip-fc-key-now", ipText(`Bugün ${formatPrice(current)}`, `Today ${formatPrice(current)}`), key);
        add("span", "ip-fc-key-mid", ipText("Orta tahmin", "Middle estimate"), key);
        add("span", "ip-fc-key-band", ipText("Olası aralık", "Likely range"), key);
    }

    if (assessment) add("p", "ip-fc-conf", assessment.text);
    add("p", "ip-muted", (flat
        ? ipText("Hiçbir model “fiyat aynı kalır” varsayımını geçemedi; bu bir yön beklentisi değildir. ",
            "No model beat the “price stays the same” assumption, so this is not a view on direction. ") : "")
        + (lastIsEstimate() ? ipText("Bugünkü fiyat Skinport'tan hesaplanan bir tahmindir. ",
            "Today's price is itself an estimate worked out from Skinport. ") : "")
        + ipText("Kaynak: Steam satış geçmişi. Geçmiş fiyatlardan hesaplanan bir tahmindir, yatırım tavsiyesi değildir.",
            "Source: Steam sales history. An estimate from past prices, not investment advice."));
}

function renderModelTable(result) {
    const wrapper = getElement("forecastModels");
    const body = getElement("forecastModelsBody");
    const backtest = result.backtest;

    if (!wrapper || !body) return;

    // Paneldeki "Denenen tüm modeller" aynı tabloyu daha ayrıntılı veriyor.
    const inPanel = (result.explanation?.model_board || []).length > 0;

    if (!backtest || !backtest.success || !backtest.models || inPanel) {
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
            warning.textContent = errorText(error);
        }

    } finally {
        if (button) button.disabled = false;
    }
}

/* ==========================================
   BULUNAMADI / AÇILAMADI
   ========================================== */

// Skin yoksa boş grafikler yerine arama ve bağlantılar gösterilir.
// itemName'e yazılmaz: kolaylik.js onu "son bakılanlar"a ekliyor.
function showItemProblem(kind) {
    const texts = {
        none: [ipText("Hangi skine bakmak istersin?", "Which skin do you want to see?"),
            ipText("Bu adreste bir skin seçilmemiş. Aşağıdan ara ya da listeden seç.",
                "No skin is selected in this address. Search below or pick one from the list.")],
        missing: [ipText("Bu skin bulunamadı", "This skin was not found"),
            ipText("Bağlantı eski ya da hatalı olabilir. Aşağıdan arayarak doğru sayfayı bulabilirsin.",
                "The link may be old or wrong. Search below to find the right page.")],
        failed: [ipText("Skin bilgisi alınamadı", "The skin could not be loaded"),
            ipText("Sunucuya şu an ulaşılamıyor. Bağlantını kontrol edip tekrar dene.",
                "The server cannot be reached right now. Check your connection and try again.")]
    }[kind];

    document.querySelector(".detail-page")?.classList.add("ip-problem");
    const box = getElement("itemProblem");
    if (!box) return;
    box.hidden = false;
    setText("itemProblemTitle", texts[0]);
    setText("itemProblemText", texts[1]);
    document.title = `${texts[0]} | SkinPulse`;

    const retry = getElement("itemProblemRetry");
    retry.hidden = kind !== "failed";
    retry.onclick = () => location.reload();

    getElement("itemProblemForm").addEventListener("submit", event => {
        event.preventDefault();
        searchSkins(getElement("itemProblemInput").value.trim());
    });
    if (kind !== "failed") loadSuggestions();
}

function skinLink(name, detail, href) {
    const row = document.createElement("li");
    const link = document.createElement("a");
    const title = document.createElement("b");
    const note = document.createElement("span");
    link.href = href;
    title.textContent = name;
    note.textContent = detail;
    link.append(title, note);
    row.appendChild(link);
    return row;
}

function showSkinLinks(heading, rows) {
    setText("itemProblemListTitle", heading);
    getElement("itemProblemList").replaceChildren(...rows);
}

async function searchSkins(query) {
    if (query.length < 2) return;
    try {
        const response = await fetch(`${API_URL}/market/search?limit=8&q=${encodeURIComponent(query)}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const results = (await response.json()).results || [];
        showSkinLinks(results.length
            ? ipText("Arama sonuçları", "Search results")
            : ipText(`“${query}” için sonuç yok`, `No results for “${query}”`),
        results.map(row => skinLink(row.market_hash_name, row.price ? formatPrice(row.price) : "",
            row.tracked_id ? `item.html?id=${Number(row.tracked_id)}`
                : `market.html#skin=${encodeURIComponent(row.market_hash_name)}`)));
    } catch (error) {
        console.error("Search error:", error);
        showSkinLinks(ipText("Arama şu an çalışmıyor. Biraz sonra tekrar dene.", "Search is not working right now. Try again shortly."), []);
    }
}

async function loadSuggestions() {
    try {
        const response = await fetch(`${API_URL}/items`);
        if (!response.ok) return;
        const items = (await response.json()).slice(0, 8);
        if (!items.length || getElement("itemProblemList").children.length) return;
        showSkinLinks(ipText("Detaylı sayfası olan skinler", "Skins with a detail page"), items.map(item =>
            skinLink(item.name + (item.wear ? ` (${item.wear})` : ""), item.price ? formatPrice(item.price) : "",
                `item.html?id=${Number(item.id)}`)));
    } catch (error) { /* arama yine çalışır */ }
}

/* ==========================================
   INITIALIZATION
   ========================================== */

// Sayfanın skini: bulunduysa bilgisi, yoksa null. item-extras.js de bunu bekler.
window.SP_ITEM = (async () => {
    if (!/^[1-9]\d{0,9}$/.test(itemId || "")) return { problem: itemId ? "missing" : "none" };
    try {
        const response = await fetch(`${API_URL}/items/${encodeURIComponent(itemId)}`);
        if (response.status === 404 || response.status === 422) return { problem: "missing" };
        if (!response.ok) return { problem: "failed" };
        return { item: await response.json() };
    } catch (error) {
        return { problem: "failed" };
    }
})().then(async found => {
    if (document.readyState === "loading") {
        await new Promise(resolve => document.addEventListener("DOMContentLoaded", resolve, { once: true }));
    }
    if (found.item) return found.item;
    showItemProblem(found.problem);
    return null;
});

function setupBackLink() {
    // Marketten gelindiyse geri git: kaydırma yeri ve filtreler korunur.
    let fromMarket = false;
    try {
        const from = new URL(document.referrer);
        fromMarket = from.origin === location.origin && from.pathname.endsWith("/market.html");
    } catch (error) { /* doğrudan açılmış */ }
    if (!fromMarket || history.length < 2) return;
    document.querySelectorAll(".back-link").forEach(link => link.addEventListener("click", event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.button) return;
        event.preventDefault();
        history.back();
    }));
}

function translateStaticTexts() {
    // item.html içindeki yeni metinler: Türkçesi sayfada, İngilizcesi data-ip-en'de.
    if (!window.I18N || I18N.lang !== "en") return;
    document.querySelectorAll("[data-ip-en]").forEach(element => {
        element.textContent = element.dataset.ipEn;
    });
}

async function initializeItemPage() {
    translateStaticTexts();
    setupBackLink();

    const item = await window.SP_ITEM;
    if (!item) return;

    initializeCharts();

    await Promise.all([
        loadItemDetails(),
        loadPriceHistory(),
        loadPrediction(currentForecastDays),
        loadSkinSpecifications(item),
        loadMarketSnapshot()
    ]);

    // Doğruluk tablosu, seçili tahmin ufkuna göre hesaplanır.
    loadPredictionAccuracy();
}

document.addEventListener("DOMContentLoaded", initializeItemPage);
