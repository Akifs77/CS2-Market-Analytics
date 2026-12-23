/* =========================================================
   SKINPULSE - ORTAK EKLER (extras.js)
   İki sayfada da script.js / item.js'ten SONRA yüklenir.
   - 4 TL desteği (USD ↔ TL düğmesi)
   - 5 Grafiklerde olay işaretleri (events.js)
   - 7 Fiyat alarmı tarayıcı bildirimleri
   - 8 Karanlık / aydınlık tema düğmesi
========================================================= */

(function () {
    "use strict";

    const LS = {
        theme: "cs2Theme",
        currency: "cs2Currency",
        manualRate: "cs2ManualUsdTry",
        lastNotification: "cs2LastNotificationId",
        showEvents: "cs2ShowEvents"
    };

    const isItemPage = document.body.classList.contains("detail-body");

    function el(tag, attrs = {}, html = "") {
        const node = document.createElement(tag);
        Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
        if (html) node.innerHTML = html;
        return node;
    }

    function esc(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    /* ---------------- TOAST ---------------- */

    function toast(message, type = "info", timeout = 6000) {
        let box = document.getElementById("cs2ToastBox");
        if (!box) {
            box = el("div", { id: "cs2ToastBox", class: "x-toast-box", "aria-live": "polite" });
            document.body.appendChild(box);
        }
        const item = el("div", { class: `x-toast x-toast-${type}` }, message);
        item.addEventListener("click", () => item.remove());
        box.appendChild(item);
        setTimeout(() => item.classList.add("x-toast-hide"), timeout);
        setTimeout(() => item.remove(), timeout + 400);
    }

    /* ---------------- 8) TEMA ---------------- */

    // Üst bardaki simgeler: emoji yerine tek kalınlıkta çizgi (her sistemde aynı görünür).
    const svg = (body) => `<svg class="x-ico" viewBox="0 0 24 24" aria-hidden="true">${body}</svg>`;
    const ICON = {
        sun: svg('<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/>'),
        moon: svg('<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>'),
        bell: svg('<path d="M6 10a6 6 0 0 1 12 0c0 5 2 6.5 2 6.5H4S6 15 6 10zM10 20h4"/>'),
        bellOff: svg('<path d="M6 10a6 6 0 0 1 12 0c0 5 2 6.5 2 6.5H4S6 15 6 10zM10 20h4M4 3l16 18"/>')
    };

    const THEME = {
        get() {
            return document.documentElement.dataset.theme === "light" ? "light" : "dark";
        },
        set(theme) {
            document.documentElement.dataset.theme = theme;
            try { localStorage.setItem(LS.theme, theme); } catch { /* yok say */ }
            const button = document.getElementById("themeToggle");
            if (button) {
                button.innerHTML = theme === "light" ? ICON.moon : ICON.sun;
                button.title = theme === "light" ? "Karanlık temaya geç" : "Aydınlık temaya geç";
            }
            if (typeof Chart !== "undefined") {
                Chart.defaults.color = theme === "light" ? "#4d5663" : "#666";
            }
            refreshCharts();
        }
    };

    // Grafik yazı/ızgara renklerini temaya göre değiştiren Chart.js eklentisi.
    const themePlugin = {
        id: "cs2ThemeColors",
        beforeUpdate(chart) {
            const light = THEME.get() === "light";
            // Ham ayarlar (chart.config.options): çözümlenmiş proxy'ye dokunma.
            const raw = chart.config?.options || {};
            const scales = raw.scales || {};

            if (!chart.$themeOrig) {
                chart.$themeOrig = { scales: {}, legend: raw.plugins?.legend?.labels?.color };
                Object.entries(scales).forEach(([id, scale]) => {
                    chart.$themeOrig.scales[id] = {
                        tick: scale.ticks?.color,
                        grid: scale.grid?.color,
                        title: scale.title?.color
                    };
                });
            }

            Object.entries(scales).forEach(([id, scale]) => {
                const orig = chart.$themeOrig.scales[id] || {};
                if (scale.ticks) scale.ticks.color = light ? "#4d5663" : orig.tick;
                if (scale.grid && scale.grid.display !== false) {
                    scale.grid.color = light ? "rgba(15, 23, 42, 0.08)" : orig.grid;
                }
                if (scale.title) scale.title.color = light ? "#4d5663" : orig.title;
            });

            const labels = raw.plugins?.legend?.labels;
            if (labels) labels.color = light ? "#1d232c" : chart.$themeOrig.legend;
        },
        afterUpdate(chart) {
            // Bazı grafikler lejant yazı rengini öğe bazında sabitliyor.
            if (THEME.get() !== "light" || !chart.legend?.legendItems) return;
            chart.legend.legendItems.forEach(item => {
                if (item.fontColor) item.fontColor = "#1d232c";
            });
        }
    };

    function refreshCharts() {
        if (typeof Chart === "undefined") return;
        Object.values(Chart.instances || {}).forEach(chart => {
            try { chart.update("none"); } catch { /* yok say */ }
        });
    }

    /* ---------------- 4) PARA BİRİMİ ---------------- */

    const CURRENCY = {
        mode: (localStorage.getItem(LS.currency) === "TRY") ? "TRY" : "USD",
        rate: null,
        info: null,

        async load() {
            try {
                const response = await fetch(`${API_URL}/fx/usdtry`);
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                const data = await response.json();
                this.rate = Number(data.rate) || null;
                this.info = data;
            } catch (error) {
                const manual = Number(localStorage.getItem(LS.manualRate));
                if (manual > 0) {
                    this.rate = manual;
                    this.info = { source: "manuel", stale: true };
                } else {
                    console.warn("USD/TRY kuru alınamadı:", error);
                }
            }
            updateCurrencyButton();
            if (this.mode === "TRY" && this.rate) rerenderPrices();
        },

        active() {
            return this.mode === "TRY" && this.rate > 0;
        },

        toggle() {
            if (this.mode === "USD" && !this.rate) {
                const typed = prompt("Kur servisine ulaşılamadı. 1 USD kaç TL? (örn. 42.5)");
                const value = Number(String(typed || "").replace(",", "."));
                if (!(value > 0)) return;
                this.rate = value;
                this.info = { source: "manuel", stale: true };
                localStorage.setItem(LS.manualRate, String(value));
            }
            this.mode = this.mode === "USD" ? "TRY" : "USD";
            localStorage.setItem(LS.currency, this.mode);
            updateCurrencyButton();
            rerenderPrices();
        }
    };

    function toNumberLoose(value) {
        if (value === null || value === undefined || value === "") return NaN;
        if (typeof value === "number") return value;
        return Number(String(value).replace(/[^0-9.\-]/g, ""));
    }

    function formatTry(usd) {
        const n = toNumberLoose(usd);
        if (!Number.isFinite(n)) return null;
        return "₺" + (n * CURRENCY.rate).toLocaleString(window.I18N ? I18N.locale : "tr-TR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
    }

    // Sayfanın kendi formatPrice fonksiyonunu sar: TL modunda ₺ döndür.
    const originalFormatPrice = window.formatPrice;
    if (typeof originalFormatPrice === "function") {
        window.formatPrice = function (value) {
            if (CURRENCY.active()) {
                const converted = formatTry(value);
                if (converted !== null) return converted;
            }
            return originalFormatPrice(value);
        };
    }

    // Her zaman USD gösteren yardımcı (envanter formu vb. için).
    window.formatUsd = function (value) {
        const n = toNumberLoose(value);
        return Number.isFinite(n)
            ? new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(n) : "--";
    };
    window.cs2Currency = CURRENCY;
    window.cs2Toast = toast;

    function updateCurrencyButton() {
        const button = document.getElementById("currencyToggle");
        if (!button) return;
        button.innerHTML = CURRENCY.mode === "TRY"
            ? `<b>₺</b> TL`
            : `<b>$</b> USD`;
        const rateText = CURRENCY.rate
            ? `1 USD = ${CURRENCY.rate.toLocaleString(window.I18N ? I18N.locale : "tr-TR", { maximumFractionDigits: 4 })} TL` +
              (CURRENCY.info?.source ? ` (${CURRENCY.info.source}${CURRENCY.info.stale ? ", eski" : ""})` : "")
            : "Kur henüz alınmadı";
        button.title = `Para birimini değiştir · ${rateText}`;
        const rateLabel = document.getElementById("fxRateLabel");
        if (rateLabel) {
            rateLabel.textContent = CURRENCY.rate
                ? `$1 = ₺${CURRENCY.rate.toLocaleString(window.I18N ? I18N.locale : "tr-TR", { maximumFractionDigits: 2 })}`
                : "";
        }
    }

    function rerenderPrices() {
        try {
            if (isItemPage) {
                if (typeof loadItemDetails === "function") loadItemDetails();
                if (typeof changeChart === "function") changeChart(typeof currentDays !== "undefined" ? currentDays : 7);
                if (typeof loadPrediction === "function") loadPrediction(typeof currentForecastDays !== "undefined" ? currentForecastDays : 7);
                if (typeof loadMarketSnapshot === "function") loadMarketSnapshot();
            } else {
                if (typeof displayItems === "function") displayItems();
                if (typeof loadAnalytics === "function") loadAnalytics();
                if (document.getElementById("tab-alerts")?.classList.contains("active") && typeof loadAlerts === "function") loadAlerts();
            }
        } catch (error) {
            console.error("Fiyatlar yeniden çizilemedi:", error);
        }
        refreshCharts();
        document.dispatchEvent(new CustomEvent("cs2:currency", { detail: { mode: CURRENCY.mode } }));
    }

    /* ---------------- 5) OLAY İŞARETLERİ ---------------- */

    const EVENT_CHART_IDS = new Set(["priceChart", "priceHistoryChart", "marketIndexChart", "wearCompareChart"]);

    function eventsEnabled() {
        return localStorage.getItem(LS.showEvents) !== "0";
    }

    function chartDates(chart) {
        if (Array.isArray(chart.$eventDates)) return chart.$eventDates;
        const labels = chart.data?.labels || [];
        if (labels.length && /^\d{4}-\d{2}-\d{2}/.test(String(labels[0]))) {
            return labels.map(label => String(label).slice(0, 10));
        }
        return null;
    }

    // Tarih dizisinde olay tarihine denk gelen (ya da sonraki ilk) indeks.
    function indexForDate(dates, day) {
        if (!dates.length || day < dates[0] || day > dates[dates.length - 1]) return -1;
        let lo = 0;
        let hi = dates.length - 1;
        while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (dates[mid] < day) lo = mid + 1; else hi = mid;
        }
        return lo;
    }

    function eventsInRange(start, end) {
        if (typeof MARKET_EVENTS === "undefined") return [];
        return MARKET_EVENTS.filter(event => {
            const eventEnd = event.end || event.date;
            return eventEnd >= start && event.date <= end;
        });
    }

    const eventPlugin = {
        id: "cs2EventMarkers",
        afterDatasetsDraw(chart) {
            if (!eventsEnabled() || !EVENT_CHART_IDS.has(chart.canvas?.id)) return;
            const dates = chartDates(chart);
            if (!dates || dates.length < 2) return;
            const x = chart.scales.x;
            const area = chart.chartArea;
            if (!x || !area) return;

            const events = eventsInRange(dates[0], dates[dates.length - 1]);
            if (!events.length) return;

            const ctx = chart.ctx;
            const light = THEME.get() === "light";
            chart.$eventHits = [];
            ctx.save();

            events.forEach(event => {
                const type = (typeof MARKET_EVENT_TYPES !== "undefined" && MARKET_EVENT_TYPES[event.type]) ||
                    { color: "#f5c518", short: "•" };
                const startIndex = indexForDate(dates, event.date < dates[0] ? dates[0] : event.date);
                if (startIndex < 0) return;
                const x1 = x.getPixelForValue(startIndex);

                // Major gibi aralıklı olaylar: hafif gölge bandı.
                if (event.end) {
                    const endDay = event.end > dates[dates.length - 1] ? dates[dates.length - 1] : event.end;
                    const endIndex = indexForDate(dates, endDay);
                    if (endIndex >= 0) {
                        const x2 = x.getPixelForValue(endIndex);
                        // Endeks grafiğinde dolgu zaten renkli: bant daha silik.
                        const soft = chart.canvas?.id === "marketIndexChart";
                        ctx.fillStyle = type.color + (soft ? (light ? "0d" : "0c") : (light ? "22" : "1f"));
                        ctx.fillRect(x1, area.top, Math.max(x2 - x1, 2), area.bottom - area.top);
                    }
                }

                ctx.strokeStyle = type.color;
                ctx.globalAlpha = 0.75;
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 4]);
                ctx.beginPath();
                ctx.moveTo(x1, area.top + 14);
                ctx.lineTo(x1, area.bottom);
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.globalAlpha = 1;

                // Üstte küçük rozet.
                ctx.fillStyle = type.color;
                ctx.beginPath();
                ctx.arc(x1, area.top + 7, 7, 0, Math.PI * 2);
                ctx.fill();
                ctx.fillStyle = "#0b0d10";
                ctx.font = "bold 9px Segoe UI, Arial, sans-serif";
                ctx.textAlign = "center";
                ctx.textBaseline = "middle";
                ctx.fillText(type.short, x1, area.top + 7.5);

                chart.$eventHits.push({ x: x1, y: area.top + 7, event });
            });

            ctx.restore();
        },
        afterEvent(chart, args) {
            if (!chart.$eventHits || !EVENT_CHART_IDS.has(chart.canvas?.id)) return;
            const e = args.event;
            if (e.type !== "mousemove" && e.type !== "click") return;
            const hit = chart.$eventHits.find(h => Math.abs(h.x - e.x) < 9 && Math.abs(h.y - e.y) < 10);
            chart.canvas.title = hit
                ? `${hit.event.date}${hit.event.end ? " → " + hit.event.end : ""} · ${hit.event.title}`
                : "";
        }
    };

    // Grafiğin altına "bu dönemdeki olaylar" listesi çizer.
    window.renderEventList = function (containerId, dates) {
        const box = document.getElementById(containerId);
        if (!box) return;
        box.hidden = false;
        if (!eventsEnabled() || !dates || dates.length < 2) {
            box.innerHTML = eventToggleHTML(containerId);
            return;
        }
        const list = eventsInRange(dates[0], dates[dates.length - 1]).slice().reverse();
        box.innerHTML = eventToggleHTML(containerId) + (list.length
            ? `<ul class="x-event-list">${list.map(event => {
                const type = MARKET_EVENT_TYPES[event.type] || { color: "#f5c518", short: "•", label: "" };
                return `<li><i style="background:${type.color}">${esc(type.short)}</i>
                    <span class="x-event-date">${esc(event.date)}${event.end ? " → " + esc(event.end) : ""}</span>
                    <span>${esc(event.title)}</span></li>`;
            }).join("")}</ul>`
            : `<p class="x-muted">Bu dönemde kayıtlı olay yok. Daha uzun bir dönem seç (1Y / TÜMÜ).</p>`);
    };

    function eventToggleHTML(containerId) {
        const legend = typeof MARKET_EVENT_TYPES !== "undefined"
            ? Object.values(MARKET_EVENT_TYPES).map(t =>
                `<span class="x-event-legend"><i style="background:${t.color}">${esc(t.short)}</i>${esc(t.label)}</span>`).join("")
            : "";
        return `<div class="x-event-head">
            <label class="x-switch"><input type="checkbox" ${eventsEnabled() ? "checked" : ""}
                onchange="cs2SetEvents(this.checked, '${containerId}')"> Olay işaretleri</label>
            <div class="x-event-legends">${legend}</div>
        </div>`;
    }

    window.cs2SetEvents = function (on) {
        localStorage.setItem(LS.showEvents, on ? "1" : "0");
        refreshCharts();
        document.dispatchEvent(new CustomEvent("cs2:events"));
    };

    /* ---------------- 7) BİLDİRİMLER ---------------- */

    const NOTIFY = {
        timer: null,
        busy: false,

        supported() {
            return "Notification" in window;
        },

        permission() {
            return this.supported() ? Notification.permission : "unsupported";
        },

        async enable() {
            if (!this.supported()) {
                toast("Bu tarayıcı bildirimleri desteklemiyor. Uyarılar sayfa içinde gösterilecek.", "error");
                return "unsupported";
            }
            if (Notification.permission === "denied") {
                toast("Bildirimler engellenmiş. Adres çubuğundaki kilit simgesinden bu site için bildirimlere izin ver.", "error", 9000);
                updateBell();
                return "denied";
            }
            let permission = Notification.permission;
            if (permission !== "granted") {
                permission = await Notification.requestPermission();
            }
            updateBell();
            if (permission === "granted") {
                new Notification("SkinPulse", {
                    body: window.I18N ? I18N.t("Bildirimler açık. Alarm tetiklenince burada haber vereceğim.") : "Bildirimler açık. Alarm tetiklenince burada haber vereceğim.",
                    tag: "cs2-test"
                });
                this.start();
            }
            return permission;
        },

        start() {
            if (this.timer) return;
            this.poll();
            this.timer = setInterval(() => this.poll(), 30000);
        },

        async poll() {
            if (this.busy) return;
            this.busy = true;
            try {
                const response = await fetch(`${API_URL}/notification-history?limit=30`);
                if (!response.ok) return;
                const data = await response.json();
                const history = (data.history || []).filter(entry => Number.isFinite(Number(entry.id)));
                const maxId = history.reduce((max, entry) => Math.max(max, Number(entry.id)), 0);
                const stored = localStorage.getItem(LS.lastNotification);

                // İlk kez açılıyorsa eski bildirimleri gösterme.
                if (stored === null) {
                    localStorage.setItem(LS.lastNotification, String(maxId));
                    return;
                }

                const last = Number(stored) || 0;
                const fresh = history
                    .filter(entry => Number(entry.id) > last)
                    .sort((a, b) => Number(a.id) - Number(b.id));

                fresh.slice(-5).forEach(entry => this.show(entry));
                if (fresh.length) document.dispatchEvent(new CustomEvent("cs2:alerts-fired"));
                if (fresh.length > 5) toast(`${fresh.length - 5} alarm daha tetiklendi. Bildirim geçmişine bak.`, "info");
                if (maxId > last) localStorage.setItem(LS.lastNotification, String(maxId));
            } catch (error) {
                console.warn("Bildirim kontrolü başarısız:", error);
            } finally {
                this.busy = false;
            }
        },

        show(entry) {
            const direction = entry.condition === "below" ? "hedefin altına düştü" : "hedefin üstüne çıktı";
            const target = window.formatPrice(entry.target_price);
            const now = window.formatPrice(entry.triggered_price);
            // Bildirim metni DOM'da olmadığı için burada çevrilir (i18n.js).
            const T = text => (window.I18N ? I18N.t(text) : text);
            const title = T(`Fiyat alarmı: ${entry.item_name}`);
            const body = T(`Fiyat ${direction}. Hedef ${target}, şu an ${now}.`);

            const page = entry.item_id ? `item.html?id=${Number(entry.item_id)}`
                : entry.market_hash_name ? `market.html#skin=${encodeURIComponent(entry.market_hash_name)}` : "";

            toast(`<b>${esc(title)}</b><br>${esc(body)}` +
                (page ? `<br><a href="${esc(page)}">Skine git →</a>` : ""),
                entry.condition === "below" ? "success" : "warn", 12000);

            if (this.permission() === "granted" && entry.via !== "push") {     // push bildirimi zaten gösterildi
                try {
                    const notification = new Notification(title, {
                        body,
                        tag: `cs2-alert-${entry.alert_id || entry.id}`,
                        data: { url: page ? "/" + page : "/market.html#alerts" }
                    });
                    notification.onclick = () => {
                        window.focus();
                        if (page) window.location.href = page;
                        notification.close();
                    };
                } catch (error) {
                    console.warn("Bildirim gösterilemedi:", error);
                }
            }
            beep();
            flashTitle(`(1) ${entry.item_name}`);
        }
    };

    window.cs2Notify = NOTIFY;

    function beep() {
        try {
            const AudioCtx = window.AudioContext || window.webkitAudioContext;
            if (!AudioCtx) return;
            const ctx = new AudioCtx();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "sine";
            osc.frequency.value = 880;
            gain.gain.setValueAtTime(0.0001, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.15, ctx.currentTime + 0.02);
            gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.5);
            osc.connect(gain).connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.55);
        } catch { /* ses çalınamadı, sorun değil */ }
    }

    let titleTimer = null;
    function flashTitle(text) {
        const original = document.title;
        let count = 0;
        clearInterval(titleTimer);
        titleTimer = setInterval(() => {
            document.title = count % 2 === 0 ? text : original;
            count += 1;
            if (count > 9 || document.hasFocus()) {
                clearInterval(titleTimer);
                document.title = original;
            }
        }, 1000);
    }

    function updateBell() {
        const bell = document.getElementById("notifyToggle");
        if (!bell) return;
        const state = NOTIFY.permission();
        bell.innerHTML = state === "granted" ? ICON.bell : ICON.bellOff;
        bell.classList.toggle("x-on", state === "granted");
        bell.title = {
            granted: "Bildirimler açık (test bildirimi için tıkla)",
            denied: "Bildirimler engellenmiş: tarayıcı site ayarlarından izin ver",
            default: "Fiyat alarmları için bildirimleri aç",
            unsupported: "Tarayıcı bildirim desteklemiyor"
        }[state];
        document.dispatchEvent(new CustomEvent("cs2:notify-state"));
    }

    // script.js'teki eski bildirim fonksiyonlarını tek sisteme bağla.
    if (!isItemPage) {
        window.startNotificationPolling = () => NOTIFY.start();
        window.checkTriggeredNotifications = () => NOTIFY.poll();
        window.showPriceNotification = entry => NOTIFY.show(entry);
        window.enableNotifications = async function () {
            const result = await NOTIFY.enable();
            const messages = {
                granted: ["Tarayıcı bildirimleri açık. Sayfa açıkken alarm tetiklenince haber verilecek.", "success"],
                denied: ["Bildirim izni verilmedi. Uyarılar sayfa içinde gösterilecek.", "error"],
                default: ["Bildirim izni verilmedi.", "error"],
                unsupported: ["Bu tarayıcı bildirimleri desteklemiyor.", "error"]
            };
            const [text, type] = messages[result] || messages.default;
            if (typeof setMessage === "function") setMessage("notificationMessage", text, type);
        };

        // Alarm oluşturunca hedef zaten geçildiyse hemen bildir.
        if (typeof window.createAlert === "function") {
            const originalCreateAlert = window.createAlert;
            window.createAlert = async function (...args) {
                const result = await originalCreateAlert.apply(this, args);
                setTimeout(() => NOTIFY.poll(), 1200);
                return result;
            };
        }
    }

    /* ---------------- ÜST BAR DÜĞMELERİ ---------------- */

    function buildHeaderTools() {
        const header = document.querySelector(".site-header");
        if (!header || document.getElementById("headerTools")) return;

        const tools = el("div", { id: "headerTools", class: "x-header-tools" });
        tools.innerHTML = `
            <span id="fxRateLabel" class="x-fx-label"></span>
            <button type="button" id="currencyToggle" class="x-tool-btn x-currency" aria-label="Para birimi"></button>
            <button type="button" id="notifyToggle" class="x-tool-btn" aria-label="Bildirimler"></button>
            <button type="button" id="themeToggle" class="x-tool-btn" aria-label="Tema"></button>
        `;
        header.appendChild(tools);

        document.getElementById("currencyToggle").addEventListener("click", () => CURRENCY.toggle());
        document.getElementById("notifyToggle").addEventListener("click", () => NOTIFY.enable());
        document.getElementById("themeToggle").addEventListener("click", () => {
            THEME.set(THEME.get() === "light" ? "dark" : "light");
        });

        THEME.set(THEME.get());
        updateCurrencyButton();
        updateBell();
    }

    /* ---------------- BAŞLAT ---------------- */

    if (typeof Chart !== "undefined") {
        Chart.register(themePlugin, eventPlugin);
    }

    function init() {
        buildHeaderTools();
        CURRENCY.load();
        // Sayfa açıkken alarmları her zaman izle (izin yoksa sayfa içi uyarı).
        NOTIFY.start();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
