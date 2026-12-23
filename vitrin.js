/* =========================================================
   SKINPULSE - VİTRİN (vitrin.js)
   ---------------------------------------------------------
   market.html ve item.html'de en son yüklenir.
   1) Piyasa ısı haritası (Genel Bakış): kategori -> skin kutuları,
      kutu büyüklüğü = işlem hacmi ($), renk = fiyat değişimi
   2) Piyasa ruh hali (Genel Bakış sağ panel): 0-100 korku / coşku
      göstergesi, bileşenleri ve 24 saat / 7 gün / 30 gün okumaları
   3) Skin kartı: skin penceresinde ve detay sayfasında paylaşılabilir
      1200x630 PNG kart (indir / kopyala / paylaş)
   Uç noktalar: /market/heatmap, /market/mood, /market/card-image
   Geri almak için HTML'deki vitrin.js / vitrin.css satırlarını silin.
========================================================= */

(function () {
    "use strict";

    const API = typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000";
    const IS_MARKET = !!document.getElementById("tab-overview");
    const IS_ITEM = !!document.getElementById("detailTabs");
    const $ = id => document.getElementById(id);
    const LANG0 = (window.I18N && window.I18N.lang) || "tr";
    // Türkçede metin olduğu gibi kalır (sözlükteki BÜYÜK harfli eşleşmeler küçük etiketleri büyütmesin).
    // Sözlükte farklı biçimde (BÜYÜK harf / başka kalıp) geçen kısa metinler için yerel karşılıklar.
    const LOCAL_EN = {
        "24 saat": "24 hours", "7 gün": "7 days", "30 gün": "30 days",
        "Satış hızı normalin {x} katı": "Sales pace {x}x normal"
    };
    const T = s => (LANG0 === "tr" ? s : LOCAL_EN[s] || (typeof window.t === "function" ? window.t(s) : s));
    // Önce doldurulur, sonra çevrilir: sözlükteki "{n} ilan" kalıpları dolu metni tanır.
    const F = (s, v) => {
        const local = LANG0 !== "tr" && LOCAL_EN[s];
        let out = local || s;
        for (const [k, val] of Object.entries(v || {})) out = out.split(`{${k}}`).join(val);
        return local ? out : T(out);
    };
    const LANG = LANG0;
    const LOCALE = LANG === "tr" ? "tr-TR" : "en-US";
    const isNum = v => typeof v === "number" && Number.isFinite(v);

    function esc(v) {
        return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    function money(v) {
        if (!isNum(v)) return "—";
        if (typeof window.formatPrice === "function") {
            try { return window.formatPrice(v); } catch (e) { /* düz yaz */ }
        }
        return "$" + v.toFixed(2);
    }
    function usd(v) {
        if (!isNum(v)) return "—";
        return "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function compactMoney(v) {
        if (!isNum(v)) return "—";
        const c = window.cs2Currency;
        let n = v, sym = "$";
        if (c && c.mode === "TRY" && c.rate) { n = v * c.rate; sym = "₺"; }
        const units = [[1e9, LANG === "tr" ? " mr" : "B"], [1e6, LANG === "tr" ? " mn" : "M"], [1e3, LANG === "tr" ? " bin" : "K"]];
        for (const [d, u] of units) if (Math.abs(n) >= d) return sym + (n / d).toLocaleString(LOCALE, { maximumFractionDigits: 1 }) + u;
        return sym + n.toLocaleString(LOCALE, { maximumFractionDigits: 0 });
    }
    const pct = (v, d = 1) => {
        if (!isNum(v)) return "—";
        const r = Number(v.toFixed(d));
        if (r === 0) return (0).toFixed(d) + "%";
        return (r > 0 ? "+" : "") + r.toFixed(d) + "%";
    };
    const num = v => Number(v || 0).toLocaleString(LOCALE);

    async function getJSON(path) {
        const res = await fetch(API + path);
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
    }

    const CATEGORY_TR = { Rifles: "Tüfekler", Pistols: "Tabancalar", SMGs: "Hafif makineliler", Heavy: "Ağır silahlar",
        Knives: "Bıçaklar", Gloves: "Eldivenler", Equipment: "Ekipman", Other: "Diğer" };
    const catName = c => T(CATEGORY_TR[c] || c);
    const isLight = () => document.documentElement.getAttribute("data-theme") === "light";

    // =====================================================
    // 1) PİYASA ISI HARİTASI
    // =====================================================

    const HEAT_CAP = { "24h": 6, "7d": 12, "30d": 25 };     // tam renk için gereken değişim (%)
    const PERIOD_LABEL = { "24h": "24 saat", "7d": "7 gün", "30d": "30 gün" };
    const heat = { period: "7d", category: "", data: null, seq: 0 };

    function hexToRgb(hex) {
        const h = hex.replace("#", "");
        return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    }
    function mix(a, b, t) {
        const A = hexToRgb(a), B = hexToRgb(b);
        return `rgb(${A.map((x, i) => Math.round(x + (B[i] - x) * t)).join(",")})`;
    }
    function heatColor(change, cap) {
        const light = isLight();
        const base = light ? "#e3e6ea" : "#262a30";
        const up = light ? "#138a52" : "#18804d";
        const down = light ? "#c8362d" : "#c03a32";
        if (!isNum(change)) return { bg: base, strong: false };
        const t = Math.min(1, Math.pow(Math.abs(change) / cap, 0.75));
        const bg = mix(base, change >= 0 ? up : down, t);
        const [r, g, b] = bg.match(/\d+/g).map(v => (v /= 255) <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
        return { bg, strong: !light || 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.179 };
    }

    // Kare oranlı ağaç haritası (squarified treemap)
    function squarify(values, x, y, w, h) {
        const total = values.reduce((a, b) => a + b, 0);
        const rects = new Array(values.length);
        if (!total || w <= 0 || h <= 0) return rects.fill({ x, y, w: 0, h: 0 });
        const scaled = values.map(v => (v * w * h) / total);
        const worst = (row, s) => {
            const sum = row.reduce((a, b) => a + b, 0);
            const max = Math.max(...row), min = Math.min(...row);
            return Math.max((s * s * max) / (sum * sum), (sum * sum) / (s * s * min));
        };
        let i = 0;
        while (i < scaled.length) {
            const side = Math.min(w, h);
            let row = [scaled[i]];
            let j = i + 1;
            let best = worst(row, side);
            while (j < scaled.length) {
                const next = row.concat(scaled[j]);
                const wn = worst(next, side);
                if (wn > best) break;
                row = next; best = wn; j++;
            }
            const sum = row.reduce((a, b) => a + b, 0);
            if (w >= h) {
                const cw = sum / h; let cy = y;
                row.forEach((a, k) => { const rh = a / cw; rects[i + k] = { x, y: cy, w: cw, h: rh }; cy += rh; });
                x += cw; w -= cw;
            } else {
                const rh = sum / w; let cx = x;
                row.forEach((a, k) => { const rw = a / rh; rects[i + k] = { x: cx, y, w: rw, h: rh }; cx += rw; });
                y += rh; h -= rh;
            }
            i = j;
        }
        return rects;
    }

    // Çok pahalı birkaç skin haritayı yutmasın: alan = hacim^0.72
    const areaOf = v => Math.pow(Math.max(v, 1), 0.72);

    function skinPart(base) {
        const s = String(base || "").replace(/^★\s*/, "");
        const i = s.indexOf(" | ");
        return i > 0 ? { weapon: s.slice(0, i), skin: s.slice(i + 3) } : { weapon: "", skin: s };
    }

    function heatPanelHtml() {
        const cats = ["", "Knives", "Rifles", "Gloves", "Pistols", "SMGs", "Heavy"];
        return `
            <div class="terminal-section-heading vt-heat-head">
                <div>
                    <h2>${esc(T("Piyasa ısı haritası"))}</h2>
                    <p class="vt-sub">${esc(T("Kutu büyüklüğü işlem hacmini ($), rengi fiyat değişimini gösterir. Bir kutuya tıkla, skin açılsın."))}</p>
                </div>
                <div class="vt-seg" role="group" aria-label="${esc(T("Dönem"))}" id="vtHeatPeriod">
                    ${["24h", "7d", "30d"].map(p => `<button type="button" data-p="${p}" class="${p === heat.period ? "on" : ""}">${esc(T(PERIOD_LABEL[p]))}</button>`).join("")}
                </div>
            </div>
            <div class="vt-heat-bar">
                <div class="vt-chips" id="vtHeatCats">
                    ${cats.map(c => `<button type="button" data-c="${c}" class="${c === heat.category ? "on" : ""}">${esc(c ? catName(c) : T("Tümü"))}</button>`).join("")}
                </div>
                <div class="vt-heat-sum" id="vtHeatSum" aria-live="polite"></div>
            </div>
            <div class="vt-heat-wrap">
                <div class="vt-heat" id="vtHeat" role="img" aria-label="${esc(T("Piyasa ısı haritası"))}">
                    <div class="vt-heat-loading">${esc(T("Yükleniyor..."))}</div>
                </div>
                <div class="vt-tip" id="vtTip" hidden></div>
            </div>
            <div class="vt-heat-foot">
                <div class="vt-legend" id="vtLegend"></div>
                <span class="vt-foot-note" id="vtHeatNote"></span>
            </div>`;
    }

    function setupHeatmap() {
        const weekly = $("weeklySkins");
        if (!weekly || $("vtHeatPanel")) return;
        const panel = document.createElement("section");
        panel.className = "terminal-panel vt-heat-panel";
        panel.id = "vtHeatPanel";
        panel.setAttribute("data-no-i18n", "");      // metinler burada T() ile çevrilir
        panel.innerHTML = heatPanelHtml();
        weekly.insertAdjacentElement("afterend", panel);

        $("vtHeatPeriod").addEventListener("click", e => {
            const b = e.target.closest("button[data-p]");
            if (!b || b.dataset.p === heat.period) return;
            heat.period = b.dataset.p;
            $("vtHeatPeriod").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
            loadHeatmap();
        });
        $("vtHeatCats").addEventListener("click", e => {
            const b = e.target.closest("button[data-c]");
            if (!b || b.dataset.c === heat.category) return;
            heat.category = b.dataset.c;
            $("vtHeatCats").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
            loadHeatmap();
        });

        const map = $("vtHeat");
        map.addEventListener("click", e => {
            const tile = e.target.closest(".vt-tile[data-n]");
            if (tile && window.MarketAll) window.MarketAll.openSkin(tile.dataset.n);
            const head = e.target.closest(".vt-cat-head[data-c]");
            if (head && !heat.category) {
                $("vtHeatCats").querySelector(`button[data-c="${head.dataset.c}"]`)?.click();
            }
        });
        map.addEventListener("keydown", e => {
            if (e.key !== "Enter" && e.key !== " ") return;
            const head = e.target.closest(".vt-cat-head[data-c]");
            if (head && !heat.category) { e.preventDefault(); head.click(); return; }
            const tile = e.target.closest(".vt-tile[data-n]");
            if (tile && window.MarketAll) { e.preventDefault(); window.MarketAll.openSkin(tile.dataset.n); }
        });
        map.addEventListener("mousemove", moveTip);
        map.addEventListener("mouseleave", () => { $("vtTip").hidden = true; });
        map.addEventListener("focusin", e => {
            const tile = e.target.closest(".vt-tile[data-n]");
            if (tile) showTip(tile, null);
        });
        map.addEventListener("focusout", () => { $("vtTip").hidden = true; });

        let lastW = 0;
        if ("ResizeObserver" in window) {
            new ResizeObserver(() => {
                const w = map.clientWidth;
                if (heat.data && Math.abs(w - lastW) > 4) { lastW = w; drawHeatmap(); }
            }).observe(map);
        }
        document.addEventListener("cs2:currency", () => heat.data && drawHeatmap());

        // Görünür olunca yükle (ilk açılışı yavaşlatmasın).
        // Bazı tarayıcılar/arka plan sekmeleri gözlemciyi hiç tetiklemez: 5 sn sonra yine de yükle.
        let started = false;
        const startOnce = () => { if (!started) { started = true; loadHeatmap(); } };
        if ("IntersectionObserver" in window) {
            const io = new IntersectionObserver(entries => {
                if (entries.some(en => en.isIntersecting)) { io.disconnect(); startOnce(); }
            }, { rootMargin: "300px" });
            io.observe(panel);
            setTimeout(() => { io.disconnect(); startOnce(); }, 5000);
        } else {
            startOnce();
        }
    }

    async function loadHeatmap() {
        const seq = ++heat.seq;
        const map = $("vtHeat");
        map.classList.add("is-loading");
        try {
            const q = `/market/heatmap?period=${heat.period}` + (heat.category ? `&category=${encodeURIComponent(heat.category)}` : "");
            const data = await getJSON(q);
            if (seq !== heat.seq) return;
            heat.data = data;
            drawHeatmap();
        } catch (e) {
            if (seq !== heat.seq) return;
            map.innerHTML = `<div class="vt-heat-loading">${esc(T("Isı haritası yüklenemedi. Sunucu çalışıyor mu?"))}</div>`;
        } finally {
            if (seq === heat.seq) map.classList.remove("is-loading");
        }
    }

    function drawHeatmap() {
        const d = heat.data;
        const map = $("vtHeat");
        if (!d || !map) return;
        const cap = HEAT_CAP[d.period] || 12;
        const W = map.clientWidth;
        const H = map.clientHeight;
        const cats = (d.categories || []).filter(c => c.items && c.items.length);
        if (!cats.length || W < 50) {
            map.innerHTML = `<div class="vt-heat-loading">${esc(T("Bu dönem için yeterli satış yok."))}</div>`;
            return;
        }
        const single = !!d.category;
        // Dar ekranda en küçük kutular okunamaz: her kategoride en büyük kutular kalır.
        if (W < 640) {
            const keep = W < 420 ? 0.4 : 0.6;
            cats.forEach((c, i) => { cats[i] = Object.assign({}, c, { items: c.items.slice(0, Math.max(3, Math.ceil(c.items.length * keep))) }); });
        }
        const catAreas = cats.map(c => c.items.reduce((a, it) => a + areaOf(it.v), 0));
        const catRects = single ? [{ x: 0, y: 0, w: W, h: H }] : squarify(catAreas, 0, 0, W, H);
        const parts = [];
        cats.forEach((c, ci) => {
            const r = catRects[ci];
            if (!r || r.w < 2 || r.h < 2) return;
            const headH = !single && r.h > 46 && r.w > 60 ? 20 : 0;
            const col = heatColor(c.change, cap);
            parts.push(`<div class="vt-cat" style="left:${r.x}px;top:${r.y}px;width:${r.w}px;height:${r.h}px">`);
            if (headH) {
                parts.push(`<div class="vt-cat-head" role="button" tabindex="0" data-c="${esc(c.name)}" title="${esc(T("Bu kategoriyi büyüt"))}">
                    <b>${esc(catName(c.name))}</b><span class="${c.change >= 0 ? "vt-up" : "vt-down"}">${pct(c.change)}</span>
                    ${r.w >= 200 ? `<i>${esc(compactMoney(c.value))}</i>` : ""}</div>`);
            }
            const vals = c.items.map(it => areaOf(it.v));
            const rects = squarify(vals, 0, headH, r.w, r.h - headH);
            c.items.forEach((it, k) => {
                const t = rects[k];
                if (!t || t.w < 1 || t.h < 1) return;
                const cc = heatColor(it.c, cap);
                const nm = skinPart(it.b);
                const size = t.w >= 120 && t.h >= 118 ? "xl" : t.w >= 96 && t.h >= 58 ? "lg" : t.w >= 54 && t.h >= 32 ? "md" : t.w >= 30 && t.h >= 18 ? "sm" : "xs";
                let inner = "";
                if (size === "xl" && it.img) inner += `<img src="${esc(it.img)}" alt="" loading="lazy" decoding="async">`;
                if (size === "xl" || size === "lg") {
                    inner += `<span class="vt-t-name">${esc(nm.skin)}</span><span class="vt-t-sub">${esc(nm.weapon)}${it.w ? " · " + esc(it.w) : ""}</span><span class="vt-t-ch">${pct(it.c)}</span>`;
                    if (size === "xl" && t.h >= 150) inner += `<span class="vt-t-price">${esc(money(it.p))}</span>`;
                } else if (size === "md") {
                    inner += `<span class="vt-t-name">${esc(nm.skin)}</span><span class="vt-t-ch">${pct(it.c)}</span>`;
                } else if (size === "sm") {
                    inner += `<span class="vt-t-ch">${pct(it.c, 0)}</span>`;
                }
                parts.push(`<div class="vt-tile vt-${size}${cc.strong || !isLight() ? " vt-strong" : ""}" tabindex="0" role="button"
                    data-n="${esc(it.n)}" data-cat="${esc(c.name)}" data-k="${k}"
                    aria-label="${esc(it.n + " " + pct(it.c))}"
                    style="left:${t.x}px;top:${t.y}px;width:${t.w}px;height:${t.h}px;background:${cc.bg}">${inner}</div>`);
            });
            parts.push(`</div>`);
        });
        map.innerHTML = parts.join("");

        // özet + gösterge
        const sum = $("vtHeatSum");
        if (sum) {
            sum.innerHTML = `
                <span><b class="vt-up">▲ ${num(d.up)}</b> ${esc(T("yükselen"))}</span>
                <span><b class="vt-down">▼ ${num(d.down)}</b> ${esc(T("düşen"))}</span>
                <span>${esc(T("Medyan"))} <b class="${(d.median_change || 0) >= 0 ? "vt-up" : "vt-down"}">${pct(d.median_change, 2)}</b></span>
                <span>${esc(T("Hacim"))} <b>${esc(compactMoney(d.total_value))}</b></span>`;
        }
        const legend = $("vtLegend");
        if (legend) {
            const stops = [-1, -0.5, -0.2, 0, 0.2, 0.5, 1].map(f => heatColor(f * cap, cap).bg);
            legend.innerHTML = `<span>${pct(-cap, 0)}</span><i style="background:linear-gradient(90deg,${stops.join(",")})"></i><span>${pct(cap, 0)}</span>`;
        }
        const note = $("vtHeatNote");
        if (note) {
            note.textContent = F("{n} likit skin · {p} değişim · Skinport satış verisi", {
                n: num(d.count), p: T(PERIOD_LABEL[d.period]).toLocaleLowerCase(LOCALE)
            });
        }
    }

    function tileData(tile) {
        const d = heat.data;
        if (!d) return null;
        const c = (d.categories || []).find(x => x.name === tile.dataset.cat);
        return c ? c.items[Number(tile.dataset.k)] : null;
    }

    function showTip(tile, ev) {
        const it = tileData(tile);
        const tip = $("vtTip");
        if (!it || !tip) return;
        if (tip.dataset.n !== it.n) {
            tip.dataset.n = it.n;
            const per = T(PERIOD_LABEL[heat.data.period]);
            tip.innerHTML = `
                <div class="vt-tip-top">
                    ${it.img ? `<img src="${esc(it.img)}" alt="" style="--rc:${esc(it.col || "#8f949c")}">` : ""}
                    <div><b>${esc(it.b)}</b><small>${esc(it.w || "")}</small></div>
                </div>
                <div class="vt-tip-grid">
                    <span>${esc(T("Fiyat"))}</span><b>${esc(money(it.p))}</b>
                    <span>${esc(per)}</span><b class="${it.c >= 0 ? "vt-up" : "vt-down"}">${pct(it.c, 2)}</b>
                    <span>${esc(T("Satış"))}</span><b>${num(it.s)}</b>
                    <span>${esc(T("Hacim"))}</span><b>${esc(compactMoney(it.v))}</b>
                </div>
                <small class="vt-tip-hint">${esc(T("Tıkla: skin analizini aç"))}</small>`;
        }
        tip.hidden = false;
        const wrap = tip.parentElement.getBoundingClientRect();
        let x, y;
        if (ev) { x = ev.clientX - wrap.left + 14; y = ev.clientY - wrap.top + 14; }
        else { const r = tile.getBoundingClientRect(); x = r.left - wrap.left + r.width / 2; y = r.top - wrap.top + r.height / 2; }
        const tw = tip.offsetWidth, th = tip.offsetHeight;
        if (x + tw > wrap.width - 4) x = Math.max(4, x - tw - 28);
        if (y + th > wrap.height - 4) y = Math.max(4, y - th - 28);
        tip.style.transform = `translate(${x}px, ${y}px)`;
    }

    function moveTip(ev) {
        const tile = ev.target.closest(".vt-tile[data-n]");
        if (!tile) { $("vtTip").hidden = true; return; }
        showTip(tile, ev);
    }

    // =====================================================
    // 2) PİYASA RUH HALİ
    // =====================================================

    const MOOD_LABEL = {
        extreme_fear: "Aşırı korku", fear: "Korku", neutral: "Nötr", greed: "Coşku", extreme_greed: "Aşırı coşku"
    };
    const MOOD_COLORS = ["#c8362d", "#de7a33", "#8f949c", "#7db84a", "#25a065"];
    const moodColor = s => MOOD_COLORS[Math.min(4, Math.max(0, Math.floor((s || 0) / 20)))];
    const COMP_LABEL = {
        breadth: "Yükselen / düşen dengesi",
        momentum: "Fiyat ivmesi",
        volume: "İşlem hacmi",
        high_end: "Bıçak ve eldiven iştahı",
        valuation: "Fiyat seviyesi"
    };

    function compDetail(c) {
        const d = c.detail || {};
        switch (c.key) {
            case "breadth": return F("{u} yükselen, {d} düşen skin", { u: num(d.up), d: num(d.down) });
            case "momentum": return F("Medyan değişim {x}", { x: pct(d.median_change, 2) });
            case "volume": return F("Satış hızı normalin {x} katı", { x: (d.ratio || 0).toLocaleString(LOCALE, { maximumFractionDigits: 2 }) });
            case "high_end": return F("Medyan değişim {x}", { x: pct(d.median_change, 2) });
            case "valuation": return F("{e} pahalı, {c} ucuz sinyal", { e: num(d.expensive), c: num(d.cheap) });
            default: return "";
        }
    }

    function arcPath(cx, cy, r, a0, a1) {
        const p = a => [cx + r * Math.cos(a), cy - r * Math.sin(a)];
        const [x0, y0] = p(a0), [x1, y1] = p(a1);
        return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
    }

    function gaugeSvg(score) {
        const segs = MOOD_COLORS.map((c, i) => {
            const a0 = Math.PI - (i * Math.PI) / 5 - 0.012;
            const a1 = Math.PI - ((i + 1) * Math.PI) / 5 + 0.012;
            return `<path d="${arcPath(100, 100, 78, i === 0 ? Math.PI : a0, i === 4 ? 0 : a1)}" stroke="${c}" />`;
        }).join("");
        const ticks = [0, 25, 50, 75, 100].map(v => {
            const a = Math.PI - (v / 100) * Math.PI;
            const x = 100 + 60 * Math.cos(a), y = 100 - 60 * Math.sin(a);
            return `<text x="${x.toFixed(1)}" y="${(y + 3).toFixed(1)}">${v}</text>`;
        }).join("");
        return `<svg viewBox="0 0 200 112" class="vt-gauge-svg" aria-hidden="true">
            <g class="vt-gauge-segs">${segs}</g>
            <g class="vt-gauge-ticks">${ticks}</g>
            <g class="vt-needle" style="transform:rotate(-90deg)">
                <line x1="100" y1="100" x2="100" y2="30" />
                <circle cx="100" cy="100" r="6" />
            </g>
        </svg>`;
    }

    function setupMood() {
        const right = document.querySelector(".ov-side-right");
        if (!right || $("vtMood")) return;
        const card = document.createElement("div");
        card.className = "kl-card vt-mood vt-wait";
        card.id = "vtMood";
        card.setAttribute("data-no-i18n", "");
        card.innerHTML = `
            <div class="kl-card-head">
                <h3>${esc(T("Piyasa ruh hali"))}</h3>
                <span class="kl-count">${esc(T("7 gün"))}</span>
            </div>
            <div class="vt-gauge">${gaugeSvg(50)}</div>
            <div class="vt-mood-scale"><span>${esc(T("Korku"))}</span><span>${esc(T("Coşku"))}</span></div>
            <div class="vt-gauge-val"><b id="vtMoodScore">--</b><span id="vtMoodLabel">${esc(T("Yükleniyor..."))}</span></div>
            <div class="vt-readings" id="vtMoodReadings"></div>
            <ul class="vt-comps" id="vtMoodComps"></ul>
            <p class="vt-mood-note" id="vtMoodNote"></p>`;
        right.insertBefore(card, right.firstElementChild);
        loadMood();
    }

    async function loadMood() {
        let d;
        try { d = await getJSON("/market/mood"); } catch (e) { d = null; }
        const card = $("vtMood");
        if (!card) return;
        card.classList.remove("vt-wait");
        if (!d || !isNum(d.score)) {
            $("vtMoodLabel").textContent = T("Veri bekleniyor");
            return;
        }
        const color = moodColor(d.score);
        card.style.setProperty("--vt-mood", color);
        $("vtMoodScore").textContent = Math.round(d.score);
        $("vtMoodLabel").textContent = T(MOOD_LABEL[d.level] || "");
        const needle = card.querySelector(".vt-needle");
        requestAnimationFrame(() => requestAnimationFrame(() => {
            needle.style.transform = `rotate(${(-90 + (d.score / 100) * 180).toFixed(1)}deg)`;
        }));

        const rd = d.readings || {};
        $("vtMoodReadings").innerHTML = ["24h", "7d", "30d"].map(p => {
            const r = rd[p];
            if (!r) return "";
            return `<div class="vt-reading${p === "7d" ? " on" : ""}" style="--c:${moodColor(r.score)}">
                <small>${esc(T(PERIOD_LABEL[p]))}</small><b>${Math.round(r.score)}</b><span>${esc(T(MOOD_LABEL[r.level] || ""))}</span>
            </div>`;
        }).join("");

        $("vtMoodComps").innerHTML = (d.components || []).map(c => `
            <li title="${esc(compDetail(c))}">
                <div class="vt-comp-top"><span>${esc(T(COMP_LABEL[c.key] || c.key))}</span><b>${Math.round(c.score)}</b></div>
                <div class="vt-comp-bar"><i style="width:${Math.max(2, Math.min(100, c.score))}%;background:${moodColor(c.score)}"></i></div>
                <small>${esc(compDetail(c))}</small>
            </li>`).join("");
        $("vtMoodNote").textContent = F("{n} likit skinin Skinport satışlarından hesaplanır. Yatırım tavsiyesi değildir.", { n: num(d.count) });
    }

    // =====================================================
    // 3) PAYLAŞILABİLİR SKİN KARTI
    // =====================================================

    const SIGNAL_LABEL = { cheap: "Ucuz görünüyor", neutral: "Normal fiyatta", expensive: "Pahalı görünüyor", unknown: "Az veri" };
    const SITE_HOST = (() => {
        try { return location.host && !/^(127\.|localhost)/.test(location.host) ? location.host : "cs2-market-analytics.onrender.com"; }
        catch (e) { return "cs2-market-analytics.onrender.com"; }
    })();

    function loadImage(src, cors) {
        return new Promise((resolve, reject) => {
            const img = new Image();
            if (cors) img.crossOrigin = "anonymous";
            img.onload = () => resolve(img);
            img.onerror = reject;
            img.src = src;
        });
    }

    async function skinImage(url) {
        if (!url) return null;
        const big = url.replace(/\/\d+fx\d+f$/, "") + "/512fx384f";
        // Önce sunucu üzerinden (canvas'ı kirletmez), olmazsa Steam'den doğrudan.
        try { return await loadImage(`${API}/market/card-image?url=${encodeURIComponent(big)}`, true); } catch (e) { /* sıradaki */ }
        try { return await loadImage(big, true); } catch (e) { return null; }
    }

    function roundRect(ctx, x, y, w, h, r) {
        ctx.beginPath();
        ctx.moveTo(x + r, y);
        ctx.arcTo(x + w, y, x + w, y + h, r);
        ctx.arcTo(x + w, y + h, x, y + h, r);
        ctx.arcTo(x, y + h, x, y, r);
        ctx.arcTo(x, y, x + w, y, r);
        ctx.closePath();
    }

    function wrapText(ctx, text, maxW, maxLines) {
        const words = String(text).split(" ");
        const lines = [];
        let line = "";
        for (const w of words) {
            const test = line ? line + " " + w : w;
            if (ctx.measureText(test).width > maxW && line) { lines.push(line); line = w; }
            else line = test;
        }
        if (line) lines.push(line);
        if (lines.length > maxLines) {
            const keep = lines.slice(0, maxLines);
            let last = keep[maxLines - 1];
            while (ctx.measureText(last + "…").width > maxW && last.length) last = last.slice(0, -1);
            keep[maxLines - 1] = last + "…";
            return keep;
        }
        return lines;
    }

    async function drawCard(canvas, data) {
        const m = data.market || {};
        const info = data.info || {};
        const ctx = canvas.getContext("2d");
        const W = 1200, H = 630;
        canvas.width = W; canvas.height = H;
        const DISPLAY = '"IBM Plex Sans", "Segoe UI", sans-serif';
        const BODY = '"IBM Plex Sans", "Segoe UI", sans-serif';
        try {
            await Promise.all([
                document.fonts.load(`600 80px "IBM Plex Sans"`),
                document.fonts.load(`600 40px "IBM Plex Sans"`),
                document.fonts.load(`400 20px "IBM Plex Sans"`)
            ]);
        } catch (e) { /* yedek yazı tipi */ }

        const rarity = m.rarity_color || info.rarity_color || "#8f949c";
        const GREEN = "#3fb67a", RED = "#e5564d", YEL = "#f4c20d", TXT = "#e9e7e2", MUT = "#8f949c";

        // zemin + ince ızgara
        ctx.fillStyle = "#121417";
        ctx.fillRect(0, 0, W, H);
        ctx.strokeStyle = "rgba(255,255,255,0.035)";
        ctx.lineWidth = 1;
        for (let x = 0; x <= W; x += 40) { ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, H); ctx.stroke(); }
        for (let y = 0; y <= H; y += 40) { ctx.beginPath(); ctx.moveTo(0, y + 0.5); ctx.lineTo(W, y + 0.5); ctx.stroke(); }
        ctx.fillStyle = rarity;
        ctx.fillRect(0, 0, 10, H);

        // sol: skin görseli
        const imgBox = { x: 50, y: 110, w: 500, h: 380 };
        ctx.fillStyle = "#181b1f";
        roundRect(ctx, imgBox.x, imgBox.y, imgBox.w, imgBox.h, 6);
        ctx.fill();
        ctx.strokeStyle = "#2a2f36";
        ctx.stroke();
        const glow = ctx.createRadialGradient(300, 330, 10, 300, 330, 260);
        glow.addColorStop(0, rarity + "40");
        glow.addColorStop(1, rarity + "00");
        ctx.fillStyle = glow;
        ctx.fillRect(imgBox.x, imgBox.y, imgBox.w, imgBox.h);
        ctx.fillStyle = rarity;
        ctx.fillRect(imgBox.x + 40, imgBox.y + imgBox.h - 52, imgBox.w - 80, 2);
        const img = await skinImage(m.image || info.image);
        if (img) {
            const scale = Math.min((imgBox.w - 40) / img.width, (imgBox.h - 70) / img.height);
            const iw = img.width * scale, ih = img.height * scale;
            ctx.drawImage(img, imgBox.x + (imgBox.w - iw) / 2, imgBox.y + (imgBox.h - 52 - ih) / 2 + 4, iw, ih);
        } else {
            ctx.fillStyle = MUT;
            ctx.font = `600 28px ${DISPLAY}`;
            ctx.textAlign = "center";
            ctx.fillText(m.weapon || info.weapon || "CS2", imgBox.x + imgBox.w / 2, imgBox.y + imgBox.h / 2);
            ctx.textAlign = "left";
        }
        ctx.font = `500 17px ${BODY}`;
        ctx.fillStyle = rarity;
        ctx.textAlign = "center";
        ctx.fillText(T(m.rarity || info.rarity || ""), imgBox.x + imgBox.w / 2, imgBox.y + imgBox.h - 22);
        ctx.textAlign = "left";

        // üst: marka + tarih
        ctx.fillStyle = YEL;
        ctx.fillRect(50, 46, 26, 26);
        ctx.strokeStyle = "#121417";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(53, 61); ctx.lineTo(59, 61); ctx.lineTo(62, 53); ctx.lineTo(66, 67); ctx.lineTo(69, 59); ctx.lineTo(73, 59);
        ctx.stroke();
        ctx.font = `700 30px ${DISPLAY}`;
        ctx.fillStyle = TXT;
        ctx.fillText("Skin", 88, 70);
        const skinW = ctx.measureText("Skin").width;
        ctx.fillStyle = YEL;
        ctx.fillText("Pulse", 88 + skinW, 70);
        ctx.font = `400 18px ${BODY}`;
        ctx.fillStyle = MUT;
        ctx.textAlign = "right";
        ctx.fillText(new Date().toLocaleDateString(LOCALE, { day: "numeric", month: "long", year: "numeric" }), W - 50, 66);
        ctx.textAlign = "left";

        // sağ: ad, fiyat, değişimler
        const X = 600, RW = W - X - 50;
        const base = data.base_name || m.base_name || data.market_hash_name || "";
        const nm = skinPart(base);
        const variant = data.variant || m.variant;
        const sub = [variant === "stattrak" ? "StatTrak™" : variant === "souvenir" ? "Souvenir" : "", nm.weapon, data.wear || m.wear ? T(data.wear || m.wear) : ""]
            .filter(Boolean).join("  ·  ");
        ctx.font = `500 20px ${BODY}`;
        ctx.fillStyle = MUT;
        ctx.fillText(sub, X, 132);
        ctx.font = `700 52px ${DISPLAY}`;
        ctx.fillStyle = TXT;
        const lines = wrapText(ctx, nm.skin || base, RW, 2);
        lines.forEach((ln, i) => ctx.fillText(ln, X, 188 + i * 54));
        let y = 188 + (lines.length - 1) * 54 + 26;

        ctx.font = `600 84px ${DISPLAY}`;
        ctx.fillStyle = YEL;
        const priceText = money(m.price);
        ctx.fillText(priceText, X, y + 76);
        const pw = ctx.measureText(priceText).width;
        if (window.cs2Currency && window.cs2Currency.mode === "TRY") {
            ctx.font = `400 18px ${BODY}`;
            ctx.fillStyle = MUT;
            ctx.fillText(usd(m.price), X + pw + 16, y + 74);
        }
        y += 104;

        // değişim kutuları
        const chips = [["24 saat", m.change_24h], ["7 gün", m.change_7d], ["30 gün", m.change_30d]];
        const cw = (RW - 24) / 3;
        chips.forEach(([lab, v], i) => {
            const cx = X + i * (cw + 12);
            ctx.fillStyle = "#1a1d21";
            roundRect(ctx, cx, y, cw, 70, 4);
            ctx.fill();
            ctx.strokeStyle = "#2a2f36";
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.font = `400 16px ${BODY}`;
            ctx.fillStyle = MUT;
            ctx.fillText(T(lab), cx + 14, y + 25);
            ctx.font = `600 30px ${DISPLAY}`;
            ctx.fillStyle = !isNum(v) ? MUT : v >= 0 ? GREEN : RED;
            ctx.fillText(isNum(v) ? (v >= 0 ? "▲ " : "▼ ") + pct(Math.abs(v)).replace("+", "") : "—", cx + 14, y + 58);
        });
        y += 90;

        // mini çizgi: 90g → 30g → 7g → şimdi → 30g tahmin
        const fc = (m.forecast || {}).d30 || {};
        const pts = [m.avg_90d, m.avg_30d, m.avg_7d, m.price].map(v => (isNum(v) ? v : null));
        const valid = pts.filter(v => v != null);
        const sparkH = 84, sparkW = RW - 170;
        if (valid.length >= 2) {
            const all = valid.concat(isNum(fc.price) ? [fc.price] : []);
            const lo = Math.min(...all), hi = Math.max(...all);
            const pad = (hi - lo) * 0.15 || hi * 0.05 || 1;
            const yy = v => y + sparkH - ((v - (lo - pad)) / ((hi + pad) - (lo - pad))) * sparkH;
            const step = sparkW / 4;
            const xy = pts.map((v, i) => (v == null ? null : [X + i * step, yy(v)])).filter(Boolean);
            const last = xy[xy.length - 1];
            const up = (m.price || 0) >= (valid[0] || 0);
            ctx.strokeStyle = up ? GREEN : RED;
            ctx.lineWidth = 3;
            ctx.lineJoin = "round";
            ctx.beginPath();
            xy.forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py)));
            ctx.stroke();
            const fill = ctx.createLinearGradient(0, y, 0, y + sparkH);
            fill.addColorStop(0, (up ? GREEN : RED) + "33");
            fill.addColorStop(1, (up ? GREEN : RED) + "00");
            ctx.fillStyle = fill;
            ctx.beginPath();
            xy.forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py)));
            ctx.lineTo(last[0], y + sparkH); ctx.lineTo(xy[0][0], y + sparkH); ctx.closePath();
            ctx.fill();
            if (isNum(fc.price)) {
                ctx.setLineDash([7, 6]);
                ctx.strokeStyle = YEL;
                ctx.lineWidth = 2.5;
                ctx.beginPath();
                ctx.moveTo(last[0], last[1]);
                ctx.lineTo(X + 4 * step, yy(fc.price));
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.fillStyle = YEL;
                ctx.beginPath(); ctx.arc(X + 4 * step, yy(fc.price), 5, 0, Math.PI * 2); ctx.fill();
            }
            ctx.fillStyle = TXT;
            ctx.beginPath(); ctx.arc(last[0], last[1], 5, 0, Math.PI * 2); ctx.fill();
            ctx.font = `400 14px ${BODY}`;
            ctx.fillStyle = MUT;
            ["90g", "30g", "7g", T("şimdi"), T("30g tahmin")].forEach((lab, i) => {
                ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
                ctx.fillText(T(lab), X + i * step + (i === 4 ? 12 : 0), y + sparkH + 20);
            });
            ctx.textAlign = "left";
        }
        // sağ alt: tahmin + sinyal
        const bx = X + RW - 150;
        ctx.font = `400 15px ${BODY}`;
        ctx.fillStyle = MUT;
        ctx.fillText(T("30 gün tahmini"), bx, y + 16);
        ctx.font = `600 30px ${DISPLAY}`;
        ctx.fillStyle = !isNum(fc.change) ? MUT : fc.change >= 0 ? GREEN : RED;
        ctx.fillText(isNum(fc.change) ? pct(fc.change) : "—", bx, y + 50);
        const sig = (m.signal || {}).key || "unknown";
        const sigCol = sig === "cheap" ? GREEN : sig === "expensive" ? RED : MUT;
        ctx.font = `600 15px ${BODY}`;
        const sigText = T(SIGNAL_LABEL[sig] || "");
        const sw = ctx.measureText(sigText).width + 22;
        ctx.strokeStyle = sigCol;
        ctx.lineWidth = 1.5;
        roundRect(ctx, bx, y + 64, sw, 28, 4);
        ctx.stroke();
        ctx.fillStyle = sigCol;
        ctx.fillText(sigText, bx + 11, y + 83);

        // alt bilgi şeridi
        ctx.fillStyle = "#1a1d21";
        ctx.fillRect(0, H - 56, W, 56);
        ctx.fillStyle = "#2a2f36";
        ctx.fillRect(0, H - 56, W, 1);
        ctx.font = `400 16px ${BODY}`;
        ctx.fillStyle = MUT;
        const stats = [
            F("30 günde {n} satış", { n: num(m.volume_30d) }),
            m.listings == null ? "" : F("{n} ilan", { n: num(m.listings) }),
            isNum(m.volatility) ? F("Oynaklık %{n}", { n: m.volatility.toLocaleString(LOCALE, { maximumFractionDigits: 1 }) }) : ""
        ].filter(Boolean).join("   ·   ");
        ctx.fillText(stats, 50, H - 22);
        ctx.textAlign = "right";
        ctx.fillStyle = TXT;
        ctx.font = `500 16px ${BODY}`;
        ctx.fillText(SITE_HOST, W - 50, H - 22);
        ctx.textAlign = "left";
        ctx.font = `400 13px ${BODY}`;
        ctx.fillStyle = "#5d636b";
        ctx.fillText(T("Skinport satış verisi. Yatırım tavsiyesi değildir."), 50, H - 72);
    }

    function cardFileName(data) {
        const base = String(data.market_hash_name || "skin").replace(/[★™|()]/g, "").replace(/[^\w\-]+/g, "-").replace(/-+/g, "-").replace(/^-|-$/g, "");
        return `skinpulse-${base.toLowerCase()}.png`;
    }

    function ensureCardModal() {
        let ov = $("vtCardModal");
        if (ov) return ov;
        ov = document.createElement("div");
        ov.id = "vtCardModal";
        ov.className = "vt-card-modal";
        ov.setAttribute("data-no-i18n", "");
        ov.hidden = true;
        ov.innerHTML = `
            <div class="vt-card-box" role="dialog" aria-modal="true" aria-labelledby="vtCardTitle">
                <div class="vt-card-head">
                    <h3 id="vtCardTitle">${esc(T("Skin kartı"))}</h3>
                    <button type="button" class="vt-x" data-vt-close aria-label="${esc(T("Kapat"))}">×</button>
                </div>
                <div class="vt-card-stage"><canvas id="vtCardCanvas" width="1200" height="630"></canvas>
                    <div class="vt-card-wait" id="vtCardWait">${esc(T("Kart hazırlanıyor..."))}</div></div>
                <div class="vt-card-actions">
                    <button type="button" class="vt-btn vt-btn-main" id="vtCardDl">${esc(T("PNG indir"))}</button>
                    <button type="button" class="vt-btn" id="vtCardCopy">${esc(T("Panoya kopyala"))}</button>
                    <button type="button" class="vt-btn" id="vtCardShare" hidden>${esc(T("Paylaş"))}</button>
                    <span class="vt-card-msg" id="vtCardMsg" aria-live="polite"></span>
                </div>
            </div>`;
        document.body.appendChild(ov);
        ov.addEventListener("click", e => { if (e.target === ov || e.target.closest("[data-vt-close]")) closeCard(); });
        return ov;
    }

    function closeCard() {
        const ov = $("vtCardModal");
        if (!ov || ov.hidden) return;
        ov.hidden = true;
        cardSeq++;
        window.SPDialog?.close(ov);
    }

    function canvasBlob(canvas) {
        return new Promise(resolve => {
            try { canvas.toBlob(b => resolve(b), "image/png"); } catch (e) { resolve(null); }
        });
    }

    let cardSeq = 0;

    async function openCard(name) {
        const ov = ensureCardModal();
        ov.hidden = false;
        window.SPDialog?.open(ov, { onClose: closeCard, scroll: false });
        const seq = ++cardSeq;
        const msg = $("vtCardMsg");
        msg.textContent = "";
        $("vtCardWait").textContent = T("Kart hazırlanıyor...");
        $("vtCardWait").hidden = false;
        // Kart hazır olana kadar önceki skinin kartı indirilemesin / paylaşılamasın.
        const buttons = [$("vtCardDl"), $("vtCardCopy"), $("vtCardShare")];
        buttons.forEach(b => { b.disabled = true; });
        ov.querySelector(".vt-card-stage img")?.remove();
        const canvas = $("vtCardCanvas");
        let data;
        try {
            data = await getJSON(`/market/skin?name=${encodeURIComponent(name)}`);
        } catch (e) {
            if (seq !== cardSeq) return;
            $("vtCardWait").textContent = T("Skin verisi alınamadı.");
            return;
        }
        if (seq !== cardSeq) return;
        // Ayrı tuvale çizilir: art arda açılan iki kart birbirinin üstüne yazmasın.
        const work = document.createElement("canvas");
        await drawCard(work, data);
        if (seq !== cardSeq) return;
        canvas.width = work.width; canvas.height = work.height;
        canvas.getContext("2d").drawImage(work, 0, 0);
        $("vtCardWait").hidden = true;
        const file = cardFileName(data);
        const blob = await canvasBlob(work);
        if (seq !== cardSeq) return;
        buttons.forEach(b => { b.disabled = false; });

        $("vtCardDl").onclick = () => {
            if (!blob) { msg.textContent = T("Görsel oluşturulamadı."); return; }
            msg.textContent = T("İndirildi.");
            window.SPSave(blob, file, () => {
                // Uygulama içinde indirme de paylaşım da yoksa: basılı tutup kaydedilebilen resim
                const pic = document.createElement("img");
                pic.src = canvas.toDataURL("image/png");
                pic.alt = data.market_hash_name || "";
                pic.className = "vt-card-pic";
                ov.querySelector(".vt-card-stage img")?.remove();
                ov.querySelector(".vt-card-stage").appendChild(pic);
                msg.textContent = LANG === "tr" ? "Kaydetmek için resme basılı tut." : "Press and hold the image to save it.";
            }, () => { msg.textContent = ""; });
        };
        if (window.SP_NATIVE === true) $("vtCardDl").textContent = LANG === "tr" ? "Kaydet" : "Save";
        const copyBtn = $("vtCardCopy");
        copyBtn.hidden = !(navigator.clipboard && window.ClipboardItem);
        copyBtn.onclick = async () => {
            try {
                await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
                msg.textContent = T("Panoya kopyalandı.");
            } catch (e) { msg.textContent = T("Kopyalanamadı, PNG indir'i kullan."); }
        };
        const shareBtn = $("vtCardShare");
        const f = blob ? new File([blob], file, { type: "image/png" }) : null;
        shareBtn.hidden = window.SP_NATIVE === true || !(f && navigator.canShare && navigator.canShare({ files: [f] }));
        shareBtn.onclick = async () => {
            try { await navigator.share({ files: [f], title: data.market_hash_name, text: `${data.market_hash_name} · SkinPulse` }); }
            catch (e) { /* kullanıcı vazgeçti */ }
        };
    }

    function cardButton(name) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "vt-card-btn";
        b.setAttribute("data-no-i18n", "");
        b.innerHTML = `${esc(T("Kart olarak paylaş"))}`;
        b.addEventListener("click", () => openCard(name));
        return b;
    }

    function setupCardHooks() {
        document.addEventListener("cs2:skin-rendered", e => {
            const name = (e.detail || {}).name;
            if (!name) return;
            // pratik.js da aynı olayı dinler; düğmeleri yerleştirdikten sonra ekle
            setTimeout(() => {
                const actions = document.querySelector(".ma-modal:not([hidden]) .ma-hero-actions") || document.querySelector(".ma-hero-actions");
                if (!actions || actions.querySelector(".vt-card-btn")) return;
                actions.appendChild(cardButton(name));
            }, 0);
        });
    }

    async function setupItemCard() {
        const id = Number(new URLSearchParams(location.search).get("id"));
        if (!id) return;
        let item = null;
        try { item = await getJSON(`/items/${id}`); } catch (e) { return; }
        if (!item || !item.name) return;
        const name = item.wear ? `${item.name} (${item.wear})` : item.name;
        const place = () => {
            const tools = document.querySelector(".pr-item-tools");
            const meta = document.querySelector(".detail-info .lt-hero-meta") || $("itemPrice");
            const host = tools || meta;
            if (!host || document.querySelector(".vt-card-btn")) return !!host;
            const btn = cardButton(name);
            if (tools) tools.insertBefore(btn, tools.children[1] || null);
            else { const w = document.createElement("div"); w.className = "pr-item-tools"; w.appendChild(btn); host.insertAdjacentElement("afterend", w); }
            return true;
        };
        // pratik.js araç satırını kurana kadar kısa süre bekle
        let tries = 0;
        const tick = () => { if (document.querySelector(".pr-item-tools") || tries++ > 12) place(); else setTimeout(tick, 250); };
        tick();
    }

    window.Vitrin = { openCard, reloadHeatmap: loadHeatmap, reloadMood: loadMood };

    function start() {
        if (IS_MARKET) {
            setupMood();
            setupHeatmap();
            setupCardHooks();
        }
        if (IS_ITEM) setupItemCard();
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
})();
