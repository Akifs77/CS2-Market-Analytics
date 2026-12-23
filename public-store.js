/* =========================================================
   SKINPULSE - KİŞİSEL VERİ DEPOSU
   config.js'den hemen SONRA, diğer betiklerden ÖNCE yüklenir.

   Site herkese açık bir sunucudayken her ziyaretçinin alarm,
   bildirim ve envanter kayıtları kendi tarayıcısında (localStorage)
   tutulur. Sayfa kodu yine /alerts, /inventory ... adreslerine
   istek atar; bu dosya o istekleri yakalayıp tarayıcıdan cevaplar.
   Güncel fiyat hesabı için kayıtlar sunucuya gönderilir, sunucu
   hiçbir şey saklamaz (/public/... uç noktaları).

   Yerelde (localhost, 127.0.0.1, Live Server) hiçbir şey değişmez:
   veriler eskisi gibi kendi market.db'nde durur.
========================================================= */

(function () {
    const KEYS = {
        alerts: "cs2PubAlerts",
        notifs: "cs2PubNotifications",
        inventory: "cs2PubInventory",
        admin: "cs2AdminToken",
        mode: "cs2StoreMode",
        lastCheck: "cs2PubAlertCheck",
    };
    const CHECK_EVERY_MS = 60 * 1000;

    const host = window.location.hostname;
    // iPhone uygulaması "localhost"tan açılsa da canlı sunucuyu kullanır.
    const isLocal = window.SP_NATIVE !== true && (
        window.location.protocol === "file:" ||
        ["localhost", "127.0.0.1", "::1", "[::1]", ""].includes(host) ||
        /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host));

    // Yönetici anahtarı: siteyi bir kez ?admin=ANAHTAR ile aç, tarayıcı hatırlar.
    try {
        const params = new URLSearchParams(window.location.search);
        if (params.has("admin")) {
            const token = params.get("admin").trim();
            if (token) localStorage.setItem(KEYS.admin, token);
            else localStorage.removeItem(KEYS.admin);
            params.delete("admin");
            const rest = params.toString();
            history.replaceState(null, "", window.location.pathname + (rest ? "?" + rest : "") + window.location.hash);
        }
    } catch { /* yok say */ }

    let forced = null;
    try { forced = localStorage.getItem(KEYS.mode); } catch { /* yok say */ }
    const BROWSER_MODE = forced ? forced === "browser" : !isLocal;

    const realFetch = window.fetch.bind(window);
    const apiBase = (typeof API_URL === "string" ? API_URL : window.location.origin).replace(/\/+$/, "");

    // ---------- yardımcılar ----------

    function load(key) {
        try {
            const value = JSON.parse(localStorage.getItem(key) || "[]");
            return Array.isArray(value) ? value : [];
        } catch {
            return [];
        }
    }

    function save(key, value) {
        try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* dolu */ }
    }

    // pwa.js dinler: alarm listesi değişince telefon bildirimi sunucusunu günceller.
    function alertsChanged() {
        try { document.dispatchEvent(new CustomEvent("cs2:alerts-changed")); } catch { /* yok say */ }
    }

    function reply(body, status = 200) {
        return new Response(JSON.stringify(body), {
            status,
            headers: { "Content-Type": "application/json" },
        });
    }

    function fail(detail, status = 400) {
        return reply({ detail }, status);
    }

    function newId() {
        return Date.now() * 100 + Math.floor(Math.random() * 100);
    }

    function nowIso() {
        return new Date().toISOString();
    }

    function adminToken() {
        try { return localStorage.getItem(KEYS.admin) || ""; } catch { return ""; }
    }

    async function serverPost(path, body) {
        const response = await realFetch(apiBase + path, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        if (!response.ok) throw new Error("API " + response.status);
        return response.json();
    }

    function readBody(init) {
        try { return JSON.parse(init?.body || "{}"); } catch { return {}; }
    }

    // Kayıttaki skin: takip numarası ya da (takip edilmeyen skin için) tam adı.
    function skinOf(body) {
        const id = Number(body.item_id);
        if (id > 0) return { item_id: id, market_hash_name: null };
        const name = String(body.market_hash_name || "").trim().slice(0, 120);
        return name ? { item_id: null, market_hash_name: name } : null;
    }

    // ---------- alarmlar ----------

    async function evaluateAlerts(list) {
        const data = await serverPost("/public/alerts/evaluate", { alerts: list });
        const byId = new Map((data.alerts || []).map((a) => [String(a.id), a]));
        const fired = new Set((data.fired || []).map(String));

        const all = load(KEYS.alerts).map((a) => byId.get(String(a.id)) || a);
        save(KEYS.alerts, all);

        if (fired.size) {
            const notifs = load(KEYS.notifs);
            const known = new Set(notifs.map((n) => String(n.alert_id)));
            for (const id of fired) {
                if (known.has(id)) continue;
                const a = byId.get(id);
                notifs.unshift({
                    id: newId(),
                    alert_id: a.id,
                    item_id: a.item_id,
                    market_hash_name: a.market_hash_name || null,
                    item_name: a.item_name,
                    condition: a.condition,
                    target_price: a.target_price,
                    triggered_price: a.triggered_price,
                    triggered_at: a.triggered_at,
                    created_at: a.created_at,
                });
            }
            save(KEYS.notifs, notifs.slice(0, 500));
            alertsChanged();
        }
        try { localStorage.setItem(KEYS.lastCheck, String(Date.now())); } catch { /* yok say */ }
        return { byId, fired };
    }

    async function checkActiveAlerts(force) {
        const active = load(KEYS.alerts).filter((a) => a.is_active);
        if (!active.length) return;
        let last = 0;
        try { last = Number(localStorage.getItem(KEYS.lastCheck) || 0); } catch { /* yok say */ }
        if (!force && Date.now() - last < CHECK_EVERY_MS) return;
        try { await evaluateAlerts(active); } catch { /* sunucu uyuyor olabilir */ }
    }

    function sortByCreated(list) {
        return list.slice().sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    }

    async function alertsList() {
        await checkActiveAlerts(true);
        return reply(sortByCreated(load(KEYS.alerts)));
    }

    async function alertCreate(init) {
        const body = readBody(init);
        const skin = skinOf(body);
        const target = Number(body.target_price);
        if (!["below", "above"].includes(body.condition)) return fail("Koşul below veya above olmalı.");
        if (!(target > 0)) return fail("Hedef fiyat sıfırdan büyük olmalı.");
        if (!skin) return fail("Skin bulunamadı.", 404);

        const alert = {
            id: newId(),
            ...skin,
            condition: body.condition,
            target_price: target,
            is_active: 1,
            created_at: nowIso(),
            triggered_at: null,
            triggered_price: null,
        };
        const all = load(KEYS.alerts);
        if (all.length >= 200) return fail("En fazla 200 alarm kurabilirsin.");
        all.push(alert);
        save(KEYS.alerts, all);
        alertsChanged();

        try {
            const { byId, fired } = await evaluateAlerts([alert]);
            const fresh = byId.get(String(alert.id));
            if (!fresh) {
                save(KEYS.alerts, load(KEYS.alerts).filter((a) => String(a.id) !== String(alert.id)));
                return fail("Skin bulunamadı.", 404);
            }
            return reply({ ...fresh, triggered_now: fired.has(String(alert.id)) });
        } catch {
            return reply(alert);   // fiyat sonra kontrol edilir
        }
    }

    function alertDelete(id) {
        const all = load(KEYS.alerts);
        const rest = all.filter((a) => String(a.id) !== String(id));
        if (rest.length === all.length) return fail("Alarm bulunamadı.", 404);
        save(KEYS.alerts, rest);
        alertsChanged();
        return reply({ success: true, message: "Fiyat alarmı silindi." });
    }

    // Tarih kutuları ziyaretçinin saatine göredir; kayıtlar ise UTC tutulur.
    function localDay(iso) {
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return String(iso || "").slice(0, 10);
        const two = (n) => String(n).padStart(2, "0");
        return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
    }

    async function notificationList(url) {
        await checkActiveAlerts(false);
        const limit = Math.min(500, Math.max(1, Number(url.searchParams.get("limit")) || 100));
        const start = url.searchParams.get("start_date");
        const end = url.searchParams.get("end_date");
        let list = load(KEYS.notifs);
        if (start) list = list.filter((n) => localDay(n.triggered_at) >= start);
        if (end) list = list.filter((n) => localDay(n.triggered_at) <= end);
        list = list
            .sort((a, b) => String(b.triggered_at).localeCompare(String(a.triggered_at)))
            .slice(0, limit);
        return reply({
            success: true,
            total: list.length,
            filters: { start_date: start, end_date: end },
            history: list,
        });
    }

    function notificationClear() {
        const count = load(KEYS.notifs).length;
        save(KEYS.notifs, []);
        return reply({ success: true, deleted_count: count, message: "Bildirim geçmişi temizlendi." });
    }

    // ---------- envanter ----------

    function inventoryRow(body, base = {}) {
        return {
            ...base,
            ...skinOf(body),
            quantity: Math.max(1, Math.floor(Number(body.quantity) || 1)),
            buy_price: Number(body.buy_price),
            buy_date: body.buy_date || null,
            note: String(body.note || "").trim().slice(0, 200) || null,
        };
    }

    async function inventoryList() {
        const entries = load(KEYS.inventory);
        try {
            return reply(await serverPost("/public/inventory/evaluate", { entries }));
        } catch {
            return fail("Sunucuya ulaşılamadı, biraz sonra tekrar dene.", 503);
        }
    }

    function inventorySave(init, id) {
        const body = readBody(init);
        if (!skinOf(body)) return fail("Skin bulunamadı.", 404);
        if (!(Number(body.buy_price) > 0)) return fail("Alış fiyatı sıfırdan büyük olmalı.");
        const all = load(KEYS.inventory);
        if (id == null) {
            if (all.length >= 200) return fail("En fazla 200 kayıt ekleyebilirsin.");
            const row = inventoryRow(body, { id: newId(), created_at: nowIso() });
            all.push(row);
            save(KEYS.inventory, all);
            return reply(row);
        }
        const index = all.findIndex((r) => String(r.id) === String(id));
        if (index < 0) return fail("Envanter kaydı bulunamadı.", 404);
        all[index] = inventoryRow(body, all[index]);
        save(KEYS.inventory, all);
        return reply(all[index]);
    }

    function inventoryDelete(id) {
        const all = load(KEYS.inventory);
        const rest = all.filter((r) => String(r.id) !== String(id));
        if (rest.length === all.length) return fail("Envanter kaydı bulunamadı.", 404);
        save(KEYS.inventory, rest);
        return reply({ success: true, message: "Envanter kaydı silindi." });
    }

    // ---------- yönlendirme ----------

    function route(method, url, init) {
        const path = url.pathname.replace(/\/+$/, "");
        let m;
        if (path === "/alerts") {
            if (method === "GET") return alertsList();
            if (method === "POST") return alertCreate(init);
        }
        if ((m = path.match(/^\/alerts\/([^/]+)$/)) && method === "DELETE") return alertDelete(m[1]);
        if (path === "/notification-history") {
            if (method === "GET") return notificationList(url);
            if (method === "DELETE") return notificationClear();
        }
        if (path === "/inventory") {
            if (method === "GET") return inventoryList();
            if (method === "POST") return inventorySave(init, null);
        }
        if ((m = path.match(/^\/inventory\/([^/]+)$/))) {
            if (method === "PUT") return inventorySave(init, m[1]);
            if (method === "DELETE") return inventoryDelete(m[1]);
        }
        return null;
    }

    window.fetch = function (input, init) {
        const rawUrl = typeof input === "string" ? input : input?.url;
        if (!rawUrl || !rawUrl.startsWith(apiBase + "/")) return realFetch(input, init);

        const method = String(init?.method || (typeof input === "object" && input.method) || "GET").toUpperCase();

        if (BROWSER_MODE) {
            try {
                const url = new URL(rawUrl);
                const local = route(method, url, init);
                if (local) return Promise.resolve(local);
            } catch { /* normal isteğe düş */ }
        }

        const token = adminToken();
        if (token && method !== "GET") {
            const headers = new Headers(init?.headers || (typeof input === "object" ? input.headers : undefined));
            headers.set("X-Admin-Token", token);
            init = { ...(init || {}), headers };
        }
        return realFetch(input, init);
    };

    // ---------- yedekle / geri yükle ----------
    // Tarayıcıdaki cs2... ayarlarının hepsi (favoriler, alarmlar, envanter,
    // filtreler, dil, tema). Yönetici ve hesap anahtarları yedeğe girmez.

    // Yedeğe girmeyen, yedekten de okunmayan kayıtlar: anahtarlar (hesap oturumu
    // dosyayı alan herkese hesabı açardı) ve cihaza özel durum.
    const NOT_IN_BACKUP = new Set([
        KEYS.admin, KEYS.mode, "cs2Account", "cs2SyncState", "cs2SyncMeta",
        "cs2PushEndpoint", "cs2PushKey", "cs2PushOff",
    ]);

    function exportAll() {
        const data = {};
        for (let i = 0; i < localStorage.length; i++) {
            const key = localStorage.key(i);
            if (key && /^cs2/i.test(key) && !NOT_IN_BACKUP.has(key)) data[key] = localStorage.getItem(key);
        }
        return { app: "cs2-market-analytics", version: 1, exported_at: nowIso(), data };
    }

    function importAll(payload) {
        if (!payload || payload.app !== "cs2-market-analytics" || !payload.data || typeof payload.data !== "object") {
            throw new Error("bad-file");
        }
        let count = 0;
        for (const [key, value] of Object.entries(payload.data)) {
            if (!/^cs2/i.test(key) || NOT_IN_BACKUP.has(key) || typeof value !== "string") continue;
            localStorage.setItem(key, value);
            count++;
        }
        alertsChanged();
        return count;
    }

    window.CS2Store = {
        browserMode: BROWSER_MODE,
        isAdmin: () => Boolean(adminToken()),
        exportAll,
        importAll,
    };
})();
