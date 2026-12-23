/* =========================================================
   SKINPULSE - UYGULAMA (PWA) + TELEFON BİLDİRİMLERİ
   Tüm sayfalarda <head> içinde "defer" ile yüklenir (diğer
   betiklerden sonra çalışır). Kaldırmak için <script src="pwa.js">,
   <link rel="manifest"> ve pwa.css satırlarını silmek yeterli.

   1) sw.js'i kaydeder: site ana ekrana uygulama olarak eklenebilir,
      internet yokken son görülen sayfalar açılır.
   2) "Uygulamayı yükle" düğmesi: Android/Chrome/Edge'de tek dokunuş,
      iPhone'da "Paylaş > Ana Ekrana Ekle" anlatımı.
   3) Bildirim izni verilince tarayıcıyı Web Push'a abone eder ve aktif
      fiyat alarmlarını sunucuya bildirir: alarm, uygulama/sekme
      kapalıyken de telefona bildirim olarak düşer (server/push.py).
   4) Android'de sayfa içi "new Notification" çalışmaz; o zaman bildirim
      servis çalışanı üzerinden gösterilir.
   iPhone uygulamasının içinde (window.SP_NATIVE) hiçbiri çalışmaz:
   yükleme önerisi, servis çalışanı ve Web Push yalnızca web içindir.
========================================================= */

(function () {
    "use strict";

    const LS = {
        dismiss: "cs2PwaDismissUntil",
        // "cs2" ile başlamaz: hesap senkronu eskiden cs2PushEndpoint'i başka cihaza
        // taşıyordu, o cihaz abone olurken ilk cihazın bildirimlerini siliyordu.
        endpoint: "spPushEndpoint",
        key: "cs2PushKey",
        off: "cs2PushOff",
        alerts: "cs2PubAlerts",
        notifs: "cs2PubNotifications",
    };

    const NATIVE = window.SP_NATIVE === true;

    const lang = () => (window.I18N && I18N.lang === "en") || document.documentElement.lang === "en" ? "en" : "tr";
    const TXT = {
        install: ["Uygulamayı yükle", "Install app"],
        installTitle: ["SkinPulse'ı telefonuna/bilgisayarına uygulama olarak ekle", "Add SkinPulse to your phone or computer as an app"],
        iosTitle: ["iPhone'a uygulama olarak ekle", "Add to iPhone home screen"],
        iosSteps: [
            "1. Safari'de alttaki <b>Paylaş</b> düğmesine dokun (kare ve yukarı ok).<br>2. <b>Ana Ekrana Ekle</b>'yi seç.<br>3. Sağ üstte <b>Ekle</b>'ye dokun.<br><br>Uygulamayı ana ekrandan açınca fiyat alarmı bildirimlerini de açabilirsin (iOS 16.4 ve sonrası).",
            "1. In Safari tap the <b>Share</b> button (square with an up arrow).<br>2. Choose <b>Add to Home Screen</b>.<br>3. Tap <b>Add</b>.<br><br>Open the app from your home screen to turn on price alert notifications (iOS 16.4+).",
        ],
        iosOther: ["iPhone'da yüklemek için sayfayı Safari'de aç.", "To install on iPhone, open this page in Safari."],
        close: ["Kapat", "Close"],
        later: ["Şimdi değil", "Not now"],
        barText: ["Ana ekrana ekle, alarm bildirimi al", "Add to home screen, get price alerts"],
        installed: ["SkinPulse yüklendi. Ana ekrandan açabilirsin.", "SkinPulse installed. Open it from your home screen."],
        pushOn: ["Telefon bildirimleri açık: alarm tetiklenince uygulama kapalıyken de haber verilecek.", "Push notifications on: you'll be notified even when the app is closed."],
        pushFail: ["Anlık bildirim aboneliği yapılamadı. Bildirimler sadece sayfa açıkken gelecek.", "Push subscription failed. Alerts will only show while the page is open."],
        pushIos: ["iPhone'da uygulama kapalıyken bildirim için önce siteyi Ana Ekrana ekle ve oradan aç.", "On iPhone, add the site to your Home Screen and open it from there to get notifications when closed."],
        update: ["Yeni sürüm hazır.", "A new version is ready."],
        reload: ["Yenile", "Reload"],
        offline: ["Çevrimdışısın: son kaydedilen veriler gösteriliyor.", "You're offline: showing the last saved data."],
        offlineApp: ["İnternet bağlantın yok.", "You're offline."],
        online: ["Bağlantı geri geldi.", "Back online."],
    };
    const T = (key) => TXT[key][lang() === "en" ? 1 : 0];

    const supportsSW = !NATIVE && "serviceWorker" in navigator && (window.isSecureContext || location.hostname === "localhost");
    const ua = navigator.userAgent || "";
    const isIOS = /iphone|ipad|ipod/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const isIOSSafari = isIOS && /safari/i.test(ua) && !/crios|fxios|edgios|opios|opt\//i.test(ua);
    const standalone = () => window.matchMedia("(display-mode: standalone)").matches
        || window.matchMedia("(display-mode: window-controls-overlay)").matches
        || navigator.standalone === true;

    if (standalone()) document.documentElement.classList.add("sp-standalone");

    function toast(message, type = "info", timeout = 7000) {
        if (typeof window.cs2Toast === "function") return window.cs2Toast(message, type, timeout);
        const box = document.createElement("div");
        box.className = "sp-pwa-toast";
        box.setAttribute("role", "status");
        box.innerHTML = message;
        document.body.appendChild(box);
        setTimeout(() => box.remove(), timeout);
    }

    function store(key, value) {
        try {
            if (value === null) localStorage.removeItem(key);
            else localStorage.setItem(key, value);
        } catch { /* gizli sekme */ }
    }

    function read(key) {
        try { return localStorage.getItem(key); } catch { return null; }
    }

    // ---------- 1) servis çalışanı ----------

    let registration = null;
    const ready = supportsSW
        ? navigator.serviceWorker.register("/sw.js", { scope: "/" }).then((reg) => {
            registration = reg;
            watchUpdates(reg);
            return navigator.serviceWorker.ready;
        }).catch((error) => {
            console.warn("Servis çalışanı kaydedilemedi:", error);
            return null;
        })
        : Promise.resolve(null);

    function watchUpdates(reg) {
        // Yeni sürüm yüklendiyse ve sayfa eski sürümle açıksa: "Yenile" önerisi.
        reg.addEventListener("updatefound", () => {
            const worker = reg.installing;
            if (!worker) return;
            worker.addEventListener("statechange", () => {
                if (worker.state === "installed" && navigator.serviceWorker.controller && standalone()) {
                    toast(`${T("update")} <a href="#" class="sp-pwa-reload">${T("reload")}</a>`, "info", 15000);
                    document.querySelectorAll(".sp-pwa-reload").forEach((a) =>
                        a.addEventListener("click", (e) => { e.preventDefault(); location.reload(); }));
                }
            });
        });
    }

    // ---------- 2) yükleme düğmesi ----------

    let deferredPrompt = null;

    function dismissed() {
        return Number(read(LS.dismiss) || 0) > Date.now();
    }

    function canOfferInstall() {
        return !NATIVE && !standalone() && (deferredPrompt || isIOS);
    }

    function headerButton() {
        if (!canOfferInstall()) return;
        const tools = document.getElementById("headerTools") || document.querySelector(".i-nav .i-actions, .i-nav-actions");
        if (!tools || document.getElementById("spInstallBtn")) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "spInstallBtn";
        btn.className = "x-tool-btn sp-install-btn";
        btn.setAttribute("data-no-i18n", "");
        btn.title = T("installTitle");
        btn.setAttribute("aria-label", T("install"));
        btn.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M12 3v11m0 0-4-4m4 4 4-4M5 17v2a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-2" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg><span>${T("install")}</span>`;
        btn.addEventListener("click", install);
        tools.insertBefore(btn, tools.firstChild);
    }

    // Şerit ilk gelişte değil, siteye başka bir gün dönene gösterilir (üst menüdeki düğme hep durur).
    const returningVisitor = (() => {
        const today = new Date().toDateString();
        const [last, days] = String(read("spVisitDays") || "").split("|");
        const count = last === today ? Number(days) || 1 : (Number(days) || 0) + 1;
        if (last !== today) store("spVisitDays", `${today}|${count}`);
        return count >= 2;
    })();

    function windowOpen() {
        return [...document.querySelectorAll('[role="dialog"], [aria-modal="true"]')]
            .some((el) => el.getClientRects().length && getComputedStyle(el).visibility !== "hidden");
    }

    function banner() {
        if (!returningVisitor) return;
        if (windowOpen()) { setTimeout(banner, 20000); return; }   // açık pencerenin üstüne binme
        if (!canOfferInstall() || dismissed() || document.getElementById("spInstallBar")) return;
        if (isIOS && !isIOSSafari) return;             // iPhone'da sadece Safari yükleyebilir
        const bar = document.createElement("div");
        bar.id = "spInstallBar";
        bar.className = "sp-install-bar";
        bar.setAttribute("data-no-i18n", "");
        bar.setAttribute("role", "dialog");
        bar.setAttribute("aria-label", T("install"));
        bar.innerHTML = `
            <img src="/images/pwa/icon-192.png" alt="" width="40" height="40">
            <div class="sp-install-text"><b>SkinPulse</b><span>${T("barText")}</span></div>
            <button type="button" class="sp-install-go">${T("install")}</button>
            <button type="button" class="sp-install-x" aria-label="${T("later")}">×</button>`;
        bar.querySelector(".sp-install-go").addEventListener("click", install);
        bar.querySelector(".sp-install-x").addEventListener("click", () => {
            store(LS.dismiss, String(Date.now() + 14 * 864e5));   // 2 hafta sorma
            removeBar();
        });
        document.body.appendChild(bar);
        document.documentElement.classList.add("sp-install-open");
        requestAnimationFrame(() => bar.classList.add("show"));
    }

    function removeBar() {
        document.getElementById("spInstallBar")?.remove();
        document.documentElement.classList.remove("sp-install-open");
    }

    function removeInstallUi() {
        removeBar();
        document.getElementById("spInstallBtn")?.remove();
    }

    async function install() {
        if (NATIVE) return;
        if (deferredPrompt) {
            const prompt = deferredPrompt;
            deferredPrompt = null;
            prompt.prompt();
            try {
                const choice = await prompt.userChoice;
                if (choice && choice.outcome === "accepted") removeInstallUi();
                window.spTrack?.(choice && choice.outcome === "accepted" ? "pwa-install" : "pwa-install-cancel");
            } catch { /* yok say */ }
            return;
        }
        if (isIOS) iosHelp();
    }

    function iosHelp() {
        document.getElementById("spIosHelp")?.remove();
        const box = document.createElement("div");
        box.id = "spIosHelp";
        box.className = "sp-ios-help";
        box.setAttribute("data-no-i18n", "");
        box.setAttribute("role", "dialog");
        box.innerHTML = `
            <div class="sp-ios-card">
                <b>${T("iosTitle")}</b>
                <p>${isIOSSafari ? T("iosSteps") : T("iosOther")}</p>
                <button type="button">${T("close")}</button>
            </div>`;
        box.addEventListener("click", (e) => {
            if (e.target === box || e.target.tagName === "BUTTON") box.remove();
        });
        document.body.appendChild(box);
    }

    window.addEventListener("beforeinstallprompt", (event) => {
        event.preventDefault();
        deferredPrompt = event;
        headerButton();
        setTimeout(banner, 4000);
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        removeInstallUi();
        toast(T("installed"), "success");
        window.spTrack?.("pwa-installed");
    });

    // ---------- 3) anlık bildirim (Web Push) ----------

    const browserMode = () => Boolean(window.CS2Store ? window.CS2Store.browserMode : true);
    const pushSupported = () => supportsSW && "PushManager" in window && "Notification" in window;

    function apiUrl(path) {
        const base = (typeof API_URL === "string" && API_URL) ? API_URL : location.origin;
        return base.replace(/\/+$/, "") + path;
    }

    function keyBytes(b64) {
        const s = b64.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - b64.length % 4) % 4);
        return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
    }

    function activeAlerts() {
        try {
            const list = JSON.parse(read(LS.alerts) || "[]");
            return Array.isArray(list) ? list.slice(0, 200).map((a) => ({
                id: a.id, item_id: Number(a.item_id) || null, market_hash_name: a.market_hash_name || null,
                condition: a.condition,
                target_price: Number(a.target_price),
                is_active: a.is_active && !a.triggered_at ? 1 : 0,
                paused: !a.is_active && !a.triggered_at && a.triggered_price == null,
            })).filter((a) => (a.item_id > 0 || a.market_hash_name) && a.target_price > 0) : [];
        } catch { return []; }
    }

    let config = null;
    async function pushConfig() {
        if (config) return config;
        const response = await fetch(apiUrl("/push/config"));
        config = response.ok ? await response.json() : { enabled: false };
        return config;
    }

    async function subscription(create) {
        const reg = await ready;
        if (!reg || !reg.pushManager) return null;
        const cfg = await pushConfig();
        if (!cfg.enabled) return null;
        let sub = await reg.pushManager.getSubscription();
        // Sunucu anahtarı değiştiyse (yeniden kurulum) eski aboneliği yenile.
        if (sub && read(LS.key) && read(LS.key) !== cfg.public_key) {
            try { await sub.unsubscribe(); } catch { /* yok say */ }
            sub = null;
        }
        if (!sub && create) {
            sub = await reg.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: keyBytes(cfg.public_key),
            });
        }
        if (sub) store(LS.key, cfg.public_key);
        return sub;
    }

    let syncTimer = null;
    let syncing = null;

    // Sekmeler sırayla eşitler: eski listeyi taşıyan istek yenisinden sonra varmasın.
    const inTurn = (work) => navigator.locks ? navigator.locks.request("sp-push-sync", work) : work();

    async function sync() {
        if (!pushSupported() || Notification.permission !== "granted" || read(LS.off) === "1") return null;
        if (syncing) {
            // Süren istek eski listeyle gitmiş olabilir: bitince bir kez daha.
            syncing.again = true;
            return syncing.promise;
        }
        const job = { again: false };
        syncing = job;
        job.promise = inTurn(async () => {
            const sub = await subscription(true);
            if (!sub) return null;
            const json = sub.toJSON();
            const previous = read(LS.endpoint);
            const body = {
                subscription: { endpoint: json.endpoint, keys: json.keys },
                mode: browserMode() ? "browser" : "server",
                lang: lang(),
                old_endpoint: previous && previous !== json.endpoint ? previous : null,
            };
            if (browserMode()) body.alerts = activeAlerts();
            const response = await fetch(apiUrl("/push/sync"), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            if (!response.ok) throw new Error("push sync " + response.status);
            const data = await response.json();
            store(LS.endpoint, json.endpoint);
            if (data.fired && data.fired.length) applyFired(data.fired);
            return data;
        }).finally(() => {
            syncing = null;
            if (job.again) syncSoon(300);
        });
        return job.promise;
    }

    function syncSoon(delay = 1500) {
        clearTimeout(syncTimer);
        syncTimer = setTimeout(() => sync().catch((e) => console.warn("Bildirim eşitleme:", e)), delay);
    }

    // Sunucunun uygulama kapalıyken tetiklediği alarmları tarayıcıya işle.
    function applyFired(list) {
        if (!browserMode()) return;
        let alerts, notifs;
        try {
            alerts = JSON.parse(read(LS.alerts) || "[]");
            notifs = JSON.parse(read(LS.notifs) || "[]");
        } catch { return; }
        if (!Array.isArray(alerts) || !Array.isArray(notifs)) return;
        const keyOf = (n) => `${n.alert_id}|${n.condition}|${Number(n.target_price)}`;
        const known = new Set(notifs.map(keyOf));
        let nextId = Math.max(Date.now() * 100, ...notifs.map((n) => Number(n.id) || 0));
        let changed = false;
        for (const entry of list) {
            const id = String(entry.alert_id);
            const alert = alerts.find((a) => a && String(a.id) === id);
            // Bu arada düzenlenen ya da duraklatılan alarm tetiklenmiş sayılmaz.
            if (alert && alert.is_active && !alert.triggered_at && alert.condition === entry.condition
                && Number(alert.target_price) === Number(entry.target_price)) {
                alert.is_active = 0;
                alert.triggered_at = entry.triggered_at;
                alert.triggered_price = entry.triggered_price;
                changed = true;
            }
            if (!known.has(keyOf(entry))) {
                notifs.unshift({
                    id: ++nextId,
                    alert_id: alert ? alert.id : entry.alert_id,
                    item_id: entry.item_id,
                    market_hash_name: entry.market_hash_name || null,
                    item_name: entry.item_name,
                    condition: entry.condition,
                    target_price: entry.target_price,
                    triggered_price: entry.triggered_price,
                    triggered_at: entry.triggered_at,
                    created_at: alert ? alert.created_at : entry.triggered_at,
                    // Telefona ulaştıysa sayfa aynı bildirimi bir daha göstermesin.
                    via: entry.sent ? "push" : "sync",
                });
                known.add(keyOf(entry));
                changed = true;
            }
        }
        if (!changed) return;
        store(LS.alerts, JSON.stringify(alerts));
        store(LS.notifs, JSON.stringify(notifs.slice(0, 500)));
        document.dispatchEvent(new CustomEvent("cs2:alerts-updated", { detail: { source: "push" } }));
        // Sunucu da öğrensin: tarayıcının bildiği alarmın bekleyen bildirimi düşer.
        document.dispatchEvent(new CustomEvent("cs2:alerts-changed"));
        document.dispatchEvent(new CustomEvent("cs2:alerts-fired", { detail: { ids: list.map((e) => String(e.alert_id)) } }));
        if (typeof window.loadAlerts === "function") { try { window.loadAlerts(); } catch { /* yok */ } }
    }

    async function enablePush(showResult) {
        if (!pushSupported()) {
            if (showResult && !NATIVE && isIOS && !standalone()) toast(T("pushIos"), "info", 10000);
            return false;
        }
        store(LS.off, null);
        try {
            const data = await sync();
            if (data && showResult) toast(T("pushOn"), "success", 8000);
            return Boolean(data);
        } catch (error) {
            console.warn("Web Push aboneliği:", error);
            if (showResult) toast(T("pushFail"), "error", 8000);
            return false;
        }
    }

    async function disablePush() {
        store(LS.off, "1");
        try {
            const sub = await subscription(false);
            if (sub) {
                await fetch(apiUrl("/push/unsubscribe"), {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ endpoint: sub.endpoint }),
                });
                await sub.unsubscribe();
            }
        } catch { /* yok say */ }
        store(LS.endpoint, null);
    }

    async function testPush() {
        const sub = await subscription(false);
        if (!sub) return false;
        const response = await fetch(apiUrl("/push/test"), {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ endpoint: sub.endpoint, lang: lang() }),
        });
        return response.ok && (await response.json()).ok;
    }

    // Bildirim zili (extras.js) izin alınca aboneliği de aç.
    function hookBell() {
        const notify = window.cs2Notify;
        if (!notify || notify.__spPush) return;
        const original = notify.enable.bind(notify);
        notify.enable = async function () {
            const result = await original();
            if (result === "granted") enablePush(true);
            return result;
        };
        notify.__spPush = true;
    }

    // ---------- 4) Android: sayfa içi bildirimi servis çalışanıyla göster ----------

    function patchNotification() {
        if (!("Notification" in window) || !supportsSW || window.Notification.__spPatched) return;
        const Original = window.Notification;
        function SPNotification(title, options) {
            try {
                return new Original(title, options);
            } catch (error) {
                // Android Chrome: "Illegal constructor" -> registration.showNotification
                const opts = Object.assign({ icon: "/images/pwa/icon-192.png", badge: "/images/pwa/badge-96.png" }, options || {});
                opts.data = opts.data || { url: location.pathname + location.search };
                ready.then((reg) => reg && reg.showNotification(title, opts)).catch(() => null);
                return { close() {}, set onclick(fn) {}, addEventListener() {} };
            }
        }
        Object.defineProperty(SPNotification, "permission", { get: () => Original.permission });
        SPNotification.requestPermission = Original.requestPermission.bind(Original);
        SPNotification.prototype = Original.prototype;
        SPNotification.__spPatched = true;
        window.Notification = SPNotification;
    }

    // ---------- başlat ----------

    patchNotification();

    function start() {
        hookBell();
        headerButton();
        if (!NATIVE && isIOS && !standalone()) setTimeout(banner, 6000);

        // Alarm eklenince / silinince sunucudaki listeyi güncelle.
        document.addEventListener("cs2:alerts-changed", () => syncSoon());
        // Açık sekmede push gelirse alarm listesini yenile.
        if (supportsSW) {
            navigator.serviceWorker.addEventListener("message", (event) => {
                const push = event.data && event.data.type === "sp-push" && event.data.data;
                if (push && push.alert) applyFired([{ ...push.alert, sent: 1 }]);
                else if (push && push.kind === "alerts") syncSoon(0);      // özet: ayrıntılar sunucudan gelir
            });
        }
        // Daha önce izin verildiyse her açılışta eşitle (sunucu yeniden başladıysa kendini onarır).
        if (pushSupported() && Notification.permission === "granted" && read(LS.off) !== "1") syncSoon(2500);

        window.addEventListener("offline", () => toast(T(NATIVE ? "offlineApp" : "offline"), "warn", 6000));
        window.addEventListener("online", () => toast(T("online"), "success", 3000));
        if (!navigator.onLine) toast(T(NATIVE ? "offlineApp" : "offline"), "warn", 6000);
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();

    window.SPApp = {
        install,
        canInstall: () => !NATIVE && (Boolean(deferredPrompt) || (isIOS && !standalone())),
        standalone,
        push: { enable: enablePush, disable: disablePush, sync, test: testPush, supported: pushSupported },
    };
})();
