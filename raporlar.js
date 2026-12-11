/* =========================================================
   CS2 MARKET ANALYTICS - RAPORLAR
   - Geri test raporu (Tahmin sekmesi): /backtest/report
   - Envanter değeri grafiği (Envanter sekmesi): /inventory/history
   script.js, config.js ve i18n.js'den SONRA yüklenir.
========================================================= */

(function () {
    "use strict";

    const $ = id => document.getElementById(id);
    // Önce {n}/{x} yerlerini doldur, sonra çevir (sözlük kalıpları hazır metinle eşleşir).
    const T = (s, vars) => {
        const filled = vars ? String(s).replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m)) : s;
        return typeof window.t === "function" ? window.t(filled) : filled;
    };
    const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
    const pct = (v, digits = 1) => (v === null || v === undefined || !Number.isFinite(Number(v)))
        ? "--" : `${Number(v).toFixed(digits)}%`;

    // Kısa model adları (tablo ve kartlar için); sözlükte EN karşılıkları var.
    const MODEL_SHORT = {
        naive: "Sabit fiyat",
        drift: "Trend sürüklenmesi (drift)",
        moving_average: "30 günlük ortalama",
        holt: "Holt üstel düzeltme",
        linear_regression: "Doğrusal regresyon",
    };

    /* =====================================================
       GERİ TEST RAPORU
    ===================================================== */

    const report = { data: null, loading: false, loadedOnce: false };

    async function loadReport(refresh = false) {
        if (report.loading || !$("backtestReport")) return;
        report.loading = true;
        const horizon = Number($("rpHorizon")?.value || 7);
        const msg = $("rpMessage");
        const btn = $("rpRefresh");
        if (btn) btn.disabled = true;
        if (msg) { msg.className = "rp-message"; msg.textContent = T("Geri testler hesaplanıyor..."); }

        try {
            const data = await apiRequest(`/backtest/report?horizon=${horizon}${refresh ? "&refresh=true" : ""}`);
            report.data = data;
            report.loadedOnce = true;
            renderReport(data);
            if (msg) msg.textContent = data.generated_at
                ? T("Son hesaplama: {x}", { x: new Date(data.generated_at).toLocaleString() })
                : "";
        } catch (error) {
            console.error("Backtest report error:", error);
            if (msg) { msg.className = "rp-message rp-error"; msg.textContent = T("Rapor yüklenemedi: {x}", { x: error.message }); }
            const rows = $("rpRows");
            if (rows) rows.innerHTML = `<tr><td colspan="7" class="rp-empty">${esc(T("Rapor yüklenemedi"))}</td></tr>`;
        } finally {
            report.loading = false;
            if (btn) btn.disabled = false;
        }
    }

    function renderReport(data) {
        const s = data.summary || {};
        const models = s.models || {};

        $("rpEvaluated").textContent = `${s.evaluated ?? 0} / ${s.total ?? 0}`;
        $("rpSkipped").textContent = s.skipped
            ? T("Verisi yetersiz skin: {n}", { n: s.skipped })
            : T("Tüm skinler test edildi");
        $("rpBeats").textContent = s.evaluated ? `${s.beats_naive} (${pct(s.beats_naive_percent, 0)})` : "--";
        $("rpBeatsSub").textContent = T("\"Fiyat aynı kalır\" tahmininden iyi");
        $("rpMedianMape").textContent = pct(s.median_mape_percent, 2);

        const ranked = Object.entries(models).sort((a, b) => b[1].wins - a[1].wins
            || (a[1].avg_mape_percent ?? 1e9) - (b[1].avg_mape_percent ?? 1e9));
        const top = ranked[0];
        if (top && top[1].wins > 0) {
            $("rpTopModel").textContent = T(MODEL_SHORT[top[0]] || top[1].name);
            $("rpTopModelSub").textContent = T("Kazandığı skin: {n}", { n: top[1].wins });
        } else {
            $("rpTopModel").textContent = "--";
            $("rpTopModelSub").textContent = "";
        }

        renderModels(ranked, s.evaluated || 0);
        renderRows(data.items || []);
    }

    function renderModels(ranked, evaluated) {
        const box = $("rpModels");
        if (!box) return;
        if (!evaluated) {
            box.innerHTML = `<p class="rp-note">${esc(T("Karşılaştırma için yeterli geçmiş veri yok."))}</p>`;
            return;
        }
        const bestKey = ranked[0]?.[0];
        box.innerHTML = ranked.map(([key, m]) => {
            const share = evaluated ? (m.wins / evaluated) * 100 : 0;
            return `
                <div class="rp-model${key === bestKey && m.wins ? " rp-best" : ""}">
                    <div class="rp-model-name">${esc(T(m.name))}
                        <small>${esc(T("Kazandığı skin: {n}", { n: m.wins }))}</small>
                    </div>
                    <div class="rp-bar" title="${share.toFixed(0)}%"><i style="width:${share.toFixed(1)}%"></i></div>
                    <div class="rp-model-stat">${pct(m.avg_mape_percent, 2)}<small>${esc(T("ort. MAPE"))}</small></div>
                    <div class="rp-model-stat">${key === "naive" ? "--" : pct(m.avg_directional_accuracy_percent, 0)}<small>${esc(T("yön isabeti"))}</small></div>
                </div>`;
        }).join("");
    }

    function renderRows(items) {
        const body = $("rpRows");
        if (!body) return;
        if (!items.length) {
            body.innerHTML = `<tr><td colspan="7" class="rp-empty">${esc(T("Takip edilen skin yok."))}</td></tr>`;
            return;
        }
        body.innerHTML = items.map(row => {
            const link = `item.html?id=${Number(row.item_id)}`;
            if (!row.success) {
                return `
                    <tr data-href="${link}">
                        <td data-no-i18n><b>${esc(row.name)}</b></td>
                        <td colspan="6" class="rp-flat">${esc(T("Veri yetersiz: {n} gün var, {x} gün gerekli", { n: row.data_points, x: row.required_points }))}</td>
                    </tr>`;
            }
            const imp = row.improvement_vs_naive_percent;
            const impCls = imp > 0.05 ? "rp-up" : imp < -0.05 ? "rp-down" : "rp-flat";
            const impText = imp === null || imp === undefined ? "--"
                : row.best_model === "naive" ? T("Naive en iyi")
                : `${Math.abs(imp).toFixed(1)}% ${T(imp >= 0 ? "daha az hata" : "daha fazla hata")}`;
            const dir = row.directional_accuracy_percent;
            const dirCls = dir === null || dir === undefined ? "rp-flat" : dir >= 55 ? "rp-up" : dir < 45 ? "rp-down" : "rp-flat";
            return `
                <tr data-href="${link}" title="${esc(T("Skin detayını aç"))}">
                    <td data-no-i18n><b>${esc(row.name)}</b></td>
                    <td><span class="rp-tag${row.beats_naive ? " rp-win" : ""}">${esc(T(MODEL_SHORT[row.best_model] || row.best_model_name))}</span></td>
                    <td class="ma-num">${pct(row.mape_percent, 2)}</td>
                    <td class="ma-num">${pct(row.naive_mape_percent, 2)}</td>
                    <td class="ma-num ${impCls}">${esc(impText)}</td>
                    <td class="ma-num ${dirCls}">${row.best_model === "naive" ? "--" : pct(dir, 0)}</td>
                    <td class="ma-num">${Number(row.test_points) || "--"}</td>
                </tr>`;
        }).join("");
    }

    function downloadReportCsv() {
        const data = report.data;
        if (!data || !(data.items || []).length) return;
        const head = ["skin", "horizon_days", "best_model", "mape_percent", "naive_mape_percent",
            "improvement_vs_naive_percent", "directional_accuracy_percent", "mae", "naive_mae",
            "test_points", "test_start", "test_end", "data_points"];
        const cell = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
        const lines = [head.join(";")].concat(data.items.map(r => [
            r.name, data.horizon, r.best_model ?? "", r.mape_percent, r.naive_mape_percent,
            r.improvement_vs_naive_percent, r.directional_accuracy_percent, r.mae, r.naive_mae,
            r.test_points, r.test_start, r.test_end, r.data_points,
        ].map(cell).join(";")));
        const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `backtest-report-${data.horizon}d-${new Date().toISOString().slice(0, 10)}.csv`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    }

    function setupReport() {
        if (!$("backtestReport")) return;
        $("rpHorizon")?.addEventListener("change", () => loadReport(false));
        $("rpRefresh")?.addEventListener("click", () => loadReport(true));
        $("rpCsv")?.addEventListener("click", downloadReportCsv);
        $("rpRows")?.addEventListener("click", event => {
            const tr = event.target.closest("tr[data-href]");
            if (tr) location.href = tr.dataset.href;
        });

        // Sekme ilk açıldığında yükle (sayfa #forecast ile açıldıysa hemen).
        const lazy = () => { if (!report.loadedOnce) loadReport(false); };
        document.querySelectorAll('[data-tab="forecast"]').forEach(b => b.addEventListener("click", lazy));
        if ($("tab-forecast")?.classList.contains("active") || location.hash === "#forecast") lazy();
    }

    /* =====================================================
       ENVANTER DEĞERİ GRAFİĞİ
    ===================================================== */

    const inv = { days: 90, chart: null, data: null, timer: null, seq: 0 };
    const money = v => (typeof window.formatPrice === "function" ? window.formatPrice(v) : `$${Number(v).toFixed(2)}`);
    const signedMoney = v => (v > 0 ? "+" : v < 0 ? "−" : "") + money(Math.abs(v));
    const shortDate = iso => {
        const d = new Date(iso + "T00:00:00");
        return d.toLocaleDateString(document.documentElement.lang === "en" ? "en-US" : "tr-TR", { day: "numeric", month: "short" });
    };

    function cssVar(name, fallback) {
        const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
        return v || fallback;
    }

    async function loadInventoryHistory() {
        if (!$("invHistoryCard")) return;
        const seq = ++inv.seq;
        try {
            const data = await apiRequest(`/inventory/history?days=${inv.days}`);
            if (seq !== inv.seq) return;            // eski istek, yenisi geldi
            inv.data = data;
            renderInventoryHistory();
        } catch (error) {
            if (seq !== inv.seq) return;
            console.error("Inventory history error:", error);
            inv.data = null;
            renderInventoryHistory(T("Grafik yüklenemedi"));
        }
    }

    function scheduleInventoryHistory() {
        clearTimeout(inv.timer);
        inv.timer = setTimeout(loadInventoryHistory, 150);
    }

    function setStat(id, text, cls) {
        const node = $(id);
        if (!node) return;
        node.textContent = text;
        if (cls !== undefined) node.className = cls;
    }

    function renderInventoryHistory(errorText) {
        const data = inv.data;
        const points = (data?.points || []).filter(p => p.units > 0);
        const empty = $("invHistoryEmpty");
        const canvas = $("invHistoryChart");
        const s = data?.summary;

        if (!points.length || !s) {
            if (inv.chart) { inv.chart.destroy(); inv.chart = null; }
            if (empty) { empty.hidden = false; empty.textContent = errorText || T("Grafik için envantere skin ekle."); }
            ["invHistPnl", "invHistPeak", "invHistLow"].forEach(id => setStat(id, "--", ""));
            ["invHistPnlSub", "invHistPeakDate", "invHistLowDate"].forEach(id => setStat(id, " "));
            return;
        }
        if (empty) empty.hidden = true;

        const pnlCls = s.pnl_change > 0 ? "rp-up" : s.pnl_change < 0 ? "rp-down" : "";
        setStat("invHistPnl", signedMoney(s.pnl_change), pnlCls);
        setStat("invHistPnlSub", T("{x} tarihinden beri", { x: shortDate(s.start_date) }));
        setStat("invHistPeak", money(s.peak_value));
        setStat("invHistPeakDate", shortDate(s.peak_date));
        setStat("invHistLow", money(s.low_value));
        setStat("invHistLowDate", shortDate(s.low_date));

        if (typeof Chart === "undefined" || !canvas) return;

        const yellow = cssVar("--t-yellow", "#f5c518");
        const muted = cssVar("--t-muted", "#8a94a3");
        const grid = cssVar("--t-border", "#232a33");
        const labels = points.map(p => shortDate(p.date));
        const datasets = [
            {
                label: T("Değer"),
                data: points.map(p => p.value),
                borderColor: yellow,
                backgroundColor: yellow + "22",
                fill: true,
                borderWidth: 2,
                pointRadius: 0,
                tension: 0.25,
            },
            {
                label: T("Maliyet"),
                data: points.map(p => p.cost),
                borderColor: muted,
                borderDash: [5, 4],
                borderWidth: 1.5,
                pointRadius: 0,
                stepped: true,
                fill: false,
            },
        ];

        if (inv.chart) {
            inv.chart.data.labels = labels;
            inv.chart.data.datasets.forEach((ds, i) => { ds.data = datasets[i].data; ds.label = datasets[i].label; });
            inv.chart.update("none");
            return;
        }

        inv.chart = new Chart(canvas, {
            type: "line",
            data: { labels, datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: { labels: { color: muted, boxWidth: 14 } },
                    tooltip: {
                        callbacks: {
                            label: ctx => `${ctx.dataset.label}: ${money(ctx.parsed.y)}`,
                            afterBody: items => {
                                const p = points[items[0]?.dataIndex];
                                return p ? `${T("Kâr / Zarar")}: ${signedMoney(p.pnl)}` : "";
                            },
                        },
                    },
                },
                scales: {
                    x: { ticks: { color: muted, maxTicksLimit: 8, autoSkip: true }, grid: { display: false } },
                    y: { ticks: { color: muted, callback: v => money(v) }, grid: { color: grid } },
                },
            },
        });
    }

    function setupInventoryHistory() {
        const card = $("invHistoryCard");
        if (!card) return;
        card.querySelectorAll(".rp-range [data-days]").forEach(btn => btn.addEventListener("click", () => {
            card.querySelectorAll(".rp-range [data-days]").forEach(b => b.classList.toggle("active", b === btn));
            inv.days = Number(btn.dataset.days) || 90;
            loadInventoryHistory();
        }));
        // Envanter her yüklendiğinde (ekleme, silme, düzenleme) grafik de yenilenir.
        document.addEventListener("cs2:inventory", scheduleInventoryHistory);
        // Para birimi değişince eksen ve kutular yeniden yazılsın.
        document.addEventListener("cs2:currency", () => {
            if (inv.chart) { inv.chart.destroy(); inv.chart = null; }
            renderInventoryHistory();
        });
    }

    document.addEventListener("DOMContentLoaded", () => {
        setupReport();
        setupInventoryHistory();
    });
})();
