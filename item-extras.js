/* =========================================================
   SKINPULSE - DETAY SAYFASI EKLERİ (item-extras.js)
   item.js ve extras.js'ten SONRA yüklenir.
   - 2 Wear karşılaştırması
   - 5 Fiyat grafiğinin altında olay listesi
   - 6 Al/sat sinyali özeti
   - Fiyat alarmı formu ve bu skinin aktif alarmları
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

    // Açık temada sarı ve turuncu çizgi beyaz üstünde okunmuyordu.
    const WEAR_COLORS_LIGHT = {
        FN: "#1f6fc4",
        MW: "#15814e",
        FT: "#8a6a00",
        WW: "#b85c00",
        BS: "#c4372e"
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

    let signalSource = "steam";   // sunucu hangi pazarın satışlarını kullandığını söyler

    async function loadSignal() {
        const badge = document.getElementById("signalBadge");
        const factorsBox = document.getElementById("signalFactors");
        if (!badge || !factorsBox) return;

        try {
            const response = await fetch(`${API_URL}/items/${encodeURIComponent(itemId)}/signal`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();

            const scored = data.score !== null && data.score !== undefined;
            signalSource = scored ? data.source || "steam" : null;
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
                caution.textContent = data.caution ? `${data.caution}` : "";
            }

            const disclaimer = document.getElementById("signalDisclaimer");
            if (disclaimer && data.disclaimer) {
                disclaimer.textContent = scored
                    ? `Puan: ${data.score} (−4 pahalı … +4 ucuz). ${data.disclaimer}` : data.disclaimer;
            }
        } catch (error) {
            signalSource = null;
            badge.textContent = "HESAPLANAMADI";
            badge.className = "x-signal-badge x-signal-unknown";
            console.error("Signal error:", error);
            factorsBox.innerHTML = `<p class="x-muted" data-no-i18n></p>`;
            factorsBox.firstChild.textContent = ipText("Sinyal şu an alınamadı.", "The signal is not available right now.");
            if (document.getElementById("signalNeedle")) document.getElementById("signalNeedle").hidden = true;
        }
    }

    // Market penceresi aynı skini Skinport satışlarıyla etiketler; sonuç farklıysa nedenini söyle.
    async function explainMarketLabel(item) {
        const box = document.getElementById("signalSource");
        if (!box) return;
        if (!signalSource) { box.textContent = ""; return; }   // etiket yok: açıklanacak bir şey de yok
        const market = signalSource === "skinport" ? "Skinport" : "Steam";
        const basis = ipText(`Bu etiket ${market} satış geçmişinden hesaplanır.`, `This label is calculated from ${market} sales history.`);
        box.textContent = basis;
        const name = item.market_hash_name || (item.wear ? `${item.name} (${item.wear})` : item.name);
        try {
            const response = await fetch(`${API_URL}/market/skin?name=${encodeURIComponent(name)}`);
            if (!response.ok) return;
            const other = (await response.json()).market || {};
            const label = {
                cheap: ipText("ucuz görünüyor", "looks cheap"),
                neutral: ipText("nötr", "neutral"),
                expensive: ipText("pahalı görünüyor", "looks expensive")
            }[other.signal?.key];
            if (!label || !other.price || market === "Skinport") return;
            box.textContent = basis + " " + ipText(
                `Market penceresi ise Skinport satışlarına bakar: orada fiyat ${formatPrice(other.price)}, etiket “${label}”. İki pazarın fiyatı farklı olduğu için sonuçlar ayrışabilir.`,
                `The market window looks at Skinport sales instead: there the price is ${formatPrice(other.price)} and the label is “${label}”. The two markets have different prices, so the results can differ.`);
        } catch (error) { /* ilk cümle yeterli */ }
    }

    /* ---------------- 2) WEAR KARŞILAŞTIRMASI ---------------- */

    async function loadWear(days = wearDays) {
        wearDays = days;
        const requestId = ++wearRequest;

        document.querySelectorAll("#wearButtons button").forEach(button => {
            const on = Number(button.dataset.wearDays) === days;
            button.classList.toggle("active", on);
            button.setAttribute("aria-pressed", String(on));
        });

        setChartMessage("wearMessage", wearData
            ? ipText("Yükleniyor...", "Loading...")
            : ipText("Aşınma fiyatları yükleniyor. İlk seferde 20-30 saniye sürebilir.",
                "Loading wear prices. The first time can take 20-30 seconds."));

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
            console.error("Wear error:", error);
            setChartMessage("wearMessage", ipText("Aşınma fiyatları alınamadı.", "The wear prices could not be loaded."),
                () => loadWear(wearDays));
        }
    }

    function renderWear() {
        const data = wearData;
        if (!data) return;

        const cards = document.getElementById("wearCards");
        const wears = data.wears || [];

        if (cards) {
            const cheapest = ipText("en ucuz", "cheapest");
            cards.innerHTML = wears.length ? `
                <table class="sp-table x-wear-table">
                    <thead><tr>
                        <th>${ipText("Aşınma", "Wear")}</th>
                        <th>${ipText("Fiyat", "Price")}</th>
                        <th>${ipText("En ucuza göre", "Vs. cheapest")}</th>
                        <th>${ipText("Dönem", "Period")}</th>
                        <th>${ipText("Günlük satış", "Sales a day")}</th>
                    </tr></thead>
                    <tbody>${wears.map(w => {
                        const name = `<b>${esc(w.short)}</b> <span>${esc(w.wear)}</span>`;
                        const other = w.tracked_item_id && String(w.tracked_item_id) !== String(itemId);
                        const change = Number(w.period_change_percent);
                        return `<tr class="${w.is_current ? "is-used" : ""}">
                            <th scope="row"><i class="sp-swatch" style="background:${wearColor(w.short)}"></i>${other
                                ? `<a href="item.html?id=${Number(w.tracked_item_id)}">${name}</a>` : name}</th>
                            <td>${w.current_price ? formatPrice(w.current_price) : ipText("fiyat yok", "no price")}</td>
                            <td>${w.premium_vs_cheapest_percent ? signed(w.premium_vs_cheapest_percent) : w.current_price ? cheapest : "–"}</td>
                            <td class="${change > 0 ? "positive" : change < 0 ? "negative" : ""}">${w.period_change_percent == null ? "–" : signed(w.period_change_percent)}</td>
                            <td>${w.avg_daily_volume_30d ?? "–"}</td>
                        </tr>`;
                    }).join("")}</tbody>
                </table>` : `<p class="x-muted">Bu skin için Steam'de aşınma fiyatı bulunamadı.</p>`;
        }

        // Kısmi sorunlar grafiğin üstünü örtmesin: altında yazılır.
        const note = document.getElementById("wearNote");
        if (note) note.textContent = [data.message, ...(data.errors || [])].filter(Boolean).join(" ");
        const drawable = wears.some(w => w.current_price || (w.series || []).length);
        setChartMessage("wearMessage", !drawable
            ? ipText("Bu skin için aşınma fiyatı bulunamadı.", "No wear prices were found for this skin.")
            : typeof Chart === "undefined"
                ? ipText("Grafik çizilemedi; fiyatlar yukarıdaki tabloda.", "The chart could not be drawn; prices are in the table above.")
                : "");

        drawWearChart(wears, data.has_history);
        describeWear(wears, data.has_history);
    }

    // İlk kayıttan sonuncuya bütün takvim günleri: kayıtsız günler eksende yer tutar.
    function wearDates(wears) {
        const known = wears.flatMap(w => (w.series || []).map(p => p.date)).sort();
        const dates = [];
        for (let day = known[0]; day && day <= known[known.length - 1]; day = shiftDay(day, 1)) dates.push(day);
        return dates;
    }

    function wearColor(short) {
        const light = document.documentElement.dataset.theme === "light";
        return (light ? WEAR_COLORS_LIGHT : WEAR_COLORS)[short] || "#8a94a3";
    }

    function describeWear(wears, hasHistory) {
        const text = wears.filter(w => w.current_price)
            .map(w => `${w.short} ${formatPrice(w.current_price)}`).join(", ");
        document.getElementById("wearCompareChart")?.setAttribute("aria-label",
            ipText("Aşınma fiyatları grafiği. ", "Wear price chart. ") + text);
        const axis = document.getElementById("wearAxisNote");
        if (axis) axis.textContent = hasHistory && wearScaleLog()
            ? ipText("Dikey eksen logaritmik: eşit yükseklik, eşit yüzde değişim demektir.",
                "The vertical axis is logarithmic: equal height means equal percentage change.")
            : "";
    }

    // Çizginin sonuna aşınma kısaltmasını yazar: çizgiler yalnızca renkle ayrılmasın.
    const wearLabels = {
        id: "ipWearLabels",
        afterDatasetsDraw(chart) {
            const used = [];
            const ends = chart.data.datasets.map((dataset, index) => {
                if (!dataset.short || !chart.isDatasetVisible(index)) return null;
                const points = chart.getDatasetMeta(index).data;
                let last = dataset.data.length - 1;
                while (last >= 0 && dataset.data[last] === null) last--;
                return last < 0 ? null : { text: dataset.short, color: wearColor(dataset.short), y: points[last].y };
            }).filter(Boolean).sort((a, b) => a.y - b.y);
            const ctx = chart.ctx;
            ctx.save();
            ctx.font = "600 12px 'IBM Plex Sans', sans-serif";
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ends.forEach(end => {
                const y = Math.max(end.y, used.length ? used[used.length - 1] + 14 : -Infinity);
                used.push(y);
                ctx.fillStyle = end.color;
                ctx.fillText(end.text, chart.chartArea.right + 6, y);
            });
            ctx.restore();
        }
    };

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
                        backgroundColor: priced.map(w => wearColor(w.short)),
                        borderRadius: 0
                    }]
                },
                options: baseOptions(false)
            });
            makeChartReadable(wearChart);
            renderEventList("wearEvents", null);
            return;
        }

        const allDates = wearDates(wears);

        const datasets = wears.filter(w => (w.series || []).length).map(w => {
            const map = new Map(w.series.map(p => [p.date, p.price]));
            return {
                label: `${w.short} · ${w.wear}`,
                short: w.short,
                data: allDates.map(d => (map.has(d) ? map.get(d) * rate : null)),
                borderColor: () => wearColor(w.short),
                backgroundColor: () => wearColor(w.short),
                segment: gapSegment,
                borderWidth: w.is_current ? 2.5 : 1.6,
                pointRadius: 0,
                tension: 0,
                spanGaps: true
            };
        });

        wearChart = new Chart(canvas, {
            type: "line",
            data: { labels: allDates, datasets },
            options: baseOptions(true),
            plugins: [wearLabels]
        });
        wearChart.$eventDates = allDates;
        makeChartReadable(wearChart);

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
            animation: false,
            interaction: { mode: "index", intersect: false },
            layout: { padding: { right: isLine ? 30 : 0 } },
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        title: tooltipTitle,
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
                    // Logaritmik eksende yalnızca 1-2-5 katları: yazılar üst üste binmesin.
                    afterBuildTicks: axis => {
                        if (axis.type !== "logarithmic") return;
                        const neat = axis.ticks.filter(tick => /^[125]e/.test(Number(tick.value).toExponential()));
                        if (neat.length >= 2) axis.ticks = neat;
                    },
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
        if (wearData) renderEventList("wearEvents", wearData.has_history ? wearDates(wearData.wears) : null);
    });

    document.addEventListener("cs2:currency", () => {
        if (wearData) renderWear();
        if (currentItem) explainMarketLabel(currentItem);
    });

    document.addEventListener("cs2:theme", () => { if (wearData) renderWear(); });

    /* ---------------- FİYAT ALARMI ---------------- */

    const $ = id => document.getElementById(id);
    let alertsRequest = 0;
    let alertsTimer = null;
    let alarmBusy = false;

    // Hedef her zaman USD'dir; TL seçiliyse karşılığı da yazılır.
    function money(value) {
        return window.formatUsd(value) + (window.cs2Currency?.active() ? ` (≈ ${formatPrice(value)})` : "");
    }

    // "27.50", "27,50", "$1,234.50", "1.234,50" -> sayı. Anlaşılan değer ipucunda da yazar.
    function readTarget(text) {
        let raw = String(text).replace(/[\s$]/g, "");
        if (!/^[\d.,]+$/.test(raw)) return NaN;
        const last = Math.max(raw.lastIndexOf("."), raw.lastIndexOf(","));
        if (last >= 0) {
            const mark = raw[last];
            const thousands = raw.split(mark).length > 2 || (raw.length - last - 1 === 3 && !/^0?[.,]/.test(raw));
            const whole = raw.slice(0, last).replace(/[.,]/g, "");
            raw = thousands ? raw.replace(/[.,]/g, "") : `${whole || "0"}.${raw.slice(last + 1)}`;
        }
        const value = Math.round(Number(raw) * 100) / 100;
        return value > 0 ? value : NaN;
    }

    // Yön seçtirmeye gerek yok: hedef şimdiki fiyatın altındaysa düşüş, üstündeyse yükseliş alarmı.
    function readAlarm() {
        const target = readTarget($("itemAlarmTarget").value);
        const price = window.SP_ITEM_PRICE;
        if (!Number.isFinite(target)) return { error: ipText("Geçerli bir fiyat yaz, örneğin 27.50.", "Enter a valid price, for example 27.50.") };
        if (Math.abs(target - price) < 0.005) return { error: ipText("Hedef şu anki fiyatla aynı. Daha düşük ya da daha yüksek bir fiyat yaz.",
            "The target equals the current price. Enter a lower or higher one.") };
        return { target, condition: target < price ? "below" : "above" };
    }

    function ruleText(condition, target) {
        return condition === "below"
            ? ipText(`${money(target)} ya da altına inince`, `at or below ${money(target)}`)
            : ipText(`${money(target)} ya da üstüne çıkınca`, `at or above ${money(target)}`);
    }

    function renderAlarmHint() {
        const price = window.SP_ITEM_PRICE;
        if (!price) return;
        const now = ipText(`Şu anki fiyat ${money(price)}. `, `The price now is ${money(price)}. `);
        const input = $("itemAlarmTarget");
        const alarm = readAlarm();
        const empty = !input.value.trim();
        input.setAttribute("aria-invalid", String(Boolean(alarm.error) && !empty));
        $("itemAlarmHint").textContent = now + (empty
            ? ipText("Hedefi yaz ya da hazır yüzdelerden birini seç.", "Type a target or pick a percentage.")
            : alarm.error || ipText(`Alarm, fiyat ${ruleText(alarm.condition, alarm.target)} çalar (${percentText((alarm.target / price - 1) * 100)}).`,
                `The alert goes off when the price is ${ruleText(alarm.condition, alarm.target)} (${percentText((alarm.target / price - 1) * 100)}).`));
        document.querySelectorAll("#itemAlarmChips button").forEach(chip =>
            chip.setAttribute("aria-pressed", String(!alarm.error && chipTarget(chip) === alarm.target)));
    }

    // Çok ucuz skinlerde yüzde 5 bir sentten azdır: hedef en az 1 sent uzakta olsun.
    function chipTarget(chip) {
        const price = window.SP_ITEM_PRICE;
        const pct = Number(chip.dataset.pct);
        const target = Math.round(price * (100 + pct)) / 100;
        const cent = pct < 0 ? Math.min(target, price - 0.01) : Math.max(target, price + 0.01);
        return Math.max(0.01, Math.round(cent * 100) / 100);
    }

    function toggleAlarmForm(open) {
        $("itemAlarmForm").hidden = !open;
        $("itemAlarmOpen").setAttribute("aria-expanded", String(open));
        if (!open) return;
        setAlarmResult("");
        renderAlarmHint();
        $("itemAlarmTarget").focus();
    }

    function setAlarmResult(text, failed, withLink) {
        const box = $("itemAlarmResult");
        box.className = "ip-alarm-result" + (failed ? " is-error" : "");
        box.textContent = text;
        if (withLink) box.append(" ", allAlarmsLink(ipText("Tüm alarmlar", "All alerts")));
    }

    function allAlarmsLink(text) {
        const link = document.createElement("a");
        link.href = "market.html#alerts";
        link.textContent = text;
        return link;
    }

    async function saveAlarm(event) {
        event.preventDefault();
        if (alarmBusy) return;
        const alarm = readAlarm();
        if (alarm.error) {
            renderAlarmHint();
            $("itemAlarmTarget").setAttribute("aria-invalid", "true");
            setAlarmResult(alarm.error, true);
            $("itemAlarmTarget").focus();
            return;
        }

        const button = $("itemAlarmSave");
        alarmBusy = true;
        button.disabled = true;
        setAlarmResult(ipText("Kaydediliyor...", "Saving..."));
        try {
            const response = await fetch(`${API_URL}/alerts`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ item_id: Number(itemId), condition: alarm.condition, target_price: alarm.target })
            });
            const saved = await response.json().catch(() => null);
            if (response.status === 409) {
                setAlarmResult(ipText(`Bu alarm zaten kurulu: fiyat ${ruleText(alarm.condition, alarm.target)}.`,
                    `You already have this alert: price ${ruleText(alarm.condition, alarm.target)}.`), true, true);
                return;
            }
            if (!response.ok || !saved) {
                const text = httpErrorText(response.status, saved?.detail);
                throw new Error(window.t ? window.t(text) : text);
            }

            $("itemAlarmTarget").value = "";
            toggleAlarmForm(false);
            $("itemAlarmOpen").focus();
            setAlarmResult(saved.triggered_now
                ? ipText(`Fiyat hedefe zaten ulaşmış (${money(saved.triggered_price ?? saved.current_price ?? alarm.target)}); alarm hemen çaldı.`,
                    `The price has already reached the target (${money(saved.triggered_price ?? saved.current_price ?? alarm.target)}), so the alert went off right away.`)
                : ipText(`Alarm kuruldu: fiyat ${ruleText(alarm.condition, alarm.target)} çalacak.`,
                    `Alert set: it goes off when the price is ${ruleText(alarm.condition, alarm.target)}.`), false, true);
        } catch (error) {
            console.error("Alert error:", error);
            const text = errorText(error);
            setAlarmResult(ipText("Alarm kurulamadı. ", "The alert was not set. ") + (window.t ? window.t(text) : text), true);
        } finally {
            alarmBusy = false;
            button.disabled = false;
            refreshAlarms();
        }
    }

    // Değişiklik olayları peş peşe gelebilir; liste bir kez okunur.
    function refreshAlarms() {
        clearTimeout(alertsTimer);
        alertsTimer = setTimeout(loadItemAlarms, 300);
    }

    async function loadItemAlarms() {
        if (alarmBusy) return;   // kayıt bitince yeniden okunur
        const requestId = ++alertsRequest;
        try {
            const response = await fetch(`${API_URL}/alerts`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const all = await response.json();
            if (requestId !== alertsRequest) return;
            const names = [currentItem.market_hash_name,
                currentItem.wear ? `${currentItem.name} (${currentItem.wear})` : currentItem.name].filter(Boolean);
            window.SP_ITEM_ALERTS = (Array.isArray(all) ? all : []).filter(alert =>
                !alert.triggered_at && Number(alert.is_active) === 1 && Number(alert.target_price) > 0 &&
                (alert.item_id ? String(alert.item_id) === String(currentItem.id) : names.includes(alert.market_hash_name)));
        } catch (error) {
            console.warn("Alarmlar okunamadı:", error);   // eldeki liste kalsın; form yine çalışır
        }
        renderItemAlarms();
        refreshAlarmLines();
    }

    function renderItemAlarms() {
        const list = $("itemAlarmList");
        const alerts = window.SP_ITEM_ALERTS || [];
        const price = window.SP_ITEM_PRICE;
        const rows = alerts.slice(0, 3).map(alert => {
            const row = document.createElement("li");
            const target = Number(alert.target_price);
            const rule = document.createElement("b");
            rule.textContent = alert.condition === "below"
                ? ipText(`${money(target)} ya da altı`, `${money(target)} or lower`)
                : ipText(`${money(target)} ya da üstü`, `${money(target)} or higher`);
            row.append(ipText("Alarmın: ", "Your alert: "), rule);
            if (price) {
                const away = document.createElement("span");
                away.textContent = ipText(`şu ankine göre ${percentText((target / price - 1) * 100)}`,
                    `${percentText((target / price - 1) * 100)} from now`);
                row.append(away);
            }
            return row;
        });
        if (alerts.length) {
            const more = document.createElement("li");
            more.append(allAlarmsLink(alerts.length > 3
                ? ipText(`${alerts.length - 3} alarm daha, tümünü yönet`, `${alerts.length - 3} more, manage all`)
                : ipText("Alarmları yönet", "Manage alerts")));
            rows.push(more);
        }
        list.replaceChildren(...rows);
        list.hidden = !alerts.length;
    }

    function setupAlarm() {
        const open = $("itemAlarmOpen");
        if (!open || !$("itemAlarmForm")) return;

        const ready = () => {
            open.disabled = window.SP_ITEM_PRICE === undefined;
            // TL'ye geçilince ya da fiyat yenilenince yazılar da yenilensin.
            if (!$("itemAlarmForm").hidden) renderAlarmHint();
            renderItemAlarms();
        };
        document.addEventListener("cs2:item-price", ready);
        ready();

        open.addEventListener("click", () => {
            // Fiyat bilinmiyorsa ya da alarm deposu yüklenmediyse tam alarm ekranına git.
            if (!window.SP_ITEM_PRICE || !window.CS2Store) {
                location.href = `market.html?alarm=${encodeURIComponent(`id:${Number(itemId)}`)}#alerts`;
                return;
            }
            toggleAlarmForm($("itemAlarmForm").hidden);
        });
        $("itemAlarmCancel").addEventListener("click", () => { toggleAlarmForm(false); setAlarmResult(""); open.focus(); });
        $("itemAlarmForm").addEventListener("keydown", event => {
            if (event.key === "Escape") $("itemAlarmCancel").click();
        });
        $("itemAlarmForm").addEventListener("submit", saveAlarm);
        $("itemAlarmTarget").addEventListener("input", () => { setAlarmResult(""); renderAlarmHint(); });
        $("itemAlarmChips").setAttribute("aria-label", ipText("Hazır hedefler", "Quick targets"));
        $("itemAlarmChips").setAttribute("role", "group");
        $("itemAlarmChips").addEventListener("click", event => {
            const chip = event.target.closest("[data-pct]");
            if (!chip) return;
            $("itemAlarmTarget").value = chipTarget(chip).toFixed(2);
            setAlarmResult("");
            renderAlarmHint();
        });

        document.addEventListener("cs2:alerts-changed", refreshAlarms);
        window.addEventListener("pageshow", event => { if (event.persisted) refreshAlarms(); });
        loadItemAlarms();
    }

    /* ---------------- SEKMELER: OK TUŞLARI ---------------- */

    function setupTabKeys() {
        const tabs = Array.from(document.querySelectorAll("#detailTabs [data-tab]"));
        tabs.forEach((tab, index) => tab.addEventListener("keydown", event => {
            const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
            if (!step) return;
            event.preventDefault();
            const next = tabs[(index + step + tabs.length) % tabs.length];
            next.focus();
            next.click();
        }));
    }

    /* ---------------- BAŞLAT ---------------- */

    let currentItem = null;

    async function init() {
        currentItem = await window.SP_ITEM;
        if (!currentItem) return;   // "bulunamadı" ekranı
        setupTabKeys();
        setupAlarm();
        loadSignal().then(() => explainMarketLabel(currentItem));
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
