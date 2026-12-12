/* SkinPulse - sekme arka plan deseni: aktif sekmeyi <body data-bg-tab> olarak işaretler.
   Desenler bg-pattern.css'te. Geri almak için bu <script> satırını silin. */
(function () {
    function sync() {
        if (!document.body) return;
        var active = document.querySelector(".tab-content.active");
        var tab = active && active.id ? active.id.replace(/^tab-/, "") : "";
        if (tab) document.body.setAttribute("data-bg-tab", tab);
        else document.body.removeAttribute("data-bg-tab");
    }
    function init() {
        sync();
        var tabs = document.querySelectorAll(".tab-content");
        if (!tabs.length || !window.MutationObserver) return;
        var mo = new MutationObserver(sync);
        tabs.forEach(function (el) { mo.observe(el, { attributes: true, attributeFilter: ["class"] }); });
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();
