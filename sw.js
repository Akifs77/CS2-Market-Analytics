/* =========================================================
   SKINPULSE - SERVİS ÇALIŞANI (Service Worker)

   - Uygulama kabuğunu önbelleğe alır: site telefona/bilgisayara
     "uygulama" olarak yüklenebilir ve internet yokken son görülen
     sayfalar ve fiyatlar açılır.
   - Fiyat alarmı bildirimlerini (Web Push) uygulama kapalıyken de
     gösterir; bildirime dokununca ilgili skin sayfası açılır.

   Önbellek kuralları:
     sayfalar (HTML)      önce ağ, yoksa önbellek, o da yoksa offline.html
     ?v=... dosyaları     önce önbellek (içerik adresle birlikte değişir)
     diğer .js/.css/görsel önbellekten hemen + arkada tazele
     API (GET, JSON)      önce ağ, yoksa AYNI adresin son kayıtlı cevabı
                          (sorgu asla yok sayılmaz: ?name= başka skinin fiyatıdır)
     POST, AI sohbeti, bildirim, Steam envanteri: asla önbelleğe alınmaz
========================================================= */

const VERSION = "sp-pwa-8";
const SHELL = `${VERSION}-shell`;
const STATIC = `${VERSION}-static`;
const API = `${VERSION}-api`;
const EXT = `${VERSION}-ext`;

const SHELL_URLS = [
    "/",
    "/market.html",
    "/item.html",
    "/offline.html",
    "/manifest.webmanifest",
    "/favicon.svg",
    "/images/pwa/icon-192.png",
    "/images/pwa/badge-96.png",
];

const STATIC_RE = /\.(?:js|css|png|jpe?g|webp|svg|ico|webmanifest|woff2?)$/i;
const NO_CACHE_RE = /^\/(?:assistant|push|public|pros\/inventory|alerts|inventory|notification-history|healthz|site-info|account|bot)(?:\/|$)/;
// Dışarıdan sadece CORS'lu (boyutu belli) dosyalar: Chart.js ve yazı tipleri.
const EXT_HOSTS = ["cdn.jsdelivr.net", "fonts.googleapis.com", "fonts.gstatic.com"];

const LIMITS = { [STATIC]: 160, [API]: 120, [EXT]: 30, [SHELL]: 40 };

// ---------- kurulum ----------

self.addEventListener("install", (event) => {
    event.waitUntil((async () => {
        const cache = await caches.open(SHELL);
        await Promise.all(SHELL_URLS.map((url) =>
            cache.add(new Request(url, { cache: "reload" })).catch(() => null)));
        // Piyasa sayfasının kullandığı dosyaları da şimdiden al (ilk çevrimdışı açılış için).
        try {
            const page = await cache.match("/market.html");
            if (page) {
                const html = await page.clone().text();
                const assets = new Set();
                const re = /\s(?:src|href)="\/?((?:images\/)?[A-Za-z0-9_.\-]+\.(?:js|css|png|svg|webp)(?:\?v=[a-f0-9]+)?)"/g;
                let m;
                while ((m = re.exec(html))) assets.add("/" + m[1]);
                // Birleştirilmiş stil ve betik paketleri (sp-bundle.css|js?v=...&f=...)
                const bundleRe = /(?:href|src)="(\/sp-bundle\.(?:css|js)\?[^"]+)"/g;
                while ((m = bundleRe.exec(html))) assets.add(m[1].replace(/&amp;/g, "&"));
                const staticCache = await caches.open(STATIC);
                await Promise.all([...assets].slice(0, 80).map((url) =>
                    staticCache.add(url).catch(() => null)));
            }
        } catch { /* önemli değil, ilk kullanımda dolar */ }
        await self.skipWaiting();
    })());
});

self.addEventListener("activate", (event) => {
    event.waitUntil((async () => {
        const keys = await caches.keys();
        await Promise.all(keys
            .filter((key) => key.startsWith("sp-") && !key.startsWith(VERSION + "-"))
            .map((key) => caches.delete(key)));
        if (self.registration.navigationPreload) {
            try { await self.registration.navigationPreload.enable(); } catch { /* yok */ }
        }
        await self.clients.claim();
    })());
});

self.addEventListener("message", (event) => {
    if (event.data === "skipWaiting") self.skipWaiting();
});

// ---------- yardımcılar ----------

async function trim(name) {
    const limit = LIMITS[name];
    if (!limit) return;
    const cache = await caches.open(name);
    const keys = await cache.keys();
    // Temel sayfalar (offline.html dahil) en eskiler olsa da silinmez.
    const old = keys.filter((key) => {
        const url = new URL(key.url);
        return name !== SHELL || url.search || !SHELL_URLS.includes(url.pathname);
    });
    for (let i = 0; i < Math.min(keys.length - limit, old.length); i++) await cache.delete(old[i]);
}

async function put(name, request, response) {
    if (!response || !response.ok || response.type === "opaque") return;
    if (/no-store/i.test(response.headers.get("Cache-Control") || "")) return;
    try {
        const cache = await caches.open(name);
        await cache.put(request, response);
        trim(name);
    } catch { /* kota dolu */ }
}

async function networkFirst(request, cacheName, event) {
    try {
        const preload = event && event.preloadResponse ? await event.preloadResponse : null;
        const response = preload || await fetch(request);
        if (response && response.ok) put(cacheName, request, response.clone());
        return response;
    } catch (error) {
        const cached = await caches.match(request, { cacheName });
        if (cached) return cached;
        throw error;
    }
}

async function cacheFirst(request, cacheName) {
    const cached = await caches.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    put(cacheName, request, response.clone());
    return response;
}

async function staleWhileRevalidate(request, cacheName, event) {
    const cached = await caches.match(request);
    const refresh = fetch(request).then((response) => {
        put(cacheName, request, response.clone());
        return response;
    });
    if (cached) {
        event.waitUntil(refresh.catch(() => null));
        return cached;
    }
    return refresh;
}

async function pageResponse(event) {
    const request = event.request;
    try {
        return await networkFirst(request, SHELL, event);
    } catch {
        const url = new URL(request.url);
        // Tam adres yoksa sayfanın sorgusuz hali: item.html?id=5 için ?id=3'ün
        // başlığı ve resmi gösterilmesin. /skin/... gibi sayfalarda çevrimdışı ekranı.
        const fallback = await caches.match(url.pathname, { cacheName: SHELL })
            || await caches.match("/offline.html", { cacheName: SHELL });
        return fallback || new Response("Çevrimdışı / Offline", {
            status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
}

// ---------- istekler ----------

self.addEventListener("fetch", (event) => {
    const request = event.request;
    if (request.method !== "GET") return;
    const url = new URL(request.url);

    if (url.origin !== self.location.origin) {
        if (EXT_HOSTS.includes(url.hostname) && request.mode === "cors") {
            event.respondWith(staleWhileRevalidate(request, EXT, event));
        }
        return;
    }

    if (url.pathname === "/sw.js" || NO_CACHE_RE.test(url.pathname)) return;

    if (request.mode === "navigate") {
        event.respondWith(pageResponse(event));
        return;
    }

    if (STATIC_RE.test(url.pathname)) {
        event.respondWith(url.searchParams.has("v")
            ? cacheFirst(request, STATIC)
            : staleWhileRevalidate(request, STATIC, event));
        return;
    }

    // Kimlikli istekler kişiye özeldir, saklanmaz.
    if (request.headers.has("Authorization") || request.headers.has("X-Admin-Token")) return;

    // API: önce ağ (güncel fiyat), çevrimdışıyken aynı adresin son kayıtlı cevabı.
    event.respondWith(networkFirst(request, API).catch(() => new Response(
        JSON.stringify({ detail: "Çevrimdışısın. / You are offline.", offline: true }),
        { status: 503, headers: { "Content-Type": "application/json" } })));
});

// ---------- anlık bildirimler ----------

self.addEventListener("push", (event) => {
    let data = {};
    try { data = event.data ? event.data.json() : {}; } catch {
        data = { body: event.data ? event.data.text() : "" };
    }
    const title = data.title || "SkinPulse";
    const options = {
        body: data.body || "",
        tag: data.tag || "skinpulse",
        icon: "/images/pwa/icon-192.png",
        badge: "/images/pwa/badge-96.png",
        lang: data.lang || undefined,
        timestamp: Date.now(),
        data: { url: data.url || "/market.html", kind: data.kind || "", alert: data.alert || null },
        actions: data.kind === "alert" ? [{ action: "open", title: data.lang === "en" ? "Open skin" : "Skine git" }] : [],
    };
    event.waitUntil((async () => {
        // Aynı bildirim ekranda duruyorsa (yinelenen gönderim) sessizce yenilenir.
        const shown = await self.registration.getNotifications({ tag: options.tag }).catch(() => []);
        options.renotify = shown.length === 0;
        await self.registration.showNotification(title, options);
        // Açık sekme varsa alarm listesini hemen güncellesin.
        const list = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        list.forEach((client) => client.postMessage({ type: "sp-push", data }));
    })());
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    let target = new URL("/market.html", self.location.origin);
    try {
        const url = new URL(event.notification.data.url, self.location.origin);
        if (url.origin === self.location.origin) target = url;      // yalnızca bu site açılır
    } catch { /* adres yok ya da bozuk */ }
    target = target.href;
    event.waitUntil((async () => {
        const list = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        for (const client of list) {
            if (client.url === target && "focus" in client) return client.focus();
        }
        for (const client of list) {
            if (new URL(client.url).origin === self.location.origin && "navigate" in client) {
                try {
                    await client.focus();
                    return await client.navigate(target);
                } catch { /* başka sekmeye geç */ }
            }
        }
        return self.clients.openWindow(target);
    })());
});

// Tarayıcı aboneliği yenilerse (anahtar süresi dolması vb.) sunucuya taşı.
self.addEventListener("pushsubscriptionchange", (event) => {
    event.waitUntil((async () => {
        try {
            const config = await (await fetch("/push/config")).json();
            if (!config.enabled) return;
            const key = Uint8Array.from(atob(config.public_key.replace(/-/g, "+").replace(/_/g, "/")
                + "=".repeat((4 - config.public_key.length % 4) % 4)), (c) => c.charCodeAt(0));
            const sub = await self.registration.pushManager.subscribe({
                userVisibleOnly: true, applicationServerKey: key });
            await fetch("/push/sync", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    subscription: sub.toJSON(),
                    old_endpoint: event.oldSubscription ? event.oldSubscription.endpoint : null,
                }),
            });
        } catch { /* site bir sonraki açılışta yeniden abone olur */ }
    })());
});
