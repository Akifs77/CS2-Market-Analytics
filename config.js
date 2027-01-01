/* =========================================================
   SKINPULSE - ORTAK AYARLAR
   script.js ve item.js'den ÖNCE yüklenmelidir.
========================================================= */

// Backend adresi kendiliğinden bulunur:
//  - Live Server (:5500) ya da dosyadan açılınca: yerel backend 127.0.0.1:8000
//  - Site backend'in kendisinden yayınlanıyorsa (Render, uvicorn :8000): aynı adres
//  - Ön yüz başka yerdeyse (Netlify vb.): HTML'deki <meta name="cs2-api" content="https://...">
//    ya da window.CS2_API_URL ile verilir.
//  - iPhone uygulamasında (window.SP_NATIVE) sayfa uygulamanın içinden açılır: canlı site adresi.
const API_URL = (function () {
    const fromMeta = document.querySelector('meta[name="cs2-api"]')?.content;
    const custom = (window.CS2_API_URL || fromMeta || "").trim();
    if (custom) return custom.replace(/\/+$/, "");
    const { protocol, port, origin, hostname } = window.location;
    if (window.SP_NATIVE === true && (protocol !== "https:" || hostname === "localhost")) {
        return "https://cs2-market-analytics.onrender.com";
    }
    if (protocol === "file:" || port === "5500" || port === "5501") {
        return "http://127.0.0.1:8000";
    }
    return origin;
})();

// Site kendi bilgisayarında mı açık (geliştirme) yoksa yayında mı?
const IS_LOCAL_SITE = (function () {
    if (window.SP_NATIVE === true) return false;
    const host = window.location.hostname;
    return window.location.protocol === "file:" ||
        ["localhost", "127.0.0.1", "::1", "[::1]", ""].includes(host) ||
        /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host);
})();

// Sunucuya ulaşılamayınca: yerelde "backend'i başlat" ipucu, yayında sade mesaj.
const PUBLIC_OFFLINE_TEXT = "Sunucuya şu an ulaşılamıyor. Birkaç saniye sonra sayfayı yenile.";
function offlineHint(localText) {
    return IS_LOCAL_SITE ? localText : PUBLIC_OFFLINE_TEXT;
}

// Ziyaretçiye gösterilen hata metni: "Failed to fetch" gibi ham tarayıcı/sunucu
// mesajları yerine sade cümle. Metinler i18n-dict.js ile çevrilir.
const SERVER_BUSY_TEXT = "Sunucu şu an cevap veremiyor. Biraz sonra tekrar dene.";
function errorText(error) {
    if (error instanceof TypeError) return "Sunucuya ulaşılamadı. Bağlantını kontrol edip tekrar dene.";
    return error?.message || "Bir hata oluştu.";
}
function httpErrorText(status, detail) {
    if (typeof detail === "string" && detail && detail !== "Internal Server Error") return detail;
    return status >= 500 ? SERVER_BUSY_TEXT : `API hatası: ${status}`;
}

// Aynı adresi sayfadaki birkaç betik birden soruyor (/items, /items/1, /bot/status).
// Aynı anda ya da 5 saniye içinde sorulursa sunucuya tek istek gider, herkes onun
// kopyasını alır. Yazma isteği (ekle/sil) sonrasında liste yeniden sorulur.
(function () {
    const SHARED = /^\/(?:items(?:\/\d+)?|bot\/status)$/;
    const KEEP_MS = 5000;
    const real = window.fetch;
    if (typeof real !== "function") return;
    const shared = new Map();      // adres -> istek

    window.fetch = function (input, options) {
        const method = String(options?.method || input?.method || "GET").toUpperCase();
        if (method !== "GET") shared.clear();
        const path = typeof input === "string" && input.startsWith(API_URL) ? input.slice(API_URL.length) : "";
        // İptali, önbellek tercihi ya da özel başlığı olan istek paylaşılmaz.
        const plain = Object.keys(options || {}).every(key => key === "method" ||
            (key === "headers" && Object.keys(options.headers || {}).every(name => name === "Content-Type")));
        if (method !== "GET" || !SHARED.test(path) || !plain) {
            return real.apply(window, arguments);
        }
        let request = shared.get(path);
        if (!request) {
            request = real.call(window, input);
            shared.set(path, request);
            const forget = () => { if (shared.get(path) === request) shared.delete(path); };
            request.then(response => response.ok ? setTimeout(forget, KEEP_MS) : forget(), forget);
        }
        return request.then(response => response.clone());
    };
})();

// Liste ve tablolardaki küçük resimler (en çok 64x48 çizilir): tam boy ya da
// 256x192 yerine 128x96. Steam dışındaki ve başka boyut isteyen adresler aynen kalır.
function smallSkinImage(url) {
    if (typeof url !== "string" || !/steamstatic\.com\/economy\/image\//.test(url)) return url;
    return url.replace(/\/256fx192f$/, "").replace(/\/$/, "") + (/\/\d+fx\d+f?$/.test(url) && !/\/256fx192f$/.test(url) ? "" : "/128fx96f");
}

// Veritabanında image_url olmayan skinler için yerel görseller.
const SKIN_IMAGES = {
    // Yerel PNG yok: ByMykel CSGO-API kataloğundaki Steam CDN görseli
    "AK-47 | Redline": "https://community.akamai.steamstatic.com/economy/image/i0CoZ81Ui0m-9KwlBY1L_18myuGuq1wfhWSaZgMttyVfPaERSR0Wqmu7LAocGIGz3UqlXOLrxM-vMGmW8VNxu5Dx60noTyLwlcK3wiFO0POlPPNSI_-RHGavzedxuPUnFniykEtzsWWBzoyuIiifaAchDZUjTOZe4RC_w4buM-6z7wzbgokUyzK-0H08hRGDMA",
    "AWP | Asiimov": "images/awp-asiimov.webp",
    "M4A4 | Howl": "images/m4a4-howl.webp",
    "USP-S | Kill Confirmed": "images/usp-kill.webp"
};

// Önce API'den gelen image_url, sonra yerel görsel; yoksa boş metin.
function getSkinImage(item) {
    if (!item) return "";
    return item.image_url || item.image || SKIN_IMAGES[item.name] || "";
}
