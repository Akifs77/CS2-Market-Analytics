/* =========================================================
   CS2 MARKET ANALYTICS - TANITIM SAYFASI (intro.js)
   config.js'ten SONRA yüklenir (API_URL, getSkinImage).
   Backend kapalıysa sayfa yine düzgün görünür; sadece canlı
   rakamlar yerine bilgi notu çıkar.
========================================================= */

(function () {
    "use strict";

    const $ = (id) => document.getElementById(id);
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    /* ---------- Tema düğmesi (market sayfasıyla aynı anahtar) ---------- */

    $("introTheme").addEventListener("click", () => {
        const light = document.documentElement.dataset.theme !== "light";
        if (light) document.documentElement.dataset.theme = "light";
        else delete document.documentElement.dataset.theme;
        try { localStorage.setItem("cs2Theme", light ? "light" : "dark"); } catch (e) {}
        renderPulse(lastIndex); // grafik renkleri temaya uysun
    });

    /* ---------- Menü: kaydırınca arka plan ---------- */

    const nav = $("introNav");
    const onScroll = () => nav.classList.toggle("scrolled", window.scrollY > 10);
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();

    /* ---------- Kaydırınca belirme ---------- */

    const revealTargets = document.querySelectorAll(
        ".i-section-head, .i-feature, .i-step, .i-pulse, .i-final"
    );
    if ("IntersectionObserver" in window && !reduceMotion) {
        const io = new IntersectionObserver((entries) => {
            entries.forEach((e) => {
                if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
            });
        }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
        revealTargets.forEach((el, i) => {
            el.classList.add("i-reveal");
            el.style.transitionDelay = `${(i % 3) * 70}ms`;
            io.observe(el);
        });
    }

    /* ---------- Özellik kartlarında imleç ışığı ---------- */

    document.querySelectorAll(".i-feature").forEach((card) => {
        card.addEventListener("pointermove", (e) => {
            const r = card.getBoundingClientRect();
            card.style.setProperty("--mx", `${e.clientX - r.left}px`);
            card.style.setProperty("--my", `${e.clientY - r.top}px`);
        });
    });

    /* ---------- Yardımcılar ---------- */

    const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

    function money(v, digits) {
        if (v === null || v === undefined || !isFinite(v)) return "--";
        const d = digits ?? (v >= 1000 ? 0 : 2);
        return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    }

    function pct(v) {
        if (v === null || v === undefined || !isFinite(v)) return "--";
        return (v > 0 ? "+" : "") + v.toFixed(2) + "%";
    }

    const trendClass = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");

    function escapeHtml(text) {
        return String(text ?? "").replace(/[&<>"']/g, (c) => (
            { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
        ));
    }

    function countUp(el, target, format) {
        if (reduceMotion || !isFinite(target)) { el.textContent = format(target); return; }
        const start = performance.now();
        const dur = 1200;
        const step = (now) => {
            const t = Math.min(1, (now - start) / dur);
            const eased = 1 - Math.pow(1 - t, 3);
            el.textContent = format(target * eased);
            if (t < 1) requestAnimationFrame(step);
            else el.textContent = format(target);
        };
        requestAnimationFrame(step);
    }

    async function getJson(path, ms = 8000) {
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), ms);
        try {
            const res = await fetch(`${API_URL}${path}`, { signal: ctrl.signal });
            if (!res.ok) throw new Error(res.status);
            return await res.json();
        } finally {
            clearTimeout(timer);
        }
    }

    function sparkPath(values, w, h, pad = 2) {
        const nums = values.filter((v) => isFinite(v));
        if (nums.length < 2) return "";
        const min = Math.min(...nums), max = Math.max(...nums);
        const span = max - min || 1;
        return nums.map((v, i) => {
            const x = (i / (nums.length - 1)) * w;
            const y = pad + (1 - (v - min) / span) * (h - pad * 2);
            return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
        }).join(" ");
    }

    function sparkValues(spark) {
        if (!Array.isArray(spark)) return [];
        return spark.map((p) => (typeof p === "number" ? p : (p && (p.v ?? p.p ?? p.price))));
    }

    /* ---------- Canlı veri ---------- */

    let lastIndex = null;

    function renderHeroStats(data) {
        const items = data.items || [];
        const s = data.stats || {};
        countUp($("statItems"), items.length, (v) => Math.round(v).toString());
        countUp($("statValue"), s.total_value, (v) => money(v, 0));
        const idx = s.index_change_percent;
        const el = $("statIndex");
        if (idx === null || idx === undefined) el.textContent = "--";
        else { el.classList.add(trendClass(idx)); countUp(el, idx, pct); }
    }

    function renderHeroCard(items) {
        const awp = items.find((it) => /AWP \| Asiimov/i.test(it.name)) || null;
        if (!awp) return;
        $("heroPrice").textContent = money(awp.listing_price || awp.price);
        const chg = $("heroChange");
        if (awp.change_percent !== null && awp.change_percent !== undefined) {
            chg.textContent = pct(awp.change_percent) + " · 30G";
            chg.classList.add(trendClass(awp.change_percent));
        }
        const d = sparkPath(sparkValues(awp.sparkline), 120, 32);
        if (d) {
            const color = awp.change_percent < 0 ? css("--i-red") : css("--i-green");
            $("heroSpark").innerHTML = `<path d="${d}" stroke="${color}"/>`;
        }
    }

    function renderTicker(items) {
        const track = $("tickerTrack");
        const rows = items.filter((it) => it.price || it.listing_price);
        if (!rows.length) {
            track.innerHTML = '<span class="i-ticker-empty">Henüz fiyat verisi yok. Market sayfasından skin ekleyebilirsin.</span>';
            return;
        }
        const html = rows.map((it) => {
            const img = typeof getSkinImage === "function" ? getSkinImage(it) : (it.image_url || "");
            const wear = it.wear ? ` <small>(${escapeHtml(it.wear)})</small>` : "";
            return `
                <a class="i-tick" href="item.html?id=${Number(it.item_id)}">
                    ${img ? `<img src="${escapeHtml(img)}" alt="" loading="lazy">` : ""}
                    <span class="i-tick-name">${escapeHtml(it.name)}${wear}</span>
                    <span class="i-tick-price">${money(it.listing_price || it.price)}</span>
                    <span class="i-tick-chg ${trendClass(it.change_percent)}">${pct(it.change_percent)}</span>
                </a>`;
        }).join("");
        // İki kopya: kesintisiz kayma için.
        track.innerHTML = html + html;
        track.style.setProperty("--i-marquee-time", `${Math.max(25, rows.length * 6)}s`);
        if (!reduceMotion) track.classList.add("running");
    }

    function renderPulse(index) {
        lastIndex = index;
        const svg = $("pulseChart");
        if (!index || index.length < 2) return;
        const W = 600, H = 200, pad = 12;
        const vals = index.map((p) => p.v);
        const min = Math.min(...vals, 100), max = Math.max(...vals, 100);
        const span = max - min || 1;
        const y = (v) => pad + (1 - (v - min) / span) * (H - pad * 2);
        const pts = vals.map((v, i) => [(i / (vals.length - 1)) * W, y(v)]);
        const line = pts.map(([x, yy], i) => `${i ? "L" : "M"}${x.toFixed(1)},${yy.toFixed(1)}`).join(" ");
        const area = `${line} L${W},${H} L0,${H} Z`;
        const up = vals[vals.length - 1] >= 100;
        const color = up ? css("--i-green") : css("--i-red");
        svg.innerHTML = `
            <defs>
                <linearGradient id="pulseFill" x1="0" x2="0" y1="0" y2="1">
                    <stop offset="0%" stop-color="${color}" stop-opacity="0.28"/>
                    <stop offset="100%" stop-color="${color}" stop-opacity="0"/>
                </linearGradient>
            </defs>
            <line class="base" x1="0" x2="${W}" y1="${y(100)}" y2="${y(100)}"/>
            <path class="area" d="${area}" fill="url(#pulseFill)"/>
            <path class="line draw" d="${line}" stroke="${color}" style="--len:2000"/>
            <circle cx="${pts[pts.length - 1][0]}" cy="${pts[pts.length - 1][1]}" r="4.5" fill="${color}"/>`;
    }

    function renderPulseText(data) {
        const s = data.stats || {};
        const b = data.breadth || {};
        $("brUp").textContent = b.rising ?? "-";
        $("brFlat").textContent = b.flat ?? "-";
        $("brDown").textContent = b.falling ?? "-";
        const idx = s.index_change_percent;
        if (idx !== null && idx !== undefined) {
            $("pulseHeadline").textContent = `Endeks 30 günde ${pct(idx)}`;
            const parts = [];
            if (s.index_members) parts.push(`${s.index_members} skinin ortak fiyat endeksi`);
            if (s.average_volatility) parts.push(`ortalama oynaklık %${s.average_volatility}`);
            $("pulseText").textContent = parts.length ? parts.join(", ") + "." : $("pulseText").textContent;
        }
    }

    function showOffline() {
        ["statItems", "statValue", "statIndex"].forEach((id) => { $(id).textContent = "--"; });
        const hint = offlineHint("Canlı fiyatlar için backend'i başlat (python -m uvicorn main:app --reload).");
        $("tickerTrack").innerHTML = '<span class="i-ticker-empty"></span>';
        $("tickerTrack").firstChild.textContent = hint;
        if (!IS_LOCAL_SITE) $("pulseOffline").textContent = PUBLIC_OFFLINE_TEXT;
        $("pulseOffline").hidden = false;
    }

    async function loadLive() {
        try {
            const data = await getJson("/analytics/overview?days=30");
            const items = data.items || [];
            renderHeroStats(data);
            renderHeroCard(items);
            renderTicker(items);
            renderPulseText(data);
            renderPulse(data.index);
        } catch (err) {
            showOffline();
        }
    }

    if (typeof API_URL === "undefined") showOffline();
    else loadLive();
})();
