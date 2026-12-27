/* =========================================================
   SKINPULSE - KÜÇÜK SKİN ARAMA KUTUSU (skin-ara.js)
   SkinAra.attach(input, list, onPick): GET /market/search ile öneri
   listesi açar; ok tuşları, Enter ve Escape çalışır. Takas ve Renge
   göre sekmeleri kullanır. Görünüm: tradeup.css (.tu-results).
========================================================= */
(function () {
    "use strict";
    const en = () => (document.documentElement.lang || "").startsWith("en");
    const L = (tr, english) => (en() ? english : tr);
    const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const safeImg = (u) => (typeof u === "string" && /^https:\/\//.test(u) ? u : "");
    const okColor = (c) => (/^#[0-9a-f]{6}$/i.test(c || "") ? c : "transparent");
    const money = (v) => (v == null || !Number.isFinite(Number(v)) ? "—"
        : typeof window.formatPrice === "function" ? window.formatPrice(Number(v)) : "$" + Number(v).toFixed(2));
    const rate = () => (window.cs2Currency?.active?.() ? Number(window.cs2Currency.rate) || 1 : 1);
    const pct = (v) => {
        const n = Number(Number(v).toFixed(1)) || 0;
        const text = Math.abs(n).toFixed(1);
        return `${n > 0 ? "+" : n < 0 ? "−" : ""}${en() ? text : text.replace(".", ",")}%`;
    };

    function attach(input, list, onPick) {
        let results = [], shownFor = "", active = -1, timer = null, controller = null;

        function close() {
            list.hidden = true;
            active = -1;
            input.setAttribute("aria-expanded", "false");
            input.removeAttribute("aria-activedescendant");
        }
        function show(html) {
            list.innerHTML = html;
            list.hidden = false;
            input.setAttribute("aria-expanded", "true");
        }
        async function run(q, pickFirst) {
            controller?.abort();
            controller = new AbortController();
            try {
                const res = await fetch(`${API_URL}/market/search?limit=8&q=${encodeURIComponent(q)}`, { signal: controller.signal });
                if (!res.ok) throw new Error(res.status);
                const data = await res.json();
                if (input.value.trim() !== q) return;
                results = (data.results || []).filter((r) => r.market_hash_name);
                shownFor = q;
                active = -1;
                if (pickFirst && results.length) { pick(0); return; }
                if (document.activeElement !== input) return;
                show(results.map((r, i) => `<li role="option" id="${list.id}-${i}" data-i="${i}" aria-selected="false">
                    <span class="tu-r-img">${safeImg(r.image) ? `<img src="${esc(r.image)}" alt="" loading="lazy">` : ""}</span>
                    <span class="tu-r-name"><b>${esc(r.base_name)}</b><small><i style="background:${okColor(r.rarity_color)}"></i>${esc(r.variant === "stattrak" ? "StatTrak™ " : "")}${esc(r.wear || r.rarity || "")}</small></span>
                    <span class="tu-r-price">${money(r.price)}</span></li>`).join("")
                    || `<li class="tu-res-empty">${L("Eşleşen skin yok.", "No matching skin.")}</li>`);
            } catch (e) {
                if (e.name === "AbortError") return;
                results = [];
                show(`<li class="tu-res-empty">${L("Arama şu an yapılamadı.", "Search is not available right now.")}</li>`);
            }
        }
        function pick(i) {
            const r = results[i];
            if (!r) return;
            input.value = "";
            close();
            onPick(r);
        }
        input.addEventListener("input", () => {
            clearTimeout(timer);
            const q = input.value.trim();
            if (q.length < 2) { controller?.abort(); close(); return; }
            timer = setTimeout(() => run(q), 180);
        });
        input.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                const q = input.value.trim();
                if (q.length < 2) return;
                e.preventDefault();
                clearTimeout(timer);
                // Liste önceki yazıya aitse yenisini bekle; yanlış skin eklenmesin.
                if (shownFor !== q || list.hidden) run(q, true); else pick(active >= 0 ? active : 0);
            } else if (e.key === "Escape") close();
            else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !list.hidden && results.length) {
                e.preventDefault();
                active = (active + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length;
                if (active < 0) active = results.length - 1;
                list.querySelectorAll("[role=option]").forEach((el, j) => el.setAttribute("aria-selected", String(j === active)));
                const el = list.querySelector(`#${list.id}-${active}`);
                input.setAttribute("aria-activedescendant", el.id);
                el.scrollIntoView({ block: "nearest" });
            }
        });
        list.addEventListener("mousedown", (e) => e.preventDefault());
        list.addEventListener("click", (e) => { const li = e.target.closest("[data-i]"); if (li) pick(Number(li.dataset.i)); });
        input.addEventListener("blur", () => setTimeout(close, 120));
    }

    window.SkinAra = { attach, L, esc, safeImg, okColor, money, rate, pct, en };
})();
