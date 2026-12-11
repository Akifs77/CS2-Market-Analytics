/* =========================================================
   CS2 MARKET ANALYTICS - DETAY SAYFASI EKLERİ (item-extras.js)
   item.js ve extras.js'ten SONRA yüklenir.
   - 2 Wear karşılaştırması
   - 5 Fiyat grafiğinin altında olay listesi
   - 6 Al/sat sinyali özeti
========================================================= */

(function () {
    "use strict";

    if (!itemId) return;

    const WEAR_COLORS = {
        FN: "#4aa3ff",
        MW: "#19c37d",
        FT: "#f5c518",
        WW: "#ff9f43",
        BS: "#f0474f"
    };

    let wearChart = null;
    let wearDays = 365;
    let wearData = null;
    let wearRequest = 0;

    function esc(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function signed(value, suffix = "%") {
        if (value === null || value === undefined || !Number.isFinite(Number(value))) return "--";
        const n = Number(value);
        return `${n > 0 ? "+" : ""}${n.toFixed(1)}${suffix}`;
    }

    /* ---------------- 6) SİNYAL ---------------- */

    async function loadSignal() {
        const badge = document.getElementById("signalBadge");
        const factorsBox = document.getElementById("signalFactors");
        if (!badge || !factorsBox) return;

        try {
            const response = await fetch(`${API_URL}/items/${encodeURIComponent(itemId)}/signal`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();

            badge.textContent = (data.label || "--").toUpperCase();
            badge.className = `x-signal-badge x-signal-${data.label_key || "unknown"}`;

            const needle = document.getElementById("signalNeedle");
            if (needle) {
                const max = data.max_score || 4;
                const score = Number(data.score) || 0;
                const pct = Math.max(0, Math.min(100, 50 + (score / max) * 50));
                needle.style.left = `${pct}%`;
                needle.hidden = data.score === null || data.score === undefined;
            }

            factorsBox.innerHTML = (data.factors || []).length
                ? data.factors.map(factor => {
                    const cls = factor.points > 0 ? "x-pos" : factor.points < 0 ? "x-neg" : "x-flat";
                    const pts = factor.points > 0 ? `+${factor.points}` : `${factor.points}`;
                    return `<div class="x-factor">
                        <span class="x-factor-name">${esc(factor.name)}</span>
                        <strong>${esc(factor.value)}</strong>
                        <small>${esc(factor.note)}</small>
                        <em class="${cls}">${esc(pts)}</em>
                    </div>`;
                }).join("")
                : `<p class="x-muted">${esc(data.message || "Sinyal hesaplanamadı.")}</p>`;

            const caution = document.getElementById("signalCaution");
            if (caution) {
                caution.hidden = !data.caution;
                caution.textContent = data.caution ? `⚠ ${data.caution}` : "";
            }

            const disclaimer = document.getElementById("signalDisclaimer");
            if (disclaimer && data.disclaimer) {
                disclaimer.textContent =
                    `Puan: ${data.score ?? "--"} (−4 pahalı … +4 ucuz). ${data.disclaimer}`;
            }
        } catch (error) {
            badge.textContent = "HESAPLANAMADI";
            badge.className = "x-signal-badge x-signal-unknown";
            factorsBox.innerHTML =
                `<p class="x-muted">Sinyal alınamadı. ${IS_LOCAL_SITE ? "Backend'i yeniden başlattın mı? " : ""}(${esc(error.message)})</p>`;
        }
    }

    /* ---------------- 2) WEAR KARŞILAŞTIRMASI ---------------- */

    async function loadWear(days = wearDays) {
        wearDays = days;
        const requestId = ++wearRequest;
        const message = document.getElementById("wearMessage");

        document.querySelectorAll("#wearButtons button").forEach(button => {
            button.classList.toggle("active", Number(button.dataset.wearDays) === days);
        });

        if (message) {
            message.hidden = false;
            message.textContent = wearData
                ? "Yükleniyor..."
                : "Aşınma fiyatları yükleniyor... (ilk seferde Steam'den 5 istek atıldığı için 20-30 sn sürebilir)";
        }

        try {
            const response = await fetch(
                `${API_URL}/items/${encodeURIComponent(itemId)}/wear-compare?days=${days}`
            );
            const data = await response.json().catch(() => null);
            if (!response.ok) throw new Error(data?.detail || `HTTP ${response.status}`);
            if (requestId !== wearRequest) return;

            wearData = data;
            renderWear();
        } catch (error) {
            if (requestId !== wearRequest) return;
            if (message) {
                message.hidden = false;
                message.textContent =
                    `Aşınma karşılaştırması alınamadı: ${error.message}.${IS_LOCAL_SITE ? " Backend'i yeniden başlattın mı?" : ""}`;
            }
        }
    }

    function renderWear() {
        const data = wearData;
        if (!data) return;

        const title = document.getElementById("wearTitle");
        if (title) title.textContent = data.base_name || "Aynı skin, farklı aşınma";

        const cards = document.getElementById("wearCards");
        const wears = data.wears || [];

        if (cards) {
            cards.innerHTML = wears.length ? wears.map(w => {
                const color = WEAR_COLORS[w.short] || "#f5c518";
                const link = w.tracked_item_id && String(w.tracked_item_id) !== String(itemId)
                    ? `<a href="item.html?id=${Number(w.tracked_item_id)}">detay →</a>`
                    : (w.is_current ? `<span class="x-tag">bu sayfa</span>` : "");
                return `<div class="x-wear-card ${w.is_current ? "x-current" : ""}" style="--wc:${color}">
                    <div class="x-wear-head"><i></i><b>${esc(w.short)}</b><span>${esc(w.wear)}</span></div>
                    <strong>${w.current_price ? formatPrice(w.current_price) : "Fiyat yok"}</strong>
                    <small>${w.premium_vs_cheapest_percent ? `En ucuzdan ${signed(w.premium_vs_cheapest_percent)} pahalı` : (w.current_price ? "En ucuz aşınma" : "")}</small>
                    <small>Dönem: ${signed(w.period_change_percent)} · Günlük satış: ${w.avg_daily_volume_30d ?? "--"}</small>
                    ${link}
                </div>`;
            }).join("") : `<p class="x-muted">Bu skin için Steam'de aşınma fiyatı bulunamadı.</p>`;
        }

        const message = document.getElementById("wearMessage");
        const notes = [data.message, ...(data.errors || [])].filter(Boolean);
        if (message) {
            message.textContent = notes.join(" ");
            message.hidden = data.has_history && !(data.errors || []).length;
        }

        drawWearChart(wears, data.has_history);
    }

    function drawWearChart(wears, hasHistory) {
        const canvas = document.getElementById("wearCompareChart");
        if (!canvas || typeof Chart === "undefined") return;

        if (wearChart) {
            wearChart.destroy();
            wearChart = null;
        }

        const rate = window.cs2Currency?.active() ? window.cs2Currency.rate : 1;

        if (!hasHistory) {
            // Geçmiş yoksa güncel fiyatlarla çubuk grafik.
            const priced = wears.filter(w => w.current_price);
            wearChart = new Chart(canvas, {
                type: "bar",
                data: {
                    labels: priced.map(w => w.short),
                    datasets: [{
                        label: "Güncel fiyat",
                        data: priced.map(w => w.current_price * rate),
                        backgroundColor: priced.map(w => WEAR_COLORS[w.short] || "#f5c518"),
                        borderRadius: 6
                    }]
                },
                options: baseOptions(false)
            });
            renderEventList("wearEvents", null);
            return;
        }

        // Tüm wear tarihlerini birleştir; eksik günler boş kalsın (çizgi birleşir).
        const allDates = Array.from(new Set(
            wears.flatMap(w => (w.series || []).map(p => p.date))
        )).sort();

        const datasets = wears.filter(w => (w.series || []).length).map(w => {
            const map = new Map(w.series.map(p => [p.date, p.price]));
            return {
                label: `${w.short} · ${w.wear}`,
                data: allDates.map(d => (map.has(d) ? map.get(d) * rate : null)),
                borderColor: WEAR_COLORS[w.short] || "#f5c518",
                backgroundColor: "transparent",
                borderWidth: w.is_current ? 2.5 : 1.6,
                pointRadius: 0,
                tension: 0.15,
                spanGaps: true
            };
        });

        wearChart = new Chart(canvas, {
            type: "line",
            data: { labels: allDates, datasets },
            options: baseOptions(true)
        });

        renderEventList("wearEvents", allDates);
    }

    function baseOptions(isLine) {
        const symbol = window.cs2Currency?.active() ? "₺" : "$";
        const money = value => symbol + Number(value).toLocaleString(symbol === "₺" ? "tr-TR" : "en-US", {
            maximumFractionDigits: value >= 100 ? 0 : 2
        });
        return {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: {
                legend: { display: isLine, labels: { color: "#cfd6df", boxWidth: 12 } },
                tooltip: {
                    callbacks: {
                        label: context => `${context.dataset.label}: ${context.raw === null ? "--" : money(context.raw)}`
                    }
                }
            },
            scales: {
                x: {
                    ticks: {
                        color: "#8a94a3",
                        maxTicksLimit: 8,
                        maxRotation: 0,
                        callback: function (value) {
                            const label = String(this.getLabelForValue(value));
                            return /^\d{4}-\d{2}-\d{2}$/.test(label)
                                ? new Date(label + "T00:00:00").toLocaleDateString(window.I18N ? I18N.locale : "tr-TR", wearDays > 365
                                    ? { month: "short", year: "2-digit" }
                                    : { day: "2-digit", month: "short" })
                                : label;
                        }
                    },
                    grid: { color: "rgba(255,255,255,0.05)" }
                },
                y: {
                    type: isLine && wearScaleLog() ? "logarithmic" : "linear",
                    ticks: { color: "#8a94a3", callback: value => money(value) },
                    grid: { color: "rgba(255,255,255,0.05)" }
                }
            }
        };
    }

    // FN ile BS arasında fark çok büyükse logaritmik eksen daha okunaklı.
    function wearScaleLog() {
        const prices = (wearData?.wears || []).map(w => w.current_price).filter(Boolean);
        if (prices.length < 2) return false;
        return Math.max(...prices) / Math.min(...prices) > 6;
    }

    function initWear() {
        const section = document.getElementById("wearSection");
        if (!section) return;

        document.querySelectorAll("#wearButtons button").forEach(button => {
            button.addEventListener("click", () => loadWear(Number(button.dataset.wearDays)));
        });

        // Bölüm ekrana gelince yükle (Steam'e gereksiz istek atma).
        if ("IntersectionObserver" in window) {
            const observer = new IntersectionObserver(entries => {
                if (entries.some(entry => entry.isIntersecting)) {
                    observer.disconnect();
                    loadWear(wearDays);
                }
            }, { rootMargin: "200px" });
            observer.observe(section);
        } else {
            loadWear(wearDays);
        }
    }

    /* ---------------- 5) FİYAT GRAFİĞİ OLAY LİSTESİ ---------------- */

    function renderPriceEvents() {
        if (typeof priceChart === "undefined" || !priceChart) return;
        renderEventList("priceEvents", priceChart.$eventDates || null);
    }

    if (typeof window.changeChart === "function") {
        const originalChangeChart = window.changeChart;
        window.changeChart = async function (...args) {
            const result = originalChangeChart.apply(this, args);
            renderPriceEvents();
            return result;
        };
    }

    document.addEventListener("cs2:events", () => {
        renderPriceEvents();
        if (wearData) renderEventList("wearEvents", wearData.has_history
            ? Array.from(new Set(wearData.wears.flatMap(w => (w.series || []).map(p => p.date)))).sort()
            : null);
    });

    document.addEventListener("cs2:currency", () => {
        if (wearData) renderWear();
    });

    /* ---------------- BAŞLAT ---------------- */

    function init() {
        loadSignal();
        initWear();
        // İlk grafik çizildikten sonra olay listesini göster.
        setTimeout(renderPriceEvents, 1500);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
