/* =========================================================
   SKINPULSE - PRATİK ÖZELLİKLER (pratik.js)
   market.html ve item.html'de EN SON yüklenir. Geri almak için
   HTML'deki pratik.css / pratik.js satırlarını silin.

   1) "Son ziyaretinden beri": favori, son bakılan ve hedefli
      skinlerin son gelişinden bu yana fiyat değişimi (Genel Bakış).
   2) Hedef fiyat + kişisel not: her skine (takip edilmese de)
      "şu fiyatın altına düşünce / üstüne çıkınca" hedefi ve not.
      Hedefe ulaşınca site açılışında haber verir. Giriş gerekmez,
      tarayıcıda saklanır.
   3) Tüm Skinler tablosuna hazır filtre setleri + kendi
      filtreni kaydetme.
   4) Karşılaştırma sepeti: skin penceresinden / detay sayfasından
      "Karşılaştırmaya ekle", iki skin olunca tek tıkla karşılaştır.

   localStorage: cs2LastVisit, cs2SkinNotes, cs2SavedFilters,
                 cs2CompareTray   (sessionStorage: cs2VisitBase)
   Backend: GET /market/prices?name=..&name=.. (toplu fiyat)
========================================================= */

(function () {
    "use strict";

    const API = typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000";
    const IS_MARKET = !!document.getElementById("tab-overview");
    const IS_ITEM = !!document.getElementById("detailTabs");

    const VISIT_KEY = "cs2LastVisit";
    const VISIT_BASE_KEY = "cs2VisitBase";
    const NOTES_KEY = "cs2SkinNotes";
    const SAVED_FILTERS_KEY = "cs2SavedFilters";
    const TRAY_KEY = "cs2CompareTray";

    const $ = id => document.getElementById(id);
    const T = s => (typeof window.t === "function" ? window.t(s) : s);

    function esc(v) {
        return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function load(key, fallback, store) {
        try {
            const v = JSON.parse((store || localStorage).getItem(key) || "null");
            return v ?? fallback;
        } catch (e) { return fallback; }
    }

    function save(key, value, store) {
        try { (store || localStorage).setItem(key, JSON.stringify(value)); } catch (e) { /* dolu/kapalı */ }
    }

    // Kullanıcının göreceği karakterlere göre kes: emoji ve aksanlı harf ortadan bölünmesin.
    function cutText(text, max) {
        const s = String(text || "");
        if (s.length <= max) return s;
        const parts = typeof Intl !== "undefined" && Intl.Segmenter
            ? Array.from(new Intl.Segmenter().segment(s), x => x.segment) : Array.from(s);
        return parts.length <= max ? s : parts.slice(0, max).join("");
    }

    const isNum = v => typeof v === "number" && Number.isFinite(v);

    function money(v) {
        if (!isNum(v)) return "--";
        if (typeof window.formatPrice === "function") {
            try { return window.formatPrice(v); } catch (e) { /* düz yaz */ }
        }
        return "$" + v.toFixed(2);
    }

    const pct = v => {
        if (!isNum(v)) return "";
        const n = Number(v.toFixed(1)) || 0;     // önce yuvarla: "-0.0%" yazmasın
        return (n > 0 ? "+" : "") + n.toFixed(1) + "%";
    };
    const pctClass = v => (!isNum(v) || Math.abs(v) < 0.05 ? "kl-flat" : v > 0 ? "kl-up" : "kl-down");

    function ago(ts) {
        const m = Math.round((Date.now() - Number(ts || 0)) / 60000);
        if (m < 1) return T("az önce");
        if (m < 60) return T(`${m} dk önce`);
        const h = Math.round(m / 60);
        if (h < 24) return T(`${h} sa önce`);
        return T(`${Math.round(h / 24)} gün önce`);
    }

    const WEAR_RE = / \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$/;
    const WEAR_SHORT = { "Factory New": "FN", "Minimal Wear": "MW", "Field-Tested": "FT", "Well-Worn": "WW", "Battle-Scarred": "BS" };
    const shortName = n => String(n || "").replace(WEAR_RE, "");
    const wearOf = n => (String(n || "").match(WEAR_RE) || [])[1] || "";

    function toast(msg, type) {
        if (window.cs2Notify && typeof window.cs2Notify.toast === "function") {
            return window.cs2Notify.toast(esc(msg), type || "info", 4500);
        }
        let box = $("prToast");
        if (!box) {
            box = document.createElement("div");
            box.id = "prToast";
            box.className = "kl-toast";
            box.setAttribute("aria-live", "polite");
            document.body.appendChild(box);
        }
        box.textContent = msg;
        box.classList.add("show");
        clearTimeout(toast._t);
        toast._t = setTimeout(() => box.classList.remove("show"), 3200);
    }

    // ---------- toplu fiyat (tek istek, 2 dk önbellek) ----------

    const priceCache = new Map();

    async function fetchPrices(names) {
        const want = [...new Set(names.filter(Boolean))].slice(0, 60);
        const now = Date.now();
        const missing = want.filter(n => { const c = priceCache.get(n); return !c || now - c.at > 120000; });
        if (missing.length) {
            const qs = missing.map(n => "name=" + encodeURIComponent(n)).join("&");
            try {
                const res = await fetch(`${API}/market/prices?${qs}`);
                if (res.ok) {
                    const data = (await res.json()).prices || {};
                    missing.forEach(n => priceCache.set(n, { at: now, data: data[n] || null }));
                }
            } catch (e) { /* sunucu kapalı: önbellekle devam */ }
        }
        const out = {};
        want.forEach(n => { const c = priceCache.get(n); if (c && c.data) out[n] = c.data; });
        return out;
    }

    // ---------- skin listeleri (kolaylik.js anahtarları) ----------

    function skinFavs() { const f = load("cs2SkinFavorites", []); return Array.isArray(f) ? f : []; }
    function recentSkins() {
        const r = load("cs2RecentViews", []);
        return Array.isArray(r) ? r.filter(x => x && x.type === "skin" && x.name).map(x => x.name) : [];
    }

    // =====================================================
    // 2) HEDEF FİYAT + NOT
    // =====================================================

    function getNotes() { const n = load(NOTES_KEY, {}); return n && typeof n === "object" && !Array.isArray(n) ? n : {}; }
    function setNotes(n) { save(NOTES_KEY, n); }

    function targetState(note, price) {
        if (!note || !isNum(note.target) || note.target <= 0 || !isNum(price)) return null;
        const hit = note.dir === "above" ? price >= note.target : price <= note.target;
        const gap = note.dir === "above"
            ? (note.target - price) / price * 100
            : (price - note.target) / price * 100;
        return { hit, gap: Math.max(0, gap) };
    }

    function stateText(st) {
        if (!st) return "";
        return st.hit ? "✓ " + T("Hedefe ulaştı") : T(`Hedefe %${st.gap.toFixed(1)} kaldı`);
    }

    /* Skin penceresinde ve detay sayfasında kullanılan küçük form. */
    function noteBox(name, price) {
        const note = getNotes()[name] || {};
        const st = targetState(note, price);
        const wrap = document.createElement("details");
        wrap.className = "pr-note-box";
        wrap.dataset.name = name;
        if (note.target || note.note) wrap.classList.add("has-note");
        wrap.innerHTML = `
            <summary>
                <span class="pr-note-title">${esc(T("Hedef fiyat ve notum"))}</span>
                <span class="pr-note-state ${st && st.hit ? "hit" : ""}">${esc(note.target ? `${note.dir === "above" ? "≥" : "≤"} $${Number(note.target).toFixed(2)}${st ? " · " + stateText(st) : ""}` : note.note ? T("Not var") : T("Ekle"))}</span>
            </summary>
            <div class="pr-note-form">
                <div class="pr-note-row">
                    <label><span>${esc(T("Hedef fiyat (USD)"))}</span>
                        <input type="number" class="pr-target" min="0" step="0.01" inputmode="decimal" placeholder="${isNum(price) ? (price * 0.9).toFixed(2) : "0.00"}" value="${note.target ? esc(note.target) : ""}"></label>
                    <label><span>${esc(T("Ne zaman haber verelim?"))}</span>
                        <select class="pr-dir">
                            <option value="below"${note.dir !== "above" ? " selected" : ""}>${esc(T("Bu fiyatın altına düşünce (almak için)"))}</option>
                            <option value="above"${note.dir === "above" ? " selected" : ""}>${esc(T("Bu fiyatın üstüne çıkınca (satmak için)"))}</option>
                        </select></label>
                </div>
                ${isNum(price) ? `<div class="pr-note-quick" role="group" aria-label="${esc(T("Hızlı hedef"))}">
                    ${[-15, -10, -5, 5, 10, 20].map(p => `<button type="button" data-pr-quick="${p}">${p > 0 ? "+" : ""}${p}%</button>`).join("")}
                </div>` : ""}
                ${isNum(price) ? `<small class="pr-note-src">${esc(T(`Hedef, Skinport fiyatıyla karşılaştırılır (şu an ${money(price)}).`))}</small>` : ""}
                <textarea class="pr-text" maxlength="300" rows="2" aria-label="${esc(T("Notun (ör. float 0.15 altını ara, Major öncesi sat)"))}" placeholder="${esc(T("Notun (ör. float 0.15 altını ara, Major öncesi sat)"))}">${esc(note.note || "")}</textarea>
                <div class="pr-note-actions">
                    <button type="button" class="kl-btn pr-save">${esc(T("Kaydet"))}</button>
                    ${note.target || note.note ? `<button type="button" class="kl-btn pr-del">${esc(T("Sil"))}</button>` : ""}
                    <small>${esc(T("Bu tarayıcıda saklanır, giriş gerekmez."))}</small>
                </div>
            </div>`;

        wrap.addEventListener("click", event => {
            const quick = event.target.closest("[data-pr-quick]");
            if (quick && isNum(price)) {
                const p = Number(quick.dataset.prQuick);
                wrap.querySelector(".pr-target").value = (price * (1 + p / 100)).toFixed(2);
                wrap.querySelector(".pr-dir").value = p < 0 ? "below" : "above";
                return;
            }
            if (event.target.closest(".pr-save")) {
                const target = Number(wrap.querySelector(".pr-target").value);
                const text = cutText(wrap.querySelector(".pr-text").value.trim(), 300);
                const dir = wrap.querySelector(".pr-dir").value === "above" ? "above" : "below";
                const notes = getNotes();
                if (!(target > 0) && !text) {
                    delete notes[name];
                } else {
                    const old = notes[name] || {};
                    const changed = old.target !== (target > 0 ? target : null) || old.dir !== dir;
                    notes[name] = { target: target > 0 ? Math.round(target * 100) / 100 : null, dir, note: text, at: Date.now(), hitAt: changed ? null : old.hitAt || null };
                    // 60'tan fazlaysa en eskiyi at
                    const keys = Object.keys(notes);
                    if (keys.length > 60) {
                        keys.sort((a, b) => (notes[a].at || 0) - (notes[b].at || 0)).slice(0, keys.length - 60).forEach(k => delete notes[k]);
                    }
                }
                setNotes(notes);
                toast(T("Kaydedildi"));
                refreshNoteBox(wrap, name, price, true);
                if (isNum(price)) lastPrices[name] = Object.assign({}, lastPrices[name], { price });
                renderTargets();
                // Görsel ve güncel fiyat kenar listesine sayfa yenilenmeden gelsin
                fetchPrices([name]).then(p => {
                    if (!p[name]) return;
                    lastPrices[name] = Object.assign({}, lastPrices[name], p[name]);
                    renderTargets();
                });
                return;
            }
            if (event.target.closest(".pr-del")) {
                const notes = getNotes();
                delete notes[name];
                setNotes(notes);
                toast(T("Hedef ve not silindi"));
                refreshNoteBox(wrap, name, price, false);
                renderTargets();
            }
        });
        return wrap;
    }

    function refreshNoteBox(old, name, price) {
        const fresh = noteBox(name, price);
        old.replaceWith(fresh);
    }

    // =====================================================
    // 4) KARŞILAŞTIRMA SEPETİ
    // =====================================================

    function getTray() { const t = load(TRAY_KEY, []); return Array.isArray(t) ? t.filter(x => x && x.ref).slice(0, 2) : []; }
    function setTray(t) { save(TRAY_KEY, t.slice(0, 2)); renderTray(); }

    function addToTray(entry) {
        let tray = getTray().filter(x => x.ref !== entry.ref);
        if (tray.length >= 2) tray = tray.slice(1);
        tray.push(entry);
        setTray(tray);
        toast(tray.length >= 2 ? T("2 skin hazır: Karşılaştır'a bas") : T("Karşılaştırmaya eklendi. Bir skin daha seç."));
    }

    function compareButton(entry) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "ma-btn ma-btn-ghost pr-cmp-add";
        b.textContent = T("Karşılaştırmaya ekle");
        b.addEventListener("click", () => addToTray(entry));
        return b;
    }

    let trayEl = null;

    function renderTray() {
        const tray = getTray();
        if (!trayEl) {
            trayEl = document.createElement("div");
            trayEl.className = "pr-tray";
            trayEl.setAttribute("role", "region");
            trayEl.setAttribute("aria-label", T("Karşılaştırma sepeti"));
            document.body.appendChild(trayEl);
            trayEl.addEventListener("click", event => {
                const rm = event.target.closest("[data-pr-rm]");
                if (rm) { setTray(getTray().filter(x => x.ref !== rm.dataset.prRm)); return; }
                if (event.target.closest(".pr-tray-clear")) { setTray([]); return; }
                if (event.target.closest(".pr-tray-go")) runCompare();
            });
        }
        trayEl.hidden = !tray.length;
        requestAnimationFrame(liftFloating);
        if (!tray.length) { trayEl.innerHTML = ""; return; }
        trayEl.innerHTML = `
            <span class="pr-tray-label">⇄ ${esc(T("Karşılaştır"))}</span>
            ${tray.map(x => `<span class="pr-tray-chip">${x.image ? `<img src="${esc(smallSkinImage(x.image))}" alt="" onerror="this.remove()">` : ""}<b data-no-i18n>${esc(shortName(x.label))}</b>${wearOf(x.label) ? `<small>${esc(WEAR_SHORT[wearOf(x.label)] || "")}</small>` : ""}<button type="button" data-pr-rm="${esc(x.ref)}" title="${esc(T("Çıkar"))}">×</button></span>`).join("")}
            ${tray.length < 2 ? `<span class="pr-tray-hint">${esc(T("bir skin daha ekle"))}</span>` : ""}
            <button type="button" class="kl-btn pr-tray-go" ${tray.length < 2 ? "disabled" : ""}>${esc(T("Karşılaştır"))} →</button>
            <button type="button" class="pr-tray-clear" title="${esc(T("Temizle"))}">✕</button>`;
    }

    // Sepet açıkken AI ve yukarı çık düğmeleri sepetin üstüne kayar (pratik.css).
    function liftFloating() {
        const h = trayEl && !trayEl.hidden ? trayEl.offsetHeight + 8 : 0;
        document.documentElement.style.setProperty("--pr-tray-h", h + "px");
    }
    window.addEventListener("resize", liftFloating);

    function runCompare() {
        const tray = getTray();
        if (tray.length < 2) return;
        if (!IS_MARKET) {
            location.href = "market.html#compare";
            return;
        }
        // açık skin penceresini kapat
        window.SPDialog?.closeAll();
        document.querySelector('.nav-tab[data-tab="compare"]')?.click();
        const pk = window.SkinPickers || {};
        if (pk.compare1 && pk.compare2) {
            pk.compare1.set(tray[0].ref, tray[0].label);
            pk.compare2.choose({ ref: tray[1].ref, label: tray[1].label });
            setTray([]);   // karşılaştırma açıldı: sepeti boşalt
        }
        setTimeout(() => $("tab-compare")?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
    }

    // =====================================================
    // GENEL BAKIŞ KARTLARI (1 ve 2)
    // =====================================================

    function card(id, icon, title, extraHead) {
        const el = document.createElement("div");
        el.className = "kl-card pr-card";
        el.id = id;
        el.innerHTML = `
            <div class="kl-card-head">
                <h3>${esc(T(title))}</h3>
                ${extraHead || ""}
            </div>
            <div class="pr-card-body"><div class="kl-empty">${esc(T("Yükleniyor..."))}</div></div>`;
        return el;
    }

    function openSkinByName(name) {
        if (window.MarketAll && typeof window.MarketAll.openSkin === "function") window.MarketAll.openSkin(name);
    }

    // ---- 1) son ziyaretinden beri ----

    function visitBase() {
        // Aynı oturumda sayfa yenilense de karşılaştırma ilk açılıştaki
        // "önceki ziyaret" ile yapılır.
        let base = load(VISIT_BASE_KEY, null, sessionStorage);
        if (!base) {
            base = load(VISIT_KEY, null) || { at: 0, prices: {} };
            save(VISIT_BASE_KEY, base, sessionStorage);
        }
        if (!base.prices || typeof base.prices !== "object") base.prices = {};
        return base;
    }

    function storeVisit(prices) {
        const prev = load(VISIT_KEY, null) || { prices: {} };
        const merged = Object.assign({}, prev.prices || {});
        Object.keys(prices).forEach(n => { if (isNum(prices[n].price)) merged[n] = prices[n].price; });
        const keys = Object.keys(merged);
        if (keys.length > 120) keys.slice(0, keys.length - 120).forEach(k => delete merged[k]);
        save(VISIT_KEY, { at: Date.now(), prices: merged });
    }

    function renderSince(prices, base) {
        const body = document.querySelector("#prSince .pr-card-body");
        if (!body) return;
        const sub = document.querySelector("#prSince .pr-since-when");
        if (!base.at) {
            body.innerHTML = `<div class="kl-empty">${esc(T("Favorilerine ve baktığın skinlere göre burada, bir sonraki gelişinde o zamandan beri ne değiştiğini göstereceğiz."))}</div>`;
            if (sub) sub.textContent = "";
            return;
        }
        if (sub) sub.textContent = ago(base.at);
        const rows = Object.keys(prices)
            .filter(n => isNum(base.prices[n]) && base.prices[n] > 0 && isNum(prices[n].price))
            .map(n => ({ name: n, old: base.prices[n], now: prices[n].price, info: prices[n], d: (prices[n].price - base.prices[n]) / base.prices[n] * 100 }));
        if (!rows.length) {
            body.innerHTML = `<div class="kl-empty">${esc(T("Henüz karşılaştıracak skin yok. Bir skini favorilere ekle ya da aç; sonraki gelişinde değişimi burada gör."))}</div>`;
            return;
        }
        rows.sort((a, b) => Math.abs(b.d) - Math.abs(a.d));
        const up = rows.filter(r => r.d >= 0.05).length;
        const down = rows.filter(r => r.d <= -0.05).length;
        const avg = rows.reduce((s, r) => s + r.d, 0) / rows.length;
        body.innerHTML = `
            <div class="pr-since-sum">
                <span class="kl-up">▲ ${up}</span><span class="kl-down">▼ ${down}</span>
                <span>${esc(T("ortalama"))} <b class="${pctClass(avg)}">${pct(avg)}</b></span>
            </div>
            <ul class="kl-list">${rows.slice(0, 6).map(r => `
                <li class="kl-row kl-row-sm" data-pr-open="${esc(r.name)}" tabindex="0" role="button" style="--rc:${esc(r.info.rarity_color || "transparent")}">
                    <span class="kl-thumb">${r.info.image ? `<img src="${esc(smallSkinImage(r.info.image))}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>
                    <span class="kl-row-main"><b data-no-i18n>${esc(shortName(r.name))}</b><small data-no-i18n>${esc(money(r.old))} → ${esc(money(r.now))}</small></span>
                    <span class="kl-row-end"><b class="${pctClass(r.d)}">${pct(r.d)}</b></span>
                </li>`).join("")}</ul>
            ${rows.length > 6 ? `<small class="pr-more">${esc(T(`+${rows.length - 6} skin daha`))}</small>` : ""}`;
    }

    // ---- 2) hedeflerim ----

    let lastPrices = {};

    function renderTargets() {
        const host = $("prTargets");
        if (!host) return;
        const body = host.querySelector(".pr-card-body");
        const notes = getNotes();
        const names = Object.keys(notes);
        const count = host.querySelector(".kl-count");
        if (count) count.textContent = names.length ? String(names.length) : "";
        if (!names.length) {
            body.innerHTML = `<div class="kl-empty">${esc(T("Bir skin aç, \"Hedef fiyat ve notum\" ile hedef koy. Fiyat oraya gelince haber veririz."))}</div>`;
            return;
        }
        const rows = names.map(n => {
            const note = notes[n];
            const info = lastPrices[n] || {};
            const st = targetState(note, info.price);
            return { n, note, info, st };
        }).sort((a, b) => (b.st && b.st.hit ? 1 : 0) - (a.st && a.st.hit ? 1 : 0) || ((a.st ? a.st.gap : 1e9) - (b.st ? b.st.gap : 1e9)));
        body.innerHTML = `<ul class="kl-list">${rows.map(({ n, note, info, st }) => {
            const goal = note.target ? `${note.dir === "above" ? "≥" : "≤"} ${money(note.target)}` : "";
            const progress = st ? Math.max(4, Math.min(100, 100 - st.gap * 4)) : 0;
            return `
                <li class="kl-row pr-target-row ${st && st.hit ? "hit" : ""}" data-pr-open="${esc(n)}" tabindex="0" role="button" style="--rc:${esc(info.rarity_color || "transparent")}">
                    <span class="kl-thumb">${info.image ? `<img src="${esc(smallSkinImage(info.image))}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>
                    <span class="kl-row-main">
                        <b data-no-i18n>${esc(shortName(n))}</b>
                        <small>${goal ? `<span data-no-i18n>${esc(goal)}</span>` : ""}${note.note ? `${goal ? " · " : ""}<span data-no-i18n>${esc(cutText(note.note, 40))}${cutText(note.note, 40) !== String(note.note) ? "…" : ""}</span>` : ""}</small>
                        ${st ? `<span class="pr-bar"><i style="width:${progress.toFixed(0)}%"></i></span>` : ""}
                    </span>
                    <span class="kl-row-end"><b>${money(info.price)}</b><small class="${st && st.hit ? "kl-up" : "kl-flat"}">${esc(st ? (st.hit ? "✓ " + T("Ulaştı") : T(`%${st.gap.toFixed(1)} kaldı`)) : "")}</small></span>
                    <button type="button" class="kl-x" data-pr-del="${esc(n)}" title="${esc(T("Sil"))}" aria-label="${esc(T("Sil"))}: ${esc(n)}">×</button>
                </li>`;
        }).join("")}</ul>`;
    }

    function notifyHits(prices) {
        const notes = getNotes();
        let changed = false;
        Object.keys(notes).forEach(n => {
            const note = notes[n];
            const st = targetState(note, prices[n] && prices[n].price);
            if (st && st.hit && !note.hitAt) {
                note.hitAt = Date.now();
                changed = true;
                toast(`${shortName(n)}: ${T("hedef fiyata ulaştı")} (${money(prices[n].price)})`, "success");
            } else if (st && !st.hit && note.hitAt) {
                note.hitAt = null;   // tekrar uzaklaştı: bir dahaki sefere yine haber ver
                changed = true;
            }
        });
        if (changed) setNotes(notes);
    }

    async function setupOverview() {
        const favList = $("klFavList");
        const left = document.querySelector(".ov-side-left");
        if (!left) return;
        const favCard = favList ? favList.closest(".kl-card") : null;

        const since = card("prSince", "", "Son ziyaretinden beri", `<span class="pr-since-when kl-count"></span>`);
        const targets = card("prTargets", "", "Hedeflerim ve notlarım", `<span class="kl-count"></span>`);
        if (favCard) {
            favCard.insertAdjacentElement("beforebegin", since);
            favCard.insertAdjacentElement("afterend", targets);
        } else {
            left.prepend(targets);
            left.prepend(since);
        }

        left.addEventListener("click", event => {
            const del = event.target.closest("[data-pr-del]");
            if (del) {
                event.stopPropagation();
                const notes = getNotes();
                delete notes[del.dataset.prDel];
                setNotes(notes);
                renderTargets();
                return;
            }
            const row = event.target.closest("[data-pr-open]");
            if (row) openSkinByName(row.dataset.prOpen);
        });
        left.addEventListener("keydown", event => {
            if (event.key !== "Enter") return;
            const row = event.target.closest("[data-pr-open]");
            if (row) openSkinByName(row.dataset.prOpen);
        });

        const base = visitBase();
        renderTargets();
        const names = [...new Set([...skinFavs(), ...Object.keys(getNotes()), ...recentSkins()])];
        if (!names.length) {
            renderSince({}, base);
            storeVisit({});
            return;
        }
        const prices = await fetchPrices(names);
        lastPrices = prices;
        renderSince(prices, base);
        renderTargets();
        notifyHits(prices);
        storeVisit(prices);
    }

    // =====================================================
    // 3) TÜM SKİNLER: HAZIR + KAYITLI FİLTRELER
    // =====================================================

    const PRESETS = [
        { label: "10$ altı yükselenler", f: { max_price: "10", trend: "up", min_volume: "20", sort: "change_7d", order: "desc" } },
        { label: "Ucuz görünenler", f: { signal: "cheap", min_volume: "20", sort: "volume", order: "desc" } },
        { label: "Ucuz görünen bıçaklar", f: { category: "Knives", signal: "cheap", min_volume: "1", sort: "importance", order: "desc" } },
        { label: "Eldivenler", f: { category: "Gloves", min_volume: "1", sort: "volume", order: "desc" } },
        { label: "Tahmini en yüksek (likit)", f: { min_volume: "100", sort: "forecast", order: "desc" } },
        { label: "1$ altı çok satanlar", f: { max_price: "1", min_volume: "100", sort: "volume", order: "desc" } },
        { label: "StatTrak™ tüfekler", f: { variant: "stattrak", category: "Rifles", min_volume: "20", sort: "importance", order: "desc" } }
    ];

    function getSaved() { const s = load(SAVED_FILTERS_KEY, []); return Array.isArray(s) ? s.filter(x => x && x.name && x.f) : []; }

    function setupFilterPresets() {
        const filters = document.querySelector("#allSkinsPanel .ma-filters, #tab-market .ma-filters");
        if (!filters || !window.MarketAll || typeof window.MarketAll.applyFilters !== "function") return;
        const bar = document.createElement("div");
        bar.className = "pr-presets";
        bar.setAttribute("aria-label", T("Hazır filtreler"));
        filters.insertAdjacentElement("beforebegin", bar);

        function render(naming) {
            const saved = getSaved();
            bar.innerHTML = `
                <span class="pr-presets-label">${esc(T("Hızlı filtre"))}</span>
                ${PRESETS.map((p, i) => `<button type="button" class="pr-chip" data-pr-preset="${i}">${esc(T(p.label))}</button>`).join("")}
                ${saved.map((s, i) => `<span class="pr-chip pr-chip-saved"><button type="button" data-pr-saved="${i}" data-no-i18n>★ ${esc(s.name)}</button><button type="button" class="pr-chip-x" data-pr-unsave="${i}" title="${esc(T("Sil"))}" aria-label="${esc(T("Sil"))}: ${esc(s.name)}">×</button></span>`).join("")}
                ${naming
                    ? `<form class="pr-save-form"><input type="text" maxlength="30" placeholder="${esc(T("Filtreye bir ad ver"))}" aria-label="${esc(T("Filtreye bir ad ver"))}" required><button type="submit" class="pr-chip">${esc(T("Kaydet"))}</button><button type="button" class="pr-chip" data-pr-cancel>${esc(T("Vazgeç"))}</button></form>`
                    : `<button type="button" class="pr-chip pr-chip-add" data-pr-save>＋ ${esc(T("Bu filtreyi kaydet"))}</button>`}`;
            if (naming) bar.querySelector(".pr-save-form input").focus();
        }

        bar.addEventListener("click", event => {
            const p = event.target.closest("[data-pr-preset]");
            if (p) {
                const preset = PRESETS[Number(p.dataset.prPreset)];
                window.MarketAll.applyFilters(preset.f);
                bar.querySelectorAll(".pr-chip.active").forEach(b => b.classList.remove("active"));
                p.classList.add("active");
                return;
            }
            const s = event.target.closest("[data-pr-saved]");
            if (s) {
                const item = getSaved()[Number(s.dataset.prSaved)];
                if (item) window.MarketAll.applyFilters(item.f);
                return;
            }
            const un = event.target.closest("[data-pr-unsave]");
            if (un) {
                const list = getSaved();
                list.splice(Number(un.dataset.prUnsave), 1);
                save(SAVED_FILTERS_KEY, list);
                render(false);
                return;
            }
            if (event.target.closest("[data-pr-save]")) { render(true); return; }
            if (event.target.closest("[data-pr-cancel]")) render(false);
        });

        bar.addEventListener("submit", event => {
            event.preventDefault();
            const input = bar.querySelector(".pr-save-form input");
            const name = cutText((input.value || "").trim(), 30);
            if (!name) return;
            const list = getSaved().filter(x => x.name !== name);
            list.push({ name, f: window.MarketAll.getFilters() });
            save(SAVED_FILTERS_KEY, list.slice(-8));
            toast(T("Filtre kaydedildi"));
            render(false);
        });

        // Elle bir filtre değişince "aktif" hazır filtre işaretini kaldır
        filters.addEventListener("change", () => bar.querySelectorAll(".pr-chip.active").forEach(b => b.classList.remove("active")));
        filters.addEventListener("click", event => {
            if (event.target.closest("#maReset, #maWearChips button")) bar.querySelectorAll(".pr-chip.active").forEach(b => b.classList.remove("active"));
        });

        render(false);
    }

    // =====================================================
    // SKİN PENCERESİ (market.html)
    // =====================================================

    function setupModalHooks() {
        document.addEventListener("cs2:skin-rendered", async event => {
            const d = event.detail || {};
            const name = d.name;
            if (!name) return;
            const hero = document.querySelector(".ma-modal:not([hidden]) .ma-hero-text") || document.querySelector(".ma-hero-text");
            if (!hero || hero.querySelector(".pr-note-box")) return;
            const price = isNum(d.price) ? d.price : null;

            const actions = hero.querySelector(".ma-hero-actions");
            const trackedLink = hero.querySelector('a[href^="item.html?id="]');
            const trackedId = trackedLink ? Number(new URLSearchParams(trackedLink.getAttribute("href").split("?")[1]).get("id")) : null;
            if (actions) {
                actions.appendChild(compareButton({
                    ref: trackedId ? `id:${trackedId}` : name,
                    label: name,
                    image: d.image || ""
                }));
            }
            hero.appendChild(noteBox(name, price));

            if (price != null) {
                lastPrices[name] = Object.assign({}, lastPrices[name] || {}, { price, image: d.image, rarity_color: d.color });
            }
        });
    }

    // =====================================================
    // DETAY SAYFASI (item.html)
    // =====================================================

    async function setupItemPage() {
        const id = Number(new URLSearchParams(location.search).get("id"));
        if (!id) return;
        let item = null;
        try {
            const res = await fetch(`${API}/items/${id}`);
            if (res.ok) item = await res.json();
        } catch (e) { /* sessiz */ }
        if (!item || !item.name) return;
        const name = item.wear ? `${item.name} (${item.wear})` : item.name;
        const prices = await fetchPrices([name]);
        const info = prices[name] || {};
        let price = isNum(info.price) ? info.price : null;
        if (price == null) {
            const raw = Number(String(item.price ?? "").replace(/[^0-9.]/g, ""));
            if (raw > 0) price = raw;
        }

        const meta = document.querySelector(".detail-info .lt-hero-meta");
        const host = meta || $("itemPrice");
        if (!host) return;
        const wrap = document.createElement("div");
        wrap.className = "pr-item-tools";
        wrap.appendChild(compareButton({ ref: `id:${id}`, label: name, image: info.image || item.image_url || "" }));
        wrap.appendChild(noteBox(name, price));
        host.insertAdjacentElement("afterend", wrap);
        if (price != null) notifyHits({ [name]: { price } });
    }

    // =====================================================

    function start() {
        renderTray();
        if (IS_MARKET) {
            setupModalHooks();
            setupOverview();
            setupFilterPresets();
            // sepetten "Karşılaştır" ile detay sayfasından gelindiyse
            if (location.hash === "#compare" && getTray().length >= 2) setTimeout(runCompare, 400);
        }
        if (IS_ITEM) setupItemPage();
        window.addEventListener("storage", e => { if (e.key === TRAY_KEY) renderTray(); });
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
})();
