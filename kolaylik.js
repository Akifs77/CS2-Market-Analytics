/* =========================================================
   SKINPULSE - KOLAYLIK ÖZELLİKLERİ (kolaylik.js)
   ---------------------------------------------------------
   market.html ve item.html'de, diğer script'lerden SONRA yüklenir.
   - Klavye kısayolları (? ile liste)
   - Favoriler (takip edilen + tüm skinler), son bakılanlar
   - Hızlı alarm, alarmlarım listesi, piyasa takvimi
   - Sekme linki (#alerts gibi), linki kopyala, CSV indir
   - İlk ziyaret ipuçları, yukarı çık düğmesi
   Geri almak için HTML'deki kolaylik.js / kolaylik.css satırlarını silin.
   localStorage: cs2RecentViews, cs2SkinFavorites, cs2TipsSeen
   (takip edilen skin favorileri script.js'in cs2MarketFavorites anahtarında)
========================================================= */

/* ---------------------------------------------------------
   SPDialog: bütün pencerelerin ortak klavye / ekran okuyucu davranışı.
   open(el, { label, onClose, card }): odağı pencereye taşır, arkadaki
   sayfayı etkisiz (inert) yapar, Esc ile en üsttekini kapatır.
   close(el): sayfayı geri açar ve odağı açan öğeye döndürür.
   Pencereler üst üste açılabilir (oyuncu -> skin -> kart).

   Geri tuşu: open'a { hash, home } verilirse pencere geçmişe bir kayıt ekler.
   Geri tuşu yalnız o pencereyi kapatır; düğme ya da Esc ile kapanınca kayıt
   geri alınır. Adres zaten o penceredeyse (paylaşılan link) kayıt eklenmez,
   kapanınca adres home olur.
--------------------------------------------------------- */
window.SPDialog = window.SPDialog || (function () {
    "use strict";
    const stack = [];      // { el, card, onClose, from, fromKey, scroll }
    // Pencere açıkken de kullanılabilir kalan yüzen öğeler
    const FLOATING = ".pr-tray, .x-toast-box, .kl-toast, .sp-pwa-toast, .hs-toast, script, style, link";

    function refresh() {
        const top = stack.length ? stack[stack.length - 1].el : null;
        Array.from(document.body.children).forEach(node => {
            const block = !!top && node !== top && !node.contains(top) && !node.matches(FLOATING);
            if (block && !node.inert) { node.inert = true; node.dataset.spInert = "1"; }
            else if (!block && node.dataset.spInert) { node.inert = false; delete node.dataset.spInert; }
        });
        document.body.classList.toggle("ma-modal-open", stack.some(d => d.scroll));
    }

    // ---------- tarayıcı geçmişi ----------

    let going = 0;          // geri alınacak kayıt sayısı
    let pending = false;    // history.go istendi, popstate bekleniyor
    let timer = null;
    let waiting = [];       // geçmiş durulunca yapılacaklar
    let tabJob = null;      // pencere açıkken değişen sekmenin adresi

    const tracked = () => stack.some(d => d.hash);
    function same(a, b) {
        if (a === b) return true;
        try { return decodeURIComponent(a) === decodeURIComponent(b); } catch (e) { return false; }
    }
    // Tarayıcı kısa sürede çok kayıt eklenmesine izin vermeyebilir: o zaman adres değişmez, site çalışır.
    function write(method, state, url) {
        try { history[method](state, "", url); return true; } catch (e) { return false; }
    }
    function goHome(entry) {
        if (same(location.hash, entry.hash)) write("replaceState", null, location.pathname + location.search + (entry.home || ""));
    }
    function whenSettled(job) { if (pending) waiting.push(job); else job(); }
    function runTab() {
        if (pending || !tabJob || tracked()) return;
        const job = tabJob;
        tabJob = null;
        job();
    }
    function flush() {
        const n = going;
        going = 0;
        timer = setTimeout(settle, 1500);      // popstate hiç gelmezse takılı kalma
        history.go(-n);
    }
    function settle() {
        clearTimeout(timer);
        if (going) { flush(); return; }
        pending = false;
        try { history.scrollRestoration = "auto"; } catch (e) { /* eski tarayıcı */ }
        const jobs = waiting;
        waiting = [];
        jobs.forEach(job => job());
        runTab();
    }

    function track(entry, hash, home) {
        entry.home = home || "";
        whenSettled(() => {
            if (!stack.includes(entry)) return;
            if (same(location.hash, hash)) {
                // Adres zaten bu pencere: link, elle yazma ya da ileri tuşu
                if (!entry.hash) entry.pushed = !!(history.state && history.state.spWin);
            } else if (entry.hash) {
                write("replaceState", history.state, hash);      // aynı pencerede başka skin
            } else {
                try { history.scrollRestoration = "manual"; } catch (e) { /* eski tarayıcı */ }
                entry.pushed = write("pushState", { spWin: 1 }, hash);
                if (!entry.pushed) return;
            }
            entry.hash = location.hash;
        });
    }

    function untrack(entry) {
        if (!entry.hash || entry.gone) return;
        if (!entry.pushed) { whenSettled(() => goHome(entry)); return; }
        going += 1;
        if (pending) return;
        pending = true;
        Promise.resolve().then(flush);
    }

    // Adres ziyaretçi tarafından değişti: adreste olmayan pencereler kapanır.
    function sync() {
        if (pending) { settle(); return; }
        const keep = stack.reduce((found, d, i) => (d.hash && same(location.hash, d.hash) ? i : found), -1);
        while (stack.slice(keep + 1).some(d => d.hash)) {
            const top = stack[stack.length - 1];
            top.gone = true;
            closeTop(top);
        }
        runTab();
    }
    window.addEventListener("popstate", sync);
    window.addEventListener("hashchange", () => { if (!pending) sync(); });

    function closeTop(top) {
        if (top.onClose) top.onClose();
        if (stack.includes(top)) close(top.el);
    }

    const visible = node => !!node && node.isConnected && node.getClientRects().length > 0;

    // Liste yeniden çizilmişse açan satırın yenisini bul (aynı veri adıyla).
    function keyOf(node) {
        const row = node && node.closest && node.closest("[data-name], [data-case], [data-pro], [data-mhn], [data-skin], [data-n]");
        if (!row) return null;
        const attr = ["data-name", "data-case", "data-pro", "data-mhn", "data-skin", "data-n"].find(a => row.hasAttribute(a));
        return { attr, value: row.getAttribute(attr) };
    }

    function giveBack(entry) {
        let target = visible(entry.from) ? entry.from : null;
        if (!target && entry.fromKey) {
            const row = Array.from(document.querySelectorAll(`[${entry.fromKey.attr}]`))
                .find(n => n.getAttribute(entry.fromKey.attr) === entry.fromKey.value && visible(n));
            if (row) target = row.matches("a, button, [tabindex]") ? row : row.querySelector("a, button, [tabindex]");
        }
        if (target) { try { target.focus({ preventScroll: true }); } catch (e) { /* odaklanamaz */ } }
    }

    function open(el, opts) {
        const o = opts || {};
        const card = o.card || el.querySelector("[role=dialog]") || el;
        if (o.label) card.setAttribute("aria-label", o.label);
        let entry = stack.find(d => d.el === el);
        if (entry) {
            entry.onClose = o.onClose || entry.onClose;
        } else {
            const from = document.activeElement === document.body ? null : document.activeElement;
            entry = { el, card, onClose: o.onClose, from, fromKey: keyOf(from), scroll: o.scroll !== false };
            stack.push(entry);
        }
        if (o.hash) track(entry, o.hash, o.home);
        refresh();
        if (o.focus !== false) {
            if (!card.hasAttribute("tabindex")) card.tabIndex = -1;
            card.focus({ preventScroll: true });
        }
    }

    function close(el) {
        const i = stack.findIndex(d => d.el === el);
        if (i < 0) return;
        const entry = stack.splice(i, 1)[0];
        refresh();
        giveBack(entry);
        untrack(entry);
        runTab();
    }

    document.addEventListener("keydown", event => {
        if (event.key !== "Escape" || event.defaultPrevented || !stack.length) return;
        event.preventDefault();
        closeTop(stack[stack.length - 1]);
    });

    return {
        open, close, isOpen: () => stack.length > 0,
        closeAll: () => { while (stack.length) closeTop(stack[stack.length - 1]); },
        // Sekme adresi (#cases): pencere açıkken yazılmaz, pencere kapanınca yazılır.
        tabHash: job => { tabJob = job; runTab(); }
    };
})();

/* ---------------------------------------------------------
   iPhone uygulaması (window.SP_NATIVE): web görünümü dosya indiremez ve
   sayfanın adresi internette açılmaz. Bu iki yardımcı farkı kapatır.
--------------------------------------------------------- */

// Dosya kaydet: tarayıcıda indirir, uygulamada paylaşım menüsünü açar.
// cannotSave: ikisi de yoksa, cancelled: kullanıcı menüyü kapatırsa çağrılır.
window.SPSave = async function (blob, name, cannotSave, cancelled) {
    if (window.SP_NATIVE === true) {
        const file = new File([blob], name, { type: blob.type });
        try {
            if (!navigator.canShare || !navigator.canShare({ files: [file] })) throw new Error("share yok");
            await navigator.share({ files: [file] });
        } catch (error) {
            if (error && error.name === "AbortError") { if (cancelled) cancelled(); }
            else if (cannotSave) cannotSave();
        }
        return;
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
};

// Paylaşılacak adres: uygulamada sitenin gerçek adresi, tarayıcıda bulunulan sayfa.
window.SPPageUrl = function () {
    if (window.SP_NATIVE !== true || typeof API_URL !== "string") return location.href;
    const page = location.pathname.split("/").pop() || "market.html";
    return `${API_URL}/${page}${location.search}${location.hash}`;
};

(function () {
    "use strict";

    const API = typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000";
    const IS_MARKET = !!document.getElementById("tab-overview");
    const IS_ITEM = !!document.getElementById("detailTabs");

    const RECENT_KEY = "cs2RecentViews";
    const SKIN_FAV_KEY = "cs2SkinFavorites";
    const ITEM_FAV_KEY = "cs2MarketFavorites";
    const TIPS_KEY = "cs2TipsSeen";

    // ---------- yardımcılar ----------

    const $ = id => document.getElementById(id);
    const T = s => (typeof window.t === "function" ? window.t(s) : s);

    function esc(v) {
        return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function load(key, fallback) {
        try {
            const v = JSON.parse(localStorage.getItem(key) || "null");
            return v ?? fallback;
        } catch (e) { return fallback; }
    }

    function save(key, value) {
        try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* dolu/kapalı */ }
    }

    function num(v) {
        if (v === null || v === undefined || v === "") return NaN;
        if (typeof v === "number") return v;
        return Number(String(v).replace(/[^0-9.\-]/g, ""));
    }

    // extras.js USD/TL seçimine uyar
    function money(v) {
        const n = num(v);
        if (!Number.isFinite(n)) return "--";
        if (typeof window.formatPrice === "function") {
            try { return window.formatPrice(n); } catch (e) { /* düz yaz */ }
        }
        return "$" + n.toFixed(2);
    }

    function pct(v) {
        const raw = num(v);
        if (!Number.isFinite(raw)) return "";
        const n = Number(raw.toFixed(1)) || 0;     // önce yuvarla: "-0.0%" yazmasın
        return (n > 0 ? "+" : "") + n.toFixed(1) + "%";
    }

    const pctClass = v => { const n = num(v); return !Number.isFinite(n) || Math.abs(n) < 0.05 ? "kl-flat" : n > 0 ? "kl-up" : "kl-down"; };

    async function api(path, options) {
        const res = await fetch(API + path, options);
        if (!res.ok) {
            let detail = res.statusText;
            try { detail = (await res.json()).detail || detail; } catch (e) { /* boş */ }
            throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
        }
        return res.status === 204 ? null : res.json();
    }

    function toast(msg, type) {
        if (window.cs2Notify && typeof window.cs2Notify.toast === "function") return window.cs2Notify.toast(esc(msg), type || "info", 3500);
        let box = $("klToast");
        if (!box) {
            box = document.createElement("div");
            box.id = "klToast";
            box.className = "kl-toast";
            box.setAttribute("aria-live", "polite");
            document.body.appendChild(box);
        }
        box.textContent = msg;
        box.classList.add("show");
        clearTimeout(toast._t);
        toast._t = setTimeout(() => box.classList.remove("show"), 2600);
    }

    function isTyping(target) {
        const el = target || document.activeElement;
        if (!el) return false;
        return /^(input|textarea|select)$/i.test(el.tagName) || el.isContentEditable;
    }

    function modalOpen() {
        return window.SPDialog.isOpen() || !!document.querySelector(".ma-modal:not([hidden]), .kl-help:not([hidden])");
    }

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
        } catch (e) {
            const ta = document.createElement("textarea");
            ta.value = text;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            try { document.execCommand("copy"); } catch (err) { /* yok */ }
            ta.remove();
        }
    }

    function copyLink() {
        copyText(window.SPPageUrl()).then(() => toast(T("Link kopyalandı")));
    }

    function imgFor(item) {
        if (typeof window.getSkinImage === "function") {
            try { return window.getSkinImage(item) || ""; } catch (e) { /* yok */ }
        }
        return item.image_url || "";
    }

    // ---------- son bakılanlar ----------

    function getRecent() { const r = load(RECENT_KEY, []); return Array.isArray(r) ? r : []; }

    function addRecent(entry) {
        const key = entry.type + ":" + (entry.type === "item" ? entry.id : entry.name);
        const list = getRecent().filter(r => (r.type + ":" + (r.type === "item" ? r.id : r.name)) !== key);
        list.unshift({ ...entry, at: Date.now() });
        save(RECENT_KEY, list.slice(0, 12));
    }

    // ---------- favoriler ----------

    function getItemFavs() { const f = load(ITEM_FAV_KEY, []); return Array.isArray(f) ? f.map(Number) : []; }
    function getSkinFavs() { const f = load(SKIN_FAV_KEY, []); return Array.isArray(f) ? f : []; }

    function toggleItemFav(id) {
        id = Number(id);
        if (typeof window.toggleFavorite === "function" && IS_MARKET) { window.toggleFavorite(id); return; }
        const favs = getItemFavs();
        const i = favs.indexOf(id);
        if (i >= 0) favs.splice(i, 1); else favs.push(id);
        save(ITEM_FAV_KEY, favs);
        afterFavChange();
    }

    function toggleSkinFav(name) {
        const favs = getSkinFavs();
        const i = favs.indexOf(name);
        if (i < 0 && favs.length >= 30) {      // en eskisini sessizce silme
            toast(window.I18N && window.I18N.lang === "en" ? "You can keep up to 30 favorites. Remove one first." : "En fazla 30 favori tutulur. Önce birini çıkar.", "error");
            return;
        }
        if (i >= 0) favs.splice(i, 1); else favs.unshift(name);
        save(SKIN_FAV_KEY, favs);
        toast(i >= 0 ? T("Favorilerden çıkarıldı") : T("Favorilere eklendi"));
        afterFavChange();
    }

    let afterFavChange = () => {};

    // ---------- kısayol listesi (? tuşu) ----------

    const KEYS_MARKET = [
        ["/", "Skin ara"],
        ["1 – 9", "Sekme değiştir"],
        ["T", "Tema değiştir (aydınlık / karanlık)"],
        ["F", "Favorilerime git"],
        ["N", "Hızlı alarm kur"],
        ["E", "Tabloyu CSV olarak indir"],
        ["L", "Bu sayfanın linkini kopyala"],
        ["Esc", "Pencereyi kapat"],
        ["?", "Bu listeyi aç / kapat"]
    ];

    const KEYS_ITEM = [
        ["1 – 5", "Detay sekmeleri"],
        ["F", "Favorilere ekle / çıkar"],
        ["T", "Tema değiştir (aydınlık / karanlık)"],
        ["L", "Bu sayfanın linkini kopyala"],
        ["B", "Markete geri dön"],
        ["?", "Bu listeyi aç / kapat"]
    ];

    let helpEl = null;

    function toggleHelp(force) {
        if (!helpEl) {
            helpEl = document.createElement("div");
            helpEl.className = "kl-help";
            helpEl.hidden = true;
            const rows = (IS_ITEM ? KEYS_ITEM : KEYS_MARKET).map(([k, d]) =>
                `<li><span class="kl-help-keys">${k.split(" ").map(p => /^[–-]$/.test(p) ? p : `<kbd>${esc(p)}</kbd>`).join(" ")}</span><span>${esc(T(d))}</span></li>`).join("");
            helpEl.innerHTML = `
                <div class="kl-help-card" role="dialog" aria-modal="true" aria-label="${esc(T("Klavye kısayolları"))}">
                    <div class="kl-card-head"><h3>${esc(T("Klavye kısayolları"))}</h3>
                        <button type="button" class="kl-x" data-kl-close title="${esc(T("Kapat"))}" aria-label="${esc(T("Kapat"))}">×</button></div>
                    <ul class="kl-help-list">${rows}</ul>
                    <p class="kl-help-note">${esc(T("Yazı yazarken kısayollar çalışmaz."))}</p>
                </div>`;
            helpEl.addEventListener("click", e => {
                if (e.target === helpEl || e.target.closest("[data-kl-close]")) toggleHelp(false);
            });
            document.body.appendChild(helpEl);
        }
        const show = force === undefined ? helpEl.hidden : force;
        if (show === !helpEl.hidden) return;
        helpEl.hidden = !show;
        if (show) window.SPDialog.open(helpEl, { onClose: () => toggleHelp(false), scroll: false });
        else window.SPDialog.close(helpEl);
    }

    // ---------- yukarı çık ----------

    function setupToTop() {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "kl-totop";
        btn.title = T("Yukarı çık");
        btn.setAttribute("aria-label", T("Yukarı çık"));
        btn.textContent = "↑";
        btn.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
        document.body.appendChild(btn);
        const onScroll = () => btn.classList.toggle("show", window.scrollY > 700);
        window.addEventListener("scroll", onScroll, { passive: true });
        onScroll();
    }

    // ---------- CSV ----------

    function tableToCSV(table) {
        const rows = [];
        table.querySelectorAll("tr").forEach(tr => {
            const cells = Array.from(tr.children).filter(c => !c.classList.contains("ov-col-spark") && !c.classList.contains("ma-empty"));
            if (!cells.length) return;
            const vals = cells.map(c => {
                // satır içindeki alt bilgileri (aşınma, rozet) " · " ile birleştir
                const text = (c.innerText || c.textContent || "").replace(/\s*\n+\s*/g, " · ").trim();
                return '"' + text.replace(/"/g, '""') + '"';
            });
            if (vals.some(v => v !== '""')) rows.push(vals.join(";"));
        });
        return rows.join("\r\n");
    }

    function downloadCSV(table, base) {
        if (!table || !table.querySelector("tbody tr td:not(.ma-empty)")) { toast(T("İndirilecek veri yok")); return; }
        const csv = "﻿" + tableToCSV(table);
        const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
        window.SPSave(blob, `${base}-${new Date().toISOString().slice(0, 10)}.csv`, () => {
            const en = window.I18N && window.I18N.lang === "en";
            copyText(csv).then(() => toast(en ? "This device cannot save files. The table was copied instead." : "Bu cihaz dosya kaydedemiyor. Tablo panoya kopyalandı."));
        });
        if (window.SP_NATIVE !== true) toast(T("CSV indirildi"));
    }

    function addCsvButton(table, base, headingSel) {
        if (!table) return;
        const panel = table.closest(headingSel ? headingSel : "section, .overview-chart-card");
        const heading = panel && panel.querySelector(".overview-chart-heading, .terminal-section-heading");
        if (!heading || heading.querySelector(".kl-csv")) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "kl-btn kl-csv";
        btn.title = T("Tabloyu CSV olarak indir");
        btn.innerHTML = `CSV`;
        btn.addEventListener("click", () => downloadCSV(table, base));
        heading.appendChild(btn);
    }

    /* =====================================================
       MARKET SAYFASI
    ===================================================== */

    function setupMarket() {
        const navButtons = Array.from(document.querySelectorAll(".main-nav [data-tab]"));
        const tabNames = navButtons.map(b => b.dataset.tab);
        const main = document.querySelector(".terminal-main");

        // --- sekme linki (#alerts) + geniş düzen sınıfı ---
        function syncWide() {
            const ov = $("tab-overview");
            if (main) main.classList.toggle("kl-wide", !!(ov && ov.classList.contains("active")));
        }

        navButtons.forEach(b => b.addEventListener("click", () => {
            const name = b.dataset.tab;
            window.SPDialog.tabHash(() => {
                if (/^#(skin|case|pro)=/.test(location.hash)) return;      // pencere bu adresten açılacak
                const hash = name === tabNames[0] ? "" : "#" + name;
                if (location.hash === hash) return;                        // Geri / İleri ile gelindi
                // Geri tuşu siteden çıkarmasın, önceki sekmeye dönsün.
                try { history.pushState(null, "", location.pathname + location.search + hash); } catch (e) { /* çok hızlı gezinme */ }
            });
            syncWide();
            if (name === "overview") setTimeout(resizeOverviewCharts, 50);
        }));

        function openTab(name) {
            const btn = navButtons.find(b => b.dataset.tab === name);
            if (btn && !btn.classList.contains("active")) btn.click();
            return !!btn;
        }

        const startHash = location.hash.replace(/^#/, "");
        if (startHash && tabNames.includes(startHash)) setTimeout(() => openTab(startHash), 0);
        window.addEventListener("hashchange", () => {
            const h = location.hash.replace(/^#/, "");
            if (!h) openTab(tabNames[0]);
            else if (tabNames.includes(h)) openTab(h);
        });
        syncWide();

        function resizeOverviewCharts() {
            if (typeof Chart === "undefined" || !Chart.getChart) return;
            document.querySelectorAll("#tab-overview canvas").forEach(c => { const ch = Chart.getChart(c); if (ch) ch.resize(); });
        }

        // --- veri ---
        let items = [];
        let alerts = [];

        async function loadItems() {
            try {
                const data = await api("/items");
                items = Array.isArray(data) ? data : [];
            } catch (e) { items = items || []; }
            renderFavs();
            renderAlerts();
        }
        // USD/TL değişince kenar panellerindeki fiyatlar da yenilensin.
        document.addEventListener("cs2:currency", () => { renderFavs(); renderAlerts(); });

        // --- favoriler ---
        const skinCache = new Map(); // name -> {data, at}

        async function skinInfo(name) {
            const c = skinCache.get(name);
            if (c && Date.now() - c.at < 10 * 60 * 1000) return c.data;
            try {
                const d = await api(`/market/skin?name=${encodeURIComponent(name)}`);
                const m = d.market || {}, inf = d.info || {};
                const data = { price: m.price, change: m.change_7d, image: m.image || inf.image || "", color: m.rarity_color || inf.rarity_color || "" };
                skinCache.set(name, { data, at: Date.now() });
                return data;
            } catch (e) {
                return null;
            }
        }

        function favRow({ kind, key, name, sub, price, change, image, color }) {
            return `
                <li class="kl-row" data-kl-open="${esc(kind)}" data-key="${esc(key)}" style="--rc:${esc(color || "transparent")}" tabindex="0" role="button">
                    <span class="kl-thumb">${image ? `<img src="${esc(image)}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>
                    <span class="kl-row-main"><b data-no-i18n>${esc(name)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</span>
                    <span class="kl-row-end"><b>${money(price)}</b><small class="${pctClass(change)}">${pct(change)}</small></span>
                    <button type="button" class="kl-star on" data-kl-unfav="${esc(kind)}" data-key="${esc(key)}" title="${esc(T("Favorilerden çıkar"))}">★</button>
                </li>`;
        }

        let favRenderId = 0;
        async function renderFavs() {
            const list = $("klFavList");
            if (!list) return;
            const myId = ++favRenderId;
            const itemFavs = getItemFavs();
            const skinFavs = getSkinFavs();
            const rows = [];
            itemFavs.forEach(id => {
                const it = items.find(i => Number(i.id) === id);
                if (!it) return;
                rows.push(favRow({ kind: "item", key: it.id, name: it.name, sub: it.wear || "", price: it.price, change: it.change, image: imgFor(it) }));
            });
            const count = $("klFavCount");
            const total = rows.length + skinFavs.length;
            if (count) count.textContent = total ? String(total) : "";
            if (!total) {
                list.innerHTML = `<li class="kl-empty">${esc(T("Henüz favorin yok. Kartlardaki ☆ veya skin penceresindeki ☆ ile ekle."))}</li>`;
                return;
            }
            // Önce takip edilenleri hemen çiz, tüm-skin favorileri gelince ekle
            const placeholder = skinFavs.map(n => favRow({ kind: "skin", key: n, name: n.replace(/ \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$/, ""), sub: (n.match(/\(([^)]+)\)$/) || [])[1] || "", price: null }));
            list.innerHTML = rows.join("") + placeholder.join("");
            const infos = await Promise.all(skinFavs.slice(0, 15).map(n => skinInfo(n)));
            if (myId !== favRenderId) return;
            const skinRows = skinFavs.map((n, i) => {
                const inf = infos[i] || {};
                return favRow({ kind: "skin", key: n, name: n.replace(/ \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$/, ""), sub: (n.match(/\(([^)]+)\)$/) || [])[1] || "", price: inf.price, change: inf.change, image: inf.image, color: inf.color });
            });
            list.innerHTML = rows.join("") + skinRows.join("");
        }

        afterFavChange = () => { renderFavs(); syncModalStar(); };

        // script.js'in favori düğmesine basılınca paneli de güncelle
        if (typeof window.toggleFavorite === "function") {
            const orig = window.toggleFavorite;
            window.toggleFavorite = function (id) {
                const r = orig.apply(this, arguments);
                renderFavs();
                return r;
            };
        }

        // --- son bakılanlar ---
        function renderRecent() {
            const list = $("klRecentList");
            if (!list) return;
            const rec = getRecent().slice(0, 6);
            if (!rec.length) {
                list.innerHTML = `<li class="kl-empty">${esc(T("Henüz bir skine bakmadın."))}</li>`;
                return;
            }
            list.innerHTML = rec.map(r => `
                <li class="kl-row kl-row-sm" data-kl-open="${esc(r.type)}" data-key="${esc(r.type === "item" ? r.id : r.name)}" tabindex="0" role="button" style="--rc:${esc(r.color || "transparent")}">
                    <span class="kl-thumb">${r.image ? `<img src="${esc(r.image)}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>
                    <span class="kl-row-main"><b data-no-i18n>${esc(r.name)}</b><small>${esc(ago(r.at))}</small></span>
                    <span class="kl-row-end">${r.price != null ? `<b>${money(r.price)}</b>` : ""}</span>
                </li>`).join("");
        }

        function ago(ts) {
            const m = Math.round((Date.now() - Number(ts || 0)) / 60000);
            if (m < 1) return T("az önce");
            if (m < 60) return T(`${m} dk önce`);
            const h = Math.round(m / 60);
            if (h < 24) return T(`${h} sa önce`);
            return T(`${Math.round(h / 24)} gün önce`);
        }

        $("klRecentClear")?.addEventListener("click", () => { save(RECENT_KEY, []); renderRecent(); });

        // satıra tıklama: aç
        function openRow(row) {
            const kind = row.dataset.klOpen, key = row.dataset.key;
            if (kind === "item") location.href = `item.html?id=${encodeURIComponent(key)}`;
            else if (kind === "skin" && window.MarketAll) window.MarketAll.openSkin(key);
        }

        document.querySelectorAll(".ov-side").forEach(side => {
            side.addEventListener("click", e => {
                const unfav = e.target.closest("[data-kl-unfav]");
                if (unfav) {
                    e.stopPropagation();
                    if (unfav.dataset.klUnfav === "item") toggleItemFav(unfav.dataset.key);
                    else toggleSkinFav(unfav.dataset.key);
                    return;
                }
                const del = e.target.closest("[data-kl-del-alert]");
                if (del) { e.stopPropagation(); deleteAlert(del.dataset.klDelAlert); return; }
                const row = e.target.closest("[data-kl-open]");
                if (row) { openRow(row); return; }
                const go = e.target.closest("[data-kl-goto]");
                if (go) { openTab(go.dataset.klGoto); window.scrollTo({ top: 0, behavior: "smooth" }); return; }
                const act = e.target.closest("[data-kl-action]");
                if (act) runAction(act.dataset.klAction);
            });
            side.addEventListener("keydown", e => {
                if (e.key !== "Enter" && e.key !== " ") return;
                const row = e.target.closest("[data-kl-open]");
                if (row && e.target === row) { e.preventDefault(); openRow(row); }
            });
        });

        // --- skin penceresi: son bakılan + ☆ ---
        let modalSkin = null;
        document.addEventListener("cs2:skin-rendered", e => {
            const d = e.detail || {};
            modalSkin = d.name;
            addRecent({ type: "skin", name: d.name, image: d.image, price: d.price, color: d.color });
            renderRecent();
            const card = document.querySelector("#skinAnalysisModal .ma-modal-card");
            if (card && !card.querySelector(".kl-modal-tools")) {
                const tools = document.createElement("div");
                tools.className = "kl-modal-tools";
                tools.innerHTML = `
                    <button type="button" class="kl-star" id="klModalStar"></button>
                    <button type="button" class="kl-btn" id="klModalShare">${esc(T("Linki kopyala"))}</button>`;
                card.appendChild(tools);
                tools.querySelector("#klModalStar").addEventListener("click", () => modalSkin && toggleSkinFav(modalSkin));
                tools.querySelector("#klModalShare").addEventListener("click", copyLink);
            }
            syncModalStar();
            addFormButtons(d);
        });

        // Skin penceresinden alarm / envanter formuna: skin seçili gelir.
        function addFormButtons(d) {
            const actions = document.querySelector("#skinAnalysisModal .ma-hero-actions");
            const ref = d.tracked_id ? `id:${Number(d.tracked_id)}` : d.name;
            if (!actions || !ref || !(d.tracked_id || window.CS2Store?.browserMode)) return;
            [["alert", "alerts", "alertTargetPrice", "Alarm kur"],
             ["inventory", "inventory", "invQty", "Envantere ekle"]].forEach(([kind, tab, field, label]) => {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "ma-btn ma-btn-ghost";
                button.textContent = T(label);
                button.addEventListener("click", () => {
                    window.SPDialog?.closeAll();
                    openTab(tab);
                    if (kind === "alert" && typeof window.SPAlarm?.open === "function") {
                        window.SPAlarm.open({
                            ...(d.tracked_id ? { item_id: Number(d.tracked_id) } : { market_hash_name: d.name }),
                            item_name: d.name, price: d.price
                        });
                        return;
                    }
                    window.SkinPickers?.[kind]?.choose({ ref, label: d.name, price: d.price });
                    focusLater($(field));
                });
                actions.appendChild(button);
            });
        }

        function syncModalStar() {
            const star = $("klModalStar");
            if (!star || !modalSkin) return;
            const on = getSkinFavs().includes(modalSkin);
            star.classList.toggle("on", on);
            star.textContent = on ? "★" : "☆";
            star.title = on ? T("Favorilerden çıkar") : T("Favorilere ekle");
            star.setAttribute("aria-label", star.title);
            star.setAttribute("aria-pressed", String(on));
        }

        // --- alarmlar ---
        async function loadAlerts() {
            try {
                const data = await api("/alerts");
                alerts = Array.isArray(data) ? data : [];
            } catch (e) {
                alerts = null;
            }
            renderAlerts();
        }

        document.addEventListener("cs2:alarm-list", event => {
            if (event.detail.alerts) { alerts = event.detail.alerts; renderAlerts(); }
        });

        function renderAlerts() {
            const list = $("klAlertList");
            if (!list) return;
            if (alerts === null) {
                list.innerHTML = `<li class="kl-empty">${esc(T(IS_LOCAL_SITE ? "Alarmlar yüklenemedi. Backend açık mı?" : "Alarmlar yüklenemedi."))}</li>`;
                return;
            }
            const active = (alerts || []).filter(a => Number(a.is_active) === 1);
            if (!active.length) {
                list.innerHTML = `<li class="kl-empty">${esc(T("Aktif alarm yok. Aşağıdan hızlıca kurabilirsin."))}</li>`;
                return;
            }
            list.innerHTML = active.slice(0, 6).map(a => {
                const it = items.find(i => Number(i.id) === Number(a.item_id));
                const cur = num(it ? it.price : a.current_price);
                const target = num(a.target_price);
                let dist = "";
                if (Number.isFinite(cur) && cur > 0) {
                    const d = (target - cur) / cur * 100;
                    dist = `<small class="kl-dist">${esc(T("hedefe"))} ${Math.abs(d).toFixed(1)}%</small>`;
                }
                return `
                    <li class="kl-row kl-row-sm kl-alert-row" data-kl-open="${a.item_id ? "item" : "skin"}" data-key="${esc(a.item_id || a.market_hash_name)}" tabindex="0" role="button">
                        <span class="kl-alert-ic ${a.condition === "below" ? "kl-down" : "kl-up"}">${a.condition === "below" ? "▼" : "▲"}</span>
                        <span class="kl-row-main"><b data-no-i18n>${esc(a.item_name || (it && it.name) || a.market_hash_name || "#" + a.item_id)}</b>${dist}</span>
                        <span class="kl-row-end"><b>${money(target)}</b><small>${esc(Number.isFinite(cur) ? T("şu an") + " " + money(cur) : "")}</small></span>
                        <button type="button" class="kl-x kl-x-sm" data-kl-del-alert="${esc(a.id)}" title="${esc(T("Alarmı sil"))}">×</button>
                    </li>`;
            }).join("") + (active.length > 6 ? `<li class="kl-empty">+${active.length - 6}</li>` : "");
        }

        async function deleteAlert(id) {
            try {
                await api(`/alerts/${Number(id)}`, { method: "DELETE" });
                toast(T("Alarm silindi"));
                await loadAlerts();
                if (typeof window.loadAlerts === "function") window.loadAlerts();
            } catch (e) {
                toast(e.message || T("Alarm silinemedi"), "error");
            }
        }

        // --- hızlı alarm ---
        function qaCurrent() {
            const price = window.SkinPickers?.quick?.picked?.price;
            return price ? Number(price) : NaN;
        }

        document.addEventListener("cs2:skin-picked", e => {
            if (e.detail?.kind !== "quick") return;
            const cur = qaCurrent();
            const cond = $("klQaCond").value;
            $("klQaPrice").value = cur > 0 ? (cur * (cond === "below" ? 0.95 : 1.05)).toFixed(2) : "";
        });

        $("klQaChips")?.addEventListener("click", e => {
            const b = e.target.closest("[data-pct]");
            if (!b) return;
            const cur = qaCurrent();
            if (!Number.isFinite(cur) || cur <= 0) { setQaMsg(T("Önce bir skin seç."), "error"); return; }
            const p = Number(b.dataset.pct);
            $("klQaCond").value = p < 0 ? "below" : "above";
            $("klQaPrice").value = (cur * (1 + p / 100)).toFixed(2);
        });

        function setQaMsg(text, type) {
            const m = $("klQaMsg");
            if (!m) return;
            m.textContent = text || "";
            m.className = "kl-msg " + (type ? "kl-msg-" + type : "");
        }

        $("klQuickAlert")?.addEventListener("submit", async e => {
            e.preventDefault();
            const skin = window.SkinRef.body($("klQaItem").value);
            const target = Number($("klQaPrice").value);
            const condition = $("klQaCond").value;
            if (!skin) { setQaMsg(T("Önce bir skin seç."), "error"); return; }
            if (!(target > 0)) { setQaMsg(T("Geçerli bir hedef fiyat gir."), "error"); return; }
            try {
                await api("/alerts", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ ...skin, condition, target_price: target })
                });
                setQaMsg(T("Alarm kuruldu ✓"), "ok");
                $("klQaPrice").value = "";
                await loadAlerts();
                if (typeof window.loadAlerts === "function") window.loadAlerts();
                setTimeout(() => setQaMsg(""), 4000);
            } catch (err) {
                setQaMsg(err.message || T("Alarm kurulamadı."), "error");
            }
        });

        // --- piyasa takvimi (events.js) ---
        function renderEvents() {
            const list = $("klEvents");
            if (!list) return;
            const evs = typeof MARKET_EVENTS !== "undefined" ? MARKET_EVENTS : [];
            const types = typeof MARKET_EVENT_TYPES !== "undefined" ? MARKET_EVENT_TYPES : {};
            if (!evs.length) { list.innerHTML = `<li class="kl-empty">${esc(T("Etkinlik yok."))}</li>`; return; }
            const today = new Date(); today.setHours(0, 0, 0, 0);
            const day = 86400000;
            const withDates = evs.map(e => ({ ...e, s: new Date(e.date + "T00:00:00"), f: new Date((e.end || e.date) + "T00:00:00") }));
            const upcoming = withDates.filter(e => e.f >= today).sort((a, b) => a.s - b.s);
            const past = withDates.filter(e => e.f < today).sort((a, b) => b.f - a.f);
            const show = [...upcoming.slice(0, 3), ...past.slice(0, Math.max(1, 4 - upcoming.length))];
            list.innerHTML = show.map(e => {
                let when;
                if (e.s <= today && e.f >= today) when = `<em class="kl-live">${esc(T("Devam ediyor"))}</em>`;
                else if (e.s > today) when = esc(T(`${Math.round((e.s - today) / day)} gün sonra`));
                else when = esc(T(`${Math.round((today - e.f) / day)} gün önce`));
                const ty = types[e.type] || {};
                return `<li class="kl-ev" style="--ec:${esc(ty.color || "var(--t-yellow)")}">
                    <span class="kl-ev-dot"></span>
                    <span class="kl-row-main"><b>${esc(e.title)}</b><small>${esc(e.date)}${e.end ? " → " + esc(e.end) : ""}</small></span>
                    <span class="kl-ev-when">${when}</span></li>`;
            }).join("");
        }

        // --- ipuçları ---
        function setupTips() {
            const box = $("klTips");
            if (!box) return;
            if (!load(TIPS_KEY, false)) box.hidden = false;
            const close = () => { box.hidden = true; save(TIPS_KEY, true); };
            $("klTipsOk")?.addEventListener("click", close);
            $("klTipsClose")?.addEventListener("click", close);
        }

        // --- hızlı işlemler ---
        function focusLater(el) { if (el) setTimeout(() => { el.scrollIntoView({ behavior: "smooth", block: "center" }); el.focus(); }, 80); }

        function runAction(name) {
            switch (name) {
                case "search": {
                    openTab("market");
                    focusLater($("searchInput"));
                    break;
                }
                case "alert": {
                    const qa = $("klQaItemSearch");
                    if (qa && qa.offsetParent) focusLater(qa);
                    else { openTab("alerts"); focusLater($("alertItemSearch")); }
                    break;
                }
                case "inventory": {
                    openTab("inventory");
                    focusLater($("invItemSearch"));
                    break;
                }
                case "compare": openTab("compare"); window.scrollTo({ top: 0, behavior: "smooth" }); break;
                case "csv": {
                    // Açık sekmenin tablosu; tablosu olmayan sekmede başka sekmenin verisi inmesin
                    const [tbl, base] = {
                        "tab-overview": [$("ovBoard"), "cs2-piyasa-tablosu"],
                        "tab-market": [document.querySelector("#allSkinsPanel .ma-table"), "cs2-tum-skinler"],
                        "tab-cases": [document.querySelector("#casesPanel .ma-table"), "cs2-kasalar"]
                    }[document.querySelector(".tab-content.active")?.id] || [];
                    downloadCSV(tbl, base);
                    break;
                }
                case "share": copyLink(); break;
                case "help": toggleHelp(true); break;
                case "favs": {
                    openTab("overview");
                    const fav = $("klFavList");
                    if (fav) setTimeout(() => fav.closest(".kl-card").scrollIntoView({ behavior: "smooth", block: "center" }), 80);
                    break;
                }
            }
        }

        // --- klavye ---
        document.addEventListener("keydown", e => {
            if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
            if (e.key === "?") { e.preventDefault(); toggleHelp(); return; }
            if (modalOpen()) return;
            if (/^[1-9]$/.test(e.key)) {
                const name = tabNames[Number(e.key) - 1];
                if (name) { e.preventDefault(); openTab(name); }
                return;
            }
            const k = e.key.toLowerCase();
            if (k === "t") $("themeToggle")?.click();
            else if (k === "f") runAction("favs");
            else if (k === "n") { openTab("overview"); runAction("alert"); }
            else if (k === "e") runAction("csv");
            else if (k === "l") copyLink();
        });

        // --- CSV düğmeleri ---
        addCsvButton($("ovBoard"), "cs2-piyasa-tablosu", ".overview-chart-card");
        addCsvButton(document.querySelector("#allSkinsPanel .ma-table"), "cs2-tum-skinler", "#allSkinsPanel");
        addCsvButton(document.querySelector("#casesPanel .ma-table"), "cs2-kasalar", "#casesPanel");

        // --- başlat ---
        setupTips();
        renderRecent();
        renderEvents();
        loadItems();
        loadAlerts();
        setInterval(loadItems, 120000);
        setInterval(loadAlerts, 60000);
        window.addEventListener("storage", e => {
            if ([ITEM_FAV_KEY, SKIN_FAV_KEY].includes(e.key)) renderFavs();
            if (e.key === RECENT_KEY) renderRecent();
        });
        // Başka bir sekmede (Alarmlar) alarm kurulunca listeyi tazele
        if (typeof window.createAlert === "function") {
            const orig = window.createAlert;
            window.createAlert = async function () { const r = await orig.apply(this, arguments); loadAlerts(); return r; };
        }
        window.addEventListener("pageshow", ev => { if (ev.persisted) { renderRecent(); renderFavs(); } });
    }

    /* =====================================================
       DETAY SAYFASI
    ===================================================== */

    function setupItem() {
        const id = Number(new URLSearchParams(location.search).get("id"));
        const nameEl = $("itemName");

        // --- favori + link düğmeleri (isim yanında) ---
        let star = null;
        if (nameEl && id) {
            const tools = document.createElement("span");
            tools.className = "kl-item-tools";
            tools.innerHTML = `
                <button type="button" class="kl-star" id="klItemStar"></button>
                <button type="button" class="kl-btn" id="klItemShare" title="${esc(T("Linki kopyala"))}">${esc(T("Linki kopyala"))}</button>`;
            nameEl.insertAdjacentElement("afterend", tools);
            star = tools.querySelector("#klItemStar");
            star.addEventListener("click", () => { toggleItemFav(id); syncStar(); toast(getItemFavs().includes(id) ? T("Favorilere eklendi") : T("Favorilerden çıkarıldı")); });
            tools.querySelector("#klItemShare").addEventListener("click", copyLink);
        }

        function syncStar() {
            if (!star) return;
            const on = getItemFavs().includes(id);
            star.classList.toggle("on", on);
            star.textContent = on ? "★" : "☆";
            star.title = on ? T("Favorilerden çıkar") : T("Favorilere ekle");
            star.setAttribute("aria-label", star.title);
            star.setAttribute("aria-pressed", String(on));
        }
        syncStar();

        // --- son bakılanlara ekle (isim yüklenince) ---
        function record() {
            const name = nameEl && nameEl.textContent.trim();
            if (!id || !name || /^(Yükleniyor|Loading)/i.test(name)) return false;
            const img = document.querySelector(".detail-hero img, #itemImage");
            const priceText = $("itemPrice")?.textContent || "";
            const price = num(priceText);
            addRecent({ type: "item", id, name, image: img ? img.getAttribute("src") : "", price: Number.isFinite(price) && !/₺|TL/.test(priceText) ? price : null });
            return true;
        }
        if (!record() && nameEl) {
            const obs = new MutationObserver(() => { if (record()) { obs.disconnect(); setTimeout(record, 2500); } });
            obs.observe(nameEl, { childList: true, characterData: true, subtree: true });
            setTimeout(() => obs.disconnect(), 30000);
        }

        // --- klavye ---
        const tabButtons = Array.from(document.querySelectorAll("#detailTabs [data-tab]"));
        document.addEventListener("keydown", e => {
            if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
            if (e.key === "?") { e.preventDefault(); toggleHelp(); return; }
            if (modalOpen()) return;
            if (/^[1-9]$/.test(e.key)) {
                const b = tabButtons[Number(e.key) - 1];
                if (b) { e.preventDefault(); b.click(); }
                return;
            }
            const k = e.key.toLowerCase();
            if (k === "f" && star) star.click();
            else if (k === "t") $("themeToggle")?.click();
            else if (k === "l") copyLink();
            else if (k === "b") location.href = "market.html";
        });
    }

    // ---------- başlat ----------

    function init() {
        setupToTop();
        if (IS_MARKET) setupMarket();
        if (IS_ITEM) setupItem();
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();
