/* =========================================================
   SKINPULSE - RAHAT KULLANIM (rahat.js)
   ---------------------------------------------------------
   market.html ve item.html'de EN SONDA yüklenir.
   - Ctrl+K / ⌘K komut paleti: skin ara, sekmeye git, tema/dil/para birimi
   - Detay sayfası: kaydırınca sekme çubuğunda fiyat şeridi
   - Detay sayfası: Steam / Skinport satış hesaplayıcı (komisyon)
   - Sekme başlığında aktif sekme / skin fiyatı
   - Yüklenemeyen skin görselleri için sade yer tutucu
   - Mobilde aktif sekmeyi görünür tut, sekme çubuğu başlığın altına yapışsın
   Geri almak için HTML'deki rahat.js / rahat.css satırlarını silin.
   localStorage: cs2SkinportFee (Skinport kesinti yüzdesi)
========================================================= */

(function () {
    "use strict";

    const API = typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000";
    const IS_MARKET = !!document.getElementById("tab-overview");
    const IS_ITEM = !!document.getElementById("detailTabs");
    const $ = id => document.getElementById(id);
    const T = s => (typeof window.t === "function" ? window.t(s) : s);
    const F = (tpl, vals) => (window.I18N && window.I18N.f ? window.I18N.f(tpl, vals) : tpl.replace(/\{(\w+)\}/g, (m, k) => vals[k]));
    const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform || "");

    function esc(v) {
        return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function num(v) {
        if (v === null || v === undefined || v === "") return NaN;
        if (typeof v === "number") return v;
        return Number(String(v).replace(/[^0-9.\-]/g, ""));
    }

    function money(v) {
        const n = num(v);
        if (!Number.isFinite(n)) return "--";
        if (typeof window.formatPrice === "function") {
            try { return window.formatPrice(n); } catch (e) { /* düz yaz */ }
        }
        return "$" + n.toFixed(2);
    }

    function norm(s) {
        return String(s || "").toLocaleLowerCase("tr-TR")
            .replace(/ı/g, "i").replace(/ş/g, "s").replace(/ğ/g, "g")
            .replace(/ü/g, "u").replace(/ö/g, "o").replace(/ç/g, "c");
    }

    function load(key, fallback) {
        try { const v = JSON.parse(localStorage.getItem(key) || "null"); return v ?? fallback; } catch (e) { return fallback; }
    }
    function save(key, value) {
        try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* kapalı */ }
    }

    function toast(msg) {
        if (window.cs2Notify && typeof window.cs2Notify.toast === "function") window.cs2Notify.toast(esc(msg), "info", 3000);
    }

    /* =====================================================
       1) Yüklenemeyen görsel -> sade yer tutucu
    ===================================================== */

    const PLACEHOLDER = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 160 120'>" +
        "<g fill='none' stroke='#8a8f98' stroke-opacity='.45' stroke-width='3' stroke-linecap='round'>" +
        "<circle cx='80' cy='60' r='22'/><path d='M80 26v14M80 80v14M46 60h14M100 60h14'/></g>" +
        "<circle cx='80' cy='60' r='3' fill='#f4c20d' fill-opacity='.8'/></svg>");

    document.addEventListener("error", e => {
        const img = e.target;
        if (!img || img.tagName !== "IMG" || img.dataset.rhFallback) return;
        if (!img.getAttribute("src")) return;
        img.dataset.rhFallback = "1";
        img.classList.add("rh-img-missing");
        img.src = PLACEHOLDER;
        if (!img.alt || img.alt === "Skin görseli") img.alt = "";
    }, true);

    // Görsel daha önce (bu betik yüklenmeden) kırıldıysa da düzelt
    function fixBrokenNow() {
        document.querySelectorAll("img").forEach(img => {
            if (img.complete && img.naturalWidth === 0 && img.getAttribute("src") && !img.dataset.rhFallback) {
                img.dataset.rhFallback = "1";
                img.classList.add("rh-img-missing");
                img.src = PLACEHOLDER;
            }
        });
    }

    /* =====================================================
       2) Başlık yüksekliği -> sekme çubuğu onun altına yapışsın
    ===================================================== */

    function syncHeaderHeight() {
        const head = document.querySelector(".site-header");
        const h = head && getComputedStyle(head).position === "sticky" ? head.offsetHeight : 0;
        document.documentElement.style.setProperty("--rh-head", h + "px");
    }

    /* =====================================================
       3) Yatay kayan sekme çubukları: aktif sekme görünsün, kenar gölgesi
    ===================================================== */

    function setupScroller(bar) {
        if (!bar) return;
        function edges() {
            const max = bar.scrollWidth - bar.clientWidth;
            bar.classList.toggle("rh-more-left", bar.scrollLeft > 4);
            bar.classList.toggle("rh-more-right", max > 4 && bar.scrollLeft < max - 4);
        }
        function center() {
            const act = bar.querySelector(".active");
            if (!act || bar.scrollWidth <= bar.clientWidth) return edges();
            const target = act.offsetLeft - (bar.clientWidth - act.offsetWidth) / 2;
            bar.scrollTo({ left: Math.max(0, target), behavior: "smooth" });
            setTimeout(edges, 350);
        }
        bar.addEventListener("scroll", edges, { passive: true });
        bar.addEventListener("click", e => { if (e.target.closest("button, a")) setTimeout(center, 30); });
        window.addEventListener("resize", edges);
        new MutationObserver(muts => {
            if (muts.some(m => m.target.matches && m.target.matches("button, a"))) setTimeout(center, 30);
        }).observe(bar, { subtree: true, attributes: true, attributeFilter: ["class"] });
        setTimeout(center, 300);
    }

    /* =====================================================
       4) Komut paleti (Ctrl+K)
    ===================================================== */

    let pal = null, palInput = null, palList = null;
    let palItems = [];      // { kind, label, sub, img, price, run }
    let palIndex = 0;
    let searchSeq = 0;
    let trackedItems = null;
    let lastFocus = null;

    async function getTracked() {
        if (trackedItems) return trackedItems;
        try {
            const res = await fetch(API + "/items");
            trackedItems = res.ok ? await res.json() : [];
        } catch (e) { trackedItems = []; }
        if (!Array.isArray(trackedItems)) trackedItems = [];
        return trackedItems;
    }

    function openSkinByName(hashName) {
        if (!hashName) return;
        const tracked = (trackedItems || []).find(i => (i.market_hash_name || "") === hashName);
        if (tracked) { location.href = `item.html?id=${Number(tracked.id)}`; return; }
        if (IS_MARKET && window.MarketAll) window.MarketAll.openSkin(hashName);
        else location.href = "market.html#skin=" + encodeURIComponent(hashName);
    }

    function commands() {
        const list = [];
        if (IS_MARKET) {
            document.querySelectorAll(".main-nav [data-tab]").forEach((b, i) => {
                list.push({ kind: "tab", label: b.textContent.trim(), sub: i < 8 ? String(i + 1) : "", run: () => b.click() });
            });
        }
        if (IS_ITEM) {
            document.querySelectorAll("#detailTabs [data-tab]").forEach((b, i) => {
                list.push({ kind: "tab", label: b.textContent.trim(), sub: String(i + 1), run: () => { b.click(); $("detailTabs").scrollIntoView({ behavior: "smooth", block: "start" }); } });
            });
            list.push({ kind: "tab", label: T("Markete dön"), sub: "B", run: () => { location.href = "market.html"; } });
            if ($("rhFee")) list.push({ kind: "act", label: T("Satış hesaplayıcı"), sub: "", run: () => openFee() });
        }
        const click = id => () => $(id)?.click();
        if ($("themeToggle")) list.push({ kind: "act", label: T("Temayı değiştir"), sub: "T", run: click("themeToggle") });
        if ($("currencyToggle")) list.push({ kind: "act", label: T("Para birimini değiştir (USD / TL)"), sub: "", run: click("currencyToggle") });
        if ($("langToggle")) list.push({ kind: "act", label: T("Dili değiştir (TR / EN)"), sub: "", run: click("langToggle") });
        list.push({
            kind: "act", label: T("Linki kopyala"), sub: "L", run: () => {
                navigator.clipboard?.writeText(window.SPPageUrl ? window.SPPageUrl() : location.href).then(() => toast(T("Link kopyalandı")), () => {});
            }
        });
        list.push({ kind: "act", label: T("Klavye kısayolları"), sub: "?", run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "?", bubbles: true })) });
        list.push({ kind: "act", label: T("Sayfanın başına dön"), sub: "", run: () => window.scrollTo({ top: 0, behavior: "smooth" }) });
        return list;
    }

    function recentEntries() {
        const r = load("cs2RecentViews", []);
        if (!Array.isArray(r)) return [];
        return r.slice(0, 5).map(e => ({
            kind: "recent",
            label: e.name || "",
            sub: e.price != null && Number.isFinite(num(e.price)) ? money(e.price) : "",
            img: e.image || "",
            run: () => {
                if (e.type === "item") location.href = `item.html?id=${encodeURIComponent(e.id)}`;
                else openSkinByName(e.name);
            }
        })).filter(e => e.label);
    }

    function buildPalette() {
        if (pal) return;
        pal = document.createElement("div");
        pal.className = "rh-pal";
        pal.hidden = true;
        pal.innerHTML = `
            <div class="rh-pal-box" role="dialog" aria-modal="true" aria-label="${esc(T("Hızlı arama"))}">
                <div class="rh-pal-top">
                    <span class="rh-pal-ic" aria-hidden="true"></span>
                    <input type="text" id="rhPalInput" autocomplete="off" spellcheck="false"
                        role="combobox" aria-expanded="true" aria-controls="rhPalList" aria-autocomplete="list"
                        placeholder="${esc(T("Skin, sekme veya komut ara..."))}" aria-label="${esc(T("Skin, sekme veya komut ara..."))}">
                    <kbd>Esc</kbd>
                    <button type="button" class="rh-pal-x" aria-label="${esc(T("Kapat"))}">×</button>
                </div>
                <ul class="rh-pal-list" id="rhPalList" role="listbox"></ul>
                <div class="rh-pal-foot">
                    <span><kbd>↑</kbd><kbd>↓</kbd> ${esc(T("seç"))}</span>
                    <span><kbd>Enter</kbd> ${esc(T("aç"))}</span>
                    <span class="rh-pal-hint">${esc(T("Skin aramak için en az 2 harf yaz"))}</span>
                </div>
            </div>`;
        document.body.appendChild(pal);
        palInput = $("rhPalInput");
        palList = $("rhPalList");

        pal.addEventListener("mousedown", e => { if (e.target === pal) closePalette(); });
        pal.querySelector(".rh-pal-x").addEventListener("click", closePalette);
        palInput.addEventListener("input", () => refreshPalette());
        palInput.addEventListener("keydown", e => {
            if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
            else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
            else if (e.key === "Enter") { e.preventDefault(); runIndex(palIndex); }
            else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
            else if (e.key === "Tab") { e.preventDefault(); move(e.shiftKey ? -1 : 1); }
        });
        palList.addEventListener("mousemove", e => {
            const li = e.target.closest("[data-i]");
            if (li && Number(li.dataset.i) !== palIndex) { palIndex = Number(li.dataset.i); paintActive(); }
        });
        palList.addEventListener("click", e => {
            const li = e.target.closest("[data-i]");
            if (li) runIndex(Number(li.dataset.i));
        });
    }

    function move(d) {
        if (!palItems.length) return;
        palIndex = (palIndex + d + palItems.length) % palItems.length;
        paintActive();
    }

    function paintActive() {
        palList.querySelectorAll("[data-i]").forEach(li => {
            const on = Number(li.dataset.i) === palIndex;
            li.classList.toggle("on", on);
            li.setAttribute("aria-selected", on ? "true" : "false");
            if (on) palInput.setAttribute("aria-activedescendant", li.id);
            if (on) li.scrollIntoView({ block: "nearest" });
        });
    }

    function runIndex(i) {
        const it = palItems[i];
        if (!it) return;
        closePalette();
        setTimeout(() => it.run(), 0);
    }

    function render(groups) {
        palItems = [];
        let html = "";
        groups.forEach(g => {
            if (!g.items.length) return;
            html += `<li class="rh-pal-group" role="presentation">${esc(g.title)}</li>`;
            g.items.forEach(it => {
                const i = palItems.push(it) - 1;
                const thumb = it.kind === "skin" || it.kind === "recent"
                    ? `<span class="rh-pal-thumb">${it.img ? `<img src="${esc(it.img)}" alt="" loading="lazy">` : ""}</span>`
                    : `<span class="rh-pal-glyph rh-g-${it.kind}" aria-hidden="true"></span>`;
                const side = it.change != null && Number.isFinite(it.change)
                    ? `<span class="rh-pal-chg ${it.change > 0.05 ? "up" : it.change < -0.05 ? "down" : ""}">${it.change > 0 ? "+" : ""}${it.change.toFixed(1)}%</span>`
                    : "";
                const sub = it.sub ? (it.kind === "tab" || it.kind === "act" ? `<kbd>${esc(it.sub)}</kbd>` : `<span class="rh-pal-sub">${esc(it.sub)}</span>`) : "";
                html += `<li class="rh-pal-item" role="option" id="rhPal${i}" data-i="${i}">${thumb}
                    <span class="rh-pal-label" data-no-i18n>${esc(it.label)}${it.wear ? ` <small>${esc(it.wear)}</small>` : ""}</span>
                    ${side}${sub}</li>`;
            });
        });
        if (!palItems.length) html = `<li class="rh-pal-empty">${esc(T("Sonuç yok"))}</li>`;
        palList.innerHTML = html;
        palIndex = Math.min(palIndex, Math.max(0, palItems.length - 1));
        paintActive();
    }

    let searchTimer = null;
    let lastSkins = [];
    let lastSkinQuery = "";

    function refreshPalette() {
        const q = palInput.value.trim();
        const nq = norm(q);
        pal.classList.toggle("rh-has-q", q.length >= 2);
        const cmds = commands().filter(c => !nq || norm(c.label).includes(nq));
        const groups = [];
        if (!q) {
            groups.push({ title: T("Son baktıkların"), items: recentEntries() });
            groups.push({ title: T("Git ve yap"), items: cmds });
            palIndex = 0;
            render(groups);
            return;
        }
        const skinsTitle = T("Skinler");
        const showSkins = q.length >= 2;
        groups.push({ title: skinsTitle, items: showSkins && lastSkinQuery && norm(q).startsWith(norm(lastSkinQuery)) ? lastSkins : [] });
        groups.push({ title: T("Git ve yap"), items: cmds });
        palIndex = 0;
        render(groups);

        clearTimeout(searchTimer);
        if (!showSkins) return;
        const seq = ++searchSeq;
        searchTimer = setTimeout(async () => {
            try {
                await getTracked();
                const res = await fetch(`${API}/market/search?q=${encodeURIComponent(q)}&limit=8`);
                if (!res.ok) throw new Error(res.statusText);
                const data = await res.json();
                if (seq !== searchSeq || pal.hidden) return;
                lastSkinQuery = q;
                lastSkins = (data.results || []).map(r => ({
                    kind: "skin",
                    label: r.base_name || r.market_hash_name,
                    wear: r.wear || "",
                    img: r.image || "",
                    sub: Number.isFinite(num(r.price)) ? money(r.price) : "",
                    change: Number.isFinite(num(r.change_7d)) ? num(r.change_7d) : null,
                    run: () => openSkinByName(r.market_hash_name || r.base_name)
                }));
                const keep = palIndex;
                render([{ title: skinsTitle, items: lastSkins }, { title: T("Git ve yap"), items: cmds }]);
                palIndex = Math.min(keep, palItems.length - 1);
                paintActive();
            } catch (e) {
                if (seq !== searchSeq) return;
                render([{ title: T("Git ve yap"), items: cmds }]);
            }
        }, 160);
    }

    function openPalette(prefill) {
        buildPalette();
        if (!pal.hidden) { palInput.focus(); return; }
        lastFocus = document.activeElement;
        pal.hidden = false;
        window.SPDialog?.open(pal, { onClose: closePalette, scroll: false, focus: false });
        document.body.classList.add("rh-pal-open");
        palInput.value = prefill || "";
        palInput.focus();
        refreshPalette();
        getTracked();
    }

    function closePalette() {
        if (!pal || pal.hidden) return;
        pal.hidden = true;
        document.body.classList.remove("rh-pal-open");
        if (window.SPDialog) { window.SPDialog.close(pal); return; }
        if (lastFocus && typeof lastFocus.focus === "function") { try { lastFocus.focus({ preventScroll: true }); } catch (e) { /* yok */ } }
    }

    document.addEventListener("keydown", e => {
        if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
            e.preventDefault();
            if (pal && !pal.hidden) closePalette(); else openPalette();
        }
    });

    function addSearchButton() {
        const tools = $("headerTools");
        if (!tools || $("rhSearchBtn")) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "rhSearchBtn";
        btn.className = "x-tool-btn rh-search-btn";
        btn.title = T("Hızlı arama") + (IS_MAC ? " (⌘K)" : " (Ctrl+K)");
        btn.setAttribute("aria-label", T("Hızlı arama"));
        btn.innerHTML = `<span class="rh-pal-ic" aria-hidden="true"></span><span class="rh-sb-text">${esc(T("Skin ara"))}</span><kbd class="rh-sb-kbd" data-no-i18n>${IS_MAC ? "⌘K" : "Ctrl K"}</kbd>`;
        btn.addEventListener("click", () => openPalette());
        tools.insertBefore(btn, tools.firstChild);

        // Dar ekranda üst barda yer yok: arama düğmesi sekme satırının başına geçer
        const nav = document.querySelector(".site-header .main-nav");
        if (nav && !$("rhNavSearch")) {
            const nb = document.createElement("button");
            nb.type = "button";
            nb.id = "rhNavSearch";
            nb.className = "rh-nav-search";
            nb.setAttribute("aria-label", T("Hızlı arama"));
            nb.innerHTML = `<span class="rh-pal-ic" aria-hidden="true"></span>`;
            nb.addEventListener("click", e => { e.stopPropagation(); openPalette(); });
            nav.insertBefore(nb, nav.firstChild);
        }
    }

    /* =====================================================
       5) Sekme başlığı
    ===================================================== */

    const BASE_TITLE = document.title;

    function setupMarketTitle() {
        const nav = Array.from(document.querySelectorAll(".main-nav [data-tab]"));
        function update() {
            const act = nav.find(b => b.classList.contains("active"));
            if (!act || act === nav[0]) { document.title = BASE_TITLE; return; }
            document.title = `${act.textContent.trim()} · SkinPulse`;
        }
        nav.forEach(b => b.addEventListener("click", () => setTimeout(update, 0)));
        setTimeout(update, 100);
    }

    /* =====================================================
       6) Detay sayfası: fiyat şeridi + satış hesaplayıcı
    ===================================================== */

    let currentUsd = NaN;

    async function loadItemPrice() {
        const id = new URLSearchParams(location.search).get("id");
        if (!id) return;
        try {
            const res = await fetch(`${API}/items/${encodeURIComponent(id)}`);
            if (!res.ok) return;
            const item = await res.json();
            const p = num(item.price);
            if (Number.isFinite(p) && p > 0) {
                currentUsd = p;
                const inp = $("rhFeePrice");
                if (inp && !inp.dataset.touched) { inp.value = p.toFixed(2); calcFee(); }
            }
        } catch (e) { /* yoksay */ }
    }

    function setupItemStrip() {
        const tabs = $("detailTabs");
        const hero = document.querySelector(".detail-hero");
        if (!tabs || !hero) return;
        const chip = document.createElement("div");
        chip.className = "rh-strip";
        chip.setAttribute("aria-hidden", "true");
        chip.innerHTML = `<img class="rh-strip-img" alt=""><span class="rh-strip-name" data-no-i18n></span>
            <strong class="rh-strip-price" data-no-i18n></strong><span class="rh-strip-chg" data-no-i18n></span>`;
        tabs.appendChild(chip);
        chip.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));

        function fill() {
            const name = ($("itemName")?.textContent || "").trim();
            const price = ($("itemPrice")?.textContent || "").trim();
            const chg = ($("itemChange")?.textContent || "").trim();
            const src = $("itemImage")?.getAttribute("src") || "";
            chip.querySelector(".rh-strip-name").textContent = name;
            chip.querySelector(".rh-strip-price").textContent = price;
            const c = chip.querySelector(".rh-strip-chg");
            c.textContent = chg && chg !== "--" ? chg : "";
            const n = num(chg);
            c.className = "rh-strip-chg " + (n > 0.05 ? "up" : n < -0.05 ? "down" : "");
            const img = chip.querySelector(".rh-strip-img");
            if (src && img.getAttribute("src") !== src) img.src = src;
            img.hidden = !src;
            if (name && name !== "Yükleniyor..." && price && price !== "--") {
                document.title = `${name} ${price} · SkinPulse`;
            }
        }
        ["itemName", "itemPrice", "itemChange", "itemImage"].forEach(id => {
            const el = $(id);
            if (el) new MutationObserver(fill).observe(el, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["src"] });
        });
        fill();

        const io = new IntersectionObserver(entries => {
            entries.forEach(en => {
                const show = !en.isIntersecting && en.boundingClientRect.top < 0;
                chip.classList.toggle("show", show);
                tabs.classList.toggle("rh-stuck", show);
            });
        }, { threshold: 0 });
        io.observe(hero.querySelector("#itemPrice") || hero);
    }

    // --- Steam komisyonu (sent cinsinden, Steam'in kendi hesabına yakın) ---
    function steamFeesFor(receiveCents) {
        const valve = Math.max(1, Math.floor(receiveCents * 0.05));
        const game = Math.max(1, Math.floor(receiveCents * 0.10));
        return valve + game;
    }
    // Alıcının ödediği fiyattan satıcının eline geçeni bul
    function steamReceive(buyerCents) {
        if (buyerCents < 3) return 0;
        let r = Math.floor(buyerCents / 1.15) + 2;
        while (r > 0 && r + steamFeesFor(r) > buyerCents) r--;
        return r;
    }
    // Eline X geçmesi için ilana yazılacak fiyat
    function steamListFor(receiveCents) {
        return receiveCents + steamFeesFor(receiveCents);
    }

    function getSkinportFee() {
        const v = Number(load("cs2SkinportFee", 8));
        return v >= 0 && v < 50 ? v : 8;
    }

    function buildFee() {
        const meta = document.querySelector(".detail-info .lt-hero-meta");
        if (!meta) return;
        const box = document.createElement("details");
        box.className = "rh-fee";
        box.id = "rhFee";
        box.innerHTML = `
            <summary>${esc(T("Satış hesaplayıcı"))} <span>${esc(T("komisyon sonrası eline ne geçer?"))}</span></summary>
            <div class="rh-fee-body">
                <div class="rh-fee-inputs">
                    <label>${esc(T("Satış fiyatı"))}
                        <span class="rh-fee-in"><i>$</i><input type="number" id="rhFeePrice" min="0" step="0.01" inputmode="decimal"></span>
                    </label>
                    <label>${esc(T("Skinport kesintisi"))}
                        <span class="rh-fee-in"><input type="number" id="rhFeeSp" min="0" max="49" step="0.5" inputmode="decimal"><i>%</i></span>
                    </label>
                </div>
                <table class="rh-fee-table">
                    <thead><tr><th></th><th>${esc(T("Alıcı öder"))}</th><th>${esc(T("Kesinti"))}</th><th>${esc(T("Eline geçer"))}</th></tr></thead>
                    <tbody>
                        <tr><th>Steam</th><td id="rhFeeStBuy">--</td><td id="rhFeeStCut">--</td><td id="rhFeeStNet">--</td></tr>
                        <tr><th>Skinport</th><td id="rhFeeSpBuy">--</td><td id="rhFeeSpCut">--</td><td id="rhFeeSpNet">--</td></tr>
                    </tbody>
                </table>
                <p class="rh-fee-rev" id="rhFeeRev"></p>
                <p class="rh-fee-note">${esc(T("Steam: %5 Steam + %10 CS2 payı. Skinport oranı hesabına göre değişebilir, kendin düzenleyebilirsin. Steam bakiyesi nakde çevrilemez."))}</p>
            </div>`;
        meta.after(box);
        $("rhFeeSp").value = getSkinportFee();
        $("rhFeePrice").addEventListener("input", e => { e.target.dataset.touched = "1"; calcFee(); });
        $("rhFeeSp").addEventListener("input", e => {
            const v = Number(e.target.value);
            if (v >= 0 && v < 50) save("cs2SkinportFee", v);
            calcFee();
        });
        box.addEventListener("toggle", () => {
            if (box.open && !$("rhFeePrice").value && Number.isFinite(currentUsd)) { $("rhFeePrice").value = currentUsd.toFixed(2); calcFee(); }
        });
    }

    function openFee() {
        const box = $("rhFee");
        if (!box) return;
        box.open = true;
        box.scrollIntoView({ behavior: "smooth", block: "center" });
        setTimeout(() => $("rhFeePrice")?.focus({ preventScroll: true }), 300);
    }

    function calcFee() {
        const price = Number($("rhFeePrice")?.value);
        const spPct = Number($("rhFeeSp")?.value);
        const set = (id, v) => { const el = $(id); if (el) el.textContent = v; };
        if (!(price > 0)) {
            ["rhFeeStBuy", "rhFeeStCut", "rhFeeStNet", "rhFeeSpBuy", "rhFeeSpCut", "rhFeeSpNet"].forEach(id => set(id, "--"));
            set("rhFeeRev", "");
            return;
        }
        const cents = Math.round(price * 100);
        const stNet = steamReceive(cents) / 100;
        set("rhFeeStBuy", money(price));
        set("rhFeeStCut", "−" + money(price - stNet));
        set("rhFeeStNet", money(stNet));
        const pct = spPct >= 0 && spPct < 50 ? spPct : 8;
        const spNet = price * (1 - pct / 100);
        set("rhFeeSpBuy", money(price));
        set("rhFeeSpCut", "−" + money(price - spNet));
        set("rhFeeSpNet", money(spNet));
        const listFor = steamListFor(cents) / 100;
        set("rhFeeRev", F("Steam'de eline tam {x} geçsin istersen ilanı {y} olarak aç.", { x: money(price), y: money(listFor) }));
    }

    /* =====================================================
       Başlat
    ===================================================== */

    function start() {
        syncHeaderHeight();
        window.addEventListener("resize", syncHeaderHeight);
        setTimeout(syncHeaderHeight, 600);
        addSearchButton();
        if (IS_MARKET) {
            setupScroller(document.querySelector(".main-nav"));
            setupMarketTitle();
        }
        if (IS_ITEM) {
            setupScroller($("detailTabs"));
            setupItemStrip();
            buildFee();
            loadItemPrice();
        }
        fixBrokenNow();
        window.addEventListener("load", fixBrokenNow);
    }

    // Diğer betikler üst bar düğmelerini kursun diye bir tur bekle
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => setTimeout(start, 0));
    else setTimeout(start, 0);

    window.SkinPulseQuick = { open: openPalette, close: closePalette };
})();
