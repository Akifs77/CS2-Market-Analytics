/* =========================================================
   CS2 MARKET ANALYTICS - DETAY SAYFASI SEKMELERİ
   Genel Bakış / Analiz / Tahmin / Aşınma / Skin Bilgisi
   Seçili sekme adres çubuğunda (#tahmin gibi) tutulur.
========================================================= */

(function () {
    "use strict";

    const tabs = document.getElementById("detailTabs");
    if (!tabs) return;

    const buttons = Array.from(tabs.querySelectorAll("[data-tab]"));
    const panes = Array.from(document.querySelectorAll(".lt-pane[data-pane]"));
    const names = buttons.map(b => b.dataset.tab);

    function resizeCharts(pane) {
        if (typeof Chart === "undefined" || !Chart.getChart) return;
        pane.querySelectorAll("canvas").forEach(canvas => {
            const chart = Chart.getChart(canvas);
            if (chart) chart.resize();
        });
    }

    function show(name, push) {
        if (!names.includes(name)) name = names[0];

        buttons.forEach(b => {
            const on = b.dataset.tab === name;
            b.classList.toggle("active", on);
            b.setAttribute("aria-selected", on ? "true" : "false");
        });

        panes.forEach(p => {
            const on = p.dataset.pane === name;
            p.hidden = !on;
            p.classList.toggle("active", on);
            if (on) requestAnimationFrame(() => resizeCharts(p));
        });

        if (push) {
            const url = location.pathname + location.search + (name === names[0] ? "" : "#" + name);
            history.replaceState(null, "", url);
        }
    }

    buttons.forEach(b => b.addEventListener("click", () => {
        show(b.dataset.tab, true);
        // Sekme çubuğu ekranın üstündeyse içeriğin başına kaydır.
        const top = tabs.getBoundingClientRect().top;
        if (top < 0) tabs.scrollIntoView({ block: "start" });
    }));

    window.addEventListener("hashchange", () => show(location.hash.slice(1), false));

    show(location.hash.slice(1), false);

    window.DetailTabs = { show: name => show(name, true) };
})();
