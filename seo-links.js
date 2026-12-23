/* =========================================================
   SKINPULSE - SKİN FİYAT SAYFASI BAĞLANTILARI (seo-links.js)
   <a data-sp-skins="/skins"> bağlantıları sunucunun hazırladığı
   /skins sayfasına gider. İngilizce seçiliyse /en/skins'e,
   Live Server'dan (:5500) açıldıysa yerel backend'e yönlendirir.
   Arama motorları href="/skins" adresini olduğu gibi görür.
========================================================= */
(function () {
    function target(path) {
        const en = (document.documentElement.lang || "").toLowerCase().startsWith("en");
        const origin = (typeof API_URL === "string" && API_URL) ? API_URL : "";
        return origin + (en ? "/en" + path : path);
    }
    function fix(event) {
        const link = event.target.closest && event.target.closest("a[data-sp-skins]");
        if (link) link.href = target(link.getAttribute("data-sp-skins") || "/skins");
    }
    // Orta tuş ve "yeni sekmede aç" click üretmez: adres basıldığı / odaklanıldığı anda düzelir.
    ["pointerdown", "focusin", "click"].forEach(function (type) { document.addEventListener(type, fix, true); });
})();
