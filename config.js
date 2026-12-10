/* =========================================================
   CS2 MARKET ANALYTICS - ORTAK AYARLAR
   script.js ve item.js'den ÖNCE yüklenmelidir.
========================================================= */

// Backend adresi: değiştirmek gerekirse sadece burayı düzenleyin.
const API_URL = "http://127.0.0.1:8000";

// Veritabanında image_url olmayan skinler için yerel görseller.
const SKIN_IMAGES = {
    // Yerel PNG yok: ByMykel CSGO-API kataloğundaki Steam CDN görseli
    "AK-47 | Redline": "https://community.akamai.steamstatic.com/economy/image/i0CoZ81Ui0m-9KwlBY1L_18myuGuq1wfhWSaZgMttyVfPaERSR0Wqmu7LAocGIGz3UqlXOLrxM-vMGmW8VNxu5Dx60noTyLwlcK3wiFO0POlPPNSI_-RHGavzedxuPUnFniykEtzsWWBzoyuIiifaAchDZUjTOZe4RC_w4buM-6z7wzbgokUyzK-0H08hRGDMA",
    "AWP | Asiimov": "images/awp-asiimov.png",
    "M4A4 | Howl": "images/m4a4-howl.png",
    "USP-S | Kill Confirmed": "images/usp-kill.png"
};

// Önce API'den gelen image_url, sonra yerel görsel; yoksa boş metin.
function getSkinImage(item) {
    if (!item) return "";
    return item.image_url || item.image || SKIN_IMAGES[item.name] || "";
}
