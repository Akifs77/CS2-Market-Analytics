/* =========================================================
   SKINPULSE - TAKAS HESABI (takas.js)
   market.html "Takas" sekmesi. Değerler ve yorum sunucudan gelir
   (POST /trade/check, /trade/parse; server/takas.py). Liste bu
   tarayıcıda durur (cs2Trade); #takas=... bağlantısıyla paylaşılır.
========================================================= */
(function () {
    "use strict";
    const panel = document.getElementById("tradePanel");
    if (!panel || !window.SkinAra || typeof API_URL === "undefined") return;

    const { L, esc, safeImg, okColor, money, rate, pct } = window.SkinAra;
    const $ = (id) => document.getElementById(id);
    const STORE = "cs2Trade";
    const SIDES = ["give", "get"];
    const TITLE = { give: () => L("Verdiğin", "You give"), get: () => L("Aldığın", "You get") };
    const MAX = 30;

    // Satır: { name, qty, phase, price } (price: kullanıcının yazdığı USD fiyat, yoksa null)
    let state = { give: [], get: [] };
    let result = null;
    let seq = 0;
    let timer = null;

    /* ---------- kayıt ve bağlantı ---------- */

    function clean(raw) {
        const side = (list) => (Array.isArray(list) ? list : []).slice(0, MAX).map((x) => {
            const [name, qty, phase, price] = Array.isArray(x) ? x : [x?.name, x?.qty, x?.phase, x?.price];
            return {
                name: String(name || "").slice(0, 200),
                qty: Math.min(100, Math.max(1, Math.round(Number(qty)) || 1)),
                phase: typeof phase === "string" ? phase.slice(0, 40) : null,
                price: price != null && price !== "" && Number.isFinite(Number(price)) && Number(price) >= 0 ? Number(price) : null,
            };
        }).filter((x) => x.name.length > 1);
        return { give: side(raw?.give ?? raw?.[0]), get: side(raw?.get ?? raw?.[1]) };
    }
    function save() {
        try { localStorage.setItem(STORE, JSON.stringify(state)); } catch (e) { /* kota */ }
    }
    function restore() {
        try { state = clean(JSON.parse(localStorage.getItem(STORE) || "{}")); } catch (e) { /* bozuk kayıt */ }
    }
    function shareLink() {
        const pack = (x) => (x.price != null ? [x.name, x.qty, x.phase, x.price] : x.phase ? [x.name, x.qty, x.phase] : x.qty > 1 ? [x.name, x.qty] : [x.name]);
        const data = JSON.stringify([state.give.map(pack), state.get.map(pack)]);
        return `${location.origin}${location.pathname}#takas=${encodeURIComponent(data)}`;
    }
    function fromHash() {
        if (!location.hash.startsWith("#takas=")) return false;
        try {
            const shared = clean(JSON.parse(decodeURIComponent(location.hash.slice(7))));
            if (!shared.give.length && !shared.get.length) return false;
            state = shared;
            save();
            return true;
        } catch (e) { return false; }
    }

    /* ---------- hesap ---------- */

    async function post(path, body) {
        const res = await fetch(`${API_URL}${path}`, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        if (!res.ok) throw Object.assign(new Error(String(res.status)), { status: res.status });
        return res.json();
    }

    async function check() {
        const my = ++seq;
        if (!state.give.length && !state.get.length) { result = null; render(); return; }
        try {
            const data = await post("/trade/check", state);
            if (my !== seq) return;
            result = data;
            // Artık bulunmayan adlar listede asılı kalmasın.
            SIDES.forEach((s) => { state[s] = state[s].filter((x) => !data[s].missing.includes(x.name)); });
            render();
        } catch (e) {
            if (my !== seq) return;
            $("tkVerdict").innerHTML = `<p>${esc(e.status === 429
                ? L("Çok sık denendi, bir dakika sonra yeniden dene.", "Too many checks. Try again in a minute.")
                : L("Fiyatlar şu an alınamadı.", "Prices are not available right now."))} <button type="button" class="ma-btn-sm" data-tk-retry>${L("Tekrar dene", "Try again")}</button></p>`;
        }
    }
    function changed(now) {
        save();
        clearTimeout(timer);
        timer = setTimeout(check, now ? 0 : 250);
    }

    function add(side, item) {
        const known = state[side].find((x) => x.name === item.name && (x.phase || null) === (item.phase || null));
        if (known) known.qty = Math.min(100, known.qty + (item.qty || 1));
        else if (state[side].length < MAX) state[side].push({ name: item.name, qty: item.qty || 1, phase: item.phase || null, price: null });
        else { window.cs2Toast?.(L(`Bir tarafa en çok ${MAX} farklı skin eklenir.`, `Up to ${MAX} different skins per side.`)); return; }
        changed(true);
    }

    /* ---------- çizim ---------- */

    function shell(side) {
        const box = panel.querySelector(`[data-side=${side}]`);
        box.innerHTML = `
            <div class="tk-head"><h3>${TITLE[side]()}</h3><strong class="tk-total" data-total></strong></div>
            <div class="tu-add ma-search-host">
                <input type="search" autocomplete="off" spellcheck="false" role="combobox" aria-expanded="false" aria-controls="tkList-${side}"
                    placeholder="${L("Skin ekle: ak redline ft", "Add a skin: ak redline ft")}" aria-label="${TITLE[side]()}: ${L("skin ekle", "add a skin")}">
                <ul class="tu-results" id="tkList-${side}" role="listbox" hidden></ul>
            </div>
            <details class="tk-paste"><summary>${L("Listeyi yapıştır", "Paste a list")}</summary>
                <textarea rows="5" aria-label="${L("Skin listesi", "List of skins")}" placeholder="2x ak redline ft&#10;AWP | Asiimov (Field-Tested)&#10;steamcommunity.com/market/listings/730/…"></textarea>
                <button type="button" class="ma-btn-sm" data-paste>${L("Skinleri bul", "Find the skins")}</button>
                <p class="tk-paste-msg" role="status"></p>
            </details>
            <ul class="tk-list"></ul>`;
        window.SkinAra.attach(box.querySelector("input[type=search]"), box.querySelector(".tu-results"),
            (r) => add(side, { name: r.market_hash_name }));
    }

    function row(item, i) {
        const img = safeImg(item.image);
        const wears = item.wears.length > 1 ? `<select data-wear aria-label="${L("Aşınma", "Wear")}">${item.wears.map((w) =>
            `<option value="${esc(w.name)}" ${w.name === item.name ? "selected" : ""}>${esc(w.short)}</option>`).join("")}</select>` : esc(item.wear_short || "");
        const phases = item.phases.length ? `<select data-phase aria-label="${L("Faz", "Phase")}"><option value="">${L("Faz seç", "Pick phase")}</option>${item.phases.map((p) =>
            `<option ${p.version === item.phase ? "selected" : ""}>${esc(p.version)}</option>`).join("")}</select>` : "";
        const change = item.change_7d == null ? "" : `<span class="${item.change_7d > 0 ? "ma-up" : item.change_7d < 0 ? "ma-down" : ""}">${pct(item.change_7d)}</span> <span>${L("7 gün", "7 days")}</span>`;
        const show = (usd) => (usd == null ? "" : String(+(usd * rate()).toFixed(2)));
        return `<li data-i="${i}">
            <button type="button" class="tk-img" data-open="${esc(item.name)}" aria-label="${esc(item.name)}">${img ? `<img src="${esc(smallSkinImage(img))}" alt="" loading="lazy">` : ""}</button>
            <div class="tk-name"><b style="--rc:${okColor(item.rarity_color)}">${item.variant === "stattrak" ? "StatTrak™ " : item.variant === "souvenir" ? "Souvenir " : ""}${esc(item.base_name)}</b>
                <small>${wears}${phases}${change}</small></div>
            <label class="tk-qty"><span class="sr-only">${L("Adet", "Quantity")}</span><input type="number" min="1" max="100" value="${item.qty}" data-qty inputmode="numeric"></label>
            <label class="tk-price"><span class="sr-only">${L("Fiyat", "Price")}</span><input type="number" min="0" step="0.01" inputmode="decimal" data-price
                class="${item.own_price ? "own" : ""}" value="${show(item.price)}" placeholder="${L("fiyat yok", "no price")}" title="${L("Kendi fiyatını yazabilirsin; boşaltırsan piyasa fiyatına döner", "Type your own price; clear it to go back to the market price")}"></label>
            <button type="button" class="tk-del" data-del aria-label="${L("Kaldır", "Remove")}: ${esc(item.name)}">×</button>
        </li>`;
    }

    function names(list) {
        const shown = list.slice(0, 3).map(esc).join(", ");
        return list.length > 3 ? `${shown} ${L(`ve ${list.length - 3} skin daha`, `and ${list.length - 3} more`)}` : shown;
    }
    function warning(w) {
        if (w.key === "too_good") return L("Fark çok büyük. Bu kadar iyi teklifler çoğunlukla dolandırıcılıktır: takas ekranındaki skinleri, aşınmalarını ve karşı tarafın hesabını tek tek kontrol et.",
            "The gap is very large. Offers this good are usually scams: check every item, its wear and the other account in the trade window.");
        if (w.key === "thin") return L(`${names(w.names)} ayda 5'ten az satılıyor; fiyatı kesin değil.`, `${names(w.names)}: fewer than 5 sales a month, so the price is uncertain.`);
        return L(`${names(w.names)} için fazı seç: Ruby ile Phase 1 arasında kat kat fark var.`, `Pick the phase for ${names(w.names)}: a Ruby costs many times more than a Phase 1.`);
    }
    function past() {
        const word = (v) => (Math.abs(v) < 0.005 ? L("denkti", "it was even") : v > 0
            ? L(`${money(v)} lehineydi`, `it was ${money(v)} in your favour`) : L(`${money(-v)} aleyhineydi`, `it was ${money(-v)} against you`));
        const parts = [];
        if (result.diff_7d_ago != null) parts.push(`${L("Bir hafta önce", "A week ago")} ${word(result.diff_7d_ago)}`);
        if (result.diff_30d_ago != null) parts.push(`${L("bir ay önce", "a month ago")} ${word(result.diff_30d_ago)}`);
        return parts.length ? `<p>${L("Aynı takas: ", "The same trade: ")}${parts.join(", ").replace(/^./, (c) => (L("tr", "en") === "tr" ? c.toLocaleLowerCase("tr") : c.toLowerCase()))}.</p>` : "";
    }

    function renderVerdict() {
        const box = $("tkVerdict");
        box.className = "tk-verdict";
        if (!result) { box.innerHTML = `<p>${L("İki tarafa da en az bir skin ekle.", "Add at least one skin to each side.")}</p>`; return; }
        const unpriced = [...result.give.unpriced, ...result.get.unpriced];
        if (!result.verdict) {
            box.innerHTML = `<p>${unpriced.length
                ? L(`${names(unpriced)} için fiyat yok. Kendi fiyatını yazarsan hesap tamamlanır.`, `No price for ${names(unpriced)}. Type your own price to finish the check.`)
                : L("Karşılaştırmak için diğer tarafa da skin ekle.", "Add skins to the other side to compare.")}</p>`;
            return;
        }
        const gap = money(Math.abs(result.diff));
        const share = result.diff_percent == null ? "" : ` (${pct(result.diff_percent)})`;
        const head = result.verdict === "fair" ? L("Takas denk", "This trade is even")
            : result.verdict === "good" ? L(`${gap} kazanıyorsun`, `You gain ${gap}`) : L(`${gap} kaybediyorsun`, `You lose ${gap}`);
        const small = result.verdict === "fair" ? L(`Fark ${gap}${share}.`, `The difference is ${gap}${share}.`)
            : L(`Verdiğin ${money(result.give.total)}, aldığın ${money(result.get.total)}${share}.`, `You give ${money(result.give.total)} and get ${money(result.get.total)}${share}.`);
        const total = result.give.total + result.get.total || 1;
        box.classList.add(`is-${result.verdict}`);
        box.innerHTML = `<h3>${head}</h3><p>${small}</p>
            <div class="tk-scale" aria-hidden="true"><i style="width:${(result.give.total / total * 100).toFixed(1)}%"></i><i style="width:${(result.get.total / total * 100).toFixed(1)}%"></i></div>
            ${past()}${result.warnings.map((w) => `<p class="tk-warn">${warning(w)}</p>`).join("")}`;
    }

    function renderFill() {
        const box = $("tkFill");
        const list = result?.fillers || [];
        box.hidden = !list.length;
        if (!list.length) return;
        box.innerHTML = `<h3>${result.fill_side === "get" ? L("Karşı taraftan bunlardan birini iste", "Ask for one of these to even it out") : L("Karşı taraf denkleştirmek isterse", "If they ask you to even it out")}</h3>
            <div class="tk-fill-list">${list.map((f) => `<button type="button" data-fill="${esc(f.name)}">
                ${safeImg(f.image) ? `<img src="${esc(f.image)}" alt="" loading="lazy">` : ""}<span><b>${esc(f.base_name)}</b><small>${esc(f.wear_short || "")} · ${money(f.price)}</small></span></button>`).join("")}</div>`;
    }

    function render() {
        // Yazılan kutunun odağı yeniden çizimde kaybolmasın.
        const focus = document.activeElement?.closest?.(".tk-list li");
        const key = focus && [focus.closest("[data-side]").dataset.side, focus.dataset.i,
            ["data-qty", "data-price", "data-wear", "data-phase", "data-del"].find((a) => document.activeElement.hasAttribute(a))];
        SIDES.forEach((side) => {
            const box = panel.querySelector(`[data-side=${side}]`);
            const data = result?.[side];
            box.querySelector("[data-total]").textContent = data?.items.length ? money(data.total) : "";
            box.querySelector(".tk-list").innerHTML = (data?.items || []).map(row).join("");
        });
        renderVerdict();
        renderFill();
        if (key?.[2]) panel.querySelector(`[data-side=${key[0]}] li[data-i="${key[1]}"] [${key[2]}]`)?.focus({ preventScroll: true });
    }

    /* ---------- olaylar ---------- */

    const sideOf = (el) => el.closest("[data-side]")?.dataset.side;
    const entryOf = (el) => state[sideOf(el)]?.[Number(el.closest("li[data-i]")?.dataset.i)];

    panel.addEventListener("click", async (e) => {
        const t = e.target;
        if (t.closest("[data-tk-retry]")) { check(); return; }
        const open = t.closest("[data-open]");
        if (open) { window.MarketAll?.openSkin?.(open.dataset.open); return; }
        const fill = t.closest("[data-fill]");
        if (fill && result) { add(result.fill_side, { name: fill.dataset.fill }); return; }
        if (t.closest("[data-del]")) {
            const side = sideOf(t);
            state[side].splice(Number(t.closest("li").dataset.i), 1);
            changed(true);
            panel.querySelector(`[data-side=${side}] input[type=search]`).focus({ preventScroll: true });
            return;
        }
        const paste = t.closest("[data-paste]");
        if (paste) {
            const side = sideOf(paste);
            const box = paste.closest(".tk-paste");
            const area = box.querySelector("textarea");
            const msg = box.querySelector(".tk-paste-msg");
            if (!area.value.trim()) { area.focus(); return; }
            paste.disabled = true;
            msg.textContent = L("Aranıyor…", "Searching…");
            try {
                const found = await post("/trade/parse", { text: area.value.slice(0, 6000) });
                found.items.forEach((item) => add(side, item));
                area.value = found.unmatched.join("\n");
                msg.textContent = (found.items.length ? L(`${found.items.length} skin eklendi.`, `${found.items.length} skins added.`) : "")
                    + (found.unmatched.length ? ` ${L("Yukarıda kalan satırlar bulunamadı; adını düzeltip yeniden dene.", "The lines left above were not found. Fix the names and try again.")}` : "")
                    + (found.skipped ? ` ${L(`Son ${found.skipped} satır okunmadı.`, `The last ${found.skipped} lines were not read.`)}` : "");
            } catch (err) {
                msg.textContent = err.status === 429 ? L("Çok sık denendi, biraz sonra yeniden dene.", "Too many tries. Wait a little.") : L("Liste şu an okunamadı.", "The list could not be read right now.");
            } finally { paste.disabled = false; }
        }
    });
    panel.addEventListener("change", (e) => {
        const t = e.target;
        const entry = t.closest("li[data-i]") && entryOf(t);
        if (!entry) return;
        if (t.matches("[data-qty]")) entry.qty = Math.min(100, Math.max(1, Math.round(Number(t.value)) || 1));
        else if (t.matches("[data-price]")) {
            const typed = parseFloat(String(t.value).replace(",", "."));
            entry.price = Number.isFinite(typed) && typed >= 0 ? typed / rate() : null;
        } else if (t.matches("[data-wear]")) { entry.name = t.value; entry.price = null; entry.phase = null; }
        else if (t.matches("[data-phase]")) { entry.phase = t.value || null; entry.price = null; }
        else return;
        changed(true);
    });

    $("tkClear").addEventListener("click", () => { state = { give: [], get: [] }; changed(true); });
    $("tkSwap").addEventListener("click", () => { state = { give: state.get, get: state.give }; changed(true); });
    $("tkShare").addEventListener("click", async () => {
        if (!state.give.length && !state.get.length) { window.cs2Toast?.(L("Önce skin ekle.", "Add skins first.")); return; }
        const link = shareLink();
        try {
            await navigator.clipboard.writeText(link);
            window.cs2Toast?.(L("Takas bağlantısı kopyalandı.", "Trade link copied."));
        } catch (e) { window.prompt(L("Bağlantıyı kopyala:", "Copy the link:"), link); }
    });
    document.addEventListener("cs2:currency", () => { if (result) render(); });

    /* ---------- başlangıç ---------- */

    SIDES.forEach(shell);
    renderVerdict();
    const tab = document.querySelector('.main-nav [data-tab="trade"]');
    let started = false;
    function start() {
        if (started) return;
        started = true;
        check();
    }
    tab?.addEventListener("click", start);
    function openShared() {
        if (!fromHash()) return;
        started = false;
        if (tab && !tab.classList.contains("active")) tab.click(); else start();
    }
    restore();
    window.addEventListener("hashchange", openShared);
    const boot = () => setTimeout(openShared, 0);
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
