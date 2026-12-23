/* =========================================================
   SKINPULSE - TRADE-UP HESAPLAYICI (tradeup.js)
   market.html "Trade-up" sekmesi. Hesap sunucuda yapılır
   (POST /tradeup/calc, server/tradeup.py); bu dosya kontratı
   kurar, tarayıcıda saklar (cs2Tradeup, hesapla senkron olur)
   ve sonucu çizer.
   Geri almak için: market.html'deki Trade-up sekme düğmesini,
   #tab-tradeup bölümünü ve tradeup.js / tradeup.css satırlarını silin.
========================================================= */

(function () {
    "use strict";

    const panel = document.getElementById("tradeupPanel");
    if (!panel || typeof API_URL === "undefined") return;

    const $ = (id) => document.getElementById(id);
    const T = (text) => (typeof window.t === "function" ? window.t(text) : text);
    const STORE = "cs2Tradeup";
    const NEED = { normal: 10, knife: 5 };
    const WEAR_SHORT = { "Factory New": "FN", "Minimal Wear": "MW", "Field-Tested": "FT", "Well-Worn": "WW", "Battle-Scarred": "BS" };
    const WEAR_LIMITS = [[0.07, "Factory New"], [0.15, "Minimal Wear"], [0.38, "Field-Tested"], [0.45, "Well-Worn"], [1.01, "Battle-Scarred"]];

    let state = { mode: "normal", stattrak: false, fee: "steam", slots: [] };
    let lastCalc = null;
    let calcTimer = null;
    let calcSeq = 0;

    /* ---------- yardımcılar ---------- */

    function esc(v) {
        return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    function money(v) {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
        if (typeof window.formatPrice === "function") return window.formatPrice(Number(v));
        return "$" + Number(v).toFixed(2);
    }
    function signedMoney(v) {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
        return (v > 0 ? "+" : v < 0 ? "−" : "") + money(Math.abs(v));
    }
    const pctText = (p, d = 1) => (p === null || p === undefined ? "—" : `%${dec((p * 100).toFixed(d))}`);
    // Ondalık ayırıcı: Türkçede virgül, İngilizcede nokta
    const dec = (v) => L(String(v).replace(".", ","), String(v));
    const cls = (v) => (v > 0.004 ? "ma-up" : v < -0.004 ? "ma-down" : "ma-muted");
    const safeImg = (u) => (typeof u === "string" && /^https:\/\//.test(u) ? u : "");
    const okColor = (c) => (/^#[0-9a-f]{6}$/i.test(c || "") ? c : "transparent");
    const L = (tr, en) => ((document.documentElement.lang || "").startsWith("en") ? en : tr);
    const finite = (v) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
    function wearFor(f) {
        if (f === null || f === undefined || !Number.isFinite(f)) return null;
        for (const [lim, name] of WEAR_LIMITS) if (f < lim) return name;
        return "Battle-Scarred";
    }

    function save() {
        try {
            localStorage.setItem(STORE, JSON.stringify({
                mode: state.mode, stattrak: state.stattrak, fee: state.fee,
                slots: state.slots.map((s) => ({ name: s.name, float: s.float, price: s.price, info: s.info })),
            }));
        } catch (e) { /* kota */ }
    }

    function load() {
        try {
            const raw = JSON.parse(localStorage.getItem(STORE) || "null");
            if (!raw || typeof raw !== "object") return;
            state.mode = raw.mode === "knife" ? "knife" : "normal";
            state.stattrak = Boolean(raw.stattrak);
            state.fee = ["steam", "skinport", "none"].includes(raw.fee) ? raw.fee : "steam";
            state.slots = Array.isArray(raw.slots) ? raw.slots.filter((s) => s && typeof s.name === "string" && s.info && typeof s.info === "object")
                // Kayıt yedek dosyasından da gelebilir: sayı olmayan değer HTML'e hiç girmesin.
                .map((s) => ({ ...s, float: finite(s.float), price: finite(s.price), info: { ...s.info, image: safeImg(s.info.image) } }))
                .slice(0, NEED[state.mode]) : [];
        } catch (e) { /* bozuk kayıt */ }
    }

    const need = () => NEED[state.mode];

    /* ---------- arama ---------- */

    const search = $("tuSearch");
    const list = $("tuResults");
    let results = [];
    let active = -1;
    let searchCtrl = null;
    let searchTimer = null;

    function closeList() {
        list.hidden = true;
        search.setAttribute("aria-expanded", "false");
        active = -1;
    }

    function renderList() {
        if (!results.length) {
            list.innerHTML = `<li class="tu-res-empty">${esc(T("Eşleşen skin yok."))}</li>`;
        } else {
            list.innerHTML = results.map((r, i) => {
                const img = safeImg(r.image);
                const where = state.mode === "knife" ? r.crate : r.collection;
                return `<li role="option" id="tuRes${i}" data-i="${i}" aria-selected="false" aria-disabled="${r.ok ? "false" : "true"}" class="${r.ok ? "" : "off"}">
                    <span class="tu-r-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy">` : ""}</span>
                    <span class="tu-r-name"><b data-no-i18n>${esc(r.base_name)}</b>
                        <small><i style="background:${okColor(r.rarity_color)}"></i><span data-no-i18n>${esc(r.rarity || "")}</span>${where ? ` · <span data-no-i18n>${esc(where)}</span>` : ""}</small>
                        ${r.ok ? "" : `<small class="tu-r-why">${esc(T(r.reason || "Bu kontrata girmez."))}</small>`}
                    </span>
                    <span class="tu-r-price">${r.price != null ? money(r.price) : ""}</span>
                </li>`;
            }).join("");
        }
        list.hidden = false;
        search.setAttribute("aria-expanded", "true");
    }

    async function runSearch(q) {
        if (searchCtrl) searchCtrl.abort();
        searchCtrl = new AbortController();
        const rarity = state.slots[0] && state.slots[0].info.rarity;
        const qs = new URLSearchParams({ q, mode: state.mode, stattrak: state.stattrak ? "true" : "false", limit: "8" });
        if (rarity) qs.set("rarity", rarity);
        try {
            const res = await fetch(`${API_URL}/tradeup/search?${qs}`, { signal: searchCtrl.signal });
            if (!res.ok) throw new Error(res.status);
            const data = await res.json();
            if (search.value.trim() !== q) return;
            results = data.results || [];
            active = -1;
            renderList();
        } catch (e) {
            if (e.name === "AbortError") return;
            results = [];
            list.innerHTML = `<li class="tu-res-empty">${esc(T("Arama şu an yapılamadı."))}</li>`;
            list.hidden = false;
        }
    }

    function defaultFloat(info) {
        const lo = Number(info.min_float), hi = Number(info.max_float);
        if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
        // Varsayılan: Field-Tested ortası (0.25), skinin aralığına sığdırılır.
        return Math.round(Math.min(hi, Math.max(lo, 0.25)) * 1000) / 1000;
    }

    function addSkin(info, count = 1) {
        const room = need() - state.slots.length;
        if (room <= 0) { flash(T(`Kontrat dolu (${need()} skin).`)); return; }
        const clean = {
            base_name: info.base_name, rarity: info.rarity, rarity_color: info.rarity_color,
            collection: info.collection, crate: info.crate, min_float: info.min_float, max_float: info.max_float,
            image: safeImg(info.image), stattrak: info.stattrak,
        };
        for (let i = 0; i < Math.min(room, count); i++) {
            state.slots.push({ name: info.base_name, float: defaultFloat(clean), price: null, info: clean });
        }
        changed();
    }

    function pick(i) {
        const r = results[i];
        if (!r) return;
        if (!r.ok) { flash(T(r.reason || "Bu kontrata girmez.")); return; }
        addSkin(r);
        search.value = "";
        closeList();
        search.focus();
    }

    search.addEventListener("input", () => {
        clearTimeout(searchTimer);
        const q = search.value.trim();
        if (q.length < 2) { closeList(); return; }
        searchTimer = setTimeout(() => runSearch(q), 180);
    });
    search.addEventListener("keydown", (e) => {
        if (list.hidden) return;
        const n = results.length;
        const set = (k) => {
            active = k;
            list.querySelectorAll("[role=option]").forEach((el, j) => el.setAttribute("aria-selected", j === k ? "true" : "false"));
            const el = list.querySelector(`#tuRes${k}`);
            if (el) { search.setAttribute("aria-activedescendant", el.id); el.scrollIntoView({ block: "nearest" }); }
        };
        if (e.key === "ArrowDown" && n) { e.preventDefault(); set((active + 1) % n); }
        else if (e.key === "ArrowUp" && n) { e.preventDefault(); set((active - 1 + n) % n); }
        else if (e.key === "Enter") { e.preventDefault(); pick(active >= 0 ? active : results.findIndex((r) => r.ok)); }
        else if (e.key === "Escape") closeList();
    });
    list.addEventListener("mousedown", (e) => e.preventDefault());
    list.addEventListener("click", (e) => {
        const li = e.target.closest("[role=option]");
        if (li) pick(Number(li.dataset.i));
    });
    search.addEventListener("blur", () => setTimeout(closeList, 120));

    /* ---------- kontrat satırları ---------- */

    const slotsEl = $("tuSlots");

    function renderSlots() {
        const n = need();
        $("tuCount").textContent = T(`${state.slots.length} / ${n} skin`);
        const calcIn = (lastCalc && lastCalc.inputs) || [];
        if (!state.slots.length) {
            slotsEl.innerHTML = "";
        } else {
            slotsEl.innerHTML = state.slots.map((s, i) => {
                const info = s.info;
                const lo = Number(info.min_float), hi = Number(info.max_float);
                const hasRange = Number.isFinite(lo) && Number.isFinite(hi);
                const wear = wearFor(s.float);
                const market = calcIn[i] && calcIn[i].name === s.name ? calcIn[i].market_price : null;
                const where = state.mode === "knife" ? info.crate : info.collection;
                return `<li data-i="${i}">
                    <span class="tu-s-img">${info.image ? `<img src="${esc(info.image)}" alt="" loading="lazy">` : ""}</span>
                    <span class="tu-s-name"><b data-no-i18n>${state.stattrak ? '<em class="st">ST</em> ' : ""}${esc(s.name)}</b>
                        <small><i style="background:${okColor(info.rarity_color)}"></i><span data-no-i18n>${esc(where || "")}</span></small></span>
                    <label class="tu-s-float"><span class="tu-lbl">${esc(T("Aşınma"))}</span>
                        <input type="number" inputmode="decimal" step="0.001" ${hasRange ? `min="${lo}" max="${hi}"` : "disabled"} value="${s.float ?? ""}" data-f="${i}" aria-label="${esc(T("Aşınma değeri"))}">
                        <em>${wear ? WEAR_SHORT[wear] : ""}</em></label>
                    <label class="tu-s-price"><span class="tu-lbl">${esc(T("Alış"))}</span>
                        <input type="number" inputmode="decimal" step="0.01" min="0" value="${s.price ?? ""}" placeholder="${market != null ? Number(market).toFixed(2) : (document.documentElement.lang || "").startsWith("en") ? "market" : "piyasa"}" data-p="${i}" aria-label="${esc(T("Alış fiyatı (boşsa piyasa fiyatı)"))}"></label>
                    <span class="tu-s-act">
                        <button type="button" class="ma-btn-sm" data-dup="${i}" title="${esc(T("Aynısından bir tane daha ekle"))}">+1</button>
                        <button type="button" class="ma-btn-sm tu-del" data-del="${i}" aria-label="${esc(T("Kaldır"))}">×</button>
                    </span>
                </li>`;
            }).join("");
        }
        const left = n - state.slots.length;
        const hint = $("tuHint");
        if (!state.slots.length) {
            hint.innerHTML = esc(state.mode === "knife"
                ? T("Gizli (Covert) bir silah skini ara ve ekle. Kasadan çıkan Gizli skinler, o kasanın bıçak ya da eldiven havuzunu açar.")
                : T("Önce bir skin ara ve ekle. Aynı skinden birden çok eklemek için satırdaki \"+1\" ya da \"Kalanı doldur\" düğmesini kullan."));
        } else if (left > 0) {
            hint.innerHTML = `${esc(T(`${left} skin daha ekle.`))} <button type="button" class="ma-btn-sm" id="tuFill">${esc(T("Kalanı sonuncuyla doldur"))}</button>`;
        } else {
            hint.textContent = T("Kontrat hazır. Aşınma ve alış fiyatını değiştirerek sonucu anında görebilirsin.");
        }
        // Ortalama normalleştirilmiş aşınma
        const norms = state.slots.map((s) => {
            const lo = Number(s.info.min_float), hi = Number(s.info.max_float);
            return Number.isFinite(lo) && Number.isFinite(hi) && hi > lo && Number.isFinite(s.float) ? (s.float - lo) / (hi - lo) : 0;
        });
        $("tuAvg").textContent = norms.length
            ? T(`Ortalama aşınma oranı: ${(norms.reduce((a, b) => a + b, 0) / norms.length).toFixed(3)}`) : "";
    }

    slotsEl.addEventListener("click", (e) => {
        const dup = e.target.closest("[data-dup]");
        const del = e.target.closest("[data-del]");
        if (dup) {
            const s = state.slots[Number(dup.dataset.dup)];
            if (state.slots.length >= need()) { flash(T(`Kontrat dolu (${need()} skin).`)); return; }
            state.slots.splice(Number(dup.dataset.dup) + 1, 0, { ...s });
            changed();
        } else if (del) {
            state.slots.splice(Number(del.dataset.del), 1);
            changed();
        }
    });

    slotsEl.addEventListener("change", (e) => {
        const f = e.target.dataset.f, p = e.target.dataset.p;
        if (f !== undefined) {
            const s = state.slots[Number(f)];
            let v = parseFloat(String(e.target.value).replace(",", "."));
            const lo = Number(s.info.min_float), hi = Number(s.info.max_float);
            if (!Number.isFinite(v)) v = defaultFloat(s.info);
            v = Math.min(hi, Math.max(lo, v));
            s.float = Math.round(v * 1e6) / 1e6;
            changed();
        } else if (p !== undefined) {
            const v = parseFloat(String(e.target.value).replace(",", "."));
            state.slots[Number(p)].price = Number.isFinite(v) && v >= 0 ? v : null;
            changed();
        }
    });

    $("tuHint").addEventListener("click", (e) => {
        if (e.target.id !== "tuFill" || !state.slots.length) return;
        const last = state.slots[state.slots.length - 1];
        while (state.slots.length < need()) state.slots.push({ ...last });
        changed();
    });

    $("tuClear").addEventListener("click", () => {
        state.slots = [];
        changed();
    });

    /* ---------- seçenekler ---------- */

    function renderControls() {
        panel.querySelectorAll(".tu-seg [data-mode]").forEach((b) =>
            b.setAttribute("aria-checked", b.dataset.mode === state.mode ? "true" : "false"));
        $("tuStatTrak").checked = state.stattrak;
        $("tuFee").value = state.fee;
        // Steam %15'i satıcının eline geçen tutarın üstüne ekler: 1,15 $'lık satıştan 1 $ kalır.
        const steamFee = $("tuFee").querySelector('option[value="steam"]');
        if (steamFee) steamFee.textContent = L("Steam (fiyat ÷ 1,15)", "Steam (price ÷ 1.15)");
        $("tuSearch").placeholder = T(state.mode === "knife"
            ? "Gizli skin ekle: ör. asiimov, hyper beast, neo-noir…"
            : "Kontrata skin ekle: ör. redline, phoenix, p250…");
    }

    panel.querySelectorAll(".tu-seg [data-mode]").forEach((b) => b.addEventListener("click", () => {
        if (state.mode === b.dataset.mode) return;
        state.mode = b.dataset.mode;
        state.slots = []; // nadirlik kuralları farklı: kontrat baştan kurulur
        changed();
    }));
    $("tuStatTrak").addEventListener("change", (e) => {
        state.stattrak = e.target.checked;
        state.slots = state.slots.filter((s) => !state.stattrak || s.info.stattrak !== false);
        changed();
    });
    $("tuFee").addEventListener("change", (e) => { state.fee = e.target.value; changed(); });

    /* ---------- sonuç ---------- */

    function flash(text) {
        const m = $("tuMsg");
        m.textContent = text;
        m.hidden = false;
        clearTimeout(flash.t);
        flash.t = setTimeout(() => { m.hidden = true; }, 4500);
    }

    function resetResult(message) {
        ["tuCost", "tuEv", "tuProfit", "tuChance"].forEach((id) => { $(id).textContent = "--"; $(id).className = ""; });
        ["tuCostSub", "tuEvSub", "tuRoi", "tuChanceSub"].forEach((id) => { $(id).innerHTML = "&nbsp;"; });
        $("tuOutBody").innerHTML = `<tr><td colspan="5" class="tu-empty">${esc(message)}</td></tr>`;
    }

    function renderResult(data) {
        const s = data.summary;
        $("tuCost").textContent = s.cost != null ? money(s.cost) : "—";
        $("tuCostSub").textContent = T(`${need()} skin, ${s.input_rarity}`);
        $("tuEv").textContent = money(s.ev_net);
        $("tuEvSub").textContent = s.fee_rate ? T(`komisyon öncesi ${money(s.ev_gross)}`) : T("komisyonsuz");
        const p = $("tuProfit");
        // Bazı sonuçların fiyatı yoksa sunucu kesin kâr vermez (null). O zaman "≈" ile kaba
        // tahmin, o da yoksa "—" gösterilir; bilinmeyen değer hiçbir yerde 0 yazılmaz.
        const exact = finite(s.expected_profit);
        const rough = exact === null ? finite(s.expected_profit_estimate) : null;
        const profit = exact ?? rough;
        p.textContent = profit === null ? "—" : (exact === null ? "≈ " : "") + signedMoney(profit);
        p.className = profit === null ? "ma-muted" : cls(profit);
        $("tuRoi").textContent = s.roi_percent != null ? T(`getiri oranı ${s.roi_percent > 0 ? "+" : ""}${s.roi_percent}%`) : "";
        const c = $("tuChance");
        const chance = finite(s.profit_probability);
        const least = chance === null ? finite(s.profit_probability_min) : null;
        c.textContent = chance !== null ? pctText(chance) : least !== null ? `≥ ${pctText(least)}` : "—";
        c.className = (chance ?? least ?? 0) >= 0.5 ? "ma-up" : chance === 0 ? "ma-down" : "";
        $("tuChanceSub").textContent = T(`${s.outcome_count} farklı sonuç`);
        if (s.priced_probability < 0.999) {
            const gap = pctText(1 - s.priced_probability);
            flash(rough !== null
                ? L(`Bazı sonuçların güncel fiyatı yok (ihtimallerin ${gap} kadarı). "≈" ile yazılan kâr, fiyatı bilinen sonuçların ortalamasından kaba bir tahmindir. "≥" ile yazılan oran en düşük kâr ihtimalidir.`,
                    `Some outcomes have no current price (${gap} of the odds). The profit marked "≈" is a rough estimate from the outcomes that do have one. The figure marked "≥" is the lowest chance of a profit.`)
                : exact === null
                    ? L(`Sonuçların ${gap} kadarının güncel fiyatı yok. Bu yüzden ortalama kâr hesaplanamadı.`,
                        `Outcomes covering ${gap} of the odds have no current price, so the average profit cannot be calculated.`)
                    : T(`Bazı sonuçların güncel fiyatı yok (ihtimallerin ${gap} kadarı). Ortalama getiri bunlar hariç hesaplandı.`));
        }
        const maxP = Math.max(...data.outcomes.map((o) => o.probability));
        $("tuOutBody").innerHTML = data.outcomes.map((o) => {
            const img = safeImg(o.image);
            const bar = Math.max(4, Math.round((o.probability / maxP) * 100));
            return `<tr data-mhn="${esc(o.market_hash_name)}" tabindex="0">
                <td><span class="tu-o-skin">
                    <span class="tu-o-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy">` : ""}</span>
                    <span><b data-no-i18n>${state.stattrak ? '<em class="st">ST</em> ' : ""}${esc(o.name)}</b>
                    <small><i style="background:${okColor(o.rarity_color)}"></i><span data-no-i18n>${esc(o.group || "")}</span></small></span>
                </span></td>
                <td class="num"><span class="tu-prob"><i style="width:${bar}%"></i></span>${pctText(o.probability, o.probability < 0.01 ? 2 : 1)}</td>
                <td class="num">${o.float != null ? `${o.float.toFixed(4)} <small>${WEAR_SHORT[o.wear] || ""}</small>` : "—"}</td>
                <td class="num">${o.price != null ? money(o.price) : `<span class="ma-muted">${esc(T("fiyat yok"))}</span>`}</td>
                <td class="num ${cls(o.profit)}">${signedMoney(o.profit)}</td>
            </tr>`;
        }).join("");
    }

    $("tuOutBody").addEventListener("click", (e) => {
        const tr = e.target.closest("tr[data-mhn]");
        if (tr && window.MarketAll && typeof window.MarketAll.openSkin === "function") window.MarketAll.openSkin(tr.dataset.mhn);
    });
    $("tuOutBody").addEventListener("keydown", (e) => {
        if ((e.key === "Enter" || e.key === " ") && e.target.matches("tr[data-mhn]")) { e.preventDefault(); e.target.click(); }
    });

    async function calculate() {
        const seq = ++calcSeq;
        if (state.slots.length !== need()) {
            lastCalc = null;
            resetResult(T(state.slots.length
                ? `Hesap için ${need() - state.slots.length} skin daha gerekiyor.`
                : "Kontrat dolunca çıkabilecek skinler burada listelenir."));
            return;
        }
        try {
            const res = await fetch(`${API_URL}/tradeup/calc`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    mode: state.mode, stattrak: state.stattrak, fee: state.fee,
                    inputs: state.slots.map((s) => ({ name: s.name, float: s.float, price: s.price })),
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (seq !== calcSeq) return;
            if (!res.ok) {
                const d = data && data.detail;
                const en = (document.documentElement.lang || "").startsWith("en");
                lastCalc = null;
                resetResult(d && typeof d === "object" ? (en ? d.en : d.tr) : T("Hesap yapılamadı, biraz sonra tekrar dene."));
                return;
            }
            lastCalc = data;
            renderResult(data);
            renderSlots(); // piyasa fiyatı ipuçları
        } catch (e) {
            if (seq !== calcSeq) return;
            resetResult(T("Sunucuya ulaşılamadı. Bağlantını kontrol edip tekrar dene."));
        }
    }


    /* ---------- kârlı görünen kontratlar ---------- */

    let ideasData = [];
    let ideasSeq = 0;

    async function loadIdeas() {
        const seq = ++ideasSeq;
        const body = $("tuIdeasBody");
        body.innerHTML = `<tr><td colspan="6" class="tu-empty">${esc(T("Liste yükleniyor…"))}</td></tr>`;
        const qs = new URLSearchParams({ mode: state.mode, stattrak: state.stattrak ? "true" : "false", fee: state.fee, limit: "15" });
        const max = $("tuIdeasMax").value;
        if (max) qs.set("max_cost", max);
        try {
            const res = await fetch(`${API_URL}/tradeup/ideas?${qs}`);
            if (!res.ok) throw new Error(res.status);
            const data = await res.json();
            if (seq !== ideasSeq) return;
            ideasData = data.ideas || [];
            if (!ideasData.length) {
                body.innerHTML = `<tr><td colspan="6" class="tu-empty">${esc(data.reason_text ? L(data.reason_text.tr, data.reason_text.en) : T("Bu seçimlerle hesaplanabilen kontrat bulunamadı."))}</td></tr>`;
                return;
            }
            body.innerHTML = ideasData.map((r, i) => {
                const img = safeImg(r.image);
                const where = state.mode === "knife" ? r.crate : r.collection;
                return `<tr>
                    <td><span class="tu-o-skin">
                        <span class="tu-o-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy">` : ""}</span>
                        <span><b data-no-i18n>${need()} × ${esc(r.input)} <small class="tu-w">${esc(WEAR_SHORT[r.input_wear] || "")}</small></b>
                        <small><i style="background:${okColor(r.rarity_color)}"></i><span data-no-i18n>${esc(where || "")}</span></small></span>
                    </span></td>
                    <td class="num">${money(r.cost)}<br><small>${esc(T(`tanesi ${money(r.input_price)}`))}</small></td>
                    <td class="num">${money(r.ev_net)}</td>
                    <td class="num ${cls(r.roi_percent)}">${finite(r.roi_percent) === null ? "—" : `${r.roi_percent > 0 ? "+" : ""}${r.roi_percent}%`}</td>
                    <td class="num">${pctText(r.profit_probability, 0)}</td>
                    <td class="num"><button type="button" class="ma-btn-sm" data-idea="${i}">${esc(T("Hesaplayıcıya al"))}</button></td>
                </tr>`;
            }).join("");
        } catch (e) {
            if (seq !== ideasSeq) return;
            body.innerHTML = `<tr><td colspan="6" class="tu-empty">${esc(T("Liste şu an alınamadı."))}</td></tr>`;
        }
    }

    $("tuIdeasBody").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-idea]");
        if (!btn) return;
        const r = ideasData[Number(btn.dataset.idea)];
        if (!r) return;
        const info = {
            base_name: r.input, rarity: r.input_rarity, rarity_color: r.rarity_color,
            collection: r.collection, crate: r.crate, min_float: r.min_float, max_float: r.max_float,
            image: safeImg(r.image), stattrak: r.stattrak_ok,
        };
        state.slots = [];
        for (let k = 0; k < need(); k++) state.slots.push({ name: r.input, float: r.input_float, price: null, info });
        changed();
        panel.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    $("tuIdeasMax").addEventListener("change", loadIdeas);

    /* ---------- koleksiyonlar ---------- */

    let collList = null;
    let collData = null;
    const WEAR_MID = { "Factory New": 0.035, "Minimal Wear": 0.11, "Field-Tested": 0.265, "Well-Worn": 0.415, "Battle-Scarred": 0.6 };
    const WEAR_RANGE = { "Factory New": [0, 0.07], "Minimal Wear": [0.07, 0.15], "Field-Tested": [0.15, 0.38], "Well-Worn": [0.38, 0.45], "Battle-Scarred": [0.45, 1] };

    async function loadCollections() {
        if (collList) return;
        try {
            const res = await fetch(`${API_URL}/tradeup/collections`);
            if (!res.ok) throw new Error(res.status);
            collList = (await res.json()).collections || [];
            $("tuCollList").innerHTML = collList.map((c) => `<option value="${esc(c.name)}"></option>`).join("");
            const firstName = state.slots[0] && state.slots[0].info.collection;
            const start = collList.find((c) => c.name === firstName) || collList.find((c) => c.name === "The Phoenix Collection") || collList[0];
            if (start) { $("tuCollInput").value = start.name; loadCollection(start.name); }
        } catch (e) {
            $("tuCollBody").innerHTML = `<p class="tu-empty">${esc(T("Koleksiyon listesi şu an alınamadı."))}</p>`;
        }
    }

    async function loadCollection(name) {
        const body = $("tuCollBody");
        body.innerHTML = `<p class="tu-empty">${esc(T("Yükleniyor…"))}</p>`;
        try {
            const qs = new URLSearchParams({ name, stattrak: state.stattrak ? "true" : "false" });
            const res = await fetch(`${API_URL}/tradeup/collection?${qs}`);
            if (!res.ok) throw new Error(res.status);
            collData = await res.json();
            renderCollection();
        } catch (e) {
            body.innerHTML = `<p class="tu-empty">${esc(T("Bu koleksiyon bulunamadı."))}</p>`;
        }
    }

    function renderCollection() {
        const d = collData;
        if (!d) return;
        const tiers = d.tiers.map((t, ti) => `
            <section class="tu-tier">
                <h4><i style="background:${okColor(t.color)}"></i><span data-no-i18n>${esc(t.rarity)}</span>
                    <small>${esc(T(`${t.skins.length} skin · her biri %${dec((t.odds_each * 100).toFixed(1))} ihtimalle çıkar`))}</small></h4>
                <ul>${t.skins.map((s, si) => `
                    <li>
                        <span class="tu-o-img">${safeImg(s.image) ? `<img src="${esc(safeImg(s.image))}" alt="" loading="lazy">` : ""}</span>
                        <span class="tu-c-name"><b data-no-i18n>${esc(s.base_name)}</b>
                            <small>${s.min_float != null ? `${Number(s.min_float).toFixed(2)} – ${Number(s.max_float).toFixed(2)}` : ""}</small></span>
                        <span class="tu-c-wears">${s.wears.map((w) => `<button type="button" class="tu-wp${w.price == null ? " none" : ""}" data-t="${ti}" data-s="${si}" data-w="${esc(w.wear)}"
                            ${s.can_trade_up && state.mode === "normal" ? "" : "disabled"} title="${esc(T("Kontrata bu aşınmayla ekle"))}">
                            <em>${esc(WEAR_SHORT[w.wear])}</em>${w.price != null ? money(w.price) : "—"}</button>`).join("")}</span>
                    </li>`).join("")}</ul>
            </section>`).join("");
        $("tuCollBody").innerHTML = tiers;
    }

    $("tuCollInput").addEventListener("change", (e) => {
        const name = e.target.value.trim();
        if (collList && collList.some((c) => c.name === name)) loadCollection(name);
    });
    $("tuCollBody").addEventListener("click", (e) => {
        const b = e.target.closest(".tu-wp");
        if (!b || b.disabled || !collData) return;
        const tier = collData.tiers[Number(b.dataset.t)];
        const s = tier.skins[Number(b.dataset.s)];
        const [a, z] = WEAR_RANGE[b.dataset.w];
        const lo = Math.max(a, s.min_float ?? 0), hi = Math.min(z, s.max_float ?? 1);
        const fl = Math.round(((lo + hi) / 2) * 1000) / 1000;
        if (state.slots.length && state.slots[0].info.rarity !== tier.rarity) {
            flash(T("Kontrattaki diğer skinlerle aynı nadirlikte değil.")); return;
        }
        if (state.slots.length >= need()) { flash(T(`Kontrat dolu (${need()} skin).`)); return; }
        state.slots.push({ name: s.base_name, float: fl, price: null, info: {
            base_name: s.base_name, rarity: tier.rarity, rarity_color: s.rarity_color, collection: collData.name,
            crate: s.crate, min_float: s.min_float, max_float: s.max_float, image: safeImg(s.image), stattrak: s.stattrak } });
        changed();
        flash(T(`${s.base_name} kontrata eklendi.`));
    });

    let ideasKey = "";
    function changed() {
        save();
        const key = `${state.mode}|${state.stattrak}|${state.fee}`;
        if (started && key !== ideasKey) {
            const stChanged = ideasKey && ideasKey.split("|")[1] !== String(state.stattrak);
            ideasKey = key;
            loadIdeas();
            loadCollections();
            if (stChanged && collData) loadCollection(collData.name);
            else if (collData) renderCollection();
        }
        renderControls();
        renderSlots();
        clearTimeout(calcTimer);
        calcTimer = setTimeout(calculate, 250);
    }

    document.addEventListener("cs2:currency", () => { renderSlots(); if (lastCalc) renderResult(lastCalc); });

    // Sekme ilk açıldığında hesapla (sayfa açılışını yavaşlatmasın).
    let started = false;
    function start() {
        if (started) return;
        started = true;
        load();
        changed();
    }
    const tabBtn = document.querySelector('[data-tab="tradeup"]');
    if (tabBtn) tabBtn.addEventListener("click", start);
    if (location.hash === "#tradeup") start();
    window.addEventListener("hashchange", () => { if (location.hash === "#tradeup") start(); });
    renderControls();
})();
