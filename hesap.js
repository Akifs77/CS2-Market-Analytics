/* =========================================================
   SKINPULSE - KULLANICI HESABI VE CİHAZLAR ARASI SENKRON
   index.html, market.html ve item.html'de en son yüklenir.

   Giriş yapan kullanıcının tarayıcıdaki cs2* kayıtları (favoriler,
   alarmlar, hedef fiyat ve notlar, kayıtlı filtreler, envanter,
   tema/dil/para birimi...) hesaba yüklenir; başka cihazda giriş
   yapınca aynı veriler gelir. Sunucu: /account/... (server/accounts.py)

   Birleştirme kuralı:
   - Bir cihazın ilk senkronunda iki taraf birleştirilir: listeler
     (favoriler, notlar, alarmlar...) birleşir, hiçbir kayıt kaybolmaz.
   - Sonra: yalnızca bir tarafta değişen kayıtta o taraf geçerlidir. İki
     tarafta da değişen listeler üç yönlü birleşir (son ortak hale göre):
     iki tarafın ekledikleri kalır, silinenler geri gelmez, aynı öğe iki
     tarafta değiştiyse yeni olan kazanır. Liste değilse yeni olan kazanır.

   localStorage: cs2Account {token, username}, cs2SyncState
   {version, linked, lastSync, snap, base}, cs2SyncMeta {anahtar: zaman}.
   Geri almak için: HTML'deki hesap.js ve hesap.css satırlarını silin.
========================================================= */

(function () {
    "use strict";

    const T = (s) => (typeof window.t === "function" ? window.t(s) : s);
    const API = (typeof API_URL === "string" ? API_URL : window.location.origin).replace(/\/+$/, "");
    const KEY_ACCOUNT = "cs2Account";
    const KEY_STATE = "cs2SyncState";
    const KEY_META = "cs2SyncMeta";
    // Bu kayıtlar cihaza özel ya da gizli: asla senkronlanmaz (sunucu da reddeder).
    const NEVER = new Set([
        "cs2AdminToken", "cs2StoreMode", "cs2i18n", "cs2VisitBase", "cs2PubAlertCheck",
        "cs2LastNotificationId", "cs2ToastBox", "cs2Account", "cs2SyncMeta", "cs2SyncState",
        "cs2LastVisit",
        // Bildirim aboneliği bu tarayıcıya aittir.
        "cs2PushEndpoint", "cs2PushKey", "cs2PushOff", "cs2PwaDismissUntil",
    ]);
    const KEY_RE = /^cs2[A-Za-z0-9_]{1,60}$/;
    const PUSH_DELAY_MS = 3000;
    const PULL_EVERY_MS = 2 * 60 * 1000;

    const storage = window.localStorage;
    const rawSet = Storage.prototype.setItem;
    const rawRemove = Storage.prototype.removeItem;

    // ---------- küçük yardımcılar ----------

    function readJSON(key, fallback) {
        try {
            const v = JSON.parse(storage.getItem(key) || "null");
            return v == null ? fallback : v;
        } catch (e) { return fallback; }
    }
    function writeJSON(key, value) {
        try { rawSet.call(storage, key, JSON.stringify(value)); } catch (e) { /* dolu */ }
    }
    function esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    function hash(str) {
        if (str == null) return "∅";
        let h = 0x811c9dc5;
        for (let i = 0; i < str.length; i++) {
            h ^= str.charCodeAt(i);
            h = Math.imul(h, 0x01000193);
        }
        return (h >>> 0).toString(36) + ":" + str.length;
    }
    function syncable(key) {
        return KEY_RE.test(key) && !NEVER.has(key);
    }
    function toast(msg, type) {
        if (window.cs2Notify && typeof window.cs2Notify.toast === "function") {
            return window.cs2Notify.toast(esc(msg), type || "info", 3800);
        }
        let box = document.getElementById("hsToast");
        if (!box) {
            box = document.createElement("div");
            box.id = "hsToast";
            box.className = "hs-toast";
            box.setAttribute("role", "status");
            document.body.appendChild(box);
        }
        box.textContent = msg;
        box.classList.add("show");
        clearTimeout(toast._t);
        toast._t = setTimeout(() => box.classList.remove("show"), 3200);
    }
    function ago(ts) {
        if (!ts) return "—";
        const min = (Date.now() - ts) / 60000;
        if (min < 1) return T("az önce");
        if (min < 60) return T("{n} dk önce").replace("{n}", Math.round(min));
        const h = min / 60;
        if (h < 48) return T("{n} saat önce").replace("{n}", Math.round(h));
        return T("{n} gün önce").replace("{n}", Math.round(h / 24));
    }
    function deviceName() {
        const ua = navigator.userAgent || "";
        const os = /Android/i.test(ua) ? "Android" : /iPhone|iPad/i.test(ua) ? "iOS" :
            /Windows/i.test(ua) ? "Windows" : /Mac OS/i.test(ua) ? "macOS" : /Linux/i.test(ua) ? "Linux" : "";
        const br = /OPR\//.test(ua) ? "Opera" : /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" :
            /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
        return [br, os].filter(Boolean).join(" · ");
    }

    // ---------- hesap durumu ----------

    function account() {
        const a = readJSON(KEY_ACCOUNT, null);
        return a && a.token && a.username ? a : null;
    }
    function state() {
        const s = readJSON(KEY_STATE, null) || {};
        return { version: s.version || 0, linked: !!s.linked, lastSync: s.lastSync || 0, snap: s.snap || {}, base: s.base || {}, user: s.user || "" };
    }
    function setState(s) { writeJSON(KEY_STATE, s); }

    async function api(path, opts = {}) {
        const acc = account();
        const headers = { "Content-Type": "application/json" };
        if (acc && opts.auth !== false) headers.Authorization = "Bearer " + acc.token;
        let res;
        try {
            res = await fetch(API + path, {
                method: opts.method || "GET",
                headers,
                body: opts.body ? JSON.stringify(opts.body) : undefined,
                cache: "no-store",
            });
        } catch (e) {
            const err = new Error(T("Sunucuya ulaşılamadı. Biraz sonra tekrar dene."));
            err.offline = true;
            throw err;
        }
        let data = {};
        try { data = await res.json(); } catch (e) { /* boş */ }
        if (!res.ok) {
            const err = new Error(T(data.detail || "İşlem yapılamadı."));
            err.status = res.status;
            err.code = data.code;
            err.data = data;
            throw err;
        }
        return data;
    }

    // ---------- yerel değişiklikleri izle ----------

    let pushTimer = null;
    function markChanged(key) {
        if (!syncable(key) || !account()) return;
        const meta = readJSON(KEY_META, {});
        meta[key] = Date.now();
        writeJSON(KEY_META, meta);
        clearTimeout(pushTimer);
        pushTimer = setTimeout(() => sync({ quiet: true }), PUSH_DELAY_MS);
    }
    Storage.prototype.setItem = function (key, value) {
        rawSet.call(this, key, value);
        if (this === storage) markChanged(String(key));
    };
    Storage.prototype.removeItem = function (key) {
        rawRemove.call(this, key);
        if (this === storage) markChanged(String(key));
    };

    function collectLocal() {
        const out = {};
        for (let i = 0; i < storage.length; i++) {
            const key = storage.key(i);
            if (syncable(key)) out[key] = storage.getItem(key);
        }
        return out;
    }

    // ---------- birleştirme ----------

    function itemKey(item) {
        if (item && typeof item === "object") {
            const id = item.id ?? item.name ?? item.market_hash_name ?? item.item_id ?? item.key;
            if (id != null) return "k:" + String(id);
        }
        return "j:" + JSON.stringify(item);
    }

    // Aynı alarm iki tarafta farklıysa: kullanıcının son düzenlemesi (duraklatma, yeni
    // hedef) kazanır; ikisi de aynı düzenlemedeyse tetiklenmiş olan. Karar verilemezse null.
    function pickAlert(a, b) {
        if (!a || !b || typeof a !== "object" || typeof b !== "object" || !a.condition || !b.condition
            || a.target_price == null || b.target_price == null || a.alert_id != null || b.alert_id != null) return null;
        const ta = Date.parse(a.updated_at) || 0, tb = Date.parse(b.updated_at) || 0;
        if (ta !== tb) return ta > tb ? a : b;
        if (Boolean(a.triggered_at) !== Boolean(b.triggered_at)) return a.triggered_at ? a : b;
        return null;
    }

    // İki cihaz aynı alarmı ayrı ayrı tetiklediyse geçmişte tek satır kalır.
    function dropTwinNotices(list) {
        const seen = new Set();
        return list.filter((n) => {
            if (!n || typeof n !== "object" || n.alert_id == null) return true;
            const key = [n.alert_id, n.condition, Number(n.target_price)].join("|");
            return !seen.has(key) && Boolean(seen.add(key));
        });
    }

    // İki değer de liste ya da nesneyse birleştir; değilse null (birleşemez).
    function mergeValues(localStr, serverStr) {
        let a, b;
        try { a = JSON.parse(localStr); b = JSON.parse(serverStr); } catch (e) { return null; }
        if (Array.isArray(a) && Array.isArray(b)) {
            const seen = new Map();
            for (const it of a.concat(b)) {
                const k = itemKey(it);
                seen.set(k, seen.has(k) ? pickAlert(seen.get(k), it) || seen.get(k) : it);
            }
            return JSON.stringify(dropTwinNotices([...seen.values()]));
        }
        if (a && b && typeof a === "object" && typeof b === "object" && !Array.isArray(a) && !Array.isArray(b)) {
            return JSON.stringify(Object.assign({}, b, a));
        }
        return null;
    }

    // Listeyi/nesneyi {öğe anahtarı: öğe} haritasına çevirir. Aynı öğe birden çok
    // kez geçiyorsa (ör. trade-up'ta iki aynı skin) null: öğe öğe birleştirilemez.
    function toMap(value) {
        const map = new Map();
        if (Array.isArray(value)) {
            for (const it of value) {
                const k = itemKey(it);
                if (map.has(k)) return null;
                map.set(k, it);
            }
        } else {
            for (const k of Object.keys(value)) map.set("p:" + k, value[k]);
        }
        return map;
    }

    // Son ortak halin özeti: hangi öğeler vardı, içerikleri neydi (veri değil, özet).
    function baseOf(str) {
        let value;
        try { value = JSON.parse(str); } catch (e) { return null; }
        if (!value || typeof value !== "object") return null;
        const map = toMap(value);
        if (!map) return null;
        const out = {};
        for (const [k, it] of map) out[hash(k)] = hash(JSON.stringify(it));
        return out;
    }

    // İki tarafta da değişen kayıt. preferLocal: aynı öğe iki tarafta da
    // değiştiyse hangisi kalsın. Birleşemezse null.
    function mergeThree(localStr, serverStr, base, preferLocal) {
        let a, b;
        try {
            a = localStr == null ? null : JSON.parse(localStr);
            b = serverStr == null ? null : JSON.parse(serverStr);
        } catch (e) { return null; }
        if (a == null && b && typeof b === "object") a = Array.isArray(b) ? [] : {};
        if (b == null && a && typeof a === "object") b = Array.isArray(a) ? [] : {};
        if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return null;
        const ma = toMap(a), mb = toMap(b);
        if (!ma || !mb) return null;
        const old = base || {};
        const had = (k) => Object.prototype.hasOwnProperty.call(old, hash(k));
        const out = new Map();
        const [first, second] = preferLocal ? [ma, mb] : [mb, ma];
        for (const [k, it] of first) {
            if (second.has(k)) {
                // Bu tarafta değişmemişse diğer tarafın (değişmiş olabilir) hali alınır.
                out.set(k, pickAlert(it, second.get(k))
                    || (had(k) && hash(JSON.stringify(it)) === old[hash(k)] ? second.get(k) : it));
            } else if (!had(k)) {
                out.set(k, it);               // yeni eklenmiş
            }                                 // ortak halde vardı: diğer tarafta silinmiş
        }
        for (const [k, it] of second) if (!first.has(k) && !had(k)) out.set(k, it);
        if (Array.isArray(a)) return JSON.stringify(dropTwinNotices([...out.values()]));
        const obj = {};
        for (const [k, v] of out) {
            Object.defineProperty(obj, k.slice(2), { value: v, enumerable: true, configurable: true, writable: true });
        }
        return JSON.stringify(obj);
    }

    // local: {anahtar: değer}, server: {anahtar: {v, t}} -> birleşmiş {anahtar: {v, t}}
    function merge(local, server, st) {
        const now = Date.now();
        const meta = readJSON(KEY_META, {});
        const out = {};
        const keys = new Set(Object.keys(local).concat(Object.keys(server)).concat(Object.keys(st.snap)));
        for (const key of keys) {
            if (!syncable(key)) continue;
            const lv = Object.prototype.hasOwnProperty.call(local, key) ? local[key] : null;
            const se = server[key] || null;
            const sv = se ? se.v : null;
            const st_ = se ? (se.t || 0) : 0;

            if (!st.linked) {
                // Bu cihazın ilk senkronu: iki tarafı da koru.
                if (lv == null) { if (se) out[key] = se; continue; }
                if (sv == null) { out[key] = { v: lv, t: meta[key] || now }; continue; }
                if (lv === sv) { out[key] = se; continue; }
                const m = mergeValues(lv, sv);
                out[key] = m != null ? { v: m, t: now } : se;     // birleşmiyorsa (tema, dil) hesaptaki kalır
                continue;
            }

            const changedHere = hash(lv) !== (st.snap[key] || "∅");
            if (changedHere) {
                const lt = meta[key] || now;
                const changedThere = se && hash(sv) !== (st.snap[key] || "∅");
                if (changedThere && sv === lv) {
                    out[key] = se;
                } else if (changedThere) {
                    // İki tarafta da değişmiş: öğe öğe birleştir, olmuyorsa en yeni kazanır.
                    const m = mergeThree(lv, sv, st.base[key], lt >= st_);
                    if (m == null) out[key] = lt >= st_ ? { v: lv, t: lt } : se;
                    else out[key] = m === sv ? se : { v: m, t: now };
                } else {
                    out[key] = { v: lv, t: lt };
                }
            } else if (se) {
                out[key] = se;
            } else if (lv != null) {
                out[key] = { v: lv, t: meta[key] || now };
            }
        }
        return out;
    }

    function sameData(a, b) {
        const ka = Object.keys(a), kb = Object.keys(b);
        if (ka.length !== kb.length) return false;
        return ka.every(k => b[k] && a[k].v === b[k].v && a[k].t === b[k].t);
    }

    // Birleşmiş veriyi bu tarayıcıya yazar; değişen anahtarları döndürür.
    // local: birleştirmede kullanılan yerel hal. O andan beri kullanıcı kaydı
    // değiştirdiyse üstüne yazılmaz; sonraki turda birleşir.
    function applyLocal(merged, local) {
        const changed = [];
        for (const [key, entry] of Object.entries(merged)) {
            const cur = storage.getItem(key);
            const seen = Object.prototype.hasOwnProperty.call(local, key) ? local[key] : null;
            if (cur !== seen) continue;
            if (entry.v == null) {
                if (cur != null) { rawRemove.call(storage, key); changed.push(key); }
            } else if (cur !== entry.v) {
                try { rawSet.call(storage, key, entry.v); changed.push(key); } catch (e) { /* dolu */ }
            }
        }
        return changed;
    }

    // ---------- senkron ----------

    let syncing = null;
    let lastError = "";

    function sync(opts = {}) {
        if (!account()) return Promise.resolve(null);
        if (syncing) { syncing.again = true; return syncing.promise; }
        const job = { again: false };
        job.promise = runSync(opts).finally(() => {
            syncing = null;
            if (job.again) sync({ quiet: true });
        });
        syncing = job;
        return job.promise;
    }

    async function runSync(opts) {
        const acc = account();
        let st = state();
        if (st.user && st.user !== acc.username.toLowerCase()) {
            st = { version: 0, linked: false, lastSync: 0, snap: {}, base: {}, user: "" };
        }
        setBadge("busy");
        const started = Date.now();
        try {
            let remote = await api("/account/data");
            let merged = null, local = {}, changedLocal = [];
            for (let attempt = 0; attempt < 4; attempt++) {
                local = collectLocal();
                merged = merge(local, remote.data || {}, st);
                if (sameData(merged, remote.data || {})) {
                    st.version = remote.version;
                    break;
                }
                try {
                    const saved = await api("/account/data", { method: "PUT", body: { data: merged, base_version: remote.version } });
                    st.version = saved.version;
                    break;
                } catch (e) {
                    if (e.status === 409 && e.data && e.data.data && attempt < 3) {
                        // Başka cihaz arada yazdı: onun verisiyle yeniden birleştir.
                        remote = { data: e.data.data, version: e.data.version };
                        continue;
                    }
                    throw e;
                }
            }
            // Sunucuya yazılan hali bu tarayıcıya uygula.
            if (account()?.token !== acc.token) return null;      // bu arada çıkış yapıldı
            changedLocal = applyLocal(merged, local);
            st.linked = true;
            st.user = acc.username.toLowerCase();
            st.lastSync = Date.now();
            st.snap = {};
            st.base = {};
            for (const [k, entry] of Object.entries(merged)) {
                st.snap[k] = hash(entry.v);
                const base = entry.v == null ? null : baseOf(entry.v);
                if (base) st.base[k] = base;
            }
            setState(st);
            // Senkron sürerken yapılan değişikliklerin zamanı kalsın (sonraki turda gider).
            const meta = readJSON(KEY_META, {});
            for (const k of Object.keys(meta)) if (meta[k] < started) delete meta[k];
            writeJSON(KEY_META, meta);
            lastError = "";
            setBadge("ok");
            renderPanel();
            // Gelen alarmlar bu cihazın telefon bildirimlerine de işlensin (pwa.js).
            if (changedLocal.includes("cs2PubAlerts")) document.dispatchEvent(new CustomEvent("cs2:alerts-changed"));
            if (changedLocal.length && !opts.noReloadHint) {
                if (opts.reload) {
                    location.reload();
                } else {
                    offerReload(changedLocal.length);
                }
            } else if (!opts.quiet) {
                toast(T("Senkronlandı"), "success");
            }
            return { changed: changedLocal.length };
        } catch (e) {
            if (e.status === 401) {
                forgetAccount(true);
                toast(T("Oturumun kapandı, tekrar giriş yap."), "warning");
            } else {
                lastError = e.message;
                setBadge("error");
                if (!opts.quiet) toast(e.message, "error");
            }
            renderPanel();
            return null;
        }
    }

    function offerReload(n) {
        let bar = document.getElementById("hsReloadBar");
        if (!bar) {
            bar = document.createElement("div");
            bar.id = "hsReloadBar";
            bar.className = "hs-reload";
            bar.setAttribute("role", "status");
            document.body.appendChild(bar);
        }
        bar.innerHTML = `<span>${esc(T("Diğer cihazından {n} kayıt geldi.").replace("{n}", n))}</span>` +
            `<button type="button" class="hs-btn hs-btn-primary">${esc(T("Sayfayı yenile"))}</button>` +
            `<button type="button" class="hs-x" aria-label="${esc(T("Kapat"))}">×</button>`;
        bar.querySelector(".hs-btn").onclick = () => location.reload();
        bar.querySelector(".hs-x").onclick = () => bar.remove();
    }

    // keepState: oturum düştü (çıkış değil). Aynı kullanıcı yeniden girince kaldığı
    // yerden senkronlansın, silinen kayıtlar geri gelmesin.
    function forgetAccount(keepState) {
        try {
            rawRemove.call(storage, KEY_ACCOUNT);
            if (keepState) { updateButton(); return; }
            rawRemove.call(storage, KEY_STATE);
            rawRemove.call(storage, KEY_META);
        } catch (e) { /* yok say */ }
        updateButton();
    }

    // Hesap silinirken istenirse: bu tarayıcıdaki kişisel kayıtlar ve sunucudaki
    // bildirim aboneliği (alarm listesiyle birlikte) de silinir.
    async function wipeDevice() {
        try {
            // Bağlantı takılırsa silme beklemesin.
            await Promise.race([window.SPApp?.push?.disable?.(), new Promise(r => setTimeout(r, 4000))]);
        } catch (e) { /* abonelik yok */ }
        const keep = new Set(["cs2AdminToken", "cs2StoreMode", "cs2PushOff", "cs2Lang", "cs2Theme"]);
        for (const key of Object.keys(storage)) {
            if ((key.startsWith("cs2") && !keep.has(key)) || key === "spAlertPrices") rawRemove.call(storage, key);
        }
    }

    // ---------- üst bar düğmesi ----------

    let badge = "";
    function setBadge(kind) { badge = kind; updateButton(); }

    const ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/></svg>';

    function buildButton() {
        const old = document.getElementById("hsAccountBtn");
        if (old) {
            // Üst bar sonradan kurulduysa yüzen düğmeyi oraya taşı.
            if (!old.classList.contains("hs-floating") || !document.getElementById("headerTools")) return;
            old.remove();
        }
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "hsAccountBtn";
        btn.setAttribute("data-no-i18n", "");
        btn.addEventListener("click", openPanel);

        const tools = document.getElementById("headerTools");
        const intro = document.getElementById("introTheme");
        if (tools) {
            btn.className = "x-tool-btn hs-acc-btn";
            tools.appendChild(btn);
        } else if (intro) {
            btn.className = "i-theme hs-acc-btn hs-intro";
            intro.parentNode.insertBefore(btn, intro);
        } else {
            btn.className = "hs-acc-btn hs-floating";
            document.body.appendChild(btn);
        }
        updateButton();
    }

    let shownUser = null;
    function updateButton() {
        const acc = account();
        const user = acc ? acc.username : "";
        if (shownUser !== null && shownUser !== user) document.dispatchEvent(new CustomEvent("cs2:account-changed"));     // yayin.js
        shownUser = user;
        const btn = document.getElementById("hsAccountBtn");
        if (!btn) return;
        btn.classList.toggle("hs-in", !!acc);
        btn.dataset.state = acc ? badge : "";
        const label = acc ? acc.username : T("Giriş yap");
        btn.innerHTML = ICON + `<span class="hs-acc-name">${esc(label)}</span><i class="hs-dot" aria-hidden="true"></i>`;
        const tip = acc ? T("Hesabım ve senkron") : T("Giriş yap: favorilerin ve alarmların tüm cihazlarında");
        btn.title = tip;
        btn.setAttribute("aria-label", tip);
    }

    // ---------- panel ----------

    let panel = null;
    let view = "login";
    let status = null;     // /account/status

    let opener = null;     // pencere kapanınca odak buraya döner

    // Sekme tuşu pencerenin dışına, arkadaki sayfaya çıkmasın.
    function trapTab(e) {
        const list = [...panel.querySelectorAll("button, input, a[href], summary")].filter(n => !n.disabled && n.getClientRects().length);
        if (!list.length) return;
        const at = document.activeElement, first = list[0], last = list[list.length - 1];
        const next = !panel.contains(at) ? first : e.shiftKey && at === first ? last : !e.shiftKey && at === last ? first : null;
        if (next) { e.preventDefault(); next.focus(); }
    }

    // Sunucu durumu geç gelirse form yeniden çizilmez: yazılan ad ve şifre silinirdi.
    function showStatus() {
        if (view === "me") { renderPanel(); return; }
        if (view !== "login" && view !== "register") return;
        const btn = panel.querySelector('.hs-form [type="submit"]');
        if (btn && !panel.querySelector(".hs-form .hs-warn")) btn.insertAdjacentHTML("beforebegin", warnBox());
    }

    function openPanel() {
        if (!panel || panel.hidden) opener = document.activeElement;
        if (!panel) {
            panel = document.createElement("div");
            panel.className = "hs-overlay";
            panel.innerHTML = `<div class="hs-dialog" role="dialog" aria-modal="true" aria-labelledby="hsTitle"><button type="button" class="hs-x hs-close" aria-label="${esc(T("Kapat"))}">×</button><div class="hs-body"></div></div>`;
            panel.addEventListener("mousedown", e => { if (e.target === panel) closePanel(); });
            panel.querySelector(".hs-close").addEventListener("click", closePanel);
            document.addEventListener("keydown", e => {
                if (!panel || panel.hidden) return;
                if (e.key === "Escape") closePanel();
                else if (e.key === "Tab") trapTab(e);
            });
            document.body.appendChild(panel);
        }
        view = account() ? "me" : "login";
        panel.hidden = false;
        document.documentElement.classList.add("hs-lock");
        renderPanel();
        if (!status) {
            api("/account/status", { auth: false }).then(s => { status = s; showStatus(); }).catch(() => { /* yok say */ });
        }
        if (account()) {
            api("/account/me").then(me => { panel.dataset.me = JSON.stringify(me); if (view === "me") renderPanel(); })
                .catch(e => { if (e.status === 401) { forgetAccount(true); view = "login"; renderPanel(); } });
        }
        setTimeout(() => { const f = panel.querySelector("input"); if (f) f.focus(); }, 30);
    }

    function closePanel() {
        if (!panel) return;
        if (view === "recovery" && !panel.querySelector("#hsSavedCheck")?.checked) {
            toast(T("Önce kurtarma kodunu kaydettiğini işaretle."), "warning");
            return;
        }
        panel.hidden = true;
        document.documentElement.classList.remove("hs-lock");
        if (opener && opener.isConnected) opener.focus({ preventScroll: true });
        if (panel.dataset.reload === "1") location.reload();
    }

    const SYNCED_LIST = "Favoriler, son baktıkların, alarmlar ve bildirimler, hedef fiyat ve notlar, kayıtlı filtreler, envanter, tema, dil ve para birimi";

    function warnBox() {
        if (status && status.persistent === false) {
            return `<p class="hs-warn">${esc(T("Uyarı: sunucu şu an geçici depolama kullanıyor. Site yeniden yayınlanınca hesaplar silinebilir."))}</p>`;
        }
        return "";
    }

    function renderPanel() {
        if (!panel || panel.hidden) return;
        const body = panel.querySelector(".hs-body");
        if (view === "recovery") return;      // kurtarma kodu ekranı kendi kendine çizilir
        const acc = account();
        if (acc && view !== "me" && view !== "password" && view !== "delete") view = "me";
        if (!acc && (view === "me" || view === "password" || view === "delete")) view = "login";

        if (view === "me") {
            const st = state();
            let me = {};
            try { me = JSON.parse(panel.dataset.me || "{}"); } catch (e) { /* yok */ }
            const count = Object.keys(collectLocal()).length;
            body.innerHTML = `
                <div class="hs-head">
                    <span class="hs-avatar" aria-hidden="true">${esc(acc.username.slice(0, 1).toUpperCase())}</span>
                    <div><h2 id="hsTitle">${esc(acc.username)}</h2>
                    <p class="hs-muted">${esc(T("Verilerin bu hesapla tüm cihazlarında aynı."))}</p></div>
                </div>
                <div class="hs-stats">
                    <div><b>${esc(ago(st.lastSync))}</b><span>${esc(T("Son senkron"))}</span></div>
                    <div><b>${count}</b><span>${esc(T("Senkronlanan kayıt"))}</span></div>
                    <div><b>${me.sessions != null ? me.sessions : "—"}</b><span>${esc(T("Açık cihaz"))}</span></div>
                </div>
                ${lastError ? `<p class="hs-error">${esc(lastError)}</p>` : ""}
                ${warnBox()}
                <p class="hs-small">${esc(T(SYNCED_LIST))}.</p>
                <div class="hs-row">
                    <button type="button" class="hs-btn hs-btn-primary" data-act="sync">${esc(T("Şimdi senkronla"))}</button>
                    <button type="button" class="hs-btn" data-act="logout">${esc(T("Çıkış yap"))}</button>
                </div>
                <details class="hs-more" open>
                    <summary>${esc(T("Hesap ayarları"))}</summary>
                    <div class="hs-row">
                        <button type="button" class="hs-btn" data-act="password">${esc(T("Şifre değiştir"))}</button>
                        <button type="button" class="hs-btn" data-act="logout-all">${esc(T("Tüm cihazlardan çıkış"))}</button>
                        <button type="button" class="hs-btn hs-btn-danger" data-act="delete">${esc(T("Hesabı sil"))}</button>
                    </div>
                </details>`;
            body.querySelector('[data-act="sync"]').onclick = async (e) => {
                e.target.disabled = true;
                await sync({});
                if (e.target.isConnected) e.target.disabled = false;
            };
            body.querySelector('[data-act="logout"]').onclick = () => doLogout(false);
            body.querySelector('[data-act="logout-all"]').onclick = () => doLogout(true);
            body.querySelector('[data-act="password"]').onclick = () => { view = "password"; renderPanel(); };
            body.querySelector('[data-act="delete"]').onclick = () => { view = "delete"; renderPanel(); };
            return;
        }

        if (view === "password") {
            body.innerHTML = `
                <h2 id="hsTitle">${esc(T("Şifre değiştir"))}</h2>
                <form class="hs-form" novalidate>
                    <label>${esc(T("Mevcut şifre"))}<input name="old" type="password" autocomplete="current-password" required></label>
                    <label>${esc(T("Yeni şifre"))}<input name="new" type="password" autocomplete="new-password" minlength="8" required></label>
                    <p class="hs-small">${esc(T("Diğer cihazlardaki oturumlar kapanır, bu cihaz açık kalır."))}</p>
                    <p class="hs-error" hidden></p>
                    <div class="hs-row"><button class="hs-btn hs-btn-primary" type="submit">${esc(T("Kaydet"))}</button>
                    <button type="button" class="hs-btn" data-act="back">${esc(T("Geri"))}</button></div>
                </form>`;
            body.querySelector('[data-act="back"]').onclick = () => { view = "me"; renderPanel(); };
            bindForm(body, async (f) => {
                await api("/account/password", { method: "POST", body: { old_password: f.old.value, new_password: f.new.value } });
                toast(T("Şifren değişti."), "success");
                view = "me";
                renderPanel();
            });
            return;
        }

        if (view === "delete") {
            body.innerHTML = `
                <h2 id="hsTitle">${esc(T("Hesabı sil"))}</h2>
                <p>${esc(T("Hesabın, sunucudaki senkron verilerin ve açık oturumların hemen ve kalıcı olarak silinir. Geri alınamaz. Bu cihazdaki kayıtlar aşağıdaki kutuyu işaretlemezsen yerinde kalır."))}</p>
                <form class="hs-form" novalidate>
                    <label>${esc(T("Onaylamak için şifren"))}<input name="pw" type="password" autocomplete="current-password" required></label>
                    <label class="hs-check" style="display:flex;flex-direction:row;min-height:44px"><input name="wipe" type="checkbox" style="flex:none;width:22px;height:22px;margin:0"> ${esc(T("Bu cihazdaki favori, alarm, envanter ve notlarımı da sil"))}</label>
                    <p class="hs-error" hidden></p>
                    <div class="hs-row"><button class="hs-btn hs-btn-danger" type="submit">${esc(T("Hesabı kalıcı olarak sil"))}</button>
                    <button type="button" class="hs-btn" data-act="back">${esc(T("Vazgeç"))}</button></div>
                </form>`;
            body.querySelector('[data-act="back"]').onclick = () => { view = "me"; renderPanel(); };
            bindForm(body, async (f) => {
                await api("/account/delete", { method: "POST", body: { password: f.pw.value } });
                const wipe = f.wipe.checked;
                clearTimeout(pushTimer);
                forgetAccount();
                delete panel.dataset.me;
                if (wipe) await wipeDevice();
                toast(T("Hesabın silindi."), "success");
                if (wipe) { setTimeout(() => location.reload(), 1200); return; }
                view = "login";
                renderPanel();
            });
            return;
        }

        // Giriş / kayıt / şifremi unuttum
        const tabs = `
            <div class="hs-tabs" role="tablist">
                <button type="button" role="tab" data-view="login" aria-selected="${view === "login"}">${esc(T("Giriş yap"))}</button>
                <button type="button" role="tab" data-view="register" aria-selected="${view === "register"}">${esc(T("Hesap oluştur"))}</button>
            </div>`;
        const intro = `<p class="hs-muted">${esc(T("Favorilerin, alarmların ve notların tüm cihazlarında aynı olsun. E-posta gerekmez."))}</p>`;

        if (view === "forgot") {
            body.innerHTML = `
                <h2 id="hsTitle">${esc(T("Şifremi unuttum"))}</h2>
                <p class="hs-muted">${esc(T("Hesabı açarken verilen kurtarma koduyla yeni şifre belirle."))}</p>
                <form class="hs-form" novalidate>
                    <label>${esc(T("Kullanıcı adı"))}<input name="user" autocomplete="username" required maxlength="24"></label>
                    <label>${esc(T("Kurtarma kodu"))}<input name="code" autocomplete="off" spellcheck="false" placeholder="XXXX-XXXX-XXXX-XXXX-XXXX" required maxlength="40"></label>
                    <label>${esc(T("Yeni şifre"))}<input name="pw" type="password" autocomplete="new-password" minlength="8" required></label>
                    <p class="hs-error" hidden></p>
                    <div class="hs-row"><button class="hs-btn hs-btn-primary" type="submit">${esc(T("Şifreyi yenile"))}</button>
                    <button type="button" class="hs-btn" data-act="back">${esc(T("Geri"))}</button></div>
                </form>`;
            body.querySelector('[data-act="back"]').onclick = () => { view = "login"; renderPanel(); };
            bindForm(body, async (f) => {
                const r = await api("/account/recover", { method: "POST", auth: false,
                    body: { username: f.user.value.trim(), recovery_code: f.code.value, new_password: f.pw.value, device: deviceName() } });
                signedIn(r, true);
            });
            return;
        }

        const isReg = view === "register";
        body.innerHTML = `
            <h2 id="hsTitle" class="hs-sr">${esc(isReg ? T("Hesap oluştur") : T("Giriş yap"))}</h2>
            ${tabs}${intro}
            <form class="hs-form" novalidate>
                <label>${esc(T("Kullanıcı adı"))}<input name="user" autocomplete="username" required minlength="3" maxlength="24" pattern="[A-Za-z0-9_.\\-]{3,24}" spellcheck="false"></label>
                <label>${esc(T("Şifre"))}<input name="pw" type="password" autocomplete="${isReg ? "new-password" : "current-password"}" required minlength="${isReg ? 8 : 1}"></label>
                ${isReg ? `<label>${esc(T("Şifre (tekrar)"))}<input name="pw2" type="password" autocomplete="new-password" required></label>
                <p class="hs-small">${esc(T("Kullanıcı adı 3-24 karakter (harf, rakam, _ . -). Şifre en az 8 karakter."))}</p>` : ""}
                <p class="hs-error" hidden></p>
                ${warnBox()}
                <button class="hs-btn hs-btn-primary hs-wide" type="submit">${esc(isReg ? T("Hesap oluştur") : T("Giriş yap"))}</button>
                ${isReg ? "" : `<button type="button" class="hs-link" data-act="forgot">${esc(T("Şifremi unuttum"))}</button>`}
            </form>
            <p class="hs-small">${esc(T("Bu cihazdaki mevcut favori ve kayıtların hesabına eklenir, hiçbiri silinmez."))}</p>`;
        body.querySelectorAll("[data-view]").forEach(b => b.onclick = () => { view = b.dataset.view; renderPanel(); body.querySelector("input")?.focus(); });
        const fg = body.querySelector('[data-act="forgot"]');
        if (fg) fg.onclick = () => { view = "forgot"; renderPanel(); };
        bindForm(body, async (f) => {
            const username = f.user.value.trim();
            if (isReg) {
                if (f.pw.value !== f.pw2.value) throw new Error(T("Şifreler aynı değil."));
                const r = await api("/account/register", { method: "POST", auth: false, body: { username, password: f.pw.value, device: deviceName() } });
                signedIn(r, true);
            } else {
                const r = await api("/account/login", { method: "POST", auth: false, body: { username, password: f.pw.value, device: deviceName() } });
                signedIn(r, false);
            }
        });
    }

    function bindForm(body, handler) {
        const form = body.querySelector("form");
        const err = form.querySelector(".hs-error");
        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            err.hidden = true;
            const btn = form.querySelector('[type="submit"]');
            btn.disabled = true;
            try {
                await handler(form.elements);
            } catch (ex) {
                err.textContent = ex.message || T("İşlem yapılamadı.");
                err.hidden = false;
            } finally {
                if (btn.isConnected) btn.disabled = false;
            }
        });
    }

    async function signedIn(r, showRecovery) {
        // Yeni hesapta bu cihaz "ilk senkron" olarak birleşir.
        writeJSON(KEY_ACCOUNT, { token: r.token, username: r.user.username });
        const prev = state();
        if (prev.user !== r.user.username.toLowerCase()) {
            setState({ version: 0, linked: false, lastSync: 0, snap: {}, user: "" });
        }
        updateButton();
        const result = await sync({ quiet: true, noReloadHint: true });
        api("/account/me").then(me => { panel.dataset.me = JSON.stringify(me); renderPanel(); }).catch(() => { /* yok say */ });
        const changed = result && result.changed;
        if (showRecovery && r.recovery_code) {
            if (changed) panel.dataset.reload = "1";
            showRecoveryCode(r.user.username, r.recovery_code);
            return;
        }
        toast(T("Hoş geldin, {x}!").replace("{x}", r.user.username), "success");
        if (changed) { location.reload(); return; }
        view = "me";
        renderPanel();
    }

    function showRecoveryCode(username, code) {
        view = "recovery";
        const body = panel.querySelector(".hs-body");
        body.innerHTML = `
            <h2 id="hsTitle">${esc(T("Kurtarma kodunu sakla"))}</h2>
            <p>${esc(T("Şifreni unutursan hesabına sadece bu kodla girebilirsin. Bir daha gösterilmeyecek."))}</p>
            <div class="hs-code" data-no-i18n>${esc(code)}</div>
            <div class="hs-row">
                <button type="button" class="hs-btn" data-act="copy">${esc(T("Kopyala"))}</button>
                <button type="button" class="hs-btn" data-act="download">${esc(T("Dosya olarak indir"))}</button>
            </div>
            <label class="hs-check"><input type="checkbox" id="hsSavedCheck"> ${esc(T("Kodu güvenli bir yere kaydettim"))}</label>
            <button type="button" class="hs-btn hs-btn-primary hs-wide" data-act="done" disabled>${esc(T("Devam"))}</button>`;
        body.querySelector('[data-act="copy"]').onclick = () => {
            (navigator.clipboard ? navigator.clipboard.writeText(code) : Promise.reject())
                .then(() => toast(T("Panoya kopyalandı."), "success"))
                .catch(() => toast(T("Kopyalanamadı, kodu elle yaz."), "warning"));
        };
        body.querySelector('[data-act="download"]').onclick = () => {
            const text = `SkinPulse\n${T("Kullanıcı adı")}: ${username}\n${T("Kurtarma kodu")}: ${code}\n`;
            const a = document.createElement("a");
            a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
            a.download = "skinpulse-kurtarma-kodu.txt";
            document.body.appendChild(a);
            a.click();
            setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
        };
        const check = body.querySelector("#hsSavedCheck");
        const done = body.querySelector('[data-act="done"]');
        check.onchange = () => { done.disabled = !check.checked; };
        done.onclick = () => {
            view = "me";
            if (panel.dataset.reload === "1") { location.reload(); return; }
            toast(T("Hesabın hazır. Verilerin artık senkronlanıyor."), "success");
            renderPanel();
        };
    }

    async function doLogout(everywhere) {
        if (everywhere && !confirm(T("Bu hesap tüm cihazlarda kapatılsın mı?"))) return;
        await sync({ quiet: true, noReloadHint: true });
        try { await api("/account/logout", { method: "POST", body: { everywhere } }); } catch (e) { /* yine de çık */ }
        forgetAccount();
        delete panel.dataset.me;
        toast(T("Çıkış yapıldı. Bu cihazdaki verilerin yerinde duruyor."), "info");
        view = "login";
        renderPanel();
    }

    // ---------- başlat ----------

    window.CS2Account = {
        account,
        sync: (o) => sync(o || {}),
        open: openPanel,
    };

    function start() {
        buildButton();
        // Diğer betikler üst barı geç kurabilir: kısa süre sonra tekrar dene.
        setTimeout(buildButton, 400);
        setTimeout(buildButton, 1500);
        if (account()) sync({ quiet: true });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible" && account() && Date.now() - state().lastSync > 30000) {
            sync({ quiet: true });
        } else if (document.visibilityState === "hidden" && pushTimer && account()) {
            clearTimeout(pushTimer);
            pushTimer = null;
            sync({ quiet: true, noReloadHint: true });
        }
    });
    setInterval(() => {
        if (document.visibilityState === "visible" && account()) sync({ quiet: true });
    }, PULL_EVERY_MS);
    // Başka sekmede giriş/çıkış yapılırsa düğmeyi güncelle.
    window.addEventListener("storage", (e) => { if (e.key === KEY_ACCOUNT) updateButton(); });
})();
