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
