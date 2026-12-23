/* =========================================================
   SKINPULSE · CS2 SKIN MARKET ANALYTICS
   Frontend - script.js
   API: FastAPI / SQLite / Steam Market
========================================================= */

const FAVORITES_KEY = "cs2MarketFavorites";

let allItems = [];
let filteredItems = [];

let comparisonChart = null;
let priceHistoryChart = null;
let predictionChart = null;
let accuracyChart = null;
let directionAccuracyChart = null;

let portfolioDistributionChart = null;
let marketSentimentChart = null;
let assetPerformanceChart = null;

let selectedCatalogItem = null;
let selectedCatalogItemId = null;

let currentMarketFilter = "all";

const CATALOG_API_URL =
    "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json";

let catalogItems = [];
let filteredCatalogItems = [];
let catalogLoadPromise = null;

// Skin görselleri ve API_URL artık config.js içinde.

/* =========================================================
   GENEL YARDIMCI FONKSİYONLAR
========================================================= */

function $(id) {
    return document.getElementById(id);
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;"
    })[char]);
}

function formatPrice(value) {
    if (value === null || value === undefined || value === "") {
        return "N/A";
    }

    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "N/A";
    }

    return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD"
    }).format(number);
}

function formatPercent(value) {
    if (
        value === null ||
        value === undefined ||
        !Number.isFinite(Number(value))
    ) {
        return "N/A";
    }

    const number = Number(value);

    return `${number > 0 ? "+" : ""}${number.toFixed(2)}%`;
}

function parseSteamPrice(value) {
    if (value === null || value === undefined || value === "") {
        return null;
    }

    if (typeof value === "number") {
        return Number.isFinite(value) ? value : null;
    }

    const cleaned = String(value)
        .replace(/[^0-9.,-]/g, "")
        .replace(/,/g, "");

    const parsed = Number(cleaned);

    return Number.isFinite(parsed) ? parsed : null;
}

function getItemPrice(item) {
    if (!item) return null;

    const steamPrice = parseSteamPrice(item.steam_price);

    if (steamPrice !== null && steamPrice > 0) return steamPrice;

    // Steam anlık fiyatı yoksa veritabanındaki son fiyatı göster (kartta "VERİTABANI FİYATI" yazar).
    const dbPrice = Number(item.price);
    return Number.isFinite(dbPrice) && dbPrice > 0 ? dbPrice : null;
}

function getPriceStatus(item) {
    if (!item) return "unknown";

    const validStatuses = [
        "fresh",
        "stale",
        "no_market_data",
        "database",
        "skinport"
    ];

    return validStatuses.includes(item.price_status)
        ? item.price_status
        : "unknown";
}

function getStatusLabel(item) {
    const labels = {
        fresh: "LIVE STEAM",
        stale: "OLD STEAM DATA",
        no_market_data: "NO STEAM PRICE",
        database: "DATABASE PRICE",
        skinport: "ESTIMATED (SKINPORT)",
        unknown: "WAITING FOR DATA"
    };

    return labels[getPriceStatus(item)];
}

// Kart fiyatının yaşı: anlık fiyat yoksa gösterilen kaydın yaşı (data_age_minutes) yazılır.
function itemPriceAge(item) {
    return item.price_age_minutes ?? item.data_age_minutes ?? null;
}

// "Canlı Steam" yalnız gerçekten Steam'den gelen taze fiyat için söylenir.
function priceSourceSummary(items, en) {
    const count = status => items.filter(item => getPriceStatus(item) === status).length;
    const live = count("fresh");
    const estimated = count("skinport");
    const old = items.filter(item => getItemPrice(item) !== null).length - live - estimated;
    return [
        live ? `${live} ${en ? "live Steam" : "canlı Steam"}` : "",
        estimated ? `${estimated} ${en ? "estimated (Skinport)" : "tahmini (Skinport)"}` : "",
        old > 0 ? `${old} ${en ? "outdated" : "eski fiyat"}` : ""
    ].filter(Boolean).join(" · ");
}

function getStatusClass(item) {
    const classes = {
        fresh: "status-fresh",
        stale: "status-stale",
        no_market_data: "status-unavailable",
        database: "status-database",
        skinport: "status-stale",
        unknown: "status-unknown"
    };

    return classes[getPriceStatus(item)];
}

// Fiyatın yaşı: dakika yerine okunur birim. Takip görevi sık çalışır;
// bir günü geçen fiyat gecikmiş sayılır ve öyle yazılır.
const PRICE_LATE_MINUTES = 24 * 60;

function priceAgeText(minutes) {
    const n = Number(minutes);
    if (minutes === null || minutes === undefined || !Number.isFinite(n) || n < 0) {
        return "Update time unavailable";
    }
    if (n < 60) return `Updated ${Math.round(n)} min ago`;
    const en = document.documentElement.lang === "en";
    const hours = Math.round(n / 60);
    if (hours < 24) return en ? `Updated ${hours} h ago` : `${hours} saat önce güncellendi`;
    const days = Math.round(n / 1440);
    return en
        ? `Delayed price: ${days} ${days === 1 ? "day" : "days"} old`
        : `Gecikmiş fiyat: ${days} gün önce`;
}

function setMessage(id, message, type = "info") {
    const element = $(id);

    if (!element) return;

    element.textContent = message;
    element.className = `message ${type}`;
}

function setText(id, value) {
    const element = $(id);

    if (element) {
        element.textContent = value ?? "N/A";
    }
}

function showError(error, fallback = "An error occurred.") {
    console.error(error);
    return error ? errorText(error) : fallback;
}

async function apiRequest(endpoint, options = {}) {
    const response = await fetch(`${API_URL}${endpoint}`, {
        ...options,
        headers: {
            "Content-Type": "application/json",
            ...(options.headers || {})
        }
    });

    let data;

    try {
        data = await response.json();
    } catch {
        data = null;
    }

    if (!response.ok) {
        throw new Error(httpErrorText(response.status, data?.detail));
    }

    return data;
}

/* FAVORITES */

function getFavorites() {
    try {
        const favorites = JSON.parse(
            localStorage.getItem(FAVORITES_KEY) || "[]"
        );

        return Array.isArray(favorites) ? favorites : [];
    } catch {
        return [];
    }
}

function saveFavorites(favorites) {
    try {
        localStorage.setItem(
            FAVORITES_KEY,
            JSON.stringify(favorites)
        );
    } catch (error) {
        console.error("Favorites could not be saved:", error);
    }
}

function isFavorite(itemId) {
    return getFavorites().includes(Number(itemId));
}

function toggleFavorite(itemId) {
    const favorites = getFavorites();
    const id = Number(itemId);

    const index = favorites.indexOf(id);

    if (index >= 0) {
        favorites.splice(index, 1);
    } else {
        favorites.push(id);
    }

    saveFavorites(favorites);
    displayItems();
}
/* =========================================================
   CATALOG ITEM DETAILS
========================================================= */

function openCatalogDetails(index) {
    const item = filteredCatalogItems[index];

    if (!item) return;

    selectedCatalogItem = item;
    selectedCatalogItemId = null;

    const modal = $("catalogDetailModal");
    const wearSelect = $("catalogDetailWear");
    const analysisButton = $("catalogDetailAnalysisButton");

    if (!modal || !wearSelect) return;

    // BASIC INFORMATION
    setText("catalogDetailName", item.name || "Unknown Skin");
    setText("catalogDetailWeapon", item.weapon?.name || "Unknown Weapon");
    setText("catalogDetailRarity", item.rarity?.name || "Unknown Rarity");

    setText(
        "catalogDetailCategory",
        item.category?.name || item.category || "CS2 Skin"
    );

    // FLOAT RANGE
    const minFloat = item.min_float;
    const maxFloat = item.max_float;

    const hasFloat =
        minFloat !== null &&
        minFloat !== undefined &&
        maxFloat !== null &&
        maxFloat !== undefined;

    setText(
        "catalogDetailFloat",
        hasFloat
            ? `FLOAT RANGE: ${Number(minFloat).toFixed(4)} - ${Number(maxFloat).toFixed(4)}`
            : "FLOAT RANGE: Unavailable"
    );

    // PATTERN
    const patternName =
        typeof item.pattern === "string"
            ? item.pattern
            : item.pattern?.name;

    setText(
        "catalogDetailPattern",
        `PATTERN: ${patternName || "Unavailable"}`
    );

    // PAINT INDEX
    setText(
        "catalogDetailPaintIndex",
        item.paint_index !== null && item.paint_index !== undefined
            ? `PAINT INDEX: ${item.paint_index}`
            : "PAINT INDEX: Unavailable"
    );

    // PHASE
    const phase = item.phase ?? item.pattern?.phase;

    setText(
        "catalogDetailPhase",
        `PHASE: ${phase || "Not specified"}`
    );

    // STATTRAK
    setText(
        "catalogDetailStatTrak",
        item.stattrak === true ? "STATTRAK: YES" : "STATTRAK: NO"
    );

    // SOUVENIR
    setText(
        "catalogDetailSouvenir",
        item.souvenir === true ? "SOUVENIR: YES" : "SOUVENIR: NO"
    );

    // RELATED COLLECTIONS
    renderCatalogRelatedItems(
        "catalogDetailCollections",
        item.collections,
        "Collection information unavailable."
    );

    // RELATED CASES
    renderCatalogRelatedItems(
        "catalogDetailCrates",
        item.crates,
        "Case information unavailable."
    );

    setText("catalogDetailMessage", "");

    // IMAGE
    const image = $("catalogDetailImage");

    if (image) {
        image.src = item.image || "";
        image.alt = item.name || "Skin Image";
        image.onerror = () => {
            image.style.display = "none";
        };
        image.style.display = item.image ? "block" : "none";
    }

    // WEAR OPTIONS
    const wears = Array.isArray(item.wears)
        ? item.wears
        : [];

    wearSelect.innerHTML = wears.map(wear => `
        <option value="${escapeHTML(wear.name)}">
            ${escapeHTML(wear.name)}
        </option>
    `).join("");

    if (wears.length === 0) {
        wearSelect.innerHTML = `
            <option value="">No wear data</option>
        `;
    }

    // WATCHLIST BUTTON
    const addButton = $("catalogDetailAddButton");

    if (addButton) {
        addButton.disabled = wears.length === 0;
        addButton.textContent = "ADD TO WATCHLIST";
    }

    // ANALYSIS BUTTON
    if (analysisButton) {
        analysisButton.style.display = "none";
    }

    modal.classList.add("active");
}

function renderCatalogRelatedItems(containerId, items, emptyMessage) {
    const container = $(containerId);

    if (!container) return;

    if (!Array.isArray(items) || items.length === 0) {
        container.innerHTML = `<p>${escapeHTML(emptyMessage)}</p>`;
        return;
    }

    container.innerHTML = items.map(entry => {
        const name = typeof entry === "string"
            ? entry
            : entry?.name || "Unknown";

        const image = typeof entry === "object"
            ? entry?.image
            : "";

        return `
            <div class="catalog-related-card">
                ${image ? `
                    <img
                        src="${escapeHTML(image)}"
                        alt="${escapeHTML(name)}"
                        loading="lazy"
                    >
                ` : ""}
                <span>${escapeHTML(name)}</span>
            </div>
        `;
    }).join("");
}

function closeCatalogDetails() {
    $("catalogDetailModal")?.classList.remove("active");
}

async function addSelectedCatalogItem() {
    if (!selectedCatalogItem) return;

    const wear = $("catalogDetailWear")?.value;
    const button = $("catalogDetailAddButton");

    if (!button) return;

    await saveCatalogItem(
        selectedCatalogItem,
        wear,
        button,
        true
    );
}/* =========================================================
   SEKME SİSTEMİ
========================================================= */

function initializeTabs() {
    const tabButtons = document.querySelectorAll("[data-tab]");

    tabButtons.forEach(button => {
        button.addEventListener("click", () => {
            const selectedTab = button.dataset.tab;

            tabButtons.forEach(tab => {
                tab.classList.remove("active");
            });

            button.classList.add("active");

            document.querySelectorAll(".tab-content").forEach(tab => {
                tab.classList.remove("active");
            });

            const target = $(`tab-${selectedTab}`);

            if (target) {
                target.classList.add("active");
            }

            if (selectedTab === "overview") {
                loadAnalytics();
            }
            if (selectedTab === "compare") {
    ensureCatalogLoaded()
        .then(() => {
            populateCatalogComparisonSelects();
        })
        .catch(error => {
            console.error("Comparison catalog loading error:", error);

            setText(
                "skinComparisonMessage",
                "Skin catalog could not be loaded."
            );
        });
}

            if (selectedTab === "history") {
                populateHistorySelect();
            }

            if (selectedTab === "forecast") {
                populatePredictionSelects();
            }

            if (selectedTab === "alerts") {
                // Alarm kontrolü yeni bildirim üretebilir: geçmiş ondan sonra okunur.
                loadAlerts().then(loadNotificationHistory);
            }

            if (selectedTab === "explorer") {
                loadExplorer();
            }
        });
    });
}


/* =========================================================
   MARKET ITEMS
========================================================= */

async function loadItems() {
    try {
        const data = await apiRequest("/items");

        allItems = Array.isArray(data) ? data : [];
        filteredItems = [...allItems];

        displayItems();

        populateComparisonSelects();
        populateHistorySelect();
        populatePredictionSelects();

        updateExplorerCount();

        loadAnalytics();

        return allItems;

    } catch (error) {
        console.error("Items loading error:", error);

        const container = $("itemContainer");

        if (container) {
            container.innerHTML = `
                <p class="error-message">${escapeHTML(PUBLIC_OFFLINE_TEXT)}</p>
            `;
        }

        return [];
    }
}

function displayItems() {
    const container = $("itemContainer");

    if (!container) return;

    let items = [...filteredItems];

    if (currentMarketFilter === "favorites") {
        items = items.filter(item => isFavorite(item.id));
    }

    if (items.length === 0) {
        container.innerHTML = `
            <div class="empty-state">
                <h3>No skins found</h3>
                <p>Try another search or filter.</p>
            </div>
        `;
        return;
    }

    container.innerHTML = items.map(item => {
        const price = getItemPrice(item);
        const favorite = isFavorite(item.id);

        const change = parseFloat(
            String(item.change || "0").replace("%", "")
        );

        const changeClass =
            change > 0 ? "positive" :
            change < 0 ? "negative" : "neutral";

        return `
            <div class="item-card">

                <div class="item-card-top">
                    <span class="item-status ${getStatusClass(item)}">
                        ${getStatusLabel(item)}
                    </span>

                    <button
                        class="favorite-button ${favorite ? "favorited" : ""}"
                        onclick="toggleFavorite(${Number(item.id)})"
                        title="Toggle favorite"
                    >
                        ${favorite ? "★" : "☆"}
                    </button>
                </div>

                <div class="item-image">
                    <img
                        src="${escapeHTML(getSkinImage(item))}"
                        alt="${escapeHTML(item.name)}"
                        onerror="this.style.display='none'"
                    >
                </div>

                <h3>${escapeHTML(item.name)}</h3>

                <div class="item-price">
                    ${formatPrice(price)}
                </div>

                ${item.change ? `<div class="item-change ${changeClass}">${escapeHTML(item.change)}</div>` : ""}

                <div class="item-meta${Number(itemPriceAge(item)) >= PRICE_LATE_MINUTES ? " is-late" : ""}">
                    ${escapeHTML(priceAgeText(itemPriceAge(item)))}
                </div>

                <a
                    class="item-detail-link"
                    href="item.html?id=${Number(item.id)}"
                >
                    View Details
                </a>

            </div>
        `;
    }).join("");
}

function searchItems() {
    const query = $("searchInput")?.value.trim().toLowerCase() || "";

    filteredItems = allItems.filter(item =>
        String(item.name || "").toLowerCase().includes(query)
    );

    displayItems();
}

function showAllItems() {
    currentMarketFilter = "all";
    filteredItems = [...allItems];
    displayItems();
}

function showFavoriteItems() {
    currentMarketFilter = "favorites";
    filteredItems = [...allItems];
    displayItems();
}/* =========================================================
   OVERVIEW / ANALYTICS
   /analytics/summary  -> KPI kartları (canlı Steam fiyatları)
   /analytics/overview -> dönem bazlı değişim, endeks, sparkline
   (overview yoksa eski /analytics/performance ile çalışır)
========================================================= */

const OVERVIEW_PERIOD_KEY = "cs2OverviewPeriod";
const OVERVIEW_PERIODS = { 7: "7D", 30: "30D", 90: "90D", 365: "1Y", 1095: "3Y" };

const OV_COLORS = {
    yellow: "#f5c518",
    yellowSoft: "rgba(245, 197, 24, 0.14)",
    green: "#19c37d",
    red: "#f0474f",
    gray: "#4a5361",
    text: "#e9edf2",
    muted: "#8a94a3",
    grid: "rgba(255, 255, 255, 0.05)",
    panel: "#11151b",
    // Dağılım grafiği için tema ile uyumlu sıralı palet
    series: ["#f5c518", "#ffd84a", "#e0a800", "#19c37d", "#3fa7ff", "#a78bfa", "#f0474f", "#ff8a3d", "#8a94a3", "#5eead4"]
};

let marketIndexChart = null;
let overviewDays = Number(localStorage.getItem(OVERVIEW_PERIOD_KEY)) || 30;
let overviewData = null;
let overviewSort = { key: "change_percent", dir: "desc" };
let overviewRequestId = 0;

if (!OVERVIEW_PERIODS[overviewDays]) overviewDays = 30;

function ovPeriodLabel() {
    return OVERVIEW_PERIODS[overviewDays] || `${overviewDays}D`;
}

function ovChangeClass(value) {
    const n = Number(value);
    if (!Number.isFinite(n) || Math.abs(n) < 0.005) return "neutral";
    return n > 0 ? "positive" : "negative";
}

function ovCompact(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "N/A";
    return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

function ovShortName(name) {
    return String(name || "").replace(/^★\s*/, "");
}

function ovTooltipDefaults() {
    return {
        backgroundColor: "rgba(10, 12, 16, 0.95)",
        borderColor: "#2f3845",
        borderWidth: 1,
        titleColor: OV_COLORS.text,
        bodyColor: OV_COLORS.text,
        padding: 10,
        cornerRadius: 8,
        displayColors: true,
        boxPadding: 4
    };
}

// Hafif inline SVG sparkline (Chart.js örneği açmadan)
function ovSparkline(points, width = 120, height = 34) {
    const values = (points || []).map(point => Number(point.p)).filter(Number.isFinite);

    if (values.length < 2) {
        return `<svg class="ov-spark" width="${width}" height="${height}"></svg>`;
    }

    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    const pad = 3;

    const coords = values.map((value, index) => {
        const x = (index / (values.length - 1)) * (width - pad * 2) + pad;
        const y = height - pad - ((value - min) / span) * (height - pad * 2);
        return [x.toFixed(1), y.toFixed(1)];
    });

    const up = values[values.length - 1] >= values[0];
    const color = up ? OV_COLORS.green : OV_COLORS.red;
    const line = coords.map(([x, y]) => `${x},${y}`).join(" ");
    const area = `${coords[0][0]},${height} ${line} ${coords[coords.length - 1][0]},${height}`;
    const [lastX, lastY] = coords[coords.length - 1];

    return `
        <svg class="ov-spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none">
            <polygon points="${area}" fill="${color}" opacity="0.10"></polygon>
            <polyline points="${line}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"></polyline>
            <circle cx="${lastX}" cy="${lastY}" r="2.2" fill="${color}"></circle>
        </svg>
    `;
}

function ovItemImage(row) {
    const local = allItems.find(item => Number(item.id) === Number(row.item_id));
    return getSkinImage({ ...(local || {}), name: row.name, image_url: row.image_url || local?.image_url });
}

function ovCurrentPrice(row) {
    return row.listing_price ?? row.price;
}

function ovIsLowLiquidity(row) {
    return row.avg_daily_volume !== null && row.avg_daily_volume !== undefined && row.avg_daily_volume < 1;
}

function ovBadges(row) {
    const badges = [];
    if (row.stale) badges.push(`<span class="ov-badge ov-badge-stale" title="Last sale data: ${escapeHTML(row.last_date)}">OLD DATA</span>`);
    else if (Number(row.data_age_days) >= 3) {
        const en = document.documentElement.lang === "en";
        badges.push(`<span class="ov-badge ov-badge-stale" title="${escapeHTML(row.last_date)}">${Number(row.data_age_days)} ${en ? "DAYS OLD" : "GÜNLÜK FİYAT"}</span>`);
    }
    if (ovIsLowLiquidity(row)) badges.push(`<span class="ov-badge" title="Less than 1 sale per day on average">LOW LIQ.</span>`);
    if (row.partial) badges.push(`<span class="ov-badge" title="History is shorter than the selected period">SHORT HIST.</span>`);
    return badges.join("");
}

/* ---------- Yükleme ---------- */

async function loadAnalytics() {
    const requestId = ++overviewRequestId;

    updateOverviewPeriodUI();

    const [summaryResult, overviewResult] = await Promise.allSettled([
        apiRequest("/analytics/summary"),
        apiRequest(`/analytics/overview?days=${overviewDays}`)
    ]);

    if (requestId !== overviewRequestId) return;

    if (summaryResult.status === "fulfilled") {
        displaySummary(summaryResult.value);
    } else {
        console.error("Summary loading error:", summaryResult.reason);
        ["totalItems", "averagePrice", "mostExpensive", "cheapest"].forEach(id => setText(id, "ERROR"));
    }

    if (overviewResult.status === "fulfilled") {
        overviewData = overviewResult.value;
        renderOverview(overviewData, summaryResult.value);
        return;
    }

    // Backend yeniden başlatılmadıysa /analytics/overview yoktur: eski uç noktaya düş.
    console.warn("Overview endpoint unavailable, falling back:", overviewResult.reason);
    setText("ovDataStatus", "RESTART BACKEND FOR FULL DATA");

    try {
        const performance = await apiRequest("/analytics/performance");
        if (requestId !== overviewRequestId) return;
        const rows = (performance.all_items || []).map(item => ({
            item_id: item.item_id,
            name: item.name,
            price: item.last_price,
            listing_price: null,
            change_percent: item.change_percent,
            sparkline: [{ p: item.first_price }, { p: item.last_price }]
        }));
        overviewData = { items: rows, index: [], breadth: null, stats: {} };
        renderOverview(overviewData, summaryResult.value);
    } catch (error) {
        console.error("Performance loading error:", error);
        setText("topGainers", "Not enough data");
        setText("topLosers", "Not enough data");
    }
}

function setOverviewPeriod(days) {
    if (!OVERVIEW_PERIODS[days] || days === overviewDays) return;
    overviewDays = days;
    localStorage.setItem(OVERVIEW_PERIOD_KEY, String(days));
    loadAnalytics();
}

function updateOverviewPeriodUI() {
    document.querySelectorAll("#overviewPeriod button").forEach(button => {
        button.classList.toggle("active", Number(button.dataset.days) === overviewDays);
    });
    document.querySelectorAll(".ov-period-label").forEach(element => {
        element.textContent = ovPeriodLabel();
    });
}

function initializeOverviewControls() {
    document.querySelectorAll("#overviewPeriod button").forEach(button => {
        button.addEventListener("click", () => setOverviewPeriod(Number(button.dataset.days)));
    });

    document.querySelectorAll("#ovBoard th[data-sort]").forEach(th => {
        th.addEventListener("click", () => {
            const key = th.dataset.sort;
            if (overviewSort.key === key) {
                overviewSort.dir = overviewSort.dir === "desc" ? "asc" : "desc";
            } else {
                overviewSort = { key, dir: key === "name" ? "asc" : "desc" };
            }
            if (overviewData) renderOverviewBoard(overviewData.items || []);
        });
    });
}

/* ---------- KPI ---------- */

function displaySummary(summary) {
    setText("totalItems", summary.total_items ?? 0);
    setText("averagePrice", formatPrice(summary.average_price));

    const exp = $("mostExpensive");
    if (exp) {
        exp.innerHTML = summary.most_expensive
            ? `${formatPrice(summary.most_expensive.price)}<small>${escapeHTML(ovShortName(summary.most_expensive.name))}</small>`
            : "N/A";
    }

    const cheap = $("cheapest");
    if (cheap) {
        cheap.innerHTML = summary.cheapest
            ? `${formatPrice(summary.cheapest.price)}<small>${escapeHTML(ovShortName(summary.cheapest.name))}</small>`
            : "N/A";
    }

    if (summary.priced_items !== undefined) {
        setText("ovTrackedSub", priceSourceSummary(allItems, document.documentElement.lang === "en") || " ");
    }
}

function displayOverviewStats(data) {
    const stats = data.stats || {};
    const breadth = data.breadth;

    setText("ovTotalValue", stats.total_value !== undefined ? formatPrice(stats.total_value) : "N/A");

    const indexEl = $("ovIndexChange");
    if (indexEl) {
        indexEl.textContent = formatPercent(stats.index_change_percent);
        indexEl.className = ovChangeClass(stats.index_change_percent);
    }

    setText(
        "ovIndexSub",
        stats.index_members ? `${stats.index_members} skins · equal-weighted` : "Equal-weighted"
    );

    setText(
        "ovMedianSub",
        stats.median_change_percent !== undefined && stats.median_change_percent !== null
            ? `Median change ${formatPercent(stats.median_change_percent)}`
            : " "
    );

    setText("ovVolume", stats.total_volume ? `${ovCompact(stats.total_volume)} sales` : "N/A");
    setText(
        "ovVolatilitySub",
        stats.average_volatility !== undefined && stats.average_volatility !== null
            ? `Avg. daily volatility ${Number(stats.average_volatility).toFixed(1)}%`
            : " "
    );

    if (breadth) {
        const total = breadth.rising + breadth.falling + breadth.flat;
        const breadthEl = $("ovBreadth");
        if (breadthEl) {
            breadthEl.innerHTML = `<span class="positive">${breadth.rising}▲</span> <span class="ov-breadth-sep">/</span> <span class="negative">${breadth.falling}▼</span>`;
        }
        const bar = $("ovBreadthBar");
        if (bar && total > 0) {
            const [up, flat, down] = bar.children;
            up.style.width = `${(breadth.rising / total) * 100}%`;
            flat.style.width = `${(breadth.flat / total) * 100}%`;
            down.style.width = `${(breadth.falling / total) * 100}%`;
        }
    } else {
        setText("ovBreadth", "N/A");
    }

    const status = $("ovDataStatus");
    if (status && data.end_date) {
        status.textContent = `STEAM DATA · ${data.end_date}`;
    }

    if (stats.stale_items) {
        setText("ovTrackedSub", `${stats.stale_items} with old market data`);
    }
}

/* ---------- Ana render ---------- */

function renderOverview(data, summary) {
    const rows = data.items || [];

    displayOverviewStats(data);
    displaySummaryFallback(rows, summary);
    displayPerformance(rows);
    renderOverviewBoard(rows);

    if (typeof Chart === "undefined") {
        console.warn("Chart.js is not loaded.");
        return;
    }

    renderMarketIndex(data);
    renderMarketSentiment(rows, data.breadth);
    renderPortfolioDistribution(rows);
    renderAssetPerformance(rows);
}

// Steam anlık fiyatı (steam_cache) yoksa — ör. canlı sitede ilk açılışta —
// Hızlı bilgi kartları $0.00 / N/A kalıyordu. Fiyat geçmişindeki son fiyatlarla doldur.
function displaySummaryFallback(rows, summary) {
    if (summary && Number(summary.priced_items) > 0) return;
    const priced = rows
        .map(row => ({ name: row.name, price: Number(ovCurrentPrice(row)), stale: row.stale }))
        .filter(row => Number.isFinite(row.price) && row.price > 0);
    if (!priced.length) return;
    const fresh = priced.filter(row => !row.stale);
    const pool = fresh.length ? fresh : priced;
    const avg = pool.reduce((sum, row) => sum + row.price, 0) / pool.length;
    const top = pool.reduce((a, b) => (b.price > a.price ? b : a));
    const low = pool.reduce((a, b) => (b.price < a.price ? b : a));
    setText("averagePrice", formatPrice(avg));
    const exp = $("mostExpensive");
    if (exp) exp.innerHTML = `${formatPrice(top.price)}<small>${escapeHTML(ovShortName(top.name))}</small>`;
    const cheap = $("cheapest");
    if (cheap) cheap.innerHTML = `${formatPrice(low.price)}<small>${escapeHTML(ovShortName(low.name))}</small>`;
}

// Geriye dönük uyumluluk: eski çağrılar için
function renderOverviewCharts() {
    if (overviewData) renderOverview(overviewData);
}

function displayPerformance(rows) {
    const active = rows.filter(row => !row.stale && Number.isFinite(Number(row.change_percent)));

    const gainers = active
        .filter(row => row.change_percent > 0)
        .sort((a, b) => b.change_percent - a.change_percent)
        .slice(0, 3);

    const losers = active
        .filter(row => row.change_percent < 0)
        .sort((a, b) => a.change_percent - b.change_percent)
        .slice(0, 3);

    renderMoverList("topGainers", gainers, "No rising skins in this period");
    renderMoverList("topLosers", losers, "No falling skins in this period");
}

function renderMoverList(containerId, rows, emptyText) {
    const container = $(containerId);
    if (!container) return;

    if (rows.length === 0) {
        container.innerHTML = `<p class="ov-empty">${escapeHTML(emptyText)}</p>`;
        return;
    }

    container.innerHTML = rows.map((row, index) => `
        <a class="ov-mover" href="item.html?id=${Number(row.item_id)}">
            <span class="ov-rank">${index + 1}</span>
            <span class="ov-thumb">
                <img src="${escapeHTML(ovItemImage(row))}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
            </span>
            <span class="ov-mover-name">
                <strong>${escapeHTML(ovShortName(row.name))}</strong>
                <small>${formatPrice(ovCurrentPrice(row))}${row.wear ? ` · ${escapeHTML(row.wear)}` : ""}</small>
            </span>
            ${ovSparkline(row.sparkline, 96, 30)}
            <span class="ov-chip ${ovChangeClass(row.change_percent)}">${formatPercent(row.change_percent)}</span>
        </a>
    `).join("");
}

/* ---------- Piyasa tablosu ---------- */

function renderOverviewBoard(rows) {
    const body = $("ovBoardBody");
    if (!body) return;

    if (rows.length === 0) {
        body.innerHTML = `<tr><td colspan="8" class="ov-empty">No market data yet.</td></tr>`;
        return;
    }

    const { key, dir } = overviewSort;
    const sign = dir === "asc" ? 1 : -1;

    const valueOf = row => key === "price" ? ovCurrentPrice(row) : row[key];

    const sorted = [...rows].sort((a, b) => {
        const va = valueOf(a);
        const vb = valueOf(b);
        if (key === "name") return sign * String(va).localeCompare(String(vb));
        const na = Number.isFinite(Number(va)) && va !== null ? Number(va) : -Infinity;
        const nb = Number.isFinite(Number(vb)) && vb !== null ? Number(vb) : -Infinity;
        return sign * (na - nb);
    });

    document.querySelectorAll("#ovBoard th[data-sort]").forEach(th => {
        th.classList.toggle("sorted", th.dataset.sort === key);
        th.dataset.dir = th.dataset.sort === key ? dir : "";
    });

    body.innerHTML = sorted.map(row => {
        const price = ovCurrentPrice(row);
        let rangeHTML = "<span class='ov-muted'>—</span>";

        if (Number.isFinite(row.period_low) && Number.isFinite(row.period_high) && row.period_high > row.period_low) {
            const pos = Math.min(100, Math.max(0, ((row.price - row.period_low) / (row.period_high - row.period_low)) * 100));
            rangeHTML = `
                <div class="ov-range" title="Low ${formatPrice(row.period_low)} · High ${formatPrice(row.period_high)}">
                    <span class="ov-range-low">${formatPrice(row.period_low)}</span>
                    <span class="ov-range-track"><span class="ov-range-dot" style="left:${pos.toFixed(1)}%"></span></span>
                    <span class="ov-range-high">${formatPrice(row.period_high)}</span>
                </div>`;
        }

        return `
            <tr class="${row.stale ? "ov-row-stale" : ""}" onclick="location.href='item.html?id=${Number(row.item_id)}'">
                <td>
                    <div class="ov-asset">
                        <span class="ov-thumb"><img src="${escapeHTML(ovItemImage(row))}" alt="" loading="lazy" onerror="this.style.visibility='hidden'"></span>
                        <span>
                            <strong>${escapeHTML(ovShortName(row.name))}</strong>
                            <small>${escapeHTML(row.wear || "")} ${ovBadges(row)}</small>
                        </span>
                    </div>
                </td>
                <td class="num ov-price">${formatPrice(price)}</td>
                <td class="num"><span class="ov-chip ${ovChangeClass(row.change_percent)}">${formatPercent(row.change_percent)}</span></td>
                <td class="ov-col-spark">${ovSparkline(row.sparkline)}</td>
                <td class="ov-col-range">${rangeHTML}</td>
                <td class="num">${row.volatility !== null && row.volatility !== undefined ? `${Number(row.volatility).toFixed(1)}%` : "—"}</td>
                <td class="num">${row.volume !== null && row.volume !== undefined ? ovCompact(row.volume) : "—"}</td>
                <td class="num ${ovChangeClass(row.from_ath_percent)}">${row.from_ath_percent !== undefined && row.from_ath_percent !== null ? formatPercent(row.from_ath_percent) : "—"}</td>
            </tr>
        `;
    }).join("");
}

/* ---------- Grafikler ---------- */

function destroyChart(chart) {
    if (chart) {
        chart.destroy();
    }
}

/* ---------- Takip edilen skin endeksi ----------
   Başlangıç = 100 çizgisine göre iki renkli çizgi + dolgu (üstü yeşil, altı kırmızı),
   zirve/dip işaretleri, son değer etiketi, dikey imleç çizgisi ve özet şeridi.
   Renkler sp-ui.css değişkenlerinden okunur; tema değişince yeniden boyanır. */

function ovxTheme() {
    const css = getComputedStyle(document.documentElement);
    const read = (name, fallback) => css.getPropertyValue(name).trim() || fallback;
    const light = document.documentElement.dataset.theme === "light";
    return {
        light,
        up: read("--t-green", light ? "#15814e" : "#3fb67a"),
        down: read("--t-red", light ? "#c4372e" : "#e5564d"),
        text: read("--t-text", light ? "#16181b" : "#e9e7e2"),
        muted: read("--t-muted", light ? "#5a6069" : "#8f949c"),
        border: read("--t-border", light ? "#d6dadf" : "#2a2f36"),
        panel: read("--t-panel", light ? "#ffffff" : "#1a1d21")
    };
}

function ovxAlpha(color, alpha) {
    const hex = String(color).replace("#", "");
    if (!/^[0-9a-f]{6}$/i.test(hex)) return color;
    const n = parseInt(hex, 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

function ovxDate(day, withYear) {
    const d = new Date(`${day}T00:00:00`);
    const locale = window.I18N ? I18N.locale : "tr-TR";
    return d.toLocaleDateString(locale, withYear
        ? { day: "numeric", month: "short", year: "numeric" }
        : { day: "numeric", month: "short" });
}

function ovxT(text) {
    return typeof window.t === "function" ? window.t(text) : text;
}

// Zirve, dip, en sert düşüş (zirveden dibe), son gün değişimi.
function ovxSummary(points) {
    let hi = 0;
    let lo = 0;
    let peak = 0;
    let ddPeak = 0;
    let ddTrough = 0;
    let maxDrawdown = 0;

    points.forEach((point, i) => {
        if (point.v > points[hi].v) hi = i;
        if (point.v < points[lo].v) lo = i;
        if (point.v > points[peak].v) peak = i;
        const drawdown = (point.v / points[peak].v - 1) * 100;
        if (drawdown < maxDrawdown) {
            maxDrawdown = drawdown;
            ddPeak = peak;
            ddTrough = i;
        }
    });

    const n = points.length;
    const lastDay = n > 1 && points[n - 2].v ? (points[n - 1].v / points[n - 2].v - 1) * 100 : null;
    return { hi, lo, maxDrawdown, ddPeak, ddTrough, lastDay };
}

function ovxRenderStats(points, summary, withYear) {
    const box = $("ovxStats");
    if (!box) return;
    const cell = (label, value, cls, note) => `
        <div class="ovx-stat">
            <dt>${escapeHTML(ovxT(label))}</dt>
            <dd><span class="ovx-num ${cls || ""}">${escapeHTML(value)}</span>${note ? `<small>${escapeHTML(note)}</small>` : ""}</dd>
        </div>`;

    const hi = points[summary.hi];
    const lo = points[summary.lo];
    const dd = summary.maxDrawdown;

    box.innerHTML =
        cell("Dönem tepesi", hi.v.toFixed(2), "", ovxDate(hi.d, withYear)) +
        cell("Dönem dibi", lo.v.toFixed(2), "", ovxDate(lo.d, withYear)) +
        cell("En sert düşüş", dd < -0.005 ? formatPercent(dd) : "—", dd < -0.005 ? "negative" : "",
            dd < -0.005 ? `${ovxDate(points[summary.ddPeak].d, withYear)} → ${ovxDate(points[summary.ddTrough].d, withYear)}` : "") +
        cell("Son gün", summary.lastDay === null ? "—" : formatPercent(summary.lastDay), ovChangeClass(summary.lastDay),
            ovxDate(points[points.length - 1].d, withYear));
    box.hidden = false;
}

// Çizgi rengi: 100'ün üstü yeşil, altı kırmızı (tek çizgide keskin geçiş).
function ovxSplitStroke(chart) {
    const th = chart.$ovx?.th || ovxTheme();
    const { chartArea, scales } = chart;
    if (!chartArea || !scales.y) return th.up;
    const y = scales.y.getPixelForValue(100);
    const f = Math.min(1, Math.max(0, (y - chartArea.top) / ((chartArea.bottom - chartArea.top) || 1)));
    const g = chart.ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
    g.addColorStop(0, th.up);
    g.addColorStop(f, th.up);
    g.addColorStop(f, th.down);
    g.addColorStop(1, th.down);
    return g;
}

const ovxData = new WeakMap();

const ovxPlugin = {
    id: "ovxIndex",
    beforeUpdate(chart) {
        const th = ovxTheme();
        const data = ovxData.get(chart.canvas) || {};
        chart.$ovx = { th, points: data.points || [], summary: data.summary || {} };
        const raw = chart.config.options;
        const ds = chart.config.data.datasets[0];
        ds.fill = {
            target: { value: 100 },
            above: ovxAlpha(th.up, th.light ? 0.12 : 0.14),
            below: ovxAlpha(th.down, th.light ? 0.12 : 0.14)
        };
        ds.pointHoverBorderColor = th.panel;
        Object.assign(raw.plugins.tooltip, {
            backgroundColor: th.panel,
            borderColor: th.border,
            titleColor: th.text,
            bodyColor: th.text,
            footerColor: th.muted
        });
        raw.scales.y.grid.color = th.light ? "rgba(15, 23, 42, 0.07)" : "rgba(255, 255, 255, 0.05)";
        raw.scales.x.border.color = th.border;
    },
    beforeDatasetsDraw(chart) {
        // Başlangıç = 100 çizgisi + doğrudan etiket.
        const { ctx, chartArea: area, scales } = chart;
        const th = chart.$ovx?.th;
        if (!th || !area || !scales.y) return;
        const y = Math.round(scales.y.getPixelForValue(100)) + 0.5;
        if (y < area.top || y > area.bottom) return;
        ctx.save();
        ctx.strokeStyle = ovxAlpha(th.muted, 0.7);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(area.left, y);
        ctx.lineTo(area.right, y);
        ctx.stroke();
        ctx.fillStyle = th.muted;
        ctx.font = "500 11px 'IBM Plex Sans', 'Segoe UI', sans-serif";
        // Sol uçta çizgi hep 100'de başlar; etiket sağda, çizginin hemen üstünde.
        // Dar ekranda eksendeki 100 yeterli.
        if (area.right - area.left >= 480) {
            ctx.textAlign = "right";
            ctx.textBaseline = "bottom";
            ctx.lineWidth = 3;
            ctx.strokeStyle = th.panel;
            ctx.strokeText(ovxT("Başlangıç 100"), area.right - 26, y - 4);
            ctx.fillText(ovxT("Başlangıç 100"), area.right - 26, y - 4);
        }
        ctx.restore();
    },
    afterDatasetsDraw(chart) {
        const { ctx, chartArea: area, scales } = chart;
        const st = chart.$ovx;
        const meta = chart.getDatasetMeta(0);
        if (!st || !area || !meta?.data?.length || !st.points.length) return;
        const th = st.th;
        const values = st.points.map(p => p.v);
        const last = values.length - 1;
        const colorOf = v => (v >= 100 ? th.up : th.down);
        const font = "600 11px 'IBM Plex Sans', 'Segoe UI', sans-serif";

        ctx.save();

        // İmleç: aktif günün dikey çizgisi.
        const active = chart.tooltip?.getActiveElements?.() || [];
        if (active.length) {
            const x = Math.round(active[0].element.x) + 0.5;
            ctx.strokeStyle = ovxAlpha(th.muted, 0.55);
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(x, area.top);
            ctx.lineTo(x, area.bottom);
            ctx.stroke();
        }

        // Zirve / dip işaretleri (son nokta zaten etiketli).
        const mark = (i, above, label) => {
            const pt = meta.data[i];
            if (!pt || i === last) return;
            ctx.fillStyle = th.panel;
            ctx.strokeStyle = colorOf(values[i]);
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, 3.5, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
            ctx.font = font;
            const text = `${ovxT(label)} ${values[i].toFixed(1)}`;
            const w = ctx.measureText(text).width;
            const tx = Math.min(Math.max(pt.x, area.left + w / 2 + 2), area.right - w / 2 - 2);
            const ty = above ? Math.max(pt.y - 9, area.top + 10) : Math.min(pt.y + 9, area.bottom - 10);
            ctx.textAlign = "center";
            ctx.textBaseline = above ? "bottom" : "top";
            ctx.lineWidth = 3;
            ctx.strokeStyle = th.panel;
            ctx.strokeText(text, tx, ty);
            ctx.fillStyle = th.text;
            ctx.fillText(text, tx, ty);
        };
        if (values[st.summary.hi] > 100.05) mark(st.summary.hi, true, "Tepe");
        if (values[st.summary.lo] < 99.95) mark(st.summary.lo, false, "Dip");

        // Son nokta + sağ eksende değer etiketi.
        const lp = meta.data[last];
        if (lp) {
            const c = colorOf(values[last]);
            ctx.fillStyle = ovxAlpha(c, 0.22);
            ctx.beginPath();
            ctx.arc(lp.x, lp.y, 7, 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = c;
            ctx.beginPath();
            ctx.arc(lp.x, lp.y, 3.5, 0, Math.PI * 2);
            ctx.fill();

            const text = values[last].toFixed(2);
            ctx.font = font;
            const w = ctx.measureText(text).width + 10;
            const h = 18;
            const x = area.right + 4;
            const y = Math.min(Math.max(lp.y - h / 2, area.top), area.bottom - h);
            ctx.fillStyle = c;
            ctx.beginPath();
            if (ctx.roundRect) ctx.roundRect(x, y, w, h, 3); else ctx.rect(x, y, w, h);
            ctx.fill();
            ctx.fillStyle = th.light ? "#ffffff" : "#0e1013";
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ctx.fillText(text, x + 5, y + h / 2 + 0.5);
        }

        ctx.restore();
    }
};

function renderMarketIndex(data) {
    const canvas = $("marketIndexChart");
    if (!canvas) return;

    destroyChart(marketIndexChart);
    marketIndexChart = null;

    const points = (data.index || []).filter(p => Number.isFinite(Number(p.v)));
    const badge = $("ovIndexBadge");
    const stats = data.stats || {};

    if (points.length < 2) {
        if (badge) badge.textContent = "";
        setText("ovxValue", "—");
        const box = $("ovxStats");
        if (box) { box.hidden = true; box.innerHTML = ""; }
        setText("ovIndexNote", "Index needs the long Steam history (restart the backend after importing).");
        return;
    }

    const withYear = overviewDays > 365;
    const last = points[points.length - 1].v;
    const summary = ovxSummary(points);

    setText("ovxValue", last.toFixed(2));
    if (badge) {
        badge.textContent = formatPercent(last - 100);
        badge.className = `ov-index-badge ov-chip ${ovChangeClass(last - 100)}`;
    }
    const members = stats.index_members && window.I18N
        ? I18N.f("{n} skin · eşit ağırlıklı", { n: stats.index_members })
        : "";
    setText("ovxSub", [members, ovxT(ovPeriodLabel()), ovxT("Başlangıç = 100")].filter(Boolean).join(" · "));
    ovxRenderStats(points, summary, withYear);

    canvas.setAttribute("aria-label", `${ovxT("Takip edilen skin endeksi")}: ${ovxDate(points[0].d, true)} → ${ovxDate(points[points.length - 1].d, true)}, 100 → ${last.toFixed(2)} (${formatPercent(last - 100)}). ${ovxT("Dönem tepesi")} ${points[summary.hi].v.toFixed(2)}, ${ovxT("Dönem dibi")} ${points[summary.lo].v.toFixed(2)}.`);

    const labels = points.map(point => point.d);
    const narrow = (canvas.parentElement?.clientWidth || 800) < 560;
    const numFont = { family: "'IBM Plex Sans', 'Segoe UI', sans-serif", size: 11, weight: "500" };
    const th = ovxTheme();
    ovxData.set(canvas, { points, summary });

    marketIndexChart = new Chart(canvas, {
        type: "line",
        data: {
            labels,
            datasets: [
                {
                    label: "Index",
                    data: points.map(point => point.v),
                    borderColor: ctx => ovxSplitStroke(ctx.chart),
                    // Kayıt olmayan günler: kesik ve soluk
                    segment: {
                        borderDash: ctx => points[ctx.p1DataIndex]?.carried ? [3, 5] : undefined,
                        borderColor: ctx => points[ctx.p1DataIndex]?.carried ? th.muted : undefined
                    },
                    fill: { target: { value: 100 } },
                    borderWidth: 2,
                    tension: 0.2,
                    cubicInterpolationMode: "monotone",
                    pointRadius: 0,
                    pointHitRadius: 12,
                    pointHoverRadius: 5,
                    pointHoverBorderWidth: 2,
                    pointHoverBackgroundColor: ctx => (Number(ctx.raw) >= 100 ? (ctx.chart.$ovx?.th || th).up : (ctx.chart.$ovx?.th || th).down)
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: { duration: 350 },
            layout: { padding: { top: 6, right: 2 } },
            interaction: { mode: "index", intersect: false },
            plugins: {
                legend: { display: false },
                tooltip: {
                    displayColors: false,
                    padding: { x: 12, y: 10 },
                    cornerRadius: 4,
                    borderWidth: 1,
                    caretSize: 0,
                    titleFont: { weight: "600", size: 12 },
                    bodyFont: { size: 12 },
                    footerFont: { size: 11, weight: "400" },
                    titleMarginBottom: 6,
                    callbacks: {
                        title: items => items.length ? ovxDate(labels[items[0].dataIndex], true) : "",
                        label: context => `${ovxT("Endeks")}  ${context.parsed.y.toFixed(2)}`,
                        afterLabel: context => {
                            const i = context.dataIndex;
                            const lines = [`${ovxT("Başlangıca göre")}  ${formatPercent(context.parsed.y - 100)}`];
                            if (i > 0 && points[i - 1].v) {
                                lines.push(`${ovxT("Önceki güne göre")}  ${formatPercent((points[i].v / points[i - 1].v - 1) * 100)}`);
                            }
                            return lines;
                        }
                    }
                }
            },
            scales: {
                x: {
                    grid: { display: false },
                    border: { color: th.border },
                    ticks: {
                        color: th.muted,
                        font: numFont,
                        autoSkip: true,
                        maxTicksLimit: narrow ? 4 : 7,
                        maxRotation: 0,
                        padding: 6,
                        callback: function (value) {
                            const label = this.getLabelForValue(value);
                            const d = new Date(`${label}T00:00:00`);
                            const locale = window.I18N ? I18N.locale : "tr-TR";
                            return withYear
                                ? d.toLocaleDateString(locale, { month: "short", year: "2-digit" })
                                : d.toLocaleDateString(locale, { month: "short", day: "numeric" });
                        }
                    }
                },
                y: {
                    position: "right",
                    suggestedMin: 100,
                    suggestedMax: 100,
                    grace: "12%",
                    grid: { color: "rgba(255, 255, 255, 0.05)", drawTicks: false },
                    border: { display: false },
                    ticks: {
                        color: th.muted,
                        font: numFont,
                        maxTicksLimit: narrow ? 4 : 6,
                        padding: 8,
                        callback: value => Number(value).toFixed(Math.abs(value % 1) > 0.001 ? 1 : 0)
                    },
                    afterFit: scale => { scale.width = Math.max(scale.width, 54); }
                }
            }
        },
        plugins: [ovxPlugin]
    });

    setText("ovIndexNote", "Each skin starts the period at 100; the line is their geometric average. Skins with old data are left out.");
    const missing = points.filter(point => point.carried).length;
    const note = $("ovIndexNote");
    if (missing && note) {
        const extra = document.createElement("span");
        extra.textContent = " " + (window.I18N ? I18N.f("{n} gün için kayıt yok; kesik çizgi son bilinen değeri taşır.", { n: missing })
            : `${missing} gün için kayıt yok; kesik çizgi son bilinen değeri taşır.`);
        note.appendChild(extra);
    }
}

function renderMarketSentiment(rows, breadth) {
    const canvas = $("marketSentimentChart");
    if (!canvas) return;

    destroyChart(marketSentimentChart);
    marketSentimentChart = null;

    let rising, falling, flat;

    if (breadth) {
        ({ rising, falling, flat } = breadth);
    } else {
        rising = rows.filter(row => Number(row.change_percent) > 0).length;
        falling = rows.filter(row => Number(row.change_percent) < 0).length;
        flat = rows.length - rising - falling;
    }

    const total = rising + falling + flat;
    const center = $("ovSentimentCenter");
    const legend = $("ovSentimentLegend");

    if (total === 0) {
        if (center) center.innerHTML = "";
        if (legend) legend.innerHTML = "";
        return;
    }

    const risingShare = Math.round((rising / total) * 100);

    if (center) {
        center.innerHTML = `<strong class="${risingShare >= 50 ? "positive" : "negative"}">${risingShare}%</strong><small>RISING</small>`;
    }

    if (legend) {
        legend.innerHTML = [
            ["Rising", rising, OV_COLORS.green],
            ["Falling", falling, OV_COLORS.red],
            ["Flat (±0.5%)", flat, OV_COLORS.gray]
        ].map(([label, count, color]) => `
            <span><i style="background:${color}"></i>${label}<b>${count}</b></span>
        `).join("");
    }

    marketSentimentChart = new Chart(canvas, {
        type: "doughnut",
        data: {
            labels: ["Rising", "Falling", "Flat"],
            datasets: [{
                data: [rising, falling, flat],
                backgroundColor: [OV_COLORS.green, OV_COLORS.red, OV_COLORS.gray],
                borderColor: OV_COLORS.panel,
                borderWidth: 3,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: "72%",
            plugins: {
                legend: { display: false },
                tooltip: {
                    ...ovTooltipDefaults(),
                    callbacks: {
                        label: context => `${context.label}: ${context.raw} skins`
                    }
                }
            }
        }
    });
}

function renderPortfolioDistribution(rows) {
    const canvas = $("portfolioDistributionChart");
    if (!canvas) return;

    destroyChart(portfolioDistributionChart);
    portfolioDistributionChart = null;

    let priced = rows
        .map(row => ({ name: ovShortName(row.name), price: Number(ovCurrentPrice(row)) }))
        .filter(row => Number.isFinite(row.price) && row.price > 0);

    // Overview verisi yoksa canlı fiyatlara düş.
    if (priced.length === 0) {
        priced = allItems
            .map(item => ({ name: ovShortName(item.name), price: getItemPrice(item) }))
            .filter(item => item.price !== null && item.price > 0);
    }

    if (priced.length === 0) return;

    priced.sort((a, b) => b.price - a.price);

    const total = priced.reduce((sum, row) => sum + row.price, 0);

    portfolioDistributionChart = new Chart(canvas, {
        type: "doughnut",
        data: {
            labels: priced.map(row => row.name),
            datasets: [{
                data: priced.map(row => row.price),
                backgroundColor: priced.map((_, index) => OV_COLORS.series[index % OV_COLORS.series.length]),
                borderColor: OV_COLORS.panel,
                borderWidth: 3,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: "62%",
            plugins: {
                legend: {
                    position: "right",
                    labels: {
                        color: OV_COLORS.text,
                        boxWidth: 10,
                        boxHeight: 10,
                        usePointStyle: true,
                        pointStyle: "circle",
                        padding: 10,
                        font: { size: 11 },
                        generateLabels: chart => chart.data.labels.map((label, index) => ({
                            text: `${label.length > 22 ? label.slice(0, 21) + "…" : label}  ${((chart.data.datasets[0].data[index] / total) * 100).toFixed(1)}%`,
                            fillStyle: chart.data.datasets[0].backgroundColor[index],
                            strokeStyle: "transparent",
                            fontColor: OV_COLORS.text,
                            hidden: !chart.getDataVisibility(index),
                            index
                        }))
                    },
                    onClick: (event, item, legend) => {
                        legend.chart.toggleDataVisibility(item.index);
                        legend.chart.update();
                    }
                },
                tooltip: {
                    ...ovTooltipDefaults(),
                    callbacks: {
                        label: context => `${context.label}: ${formatPrice(context.raw)} (${((context.raw / total) * 100).toFixed(1)}%)`
                    }
                }
            }
        }
    });
}

function renderAssetPerformance(rows) {
    const canvas = $("assetPerformanceChart");
    if (!canvas) return;

    destroyChart(assetPerformanceChart);
    assetPerformanceChart = null;

    const items = rows
        .filter(row => Number.isFinite(Number(row.change_percent)))
        .map(row => ({ ...row, change_percent: Number(row.change_percent) }))
        .sort((a, b) => b.change_percent - a.change_percent);

    if (items.length === 0) return;

    const wrapper = canvas.parentElement;
    if (wrapper) wrapper.style.height = `${Math.max(240, items.length * 34 + 40)}px`;

    assetPerformanceChart = new Chart(canvas, {
        type: "bar",
        data: {
            labels: items.map(row => ovShortName(row.name)),
            datasets: [{
                label: "Change (%)",
                data: items.map(row => row.change_percent),
                backgroundColor: items.map(row =>
                    row.stale ? "rgba(138, 148, 163, 0.45)" :
                    row.change_percent >= 0 ? "rgba(25, 195, 125, 0.85)" : "rgba(240, 71, 79, 0.85)"
                ),
                borderRadius: 4,
                borderSkipped: false,
                barThickness: 16
            }]
        },
        options: {
            indexAxis: "y",
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    ...ovTooltipDefaults(),
                    callbacks: {
                        label: context => {
                            const row = items[context.dataIndex];
                            return `${formatPercent(context.raw)}${row.stale ? " (old data)" : ""}`;
                        }
                    }
                }
            },
            scales: {
                x: {
                    grid: {
                        color: context => context.tick.value === 0 ? "rgba(245, 197, 24, 0.5)" : OV_COLORS.grid
                    },
                    border: { display: false },
                    ticks: {
                        color: OV_COLORS.muted,
                        callback: value => `${value}%`
                    }
                },
                y: {
                    grid: { display: false },
                    border: { display: false },
                    ticks: { color: OV_COLORS.text, font: { size: 11 } }
                }
            }
        }
    });
}

/* =========================================================
   COMPARISON
========================================================= */

// MARKET ITEM COMPARISON
function populateComparisonSelects() {
    const select1 = $("compareItem1");
    const select2 = $("compareItem2");

    // Artık aramalı seçici var (skin-picker.js); eski <select> yoksa doldurmaya gerek yok.
    if (!select1 || !select2 || select1.tagName !== "SELECT") return;

    const previous1 = select1.value;
    const previous2 = select2.value;

    const options = allItems.map(item => `
        <option value="${Number(item.id)}">
            ${escapeHTML(item.name)}
        </option>
    `).join("");

    select1.innerHTML =
        `<option value="">Select a skin</option>${options}`;

    select2.innerHTML =
        `<option value="">Select a skin</option>${options}`;

    if (previous1) select1.value = previous1;
    if (previous2) select2.value = previous2;
}

async function compareItems() {
    const first = $("compareItem1")?.value;
    const second = $("compareItem2")?.value;
    const days = Number($("compareDays")?.value || 30);

    if (!first || !second) {
        setMessage(
            "comparisonMessage",
            "Please select two skins.",
            "error"
        );
        return;
    }

    if (first === second) {
        setMessage(
            "comparisonMessage",
            "Please select two different skins.",
            "error"
        );
        return;
    }

    try {
        setMessage(
            "comparisonMessage",
            "Comparing skins...",
            "info"
        );

        // Takip edilen ("id:5") ya da tüm skinlerden herhangi biri (market_hash_name).
        const data = await apiRequest(
            `/market/compare?ref=${encodeURIComponent(first)}&ref=${encodeURIComponent(second)}&days=${days}`
        );

        displayComparisonCards(data);
        displayComparisonChart(data);
        displayVolatility(data);

        setMessage(
            "comparisonMessage",
            `Comparison completed. Best performer: ${data.best_performer || "Not available"}`,
            "success"
        );

    } catch (error) {
        setMessage(
            "comparisonMessage",
            showError(error),
            "error"
        );
    }
}


// CATALOG SKIN COMPARISON
function getCatalogComparisonValue(item, key) {
    switch (key) {
        case "name":
            return item.name || "Unknown";

        case "weapon":
            return item.weapon?.name || "Unknown";

        case "category":
            return item.category?.name ||
                item.category ||
                "Unknown";

        case "rarity":
            return item.rarity?.name || "Unknown";

        case "float":
            return item.min_float != null && item.max_float != null
                ? `${Number(item.min_float).toFixed(4)} - ${Number(item.max_float).toFixed(4)}`
                : "Unavailable";

        case "pattern":
            return typeof item.pattern === "string"
                ? item.pattern
                : item.pattern?.name || "Unavailable";

        case "paint_index":
            return item.paint_index ?? "Unavailable";

        case "phase":
            return item.phase ?? item.pattern?.phase ?? "Unavailable";

        case "stattrak":
            return item.stattrak === true ? "Supported" : "Not supported";

        case "souvenir":
            return item.souvenir === true ? "Supported" : "Not supported";

        case "wears":
            return Array.isArray(item.wears) && item.wears.length
                ? item.wears.map(wear => wear.name).join(", ")
                : "Unavailable";

        case "collections":
        case "crates": {
            const entries = item[key];

            if (!Array.isArray(entries) || entries.length === 0) {
                return "Unavailable";
            }

            return entries.map(entry =>
                typeof entry === "string"
                    ? entry
                    : entry?.name || "Unknown"
            ).join(", ");
        }

        default:
            return "Unavailable";
    }
}

async function compareCatalogSkins() {
    const message = $("skinComparisonMessage");
    const result = $("skinComparisonResult");
    const select1 = $("compareSkin1");
    const select2 = $("compareSkin2");

    if (!result || !select1 || !select2) return;

    try {
        if (catalogItems.length === 0) {
            if (message) {
                message.textContent = "Loading skin catalog...";
            }

            await ensureCatalogLoaded();
            populateCatalogComparisonSelects();
        }

        const firstIndex = select1.value;
        const secondIndex = select2.value;

        if (firstIndex === "" || secondIndex === "") {
            if (message) {
                message.textContent = "Please select two skins.";
            }

            result.innerHTML = "";
            return;
        }

        if (firstIndex === secondIndex) {
            if (message) {
                message.textContent = "Please select two different skins.";
            }

            result.innerHTML = "";
            return;
        }

        const first = catalogItems[Number(firstIndex)];
        const second = catalogItems[Number(secondIndex)];

        if (!first || !second) {
            throw new Error("Selected skin could not be found.");
        }

        const fields = [
            ["Weapon", "weapon"],
            ["Category", "category"],
            ["Rarity", "rarity"],
            ["Float Range", "float"],
            ["Pattern", "pattern"],
            ["Paint Index", "paint_index"],
            ["Phase", "phase"],
            ["StatTrak", "stattrak"],
            ["Souvenir", "souvenir"],
            ["Wear Options", "wears"],
            ["Collections", "collections"],
            ["Available Cases", "crates"]
        ];

        const rows = fields.map(([label, key]) => {
            const firstValue = getCatalogComparisonValue(first, key);
            const secondValue = getCatalogComparisonValue(second, key);

            return `
                <tr>
                    <th>${escapeHTML(label)}</th>
                    <td>${escapeHTML(firstValue)}</td>
                    <td>${escapeHTML(secondValue)}</td>
                </tr>
            `;
        }).join("");

        const firstImage = first.image || "";
        const secondImage = second.image || "";

        result.innerHTML = `
            <div class="skin-comparison-result">

                <div class="skin-comparison-preview">

                    <div class="skin-comparison-item">
                        ${
                            firstImage
                                ? `<img src="${escapeHTML(firstImage)}"
                                    alt="${escapeHTML(first.name)}"
                                    onerror="this.style.display='none'">`
                                : ""
                        }
                        <h3>${escapeHTML(first.name || "Unknown Skin")}</h3>
                    </div>

                    <div class="skin-comparison-vs">VS</div>

                    <div class="skin-comparison-item">
                        ${
                            secondImage
                                ? `<img src="${escapeHTML(secondImage)}"
                                    alt="${escapeHTML(second.name)}"
                                    onerror="this.style.display='none'">`
                                : ""
                        }
                        <h3>${escapeHTML(second.name || "Unknown Skin")}</h3>
                    </div>

                </div>

                <div class="skin-comparison-table-wrapper">
                    <table class="skin-comparison-table">
                        <thead>
                            <tr>
                                <th>PROPERTY</th>
                                <th>FIRST SKIN</th>
                                <th>SECOND SKIN</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${rows}
                        </tbody>
                    </table>
                </div>

            </div>
        `;

        if (message) {
            message.textContent =
                "Skin comparison completed successfully.";
        }

    } catch (error) {
        console.error("Catalog comparison error:", error);

        if (message) {
            message.textContent =
                errorText(error);
        }

        result.innerHTML = "";
    }
}

// MARKET COMPARISON RESULTS
function displayComparisonCards(data) {
    const container = $("comparisonCards");

    if (!container) return;

    container.innerHTML = (data.items || []).map(item => `
        <div class="comparison-card">
            <h3>${escapeHTML(item.name)}</h3>

            <p>
                First Price:
                <strong>${formatPrice(item.first_price)}</strong>
            </p>

            <p>
                Last Price:
                <strong>${formatPrice(item.last_price)}</strong>
            </p>

            <p>
                Change:
                <strong>${formatPercent(item.change_percent)}</strong>
            </p>

            <p>
                Data Points:
                <strong>${item.data_points ?? 0}</strong>
            </p>
        </div>
    `).join("");
}

function displayComparisonChart(data) {
    const canvas = $("comparisonChart");

    if (!canvas || typeof Chart === "undefined") return;

    destroyChart(comparisonChart);
    comparisonChart = null;

    const items = data.items || [];

    const labels = [
        ...new Set(
            items.flatMap(item =>
                (item.daily_prices || []).map(point => point.date)
            )
        )
    ].sort();

    const datasets = items.map(item => {
        const priceMap = new Map(
            (item.daily_prices || []).map(point => [
                point.date,
                point.change_percent
            ])
        );

        return {
            label: item.name,
            data: labels.map(date =>
                priceMap.has(date) ? priceMap.get(date) : null
            ),
            spanGaps: true,
            tension: 0.25
        };
    });

    comparisonChart = new Chart(canvas, {
        type: "line",
        data: {
            labels,
            datasets
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                intersect: false,
                mode: "index"
            },
            plugins: {
                tooltip: {
                    callbacks: {
                        label: context =>
                            `${context.dataset.label}: ${formatPercent(context.raw)}`
                    }
                }
            },
            scales: {
                y: {
                    title: {
                        display: true,
                        text: "Change from first price (%)"
                    }
                }
            }
        }
    });
}

function displayVolatility(data) {
    const container = $("volatilityCards");

    if (!container) return;

    container.innerHTML = (data.items || []).map(item => `
        <div class="volatility-card">
            <h4>${escapeHTML(item.name)}</h4>

            <p>
                Volatility:
                <strong>
                    ${
                        item.volatility_percent == null
                            ? "Insufficient data"
                            : `${Number(item.volatility_percent).toFixed(2)}%`
                    }
                </strong>
            </p>
        </div>
    `).join("");
}/* =========================================================
   PRICE HISTORY
========================================================= */

function populateHistorySelect() {
    const select = $("historyItemSelect");

    // Artık aramalı seçici var (skin-picker.js).
    if (!select || select.tagName !== "SELECT") return;

    const previous = select.value;

    select.innerHTML = `
        <option value="">Select a skin</option>
        ${allItems.map(item => `
            <option value="${Number(item.id)}">
                ${escapeHTML(item.name)}
            </option>
        `).join("")}
    `;

    if (previous) select.value = previous;
}

async function loadPriceHistory() {
    const itemId = $("historyItemSelect")?.value;
    const days = Number($("historyPeriodSelect")?.value || 30);

    if (!itemId) {
        setMessage(
            "priceHistoryMessage",
            "Please select a skin.",
            "error"
        );
        return;
    }

    try {
        setMessage(
            "priceHistoryMessage",
            "Loading price history...",
            "info"
        );

        // Takip edilen ("id:5") ya da tüm skinlerden herhangi biri (market_hash_name).
        const data = await apiRequest(
            `/market/history?ref=${encodeURIComponent(itemId)}&days=${days}`
        );

        displayPriceHistory(data);
        setText("priceHistorySource", {
            tracked: "STEAM MARKET · USD",
            steam: "STEAM MARKET · USD",
            snapshots: "SKINPORT · USD",
            skinport_avg: "SKINPORT ORT. · USD"
        }[data.source] || "USD");

        setMessage(
            "priceHistoryMessage",
            data.message || "History loaded.",
            data.data_points > 0 ? "success" : "info"
        );

    } catch (error) {
        setMessage(
            "priceHistoryMessage",
            showError(error),
            "error"
        );
    }
}

function displayPriceHistory(data) {
    setText("historyFirstPrice", formatPrice(data.first_price));
    setText("historyLastPrice", formatPrice(data.last_price));
    setText("historyHighestPrice", formatPrice(data.highest_price));
    setText("historyLowestPrice", formatPrice(data.lowest_price));
    setText("historyChange", formatPercent(data.change_percent));

    const canvas = $("priceHistoryChart");

    if (!canvas || typeof Chart === "undefined") return;

    destroyChart(priceHistoryChart);
    priceHistoryChart = null;

    const points = data.daily_prices || [];

    priceHistoryChart = new Chart(canvas, {
        type: "line",
        data: {
            labels: points.map(point => point.date),
            datasets: [{
                label: "Price (USD)",
                data: points.map(point => point.price),
                tension: 0.25,
                fill: false
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                tooltip: {
                    callbacks: {
                        label: context =>
                            formatPrice(context.raw)
                    }
                }
            },
            scales: {
                y: {
                    title: {
                        display: true,
                        text: "Price (USD)"
                    }
                }
            }
        }
    });
}


/* =========================================================
   PRICE PREDICTION
========================================================= */

function populatePredictionSelects() {
    const predictionSelect = $("predictionItemSelect");
    const accuracySelect = $("accuracyItemSelect");

    const options = `
        <option value="">Select a skin</option>
        ${allItems.map(item => `
            <option value="${Number(item.id)}">
                ${escapeHTML(item.name)}
            </option>
        `).join("")}
    `;

    if (predictionSelect) {
        const previous = predictionSelect.value;

        predictionSelect.innerHTML = options;

        if (previous) {
            predictionSelect.value = previous;
        }
    }

    if (accuracySelect) {
        const previous = accuracySelect.value;

        accuracySelect.innerHTML = options;

        if (previous) {
            accuracySelect.value = previous;
        }
    }
}

async function loadPrediction() {
    const itemId = $("predictionItemSelect")?.value;

    const forecastDays = Number(
        $("predictionDaysSelect")?.value || 7
    );

    if (!itemId) {
        setMessage(
            "predictionMessage",
            "Please select a skin.",
            "error"
        );
        return;
    }

    try {
        setMessage(
            "predictionMessage",
            "Calculating prediction...",
            "info"
        );

        const data = await apiRequest(
            `/items/${encodeURIComponent(itemId)}/prediction?days=365&forecast_days=${forecastDays}`
        );

        displayPrediction(data);

        setMessage(
            "predictionMessage",
            data.message || data.warning || "Prediction completed.",
            data.success ? "success" : "info"
        );

    } catch (error) {
        setMessage(
            "predictionMessage",
            showError(error),
            "error"
        );
    }
}

function displayPrediction(data) {
    if (!data.success) {
        setText("forecastCurrentPrice", "N/A");
        setText("forecastExpectedPrice", "N/A");
        setText("forecastChange", "N/A");
        setText("forecastModel", "Insufficient data");

        const canvas = $("predictionChart");

        if (canvas && predictionChart) {
            destroyChart(predictionChart);
            predictionChart = null;
        }

        return;
    }

    const predictions = data.predictions || [];

    const currentPrice = Number(data.current_price);

    const expectedPrice = predictions.length
        ? Number(predictions[predictions.length - 1].predicted_price)
        : null;

    const change = (
        expectedPrice !== null &&
        Number.isFinite(expectedPrice) &&
        currentPrice > 0
    )
        ? ((expectedPrice - currentPrice) / currentPrice) * 100
        : null;

    setText("forecastCurrentPrice", formatPrice(currentPrice));
    setText("forecastExpectedPrice", formatPrice(expectedPrice));
    setText("forecastChange", formatPercent(change));
    setText("forecastModel", data.model || "N/A");

    const canvas = $("predictionChart");

    if (!canvas || typeof Chart === "undefined") return;

    destroyChart(predictionChart);
    predictionChart = null;

    predictionChart = new Chart(canvas, {
        type: "line",
        data: {
            labels: predictions.map(point => point.date),
            datasets: [
                {
                    label: "Predicted Price",
                    data: predictions.map(point => point.predicted_price),
                    tension: 0.25
                },
                {
                    label: "Upper Bound",
                    data: predictions.map(point => point.upper_bound),
                    borderDash: [5, 5],
                    pointRadius: 0
                },
                {
                    label: "Lower Bound",
                    data: predictions.map(point => point.lower_bound),
                    borderDash: [5, 5],
                    pointRadius: 0
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                tooltip: {
                    callbacks: {
                        label: context =>
                            `${context.dataset.label}: ${formatPrice(context.raw)}`
                    }
                }
            },
            scales: {
                y: {
                    title: {
                        display: true,
                        text: "Price (USD)"
                    }
                }
            }
        }
    });
}/* =========================================================
   PREDICTION ACCURACY / BACKTESTING
========================================================= */

async function loadAccuracy() {
    const itemId = $("accuracyItemSelect")?.value;
    const days = Number($("accuracyPeriodSelect")?.value || 365);

    if (!itemId) {
        setMessage(
            "accuracyMessage",
            "Please select a skin.",
            "error"
        );
        return;
    }

    try {
        setMessage(
            "accuracyMessage",
            "Running backtesting...",
            "info"
        );

        const [accuracy, models] = await Promise.all([
            apiRequest(
                `/items/${encodeURIComponent(itemId)}/prediction/accuracy?days=${days}`
            ),
            apiRequest(
                `/items/${encodeURIComponent(itemId)}/prediction/models?days=${days}`
            )
        ]);

        displayAccuracy(accuracy);

        if (models.success) {
            const bestModel = models.best_model || "N/A";

            setMessage(
                "accuracyMessage",
                `Backtesting completed. Best model: ${bestModel}. ${models.warning || ""}`,
                "success"
            );
        } else {
            setMessage(
                "accuracyMessage",
                accuracy.message || models.message || "Not enough data.",
                "info"
            );
        }

    } catch (error) {
        setMessage(
            "accuracyMessage",
            showError(error),
            "error"
        );
    }
}

function displayAccuracy(data) {
    const metrics = data.metrics;

    if (!data.success || !metrics) {
        const message = data.message || "Not enough data.";

        [
            "accuracyMAE",
            "accuracyRMSE",
            "accuracyMAPE",
            "accuracyScore",
            "accuracyCount",
            "accuracyCorrectDirections",
            "accuracyNaiveMAE",
            "accuracyMaxError",
            "accuracyMedianError",
            "accuracyBaseline",
            "accuracyReliability"
        ].forEach(id => setText(id, "N/A"));

        setText("accuracyReliability", message);

        destroyChart(accuracyChart);
        destroyChart(directionAccuracyChart);

        accuracyChart = null;
        directionAccuracyChart = null;

        return;
    }

    const predictions = data.predictions || [];

    setText("accuracyMAE", formatPrice(metrics.mae));
    setText("accuracyRMSE", formatPrice(metrics.rmse));

    setText(
        "accuracyMAPE",
        metrics.mape_percent == null
            ? "N/A"
            : `${Number(metrics.mape_percent).toFixed(2)}%`
    );

    setText(
        "accuracyScore",
        metrics.directional_accuracy_percent == null
            ? "N/A"
            : `${Number(metrics.directional_accuracy_percent).toFixed(2)}%`
    );

    setText(
        "accuracyCount",
        data.test_points ?? predictions.length
    );

    setText(
        "accuracyCorrectDirections",
        metrics.correct_directions ?? 0
    );

    setText(
        "accuracyNaiveMAE",
        formatPrice(metrics.naive_mae)
    );

    const errors = predictions
        .map(item => Number(item.absolute_error))
        .filter(Number.isFinite);

    const maxError = errors.length
        ? Math.max(...errors)
        : null;

    const sortedErrors = [...errors].sort((a, b) => a - b);

    let medianError = null;

    if (sortedErrors.length) {
        const middle = Math.floor(sortedErrors.length / 2);

        medianError = sortedErrors.length % 2
            ? sortedErrors[middle]
            : (
                sortedErrors[middle - 1] +
                sortedErrors[middle]
            ) / 2;
    }

    setText("accuracyMaxError", formatPrice(maxError));
    setText("accuracyMedianError", formatPrice(medianError));

    setText(
        "accuracyBaseline",
        metrics.beats_naive_baseline
            ? "Model beats naive baseline"
            : "Model does not beat naive baseline"
    );

    setText(
        "accuracyReliability",
        data.reliability || data.status || "N/A"
    );

    renderAccuracyChart(predictions);
    renderDirectionAccuracyChart(metrics, predictions);
}

function renderAccuracyChart(predictions) {
    const canvas = $("accuracyChart");

    if (!canvas || typeof Chart === "undefined") return;

    destroyChart(accuracyChart);
    accuracyChart = null;

    if (!predictions.length) return;

    accuracyChart = new Chart(canvas, {
        type: "line",
        data: {
            labels: predictions.map(item => item.date),
            datasets: [
                {
                    label: "Actual Price",
                    data: predictions.map(item => item.actual_price),
                    tension: 0.2
                },
                {
                    label: "Predicted Price",
                    data: predictions.map(item => item.predicted_price),
                    tension: 0.2
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                tooltip: {
                    callbacks: {
                        label: context =>
                            `${context.dataset.label}: ${formatPrice(context.raw)}`
                    }
                }
            }
        }
    });
}

function renderDirectionAccuracyChart(metrics, predictions) {
    const canvas = $("directionAccuracyChart");

    if (!canvas || typeof Chart === "undefined") return;

    destroyChart(directionAccuracyChart);
    directionAccuracyChart = null;

    const correct = Number(metrics.correct_directions || 0);
    const incorrect = Math.max(0, predictions.length - correct);

    directionAccuracyChart = new Chart(canvas, {
        type: "doughnut",
        data: {
            labels: ["Correct Direction", "Incorrect Direction"],
            datasets: [{
                data: [correct, incorrect]
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    position: "bottom"
                }
            }
        }
    });
}/* =========================================================
   PRICE ALERTS
========================================================= */

// Seçilen skinin bugünkü fiyatı ve alarmın hangi fiyata bakacağı.
document.addEventListener("cs2:skin-picked", event => {
    const { kind, item } = event.detail || {};
    const note = $("alertNow");
    if (kind !== "alert" || !note) return;

    if (!item) {
        note.textContent = "Takip edilen skinlerde Steam fiyatı ya da tahmini, diğerlerinde Skinport fiyatı izlenir.";
        return;
    }
    const now = item.price ? `$${Number(item.price).toFixed(2)}` : "--";
    note.textContent = item.ref.startsWith("id:")
        ? `Şu anki fiyat: ${now}. Alarm Steam fiyatına ya da tahminine bakar.`
        : `Şu anki fiyat: ${now}. Alarm Skinport fiyatına bakar.`;
});

async function createAlert() {
    const skin = window.SkinRef?.body($("alertItem")?.value);
    const condition = $("alertCondition")?.value;
    const targetPrice = Number($("alertTargetPrice")?.value);

    if (
        !skin ||
        !condition ||
        !Number.isFinite(targetPrice) ||
        targetPrice <= 0
    ) {
        setMessage(
            "alertMessage",
            "Please enter a valid skin and target price.",
            "error"
        );
        return;
    }

    try {
        await apiRequest("/alerts", {
            method: "POST",
            body: JSON.stringify({
                ...skin,
                condition,
                target_price: targetPrice
            })
        });

        setMessage(
            "alertMessage",
            "Price alert created successfully.",
            "success"
        );

        $("alertTargetPrice").value = "";

        await loadAlerts();
        await loadNotificationHistory();

    } catch (error) {
        setMessage(
            "alertMessage",
            showError(error),
            "error"
        );
    }
}

async function loadAlerts() {
    try {
        const alerts = await apiRequest("/alerts");

        displayAlerts(alerts);

    } catch (error) {
        console.error("Alert loading error:", error);
    }
}

function displayAlerts(alerts) {
    const container = $("alertsContainer");

    if (!container) return;

    if (!Array.isArray(alerts) || alerts.length === 0) {
        container.innerHTML = `
            <p class="empty-state">No price alerts found.</p>
        `;
        return;
    }

    container.innerHTML = alerts.map(alert => `
        <div class="alert-card">

            <div>
                <h3><a class="alert-skin-link" href="${escapeHTML(window.SkinRef.href(alert))}" data-no-i18n>${escapeHTML(alert.item_name || alert.market_hash_name)}</a></h3>

                <p>
                    ${
                        alert.condition === "below"
                            ? "Price falls below"
                            : "Price rises above"
                    }
                    <strong>${formatPrice(alert.target_price)}</strong>
                </p>

                <p>
                    Status:
                    <strong>
                        ${alert.is_active ? "Active" : "Triggered"}
                    </strong>
                </p>

                ${
                    alert.is_active && alert.current_price
                        ? `<p>${alert.market_hash_name
                            ? `Şu anki Skinport fiyatı: ${formatPrice(alert.current_price)}`
                            : `Şu anki fiyat: ${formatPrice(alert.current_price)}`}</p>`
                        : ""
                }

                ${
                    alert.triggered_price != null
                        ? `<p>Triggered at: ${formatPrice(alert.triggered_price)}</p>`
                        : ""
                }
            </div>

            <button
                class="delete-alert-button"
                onclick="deleteAlert(${Number(alert.id)})"
            >
                Delete
            </button>

        </div>
    `).join("");
}

async function deleteAlert(alertId) {
    if (!confirm("Are you sure you want to delete this alert?")) {
        return;
    }

    try {
        await apiRequest(`/alerts/${Number(alertId)}`, {
            method: "DELETE"
        });

        await loadAlerts();

    } catch (error) {
        alert(showError(error));
    }
}
/* =========================================================
   BROWSER NOTIFICATIONS
========================================================= */

let notificationPollingStarted = false;
let notificationPollingInitialized = false;
let knownNotificationIds = new Set();
let notificationCheckInProgress = false;

async function enableNotifications() {
    if (!("Notification" in window)) {
        setMessage(
            "notificationMessage",
            "This browser does not support notifications.",
            "error"
        );
        return;
    }

    try {
        const permission = await Notification.requestPermission();

        if (permission === "granted") {
            setMessage(
                "notificationMessage",
                "Browser notifications enabled.",
                "success"
            );

            startNotificationPolling();

        } else {
            setMessage(
                "notificationMessage",
                "Notification permission was not granted.",
                "error"
            );
        }

    } catch (error) {
        setMessage(
            "notificationMessage",
            showError(error),
            "error"
        );
    }
}

function startNotificationPolling() {
    if (
        notificationPollingStarted ||
        !("Notification" in window) ||
        Notification.permission !== "granted"
    ) {
        return;
    }

    notificationPollingStarted = true;

    checkTriggeredNotifications();

    setInterval(checkTriggeredNotifications, 15000);
}

async function checkTriggeredNotifications() {
    if (notificationCheckInProgress) return;

    notificationCheckInProgress = true;

    try {
        const response = await apiRequest(
            "/notification-history?limit=50"
        );

        const history = response.history || [];

        // İlk istekte eski bildirimleri kaydet.
        if (!notificationPollingInitialized) {
            history.forEach(entry => {
                knownNotificationIds.add(Number(entry.id));
            });

            notificationPollingInitialized = true;
            return;
        }

        // Yeni bildirimleri bul.
        const newNotifications = history.filter(entry => {
            const id = Number(entry.id);

            if (knownNotificationIds.has(id)) {
                return false;
            }

            knownNotificationIds.add(id);
            return true;
        });

        newNotifications.reverse().forEach(showPriceNotification);

        // Bellek kullanımını sınırlı tut.
        if (knownNotificationIds.size > 500) {
            knownNotificationIds = new Set(
                Array.from(knownNotificationIds).slice(-250)
            );
        }

    } catch (error) {
        console.error("Notification check error:", error);

    } finally {
        notificationCheckInProgress = false;
    }
}

function showPriceNotification(entry) {
    if (
        !("Notification" in window) ||
        Notification.permission !== "granted"
    ) {
        return;
    }

    const conditionText =
        entry.condition === "below"
            ? "düştü"
            : "yükseldi";

    // Bildirim metni DOM'da olmadığı için burada çevrilir (i18n.js).
    const T = text => (window.I18N ? I18N.t(text) : text);

    const notification = new Notification(
        T(`CS2 Fiyat Alarmı: ${entry.item_name}`),
        {
            body:
                T(`Fiyat ${conditionText}!`) + "\n" +
                T(`Hedef: ${formatPrice(entry.target_price)}`) + "\n" +
                T(`Tetiklenen fiyat: ${formatPrice(entry.triggered_price)}`),
            tag: `cs2-alert-${entry.id}`
        }
    );

    notification.onclick = () => {
        window.focus();
        notification.close();
    };
}/* =========================================================
   NOTIFICATION HISTORY
========================================================= */

async function loadNotificationHistory() {
    const startDate = $("historyStartDate")?.value || "";
    const endDate = $("historyEndDate")?.value || "";

    let endpoint = "/notification-history?limit=500";

    if (startDate) {
        endpoint += `&start_date=${encodeURIComponent(startDate)}`;
    }

    if (endDate) {
        endpoint += `&end_date=${encodeURIComponent(endDate)}`;
    }

    try {
        setMessage(
            "historyMessage",
            "Loading notification history...",
            "info"
        );

        const data = await apiRequest(endpoint);

        displayNotificationHistory(data.history || []);

        setMessage(
            "historyMessage",
            `${data.total ?? 0} notification(s) found.`,
            "success"
        );

    } catch (error) {
        setMessage(
            "historyMessage",
            showError(error),
            "error"
        );
    }
}

function displayNotificationHistory(history) {
    const container = $("notificationHistoryContainer");

    if (!container) return;

    if (!Array.isArray(history) || history.length === 0) {
        container.innerHTML = `
            <p class="empty-state">No notification history found.</p>
        `;
        return;
    }

    container.innerHTML = history.map(record => `
        <div class="notification-history-card">

            <h3>${escapeHTML(record.item_name)}</h3>

            <p>
                ${
                    record.condition === "below"
                        ? "Price falls below"
                        : "Price rises above"
                }
                <strong>${formatPrice(record.target_price)}</strong>
            </p>

            <p>
                Triggered Price:
                <strong>${formatPrice(record.triggered_price)}</strong>
            </p>

            <p>
                Date:
                ${escapeHTML(
                    record.triggered_at
                        ? new Date(record.triggered_at).toLocaleString(window.I18N ? I18N.locale : undefined)
                        : "N/A"
                )}
            </p>

        </div>
    `).join("");
}

async function clearNotificationHistory() {
    if (!confirm("Delete all notification history?")) {
        return;
    }

    try {
        const result = await apiRequest("/notification-history", {
            method: "DELETE"
        });

        setMessage(
            "historyMessage",
            `${result.deleted_count ?? 0} notification(s) deleted.`,
            "success"
        );

        await loadNotificationHistory();

    } catch (error) {
        setMessage(
            "historyMessage",
            showError(error),
            "error"
        );
    }
}/* =========================================================
   SKIN EXPLORER
   External CS2 skin catalog
========================================================= */

async function ensureCatalogLoaded() {
    if (catalogItems.length > 0) {
        return catalogItems;
    }

    if (!catalogLoadPromise) {
        catalogLoadPromise = fetch(CATALOG_API_URL)
            .then(response => {
                if (!response.ok) {
                    throw new Error(
                        `Catalog API error: ${response.status}`
                    );
                }

                return response.json();
            })
            .then(data => {
                if (!Array.isArray(data)) {
                    throw new Error("Invalid catalog data.");
                }

                catalogItems = data;

                return catalogItems;
            })
            .catch(error => {
                catalogLoadPromise = null;
                throw error;
            });
    }

    return catalogLoadPromise;
}


// CATALOG COMPARISON SELECTS
// Not: Market karşılaştırmasıyla aynı isim kullanılmıyor.
function populateCatalogComparisonSelects() {
    const select1 = $("compareSkin1");
    const select2 = $("compareSkin2");

    if (!select1 || !select2) return;

    const previous1 = select1.value;
    const previous2 = select2.value;

    // Bütün katalogdaki skinleri kullan.
    const options = catalogItems.map((item, index) => {
        const name = item.name || "Unknown Skin";
        const weapon = item.weapon?.name || "Unknown Weapon";

        return `
            <option value="${index}">
                ${escapeHTML(name)} — ${escapeHTML(weapon)}
            </option>
        `;
    }).join("");

    select1.innerHTML =
        `<option value="">Select first skin</option>${options}`;

    select2.innerHTML =
        `<option value="">Select second skin</option>${options}`;

    if (previous1 && Number(previous1) < catalogItems.length) {
        select1.value = previous1;
    }

    if (previous2 && Number(previous2) < catalogItems.length) {
        select2.value = previous2;
    }

    console.log(
        "Comparison catalog options:",
        catalogItems.length
    );
}
// LOAD AND FILTER CATALOG
async function loadExplorer() {
    const container = $("skinCatalogGrid");

    if (!container) return;

    try {
        if (catalogItems.length === 0) {
            container.innerHTML = `
                <p class="empty-state">
                    Loading CS2 skin catalog...
                </p>
            `;
        }

        await ensureCatalogLoaded();

        // "ak47 redline", "ak-47 redline" ve "redline ak" aynı sonucu versin
        const compact = value => String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "");
        const queryWords = ($("catalogSearchInput")?.value || "")
            .split(/\s+/).map(compact).filter(Boolean);

        const categoryValue =
            $("catalogCategoryFilter")?.value || "";

        const rarityValue =
            $("catalogRarityFilter")?.value || "";

        const wearValue =
            $("catalogWearFilter")?.value || "";

        const statTrakValue =
            $("catalogStatTrakFilter")?.value || "";

        const souvenirValue =
            $("catalogSouvenirFilter")?.value || "";

        // NORMALIZATION
        const normalize = value => String(value || "")
            .toLowerCase()
            .trim()
            .replace(/\s+grade$/i, "")
            .replace(/-/g, " ")
            .replace(/\s+/g, " ");

        const selectedRarity = normalize(rarityValue);
        const selectedWear = normalize(wearValue);

        const items = catalogItems.filter(item => {
            const name = String(item.name || "").toLowerCase();

            const weapon = String(
                item.weapon?.name || ""
            ).toLowerCase();

            const pattern = String(
                typeof item.pattern === "string"
                    ? item.pattern
                    : item.pattern?.name || ""
            ).toLowerCase();

            const rarityName = normalize(item.rarity?.name);

            const categoryName = String(
                item.category?.name || item.category || ""
            ).toLowerCase();

            const searchableText = compact([
                name,
                weapon,
                pattern,
                rarityName
            ].join(" "));

            // SEARCH
            const matchesSearch =
                queryWords.every(word => searchableText.includes(word));

            // CATEGORY DETECTION
            const isKnife =
                categoryName.includes("knife") ||
                weapon.includes("knife") ||
                name.includes("knife");

            const isGlove =
                categoryName.includes("glove") ||
                weapon.includes("glove") ||
                name.includes("glove");

            let matchesCategory = true;

            if (categoryValue === "weapon") {
                matchesCategory = !isKnife && !isGlove;
            } else if (categoryValue === "knife") {
                matchesCategory = isKnife;
            } else if (categoryValue === "glove") {
                matchesCategory = isGlove;
            }

            // RARITY
            const matchesRarity =
                !selectedRarity ||
                rarityName === selectedRarity;

            // WEAR
            const wears = Array.isArray(item.wears)
                ? item.wears
                : [];

            const matchesWear =
                !selectedWear ||
                wears.some(wear =>
                    normalize(wear.name) === selectedWear
                );

            // STATTRAK
            const matchesStatTrak =
                statTrakValue === "" ||
                String(item.stattrak) === statTrakValue;

            // SOUVENIR
            const matchesSouvenir =
                souvenirValue === "" ||
                (
                    souvenirValue === "true"
                        ? item.souvenir === true
                        : item.souvenir !== true
                );

            return (
                matchesSearch &&
                matchesCategory &&
                matchesRarity &&
                matchesWear &&
                matchesStatTrak &&
                matchesSouvenir
            );
        });

        filteredCatalogItems = items;

        displayExplorerItems(filteredCatalogItems);

    } catch (error) {
        console.error("Explorer loading error:", error);

        container.innerHTML = `
            <p class="error-message">
                Skin catalog could not be loaded.
                ${escapeHTML(errorText(error))}
            </p>
        `;

        setText("catalogCount", "0");
    }
}


// DISPLAY CATALOG CARDS
// 2.200'den fazla kart var: hepsi birden çizilince telefon donuyordu.
// Kartlar adım adım eklenir; data-catalog-index tüm listedeki sıradır.
const CATALOG_STEP = 48;
let catalogShown = 0;

function showMoreCatalog() {
    const container = $("skinCatalogGrid");
    const next = filteredCatalogItems.slice(catalogShown, catalogShown + CATALOG_STEP);
    if (!container || !next.length) return;
    const first = catalogShown;
    container.insertAdjacentHTML("beforeend", catalogCardsHTML(next, first));
    catalogShown += next.length;
    updateCatalogMore();
    // Klavyeyle ilerleyen kişi yeni kartların ilkinden devam etsin
    container.children[first]?.querySelector(".catalog-details-button")?.focus({ preventScroll: true });
}

function updateCatalogMore() {
    const button = $("catalogMore");
    if (!button) return;
    const left = filteredCatalogItems.length - catalogShown;
    const en = document.documentElement.lang === "en";
    button.hidden = left <= 0;
    button.textContent = en
        ? `Show ${Math.min(CATALOG_STEP, left)} more (${catalogShown} of ${filteredCatalogItems.length})`
        : `${Math.min(CATALOG_STEP, left)} skin daha göster (${catalogShown} / ${filteredCatalogItems.length})`;
}

function displayExplorerItems(items) {
    const container = $("skinCatalogGrid");

    if (!container) return;

    setText("catalogCount", items.length);

    catalogShown = Math.min(CATALOG_STEP, items.length);
    updateCatalogMore();

    if (items.length === 0) {
        container.innerHTML = `
            <p class="empty-state">
                No skins found.
            </p>
        `;
        return;
    }

    container.innerHTML = catalogCardsHTML(items.slice(0, catalogShown), 0);
}

function catalogCardsHTML(items, offset) {
    return items.map((item, position) => {
        const index = offset + position;
        const name = item.name || "Unknown Skin";
        const image = item.image || "";
        const weapon = item.weapon?.name || "Unknown Weapon";
        const rarity = item.rarity?.name || "Unknown Rarity";
        const rarityColor = item.rarity?.color || "#888888";

        const wears = Array.isArray(item.wears)
            ? item.wears
            : [];

        const wearOptions = wears.map(wear => `
            <option value="${escapeHTML(wear.name)}">
                ${escapeHTML(wear.name)}
            </option>
        `).join("");

        const hasWears = wears.length > 0;

        // BADGES
        const badges = `
            ${
                item.stattrak === true
                    ? '<span class="catalog-badge stattrak-badge">STATTRAK</span>'
                    : ""
            }

            ${
                item.souvenir === true
                    ? '<span class="catalog-badge souvenir-badge">SOUVENIR</span>'
                    : ""
            }
        `;

        return `
            <div class="catalog-card">

                <div class="catalog-image">
                    <img
                        src="${escapeHTML(image)}"
                        alt="${escapeHTML(name)}"
                        loading="lazy"
                        onerror="this.style.display='none'"
                    >
                </div>

                <div class="catalog-item-badges">
                    ${badges}
                </div>

                <h3>${escapeHTML(name)}</h3>

                <p class="catalog-price">
                    ${escapeHTML(weapon)}
                </p>

                <span
                    class="catalog-rarity"
                    style="--rc:${escapeHTML(rarityColor)}"
                >
                    ${escapeHTML(rarity)}
                </span>

                <div class="catalog-wear-control">
                    <label>WEAR CONDITION</label>

                    <select
                        class="catalog-wear-select"
                        ${!hasWears ? "disabled" : ""}
                    >
                        ${
                            hasWears
                                ? wearOptions
                                : '<option value="">No wear data</option>'
                        }
                    </select>
                </div>

                <button
                    type="button"
                    class="catalog-details-button"
                    data-catalog-index="${index}"
                >
                    VIEW DETAILS
                </button>

                <button
                    type="button"
                    class="add-watchlist-button"
                    data-catalog-index="${index}"
                    ${!hasWears ? "disabled" : ""}
                >
                    ADD TO WATCHLIST
                </button>

            </div>
        `;
    }).join("");
}


// CATALOG COUNT
function updateExplorerCount() {
    if (catalogItems.length > 0) {
        setText("catalogCount", catalogItems.length);
    }
}


// SAVE CATALOG ITEM TO WATCHLIST
async function saveCatalogItem(item, wear, button, fromModal = false) {
    if (!item || !wear) {
        const message = "Please select a valid wear condition.";

        if (fromModal) {
            setText("catalogDetailMessage", message);
        } else {
            setMessage("catalogMessage", message, "error");
        }

        return;
    }

    const originalText = button.textContent;

    try {
        button.disabled = true;
        button.textContent = "ADDING...";

        const result = await apiRequest("/watchlist", {
            method: "POST",
            body: JSON.stringify({
                name: item.name,
                wear: wear,
                image_url: item.image || "",
                weapon: item.weapon?.name || "",
                rarity: item.rarity?.name || ""
            })
        });

        const savedItem = result.item || result;
        const itemId = savedItem.id ?? result.id;

        const successMessage =
            `${savedItem.market_hash_name || item.name} added to watchlist!`;

        if (fromModal) {
            setText("catalogDetailMessage", successMessage);

            if (itemId) {
                selectedCatalogItemId = itemId;

                const analysisButton =
                    $("catalogDetailAnalysisButton");

                if (analysisButton) {
                    analysisButton.style.display = "block";
                }
            }
        } else {
            setMessage(
                "catalogMessage",
                successMessage,
                "success"
            );
        }

        await loadItems();

        button.textContent = "ADDED";

    } catch (error) {
        if (fromModal) {
            setText("catalogDetailMessage", showError(error));
        } else {
            setMessage(
                "catalogMessage",
                showError(error),
                "error"
            );
        }

        button.disabled = false;
        button.textContent = originalText;
    }
}


// ADD CATALOG ITEM
async function addCatalogItem(index, button) {
    const item = filteredCatalogItems[index];

    if (!item) return;

    const card = button.closest(".catalog-card");

    const wear = card?.querySelector(
        ".catalog-wear-select"
    )?.value;

    await saveCatalogItem(item, wear, button, false);
}/* =========================================================
   EVENT LISTENERS
========================================================= */

function initializeEventListeners() {

    // MARKET SEARCH
    $("searchInput")?.addEventListener(
        "input",
        searchItems
    );

    // MARKET FILTERS
    $("showAllButton")?.addEventListener(
        "click",
        showAllItems
    );

    $("showFavoritesButton")?.addEventListener(
        "click",
        showFavoriteItems
    );

    // CATALOG COMPARISON
    if (typeof compareCatalogSkins === "function") {
    $("compareSkinsButton")?.addEventListener(
        "click",
        compareCatalogSkins
    );
}

    // PRICE HISTORY
    $("loadPriceHistoryButton")?.addEventListener(
        "click",
        loadPriceHistory
    );

    // NOTIFICATION HISTORY
    $("refreshHistoryButton")?.addEventListener(
        "click",
        loadNotificationHistory
    );

    $("filterHistoryButton")?.addEventListener(
        "click",
        loadNotificationHistory
    );

    $("clearHistoryFilterButton")?.addEventListener(
        "click",
        () => {
            if ($("historyStartDate")) {
                $("historyStartDate").value = "";
            }

            if ($("historyEndDate")) {
                $("historyEndDate").value = "";
            }

            loadNotificationHistory();
        }
    );

    $("deleteHistoryButton")?.addEventListener(
        "click",
        clearNotificationHistory
    );

    // PREDICTION
    $("loadPredictionButton")?.addEventListener(
        "click",
        loadPrediction
    );

    // ACCURACY
    $("loadAccuracyButton")?.addEventListener(
        "click",
        loadAccuracy
    );

    // PRICE ALERTS
    $("createAlertButton")?.addEventListener(
        "click",
        createAlert
    );

    $("refreshAlertsButton")?.addEventListener(
        "click",
        loadAlerts
    );

    // BROWSER NOTIFICATIONS
    $("enableNotificationsButton")?.addEventListener(
        "click",
        enableNotifications
    );

    // EXPLORER SEARCH
    $("catalogSearchInput")?.addEventListener(
        "input",
        loadExplorer
    );

    // EXPLORER FILTERS
    $("catalogCategoryFilter")?.addEventListener(
        "change",
        loadExplorer
    );

    $("catalogRarityFilter")?.addEventListener(
        "change",
        loadExplorer
    );

    $("catalogWearFilter")?.addEventListener(
        "change",
        loadExplorer
    );

    $("catalogStatTrakFilter")?.addEventListener(
        "change",
        loadExplorer
    );

    $("catalogSouvenirFilter")?.addEventListener(
        "change",
        loadExplorer
    );

    $("catalogMore")?.addEventListener("click", showMoreCatalog);

    // EXPLORER CARD ACTIONS
    $("skinCatalogGrid")?.addEventListener(
        "click",
        function (event) {

            const detailsButton = event.target.closest(
                ".catalog-details-button"
            );

            const addButton = event.target.closest(
                ".add-watchlist-button"
            );

            if (detailsButton) {
                const index = Number(
                    detailsButton.dataset.catalogIndex
                );

                openCatalogDetails(index);
                return;
            }

            if (addButton) {
                const index = Number(
                    addButton.dataset.catalogIndex
                );

                addCatalogItem(index, addButton);
            }
        }
    );

    // MODAL CLOSE BUTTON
    $("catalogDetailClose")?.addEventListener(
        "click",
        closeCatalogDetails
    );

    // CLICK OUTSIDE MODAL
    $("catalogDetailModal")?.addEventListener(
        "click",
        function (event) {
            if (event.target.id === "catalogDetailModal") {
                closeCatalogDetails();
            }
        }
    );

    // ADD TO WATCHLIST FROM MODAL
    $("catalogDetailAddButton")?.addEventListener(
        "click",
        addSelectedCatalogItem
    );

    // OPEN ITEM ANALYSIS
    $("catalogDetailAnalysisButton")?.addEventListener(
        "click",
        function () {
            if (!selectedCatalogItemId) return;

            window.location.href =
                `item.html?id=${encodeURIComponent(selectedCatalogItemId)}`;
        }
    );

    // CLOSE MODAL WITH ESC
    document.addEventListener(
        "keydown",
        function (event) {
            if (event.key === "Escape") {
                closeCatalogDetails();
            }
        }
    );
}
/* =========================================================
   APPLICATION INITIALIZATION
========================================================= */

document.addEventListener("DOMContentLoaded", async () => {

    initializeTabs();
    initializeEventListeners();
    initializeOverviewControls();

    // loadItems() bittiğinde Overview'u de yükler.
    await loadItems();

    if (
        "Notification" in window &&
        Notification.permission === "granted"
    ) {
        startNotificationPolling();
    }

    console.log("SkinPulse initialized.");

});