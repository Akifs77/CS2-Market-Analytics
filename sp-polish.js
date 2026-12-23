/* SkinPulse - son rötuş davranışları (sp-polish.css ile birlikte).
   1) Henüz çizilmemiş grafik kutularına boş durum yazısı koyar.
   2) Değer gelmemiş KPI'ları ("--", "-", "—") soluk gösterir.
   3) Detay sayfasında günlük değişimi yeşil / kırmızı boyar.
   Chart.js'ten hemen sonra yüklenmeli. */
(function () {
    "use strict";
    var EN = (document.documentElement.lang || "tr").indexOf("en") === 0;

    var EMPTY = {
        comparisonChart: ["İki skin seçip Karşılaştır'a bas; performans çizgileri burada çıkar.",
                          "Pick two skins and press Compare; performance lines appear here."],
        priceHistoryChart: ["Bir skin seç; geçmiş fiyat grafiği burada çıkar.",
                            "Pick a skin; its price history chart appears here."],
        predictionChart: ["Skin ve süre seçip Tahmin oluştur'a bas; tahmin ve %90 aralığı burada çizilir.",
                          "Pick a skin and horizon, then press Create forecast; the forecast and 90% band are drawn here."],
        accuracyChart: ["Bir skin seçip doğruluğu analiz et; geçmiş tahminler gerçek fiyatla burada karşılaştırılır.",
                        "Pick a skin and analyze accuracy; past forecasts are compared with real prices here."],
        directionAccuracyChart: ["Yön isabeti, doğruluk analizinden sonra burada görünür.",
                                 "Direction hit rate appears here after the accuracy analysis."]
    };

    function slotOf(canvas) { return canvas && canvas.parentElement; }

    function markEmpty() {
        Object.keys(EMPTY).forEach(function (id) {
            var c = document.getElementById(id);
            var slot = slotOf(c);
            if (!slot) return;
            var drawn = window.Chart && window.Chart.getChart && window.Chart.getChart(c);
            slot.setAttribute("data-sp-empty", EMPTY[id][EN ? 1 : 0]);
            slot.classList.toggle("sp-chart-empty", !drawn);
        });
    }

    // Grafik çizilmeden (boyut ölçülmeden) önce boş durumu kaldır,
    // silinince geri koy.
    if (window.Chart && window.Chart.register) {
        // Grafik yazıları da sayfanın yazı tipiyle (yoksa Arial çiziliyor)
        window.Chart.defaults.font.family = getComputedStyle(document.documentElement).getPropertyValue("--sp-body").trim() || window.Chart.defaults.font.family;
        window.Chart.register({
            id: "spEmptyState",
            beforeInit: function (chart) {
                var slot = slotOf(chart.canvas);
                if (slot) slot.classList.remove("sp-chart-empty");
            },
            afterDestroy: function (chart) {
                var c = chart.canvas;
                if (c && EMPTY[c.id] && slotOf(c)) slotOf(c).classList.add("sp-chart-empty");
            }
        });
    }

    var PH = /^\s*(--|-|—|–)\s*$/;
    function dimPlaceholders(root) {
        (root || document).querySelectorAll(
            ".stat-card strong, .stat-card > p, .analytics-card > p, .x-card strong, .ov-kpis p, .mp-kpis p, .ph-stat strong"
        ).forEach(function (el) {
            el.classList.toggle("sp-placeholder", PH.test(el.textContent));
        });
    }

    // Skin seçilmeden önce bütün kutuları "--" olan özet satırı gizlenir; ilk değerle açılır.
    function hideEmptyGroups() {
        document.querySelectorAll(".price-history-stats, .prediction-stats, #predictionAccuracySection .stats-grid, #predictionAccuracySection .lt-more").forEach(function (group) {
            var values = group.querySelectorAll("p, strong");
            var empty = values.length > 0 && Array.prototype.every.call(values, function (el) {
                return PH.test(el.textContent);
            });
            if (group.classList.contains("sp-hepsi-bos") !== empty) group.classList.toggle("sp-hepsi-bos", empty);
        });
    }

    function colorChange() {
        ["itemChange", "forecastChange"].forEach(colorOne);
    }
    function colorOne(id) {
        var el = document.getElementById(id);
        if (!el) return;
        var v = parseFloat((el.textContent || "").replace(",", ".").replace(/[^0-9.+-]/g, ""));
        el.classList.toggle("positive", v > 0);
        el.classList.toggle("negative", v < 0);
    }

    var queued = false;
    function refresh() {
        if (queued) return;
        queued = true;
        requestAnimationFrame(function () {
            queued = false;
            dimPlaceholders();
            hideEmptyGroups();
            colorChange();
        });
    }

    function start() {
        markEmpty();
        refresh();
        new MutationObserver(refresh).observe(document.body, {
            subtree: true, childList: true, characterData: true
        });
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
})();
