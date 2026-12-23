/* =========================================================
   SKINPULSE - UYGULAMA KABUĞU (market.html)
   - Beş bölümlü gezinme: Piyasa, Skinler, Kasalar, Envanter, Araçlar.
     Sekmeler eskisi gibi [data-tab] düğmeleridir; hangi bölümde
     oldukları data-in ile yazılır. Bu dosya yalnızca açık bölümü izler,
     sekmeyi değiştiren script.js'tir.
   - Skinler sekmesinde "Tüm skinler / Takip edilenler" görünümü.
   - Genel Bakış'ta telefonda kapalı duran takip raporu.
   - #case=... ve #pro=... bağlantıları sekme açılırken kaybolmasın.
   Gövdedeki ilk betik olarak yüklenir. Stil: defter.css.
========================================================= */
(function () {
    "use strict";
    const EN = document.documentElement.lang === "en";
    const L = (tr, en) => (EN ? en : tr);
    const $ = id => document.getElementById(id);
    // theme.css yumuşak kaydırma açıyor: sekme değişince eski konumdan yukarı akmasın.
    const toTop = () => window.scrollTo({ top: 0, left: 0, behavior: "instant" });

    // Sözlüğe bağlı olmayan sabit metinler: İngilizcesi data-en içinde.
    if (EN) document.querySelectorAll("[data-en]").forEach(el => { el.textContent = el.dataset.en; });

    const nav = document.querySelector(".sp-nav");
    if (!nav) return;
    const groups = Array.from(nav.querySelectorAll(".sp-group"));
    const tabs = Array.from(nav.querySelectorAll("[data-tab]"));
    const subs = nav.querySelector(".sp-subs");
    const lastTab = {};          // bölüm -> en son açılan sekme

    function sync(tab) {
        const name = tab.dataset.in;
        lastTab[name] = tab.dataset.tab;
        groups.forEach(g => {
            const on = g.dataset.group === name;
            g.classList.toggle("active", on);
            if (on) g.setAttribute("aria-current", "true"); else g.removeAttribute("aria-current");
        });
        let count = 0;
        tabs.forEach(t => {
            const inGroup = t.dataset.in === name;
            t.hidden = !inGroup;
            if (inGroup) count++;
            if (t === tab) t.setAttribute("aria-current", "page"); else t.removeAttribute("aria-current");
        });
        subs.dataset.group = name;
        subs.hidden = count < 2;
        if (tab.offsetParent) subs.scrollTo({ left: tab.offsetLeft - (subs.clientWidth - tab.offsetWidth) / 2 });
    }

    groups.forEach(g => g.addEventListener("click", () => {
        const list = tabs.filter(t => t.dataset.in === g.dataset.group);
        const again = g.classList.contains("active");
        const target = again ? list[0] : list.find(t => t.dataset.tab === lastTab[g.dataset.group]) || list[0];
        if (!target.classList.contains("active")) target.click();
        toTop();
    }));

    // kolaylik.js sekme tıklanınca adresi "#cases" yapar; ayrıntı bağlantısını bir kez geri koy.
    let deep = /^#(case|pro)=/.test(location.hash) ? location.hash : "";

    // Sekmeyi hangi betik açarsa açsın (kısayol, arama, bağlantı) bölüm de değişsin.
    document.addEventListener("click", event => {
        const tab = event.target.closest && event.target.closest(".sp-nav [data-tab]");
        if (!tab) return;
        if (deep && tab.dataset.tab === (deep.startsWith("#case=") ? "cases" : "pros")) history.replaceState(null, "", deep);
        if (deep) deep = "";
        if (tab.dataset.tab === "market" && !event.isTrusted) setView("all");
        sync(tab);
        if (event.isTrusted) toTop();
    });
    sync(nav.querySelector("[data-tab].active") || tabs[0]);

    // ---------- Skinler: tüm skinler / takip edilenler ----------

    const market = $("tab-market");
    const viewButtons = Array.from(document.querySelectorAll(".sp-view [data-view]"));
    function setView(view) {
        if (!market) return;
        market.dataset.view = view;
        viewButtons.forEach(b => {
            const on = b.dataset.view === view;
            b.classList.toggle("active", on);
            b.setAttribute("aria-pressed", String(on));
        });
    }
    viewButtons.forEach(b => b.addEventListener("click", () => setView(b.dataset.view)));
    // Enter ve "tabloda göster" tüm skinler tablosuna gider: tablo görünür olsun.
    market?.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id === "searchInput") setView("all"); }, true);
    market?.addEventListener("click", e => { if (e.target.closest("[data-action=table]")) setView("all"); }, true);

    const filters = [$("showAllButton"), $("showFavoritesButton")];
    filters.forEach(b => b?.addEventListener("click", () => filters.forEach(x => {
        x.classList.toggle("active", x === b);
        x.setAttribute("aria-pressed", String(x === b));
    })));

    // ---------- Genel Bakış: takip raporu (telefon) ----------

    const more = $("spOvMore");
    more?.addEventListener("click", () => {
        const open = $("analytics").classList.toggle("sp-open");
        more.setAttribute("aria-expanded", String(open));
        more.textContent = open ? L("Takip edilen skinlerin raporunu gizle", "Hide the tracked skins report")
            : more.dataset.en && EN ? more.dataset.en : "Takip edilen skinlerin raporunu göster";
        // Kapalıyken 0 boyutla çizilen grafikler yeni genişliğe otursun
        if (open && window.Chart) document.querySelectorAll("#analytics canvas").forEach(c => window.Chart.getChart(c)?.resize());
    });
})();
