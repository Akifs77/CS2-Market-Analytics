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
        // Son görülen fiyatlar. "cs2" ile başlamaz: hesaba eşitlenmez, yoksa her fiyat
        // değişimi alarmı "değişmiş" gösterir ve başka cihazdaki düzenlemeyi ezerdi.
        prices: "spAlertPrices",
    };
    const CHECK_EVERY_MS = 60 * 1000;
    const PRICE_KEEP_MS = 60 * 60 * 1000;      // sunucuya ulaşılamazsa bundan eski fiyat gösterilmez
    // server/alert_store.py ile aynı sınırlar
    const MAX_ALERTS = 200;
    const MAX_NOTE = 80;
    const MAX_TARGET = 10000000;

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

    // Artan numara: aynı anda tetiklenen iki alarmın bildirimi aynı numarayı almasın.
    let lastId = 0;
    function newId() {
        lastId = Math.max(lastId + 1, Date.now() * 100 + Math.floor(Math.random() * 100));
        return lastId;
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

    const sameId = (a, b) => String(a) === String(b);
    const skinKey = (a) => (Number(a.item_id) > 0 ? "id:" + Number(a.item_id) : String(a.market_hash_name || ""));
    const isTriggered = (a) => Boolean(a.triggered_at) || a.triggered_price != null;
    const isActive = (a) => Boolean(a.is_active) && !isTriggered(a);
    const validTarget = (n) => Number.isFinite(n) && n > 0 && n <= MAX_TARGET;

    // Yedekten ya da eski sürümden gelen bozuk kayıt diğerlerini durdurmasın.
    function loadAlerts() {
        return load(KEYS.alerts).filter((a) => a && typeof a === "object" && a.id != null && skinKey(a)
            && ["below", "above"].includes(a.condition) && Number(a.target_price) > 0);
    }

    function loadPrices() {
        try {
            const value = JSON.parse(localStorage.getItem(KEYS.prices) || "{}");
            return value && typeof value === "object" && !Array.isArray(value) ? value : {};
        } catch { return {}; }
    }

    // Aynı içeriği yeniden yazmak gereksiz hesap eşitlemesi başlatır.
    function saveAlerts(list) {
        if (JSON.stringify(list) !== localStorage.getItem(KEYS.alerts)) save(KEYS.alerts, list);
    }

    // Kayıt -> sayfaya giden alarm (server/alert_store.py ile aynı alanlar).
    function alertView(a, prices = loadPrices()) {
        const seen = prices[skinKey(a)];
        const known = seen && Date.now() - seen.t < PRICE_KEEP_MS;
        return {
            id: a.id,
            item_id: a.item_id || null,
            market_hash_name: a.item_id ? null : a.market_hash_name || null,
            item_name: a.item_name || a.market_hash_name || null,
            condition: a.condition,
            target_price: Number(a.target_price),
            note: String(a.note || "").slice(0, MAX_NOTE * 2) || null,
            is_active: isActive(a) ? 1 : 0,
            created_at: a.created_at || null,
            triggered_at: a.triggered_at || null,
            triggered_price: a.triggered_price ?? null,
            current_price: known ? seen.p : null,
            price_stale: Boolean(known && seen.s),
            start_price: a.start_price ?? null,
        };
    }

    // Aynı alarmın aynı ayarla ikinci bildirimi geçmişe girmez (sekme + telefon bildirimi).
    const noticeKey = (n) => `${n.alert_id}|${n.condition}|${Number(n.target_price)}`;

    async function evaluateAlerts(list) {
        // Not sunucuya gönderilmez: hesap için gerekmez.
        const sent = new Map(list.filter((a) => validTarget(Number(a.target_price))).map((a) => [String(a.id), {
            id: a.id,
            item_id: a.item_id || null,
            market_hash_name: a.item_id ? null : a.market_hash_name,
            condition: a.condition,
            target_price: Number(a.target_price),
            is_active: isActive(a) ? 1 : 0,
        }]));
        if (!sent.size) return { byId: new Map(), fired: new Set() };
        const data = await serverPost("/public/alerts/evaluate", { alerts: [...sent.values()].slice(0, MAX_ALERTS) });
        const byId = new Map((data.alerts || []).map((a) => [String(a.id), a]));
        const wanted = new Set((data.fired || []).map(String));
        const fired = new Set();

        // İstek sürerken alarm silinmiş, düzenlenmiş ya da duraklatılmış olabilir:
        // kayıt yeniden okunur, yalnızca sunucunun hesapladıkları yazılır ve
        // tetiklenme ancak ayarlar hâlâ gönderilenle aynıysa geçerlidir.
        const all = loadAlerts();
        const prices = loadPrices();
        const now = Date.now();
        const notifs = load(KEYS.notifs);
        const known = new Set(notifs.map(noticeKey));
        for (const a of all) {
            const id = String(a.id);
            const fresh = byId.get(id);
            const asked = sent.get(id);
            // Eski sürüm fiyatı kaydın içinde tutuyordu.
            delete a.current_price;
            delete a.price_stale;
            if (!fresh) {
                if (asked) delete prices[skinKey(a)];      // skin artık listede yok
                continue;
            }
            a.item_name = fresh.item_name;
            if (fresh.current_price) prices[skinKey(a)] = { p: fresh.current_price, t: now, s: fresh.price_stale ? 1 : 0 };
            else delete prices[skinKey(a)];

            const same = isActive(a) && asked.is_active === 1
                && a.condition === asked.condition && Number(a.target_price) === asked.target_price;
            if (!wanted.has(id) || !same) continue;
            a.is_active = 0;
            a.triggered_at = fresh.triggered_at;
            a.triggered_price = fresh.triggered_price;
            fired.add(id);
            const notice = {
                id: newId(),
                alert_id: a.id,
                item_id: a.item_id || null,
                market_hash_name: a.market_hash_name || null,
                item_name: a.item_name,
                condition: a.condition,
                target_price: Number(a.target_price),
                triggered_price: a.triggered_price,
                triggered_at: a.triggered_at,
                created_at: a.created_at,
            };
            if (known.has(noticeKey(notice))) continue;
            known.add(noticeKey(notice));
            notifs.unshift(notice);
        }
        const used = new Set(all.map(skinKey));
        for (const key of Object.keys(prices)) if (!used.has(key)) delete prices[key];
        save(KEYS.prices, prices);
        saveAlerts(all);
        if (fired.size) {
            save(KEYS.notifs, notifs.slice(0, 500));
            alertsChanged();
            document.dispatchEvent(new CustomEvent("cs2:alerts-fired", { detail: { ids: [...fired] } }));
        }
        return { byId, fired };
    }

    // Bütün alarmlar sorulur (duraklatılan ve tetiklenenin de güncel fiyatı görünsün);
    // sunucu yalnızca aktif olanları tetikler. Aynı anda gelen çağrılar tek isteği paylaşır.
    let checking = null;

    async function checkAlerts(force) {
        const list = loadAlerts();
        if (!list.length || (!force && !list.some(isActive))) return;
        let last = 0;
        try { last = Number(localStorage.getItem(KEYS.lastCheck) || 0); } catch { /* yok say */ }
        if (!force && Date.now() - last < CHECK_EVERY_MS) return;
        const what = JSON.stringify(list);
        if (!checking || checking.what !== what) {
            // Önce yazılır: açık olan diğer sekmeler aynı dakikada bir daha sormasın.
            try { localStorage.setItem(KEYS.lastCheck, String(Date.now())); } catch { /* yok say */ }
            const job = { what };
            job.promise = evaluateAlerts(list).finally(() => { if (checking === job) checking = null; });
            checking = job;
        }
        try { await checking.promise; } catch { /* sunucu uyuyor olabilir */ }
    }

    function sortByCreated(list) {
        return list.slice().sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    }

    async function alertsList() {
        await checkAlerts(true);
        const prices = loadPrices();
        return reply(sortByCreated(loadAlerts()).map((a) => alertView(a, prices)));
    }

    // Gönderilen alanları denetler: { value } ya da { error }. note: null notu siler.
    function alertFields(body) {
        const value = {};
        if (body.condition != null) {
            if (!["below", "above"].includes(body.condition)) return { error: "Koşul below veya above olmalı." };
            value.condition = body.condition;
        }
        if (body.target_price != null) {
            const target = typeof body.target_price === "boolean" ? NaN : Number(body.target_price);
            if (target > MAX_TARGET) return { error: "Hedef fiyat çok büyük." };
            if (!validTarget(target)) return { error: "Hedef fiyat sıfırdan büyük olmalı." };
            value.target_price = target;
        }
        if (body.note !== undefined) {
            // Düz metindir; HTML'i sayfa kaçırır. Görünmez denetim karakterleri atılır.
            const note = String(body.note ?? "").replace(/[\p{C}\p{Z}\s]+/gu, " ").trim();
            if ([...note].length > MAX_NOTE) return { error: `Not en fazla ${MAX_NOTE} karakter olabilir.` };
            value.note = note || null;
        }
        if (body.is_active != null) {
            if (![0, 1, true, false].includes(body.is_active)) return { error: "Alarm durumu geçersiz." };
            value.is_active = body.is_active ? 1 : 0;
        }
        return { value };
    }

    function hasDuplicate(all, a) {
        return all.some((b) => !sameId(b.id, a.id) && isActive(b) && skinKey(b) === skinKey(a)
            && b.condition === a.condition && Number(b.target_price) === Number(a.target_price));
    }

    const DUPLICATE = "Bu alarm zaten kurulu: aynı skin, aynı koşul ve aynı hedef fiyat.";

    async function alertCreate(init) {
        const body = readBody(init);
        const skin = skinOf(body);
        const { value, error } = alertFields({ ...body, is_active: null });
        if (error) return fail(error);
        if (!value.condition) return fail("Koşul below veya above olmalı.");
        if (!value.target_price) return fail("Hedef fiyat sıfırdan büyük olmalı.");
        if (!skin) return fail("Skin bulunamadı.", 404);

        const alert = {
            id: newId(),
            ...skin,
            condition: value.condition,
            target_price: value.target_price,
            note: value.note || null,
            is_active: 1,
            created_at: nowIso(),
            triggered_at: null,
            triggered_price: null,
            start_price: null,
        };
        const all = loadAlerts();
        if (hasDuplicate(all, alert)) return fail(DUPLICATE, 409);
        if (all.length >= MAX_ALERTS) return fail(`En fazla ${MAX_ALERTS} alarm kurabilirsin.`);
        all.push(alert);
        saveAlerts(all);
        if (!loadAlerts().some((a) => sameId(a.id, alert.id))) {
            return fail("Tarayıcının kayıt alanı dolu, alarm kaydedilemedi.", 507);
        }
        alertsChanged();

        try {
            const { byId, fired } = await evaluateAlerts([alert]);
            const fresh = byId.get(String(alert.id));
            if (!fresh) {
                saveAlerts(loadAlerts().filter((a) => !sameId(a.id, alert.id)));
                alertsChanged();
                return fail("Skin bulunamadı.", 404);
            }
            const now = loadAlerts();
            const saved = now.find((a) => sameId(a.id, alert.id));
            if (saved && fresh.current_price) {
                saved.start_price = fresh.current_price;
                saveAlerts(now);
            }
            return reply({ ...alertView(saved || alert), triggered_now: fired.has(String(alert.id)) });
        } catch {
            return reply({ ...alertView(alert), triggered_now: false });   // fiyat sonra kontrol edilir
        }
    }

    async function alertUpdate(id, init) {
        const { value, error } = alertFields(readBody(init));
        if (error) return fail(error);
        if (!Object.keys(value).length) return fail("Değiştirilecek bir alan gönderilmedi.");
        const all = loadAlerts();
        const alert = all.find((a) => sameId(a.id, id));
        if (!alert) return fail("Alarm bulunamadı.", 404);
        if (isTriggered(alert)) return fail("Tetiklenmiş alarm değiştirilemez; yeniden kurabilirsin.", 409);
        const next = { ...alert, ...value };
        if (isActive(next) && hasDuplicate(all, next)) return fail(DUPLICATE, 409);
        // updated_at: iki cihazda değişen alarmda hangisinin yeni olduğunu gösterir (hesap.js).
        Object.assign(alert, value, { updated_at: nowIso() });
        saveAlerts(all);
        alertsChanged();
        let fired = new Set();
        try { ({ fired } = await evaluateAlerts([alert])); } catch { /* fiyat sonra kontrol edilir */ }
        const saved = loadAlerts().find((a) => sameId(a.id, id)) || alert;
        return reply({ ...alertView(saved), triggered_now: fired.has(String(alert.id)) });
    }

    // Tetiklenen alarmın yerine YENİ numaralı alarm: geçmiş ve bildirimler karışmaz.
    async function alertRearm(id, init) {
        const { condition, target_price } = readBody(init);
        const { value, error } = alertFields({ condition, target_price });
        if (error) return fail(error);

        const plan = (all) => {
            const old = all.find((a) => sameId(a.id, id));
            if (!old) return { bad: fail("Alarm bulunamadı.", 404) };
            if (!isTriggered(old)) return { bad: fail("Bu alarm henüz tetiklenmedi, yeniden kurmaya gerek yok.", 409) };
            const alert = {
                id: newId(),
                item_id: old.item_id || null,
                market_hash_name: old.item_id ? null : old.market_hash_name,
                item_name: old.item_name,
                condition: value.condition || old.condition,
                target_price: value.target_price || Number(old.target_price),
                note: old.note || null,
                is_active: 1,
                created_at: nowIso(),
                triggered_at: null,
                triggered_price: null,
                start_price: null,
            };
            return hasDuplicate(all, alert) ? { bad: fail(DUPLICATE, 409) } : { alert };
        };

        const first = plan(loadAlerts());
        if (first.bad) return first.bad;
        let seen;
        try {
            const { id: tempId, item_id, market_hash_name, condition: c, target_price: t } = first.alert;
            const data = await serverPost("/public/alerts/evaluate", {
                alerts: [{ id: tempId, item_id, market_hash_name, condition: c, target_price: t, is_active: 0 }] });
            seen = (data.alerts || [])[0];
        } catch {
            return fail("Sunucuya ulaşılamadı, biraz sonra tekrar dene.", 503);   // hedef geçilmiş mi bilinmiyor
        }
        if (!seen) return fail("Skin bulunamadı.", 404);
        const price = seen.current_price;
        const { condition: c, target_price: t } = first.alert;
        if (price && (c === "below" ? price <= t : price >= t)) {
            return fail("Fiyat bu hedefe zaten ulaşmış. Yeniden kurmak için hedefi değiştir.", 409);
        }

        // İstek sürerken başka sekme aynı alarmı kurmuş ya da silmiş olabilir.
        const all = loadAlerts();
        const again = plan(all);
        if (again.bad) return again.bad;
        const alert = { ...again.alert, item_name: seen.item_name, start_price: price || null };
        const rest = all.filter((a) => !sameId(a.id, id));
        rest.push(alert);
        if (price) {
            const prices = loadPrices();
            prices[skinKey(alert)] = { p: price, t: Date.now(), s: seen.price_stale ? 1 : 0 };
            save(KEYS.prices, prices);
        }
        saveAlerts(rest);
        alertsChanged();
        return reply({ ...alertView(alert), triggered_now: false });
    }

    function alertDelete(id) {
        const all = loadAlerts();
        const rest = all.filter((a) => !sameId(a.id, id));
        if (rest.length === all.length) return fail("Alarm bulunamadı.", 404);
        saveAlerts(rest);
        alertsChanged();
        return reply({ success: true, message: "Fiyat alarmı silindi." });
    }

    function alertsDelete(url) {
        if (url.searchParams.get("state") !== "triggered") return fail("Yalnızca tetiklenmiş alarmlar toplu silinebilir.");
        const all = loadAlerts();
        const rest = all.filter((a) => !isTriggered(a));
        if (rest.length !== all.length) {
            saveAlerts(rest);
            alertsChanged();
        }
        return reply({ success: true, deleted_count: all.length - rest.length });
    }

    // Tarih kutuları ziyaretçinin saatine göredir; kayıtlar ise UTC tutulur.
    function localDay(iso) {
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return String(iso || "").slice(0, 10);
        const two = (n) => String(n).padStart(2, "0");
        return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
    }

    async function notificationList(url) {
        await checkAlerts(false);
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
            if (method === "DELETE") return alertsDelete(url);
        }
        if ((m = path.match(/^\/alerts\/([^/]+)$/))) {
            if (method === "DELETE") return alertDelete(m[1]);
            if (method === "PATCH") return alertUpdate(m[1], init);
        }
        if ((m = path.match(/^\/alerts\/([^/]+)\/rearm$/)) && method === "POST") return alertRearm(m[1], init);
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

    // Başka sekmede değişen alarmlar bu sekmede de yenilensin (alerts-changed değil:
    // değişikliği yapan sekme sunucuya zaten bildirdi).
    if (BROWSER_MODE) {
        window.addEventListener?.("storage", (event) => {
            if (event.key !== KEYS.alerts) return;
            document.dispatchEvent(new CustomEvent("cs2:alerts-updated", { detail: { source: "tab" } }));
        });
    }

    window.CS2Store = {
        browserMode: BROWSER_MODE,
        isAdmin: () => Boolean(adminToken()),
        exportAll,
        importAll,
    };
})();
