/* =========================================================
   SKINPULSE - BÜTÇEYE GÖRE LOADOUT (loadout.js)
   market.html > Keşfet sekmesinin başındaki panel.
   GET /loadout (server/loadout.py). Ayarlar localStorage
   cs2Loadout'ta tutulur. Geri almak için: #loadoutPanel bölümünü ve
   loadout.js / loadout.css satırlarını silin.
========================================================= */

(function () {
    "use strict";

    const panel = document.getElementById("loadoutPanel");
    if (!panel || typeof API_URL === "undefined") return;

    const $ = (id) => document.getElementById(id);
    const T = (text) => (typeof window.t === "function" ? window.t(text) : text);
    const STORE = "cs2Loadout";
    const L = (tr, english) => (en() ? english : tr);
    const en = () => (document.documentElement.lang || "").startsWith("en");

    let data = null;
    let chosen = {};   // slot -> seçili skin (alternatiflerden değiştirilebilir)
    let seq = 0;
    let budgetUsd = Number($("loBudget").value) || 200;      // USD saklanır, kutu seçili para birimini gösterir

    const fxRate = () => (window.cs2Currency?.active?.() ? Number(window.cs2Currency.rate) || 1 : 1);

    function paintBudget() {
        const rate = fxRate();
        const sign = rate !== 1 ? "₺" : "$";
        $("loBudget").value = Math.round(budgetUsd * rate);
        const label = $("loBudget").closest("label").firstChild;
        if (label) label.nodeValue = `${T("Bütçe")} (${sign})`;
        panel.querySelectorAll(".lo-quick [data-b]").forEach((b) => {
            b.textContent = sign + Math.round(Number(b.dataset.b) * rate).toLocaleString(en() ? "en-US" : "tr-TR");
        });
    }

    function readBudget() {
        const typed = Number($("loBudget").value) || 0;
        // Kutuya dokunulmadıysa yuvarlanmış karşılığı değil asıl tutarı kullan
        if (typed === Math.round(budgetUsd * fxRate())) return;
        budgetUsd = Math.min(1000000, Math.max(1, Math.round((typed / fxRate()) * 100) / 100));
    }

    function esc(v) {
        return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    function money(v) {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
        if (typeof window.formatPrice === "function") return window.formatPrice(Number(v));
        return "$" + Number(v).toFixed(2);
    }
    const safeImg = (u) => (typeof u === "string" && /^https:\/\//.test(u) ? u : "");
    const okColor = (c) => (/^#[0-9a-f]{6}$/i.test(c || "") ? c : "transparent");
    const pct = (v) => {
        if (v === null || v === undefined) return "";
        const n = Number(Number(v).toFixed(1)) || 0;     // önce yuvarla: "-0.0%" yazmasın
        return `${n > 0 ? "+" : ""}${n.toFixed(1)}%`;
    };

    function settings() {
        return {
            budget: budgetUsd,
            side: $("loSide").value,
            wear: $("loWear").value,
            knife: $("loKnife").checked,
            gloves: $("loGloves").checked,
            stattrak: $("loSt").checked,
            colour: $("loColour").value,
        };
    }

    // Renk listesi renk.js'ten gelir; "Renge göre" sekmesinden özel renk de atanabilir.
    function setColour(value) {
        const wanted = String(value || "").split(",").filter((h) => /^#[0-9a-f]{6}$/i.test(h)).slice(0, 3).join(",");
        const select = $("loColour");
        if (wanted && !Array.from(select.options).some((o) => o.value === wanted)) {
            select.querySelector("[data-own]")?.remove();
            const own = new Option(L("Seçtiğin renk", "Your colour"), wanted);
            own.dataset.own = "1";
            select.add(own);
        }
        select.value = wanted;
    }

    function restore() {
        try {
            const s = JSON.parse(localStorage.getItem(STORE) || "null");
            if (!s) return;
            if (s.budget > 0) budgetUsd = Math.min(1000000, Math.max(1, Number(s.budget)));
            if (["both", "t", "ct"].includes(s.side)) $("loSide").value = s.side;
            if (["any", "ft", "clean", "fn"].includes(s.wear)) $("loWear").value = s.wear;
            $("loKnife").checked = s.knife !== false;
            $("loGloves").checked = s.gloves !== false;
            $("loSt").checked = Boolean(s.stattrak);
            setColour(s.colour);
        } catch (e) { /* bozuk kayıt */ }
    }

    function card(pick) {
        const cur = chosen[pick.slot] || pick;
        const options = [pick, ...(pick.alternatives || [])]
            .filter((o, i, arr) => arr.findIndex((x) => x.market_hash_name === o.market_hash_name) === i)
            .sort((a, b) => a.price - b.price);
        const img = safeImg(cur.image);
        const label = en() ? pick.label_en : pick.label;
        return `<article class="lo-card" style="--rc:${okColor(cur.rarity_color)}">
            <header><span>${esc(label)}</span><span class="lo-chg ${cur.change_7d > 0 ? "up" : cur.change_7d < 0 ? "down" : ""}">${esc(pct(cur.change_7d))}</span></header>
            <button type="button" class="lo-open" data-mhn="${esc(cur.market_hash_name)}" aria-label="${esc(cur.market_hash_name)}">
                <span class="lo-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy">` : ""}</span>
                <b data-no-i18n>${esc(cur.base_name || cur.market_hash_name)}</b>
                <small data-no-i18n>${esc(cur.wear || "")}</small>
            </button>
            <div class="lo-foot">
                <strong>${money(cur.price)}</strong>
                <select data-slot="${esc(pick.slot)}" aria-label="${esc(T("Başka bir seçenek"))}">
                    ${options.map((o) => `<option value="${esc(o.market_hash_name)}" ${o.market_hash_name === cur.market_hash_name ? "selected" : ""}>${esc(o.market_hash_name)} · ${esc(money(o.price))}</option>`).join("")}
                </select>
            </div>
        </article>`;
    }

    function render() {
        const grid = $("loGrid");
        const total = $("loTotal");
        if (!data) return;
        if (!data.ok) {
            total.hidden = false;
            total.className = "lo-total warn";
            total.textContent = data.reason === "budget_low"
                ? T(`Bu seçimlerle en ucuz set ${money(data.minimum)} tutuyor. Bütçeyi artır ya da bıçak/eldiveni kapat.`)
                : T("Şu an fiyat verisi yok, biraz sonra tekrar dene.");
            grid.innerHTML = "";
            return;
        }
        const sum = data.picks.reduce((a, p) => a + (chosen[p.slot] || p).price, 0);
        const left = data.budget - sum;
        total.hidden = false;
        total.className = `lo-total${left < 0 ? " warn" : ""}`;
        total.innerHTML = `<span>${esc(T("Toplam"))} <b>${money(sum)}</b></span>
            <span>${esc(T("Bütçe"))} <b>${money(data.budget)}</b></span>
            <span>${esc(left >= 0 ? T("Kalan") : T("Bütçe aşımı"))} <b class="${left < 0 ? "down" : ""}">${money(Math.abs(left))}</b></span>
            <span class="lo-bar"><i style="width:${Math.min(100, (sum / data.budget) * 100).toFixed(1)}%"></i></span>`;
        grid.innerHTML = data.picks.map(card).join("");
    }

    async function build() {
        readBudget();
        paintBudget();
        const s = settings();
        try { localStorage.setItem(STORE, JSON.stringify(s)); } catch (e) { /* kota */ }
        const my = ++seq;
        $("loGrid").setAttribute("aria-busy", "true");
        $("loTotal").hidden = true;      // eski setin toplamı yeni istekle karışmasın
        $("loGrid").innerHTML = `<p class="tu-empty">${esc(T("Loadout kuruluyor…"))}</p>`;
        const qs = new URLSearchParams({
            budget: String(s.budget), side: s.side, wear: s.wear,
            knife: String(s.knife), gloves: String(s.gloves), stattrak: String(s.stattrak),
        });
        s.colour.split(",").filter(Boolean).forEach((h) => qs.append("hex", h));
        try {
            const res = await fetch(`${API_URL}/loadout?${qs}`);
            if (!res.ok) throw new Error(res.status);
            const json = await res.json();
            if (my !== seq) return;
            $("loGrid").removeAttribute("aria-busy");
            data = json;
            chosen = {};
            render();
        } catch (e) {
            if (my !== seq) return;
            data = null;
            $("loGrid").removeAttribute("aria-busy");
            $("loGrid").innerHTML = `<p class="tu-empty">${esc(T("Loadout şu an kurulamadı. Bağlantını kontrol edip tekrar dene."))}<br><button type="button" class="ma-btn-sm" data-lo-retry>${esc(en() ? "Try again" : "Tekrar dene")}</button></p>`;
        }
    }

    $("loBudget").addEventListener("input", () => { if ($("loBudget").value) readBudget(); });
    $("loForm").addEventListener("submit", (e) => { e.preventDefault(); build(); });
    panel.querySelectorAll(".lo-quick [data-b]").forEach((b) => b.addEventListener("click", () => {
        budgetUsd = Number(b.dataset.b);
        paintBudget();
        build();
    }));
    ["loSide", "loWear", "loKnife", "loGloves", "loSt", "loColour"].forEach((id) => $(id).addEventListener("change", build));

    $("loGrid").addEventListener("change", (e) => {
        const sel = e.target.closest("select[data-slot]");
        if (!sel || !data) return;
        const pick = data.picks.find((p) => p.slot === sel.dataset.slot);
        if (!pick) return;
        const all = [pick, ...(pick.alternatives || [])];
        chosen[pick.slot] = all.find((o) => o.market_hash_name === sel.value) || pick;
        render();
        // Kartlar yeniden çizildi: klavye odağı aynı kutuda kalsın
        Array.from($("loGrid").querySelectorAll("select[data-slot]")).find((x) => x.dataset.slot === pick.slot)?.focus({ preventScroll: true });
    });
    $("loGrid").addEventListener("click", (e) => {
        if (e.target.closest("[data-lo-retry]")) { build(); return; }
        const btn = e.target.closest(".lo-open");
        if (btn && window.MarketAll && typeof window.MarketAll.openSkin === "function") window.MarketAll.openSkin(btn.dataset.mhn);
    });
    document.addEventListener("cs2:currency", () => { paintBudget(); render(); });
    $("loTotal").setAttribute("role", "status");
    paintBudget();

    (window.SPColours || []).forEach((c) => $("loColour").add(new Option(L(c.tr, c.en), c.hex)));
    window.Loadout = {
        withColours(hexes) {
            start();
            setColour(hexes.join(","));
            build();
        },
    };

    // Sekme ilk açıldığında kur (sayfa açılışını yavaşlatmasın).
    let started = false;
    function start() {
        if (started) return;
        started = true;
        restore();
        build();
    }
    const tab = document.querySelector('[data-tab="explorer"]');
    if (tab) tab.addEventListener("click", start);
    if (location.hash === "#explorer") start();
    window.addEventListener("hashchange", () => { if (location.hash === "#explorer") start(); });
})();
