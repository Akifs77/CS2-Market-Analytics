/* =========================================================
   SKINPULSE - RENGE GÖRE SKİN (renk.js)
   market.html "Renge göre" sekmesi: GET /colours/skins (server/renk.py).
   window.SPColours: hazır renkler; loadout.js'teki renk seçimi de kullanır.
========================================================= */
(function () {
    "use strict";
    window.SPColours = [
        { hex: "#c8202b", tr: "Kırmızı", en: "Red" }, { hex: "#e8731c", tr: "Turuncu", en: "Orange" },
        { hex: "#e6b422", tr: "Sarı / altın", en: "Yellow / gold" }, { hex: "#3f9b3f", tr: "Yeşil", en: "Green" },
        { hex: "#1fa7a0", tr: "Turkuaz", en: "Teal" }, { hex: "#2f66c9", tr: "Mavi", en: "Blue" },
        { hex: "#7a3fc0", tr: "Mor", en: "Purple" }, { hex: "#e06aa6", tr: "Pembe", en: "Pink" },
        { hex: "#8a5a35", tr: "Kahverengi", en: "Brown" }, { hex: "#2b2c30", tr: "Siyah", en: "Black" },
        { hex: "#8b9097", tr: "Gri", en: "Grey" }, { hex: "#eceded", tr: "Beyaz", en: "White" },
    ];

    const panel = document.getElementById("colourPanel");
    if (!panel || !window.SkinAra || typeof API_URL === "undefined") return;
    const { L, esc, safeImg, okColor, money, rate, pct } = window.SkinAra;
    const $ = (id) => document.getElementById(id);
    const CATS = [["", L("Hepsi", "All")], ["Knives", L("Bıçak", "Knives")], ["Gloves", L("Eldiven", "Gloves")], ["Rifles", L("Tüfek", "Rifles")],
        ["Pistols", L("Tabanca", "Pistols")], ["SMGs", "SMG"], ["Heavy", L("Ağır", "Heavy")]];
    const NAME = Object.fromEntries(window.SPColours.map((c) => [c.hex, L(c.tr, c.en)]));

    let picked = ["#c8202b"];
    let like = null;          // { name, base_name, image, colours }
    let category = "";
    let page = 1;
    let seq = 0;

    function paintPicker() {
        $("rkSwatches").innerHTML = window.SPColours.map((c) => `<button type="button" data-hex="${c.hex}" aria-pressed="${!like && picked.includes(c.hex)}">
            <i style="background:${c.hex}"></i>${esc(L(c.tr, c.en))}</button>`).join("");
        $("rkCats").innerHTML = CATS.map(([k, name]) => `<button type="button" data-cat="${k}" class="${k === category ? "active" : ""}" aria-pressed="${k === category}">${esc(name)}</button>`).join("");
        const box = $("rkSource");
        const own = like ? [] : picked.filter((h) => !NAME[h]);
        box.hidden = !like && !own.length;
        box.innerHTML = like
            ? `${safeImg(like.image) ? `<img src="${esc(like.image)}" alt="">` : ""}<span>${L(`<b>${esc(like.base_name)}</b> ile uyumlu skinler`, `Skins that go with <b>${esc(like.base_name)}</b>`)}</span>
               ${like.colours.map((h) => `<i style="background:${okColor(h)}"></i>`).join("")}<button type="button" class="ma-btn-sm" data-unlike>${L("Kaldır", "Remove")}</button>`
            : own.map((h) => `<button type="button" class="ma-btn-sm" data-drop="${h}"><i style="background:${h}"></i> ${h} ×</button>`).join("");
    }

    function card(r) {
        const img = safeImg(r.image);
        return `<button type="button" class="rk-card" data-open="${esc(r.market_hash_name)}">
            <span class="rk-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy">` : ""}</span>
            <span class="rk-bar" aria-hidden="true">${r.colours.map(([h, s]) => `<i style="background:${okColor(h)};flex:${Number(s) || 0}"></i>`).join("")}</span>
            <b>${esc(r.base_name)}</b>
            <span class="rk-foot"><span>${money(r.price)} <small>${esc(r.wear_short || "")}</small></span>
            ${r.change_7d == null ? "" : `<small class="${r.change_7d > 0 ? "ma-up" : r.change_7d < 0 ? "ma-down" : ""}">${pct(r.change_7d)}</small>`}</span></button>`;
    }

    async function load(more) {
        const my = ++seq;
        page = more ? page + 1 : 1;
        const qs = new URLSearchParams({ page, page_size: 24 });
        if (like) qs.set("like", like.name); else picked.forEach((h) => qs.append("hex", h));
        if (category) qs.set("category", category);
        const max = parseFloat($("rkMax").value);
        if (max > 0) qs.set("max_price", String(max / rate()));
        const grid = $("rkGrid");
        grid.setAttribute("aria-busy", "true");
        try {
            const res = await fetch(`${API_URL}/colours/skins?${qs}`);
            if (my !== seq) return;
            if (res.status === 404 && like) {
                like = null;
                paintPicker();
                window.cs2Toast?.(L("Bu skinin renk bilgisi henüz yok.", "There is no colour data for this skin yet."));
                load();
                return;
            }
            if (!res.ok) throw new Error(res.status);
            const data = await res.json();
            if (my !== seq) return;
            if (data.source) { like = { ...like, ...data.source }; paintPicker(); }
            const html = data.rows.map(card).join("");
            if (more) grid.insertAdjacentHTML("beforeend", html);
            else grid.innerHTML = html || `<p class="tu-empty">${L("Bu renk ve fiyatta skin yok. Fiyat sınırını yükselt ya da renklerden birini çıkar.", "No skin in this colour and price. Raise the price limit or remove a colour.")}</p>`;
            $("rkCount").textContent = data.total ? L(`${data.total} skin`, `${data.total} skins`) : "";
            $("rkMore").hidden = data.page * data.page_size >= data.total;
        } catch (e) {
            if (my !== seq) return;
            if (more) page -= 1;
            else grid.innerHTML = `<p class="tu-empty">${L("Liste şu an alınamadı.", "The list is not available right now.")} <button type="button" class="ma-btn-sm" data-rk-retry>${L("Tekrar dene", "Try again")}</button></p>`;
        } finally { if (my === seq) grid.removeAttribute("aria-busy"); }
    }

    function toggle(hex) {
        if (like) { like = null; picked = [hex]; }
        else if (picked.includes(hex)) { if (picked.length > 1) picked = picked.filter((h) => h !== hex); }
        else picked = [...picked, hex].slice(-3);
        paintPicker();
        load();
    }

    panel.addEventListener("click", (e) => {
        const t = e.target;
        const hex = t.closest("[data-hex]"), cat = t.closest("[data-cat]"), open = t.closest("[data-open]"), drop = t.closest("[data-drop]");
        if (hex) { toggle(hex.dataset.hex); panel.querySelector(`[data-hex="${hex.dataset.hex}"]`)?.focus({ preventScroll: true }); }
        else if (cat) { category = cat.dataset.cat; paintPicker(); load(); panel.querySelector(`[data-cat="${category}"]`)?.focus({ preventScroll: true }); }
        else if (drop) { picked = picked.filter((h) => h !== drop.dataset.drop); if (!picked.length) picked = ["#c8202b"]; paintPicker(); load(); }
        else if (t.closest("[data-unlike]")) { like = null; paintPicker(); load(); }
        else if (t.closest("[data-rk-retry]")) load();
        else if (open) window.MarketAll?.openSkin?.(open.dataset.open);
    });
    $("rkOwn").addEventListener("change", (e) => {
        const hex = e.target.value.toLowerCase();
        if (like || !picked.includes(hex)) toggle(hex);
    });
    $("rkMax").addEventListener("change", () => load());
    $("rkMore").addEventListener("click", () => load(true));
    $("rkSet").addEventListener("click", () => {
        const colours = like ? like.colours : picked;
        document.querySelector('.main-nav [data-tab="explorer"]')?.click();
        window.Loadout?.withColours(colours);
    });
    $("rkLike").placeholder = L("Elindeki skin: awp asiimov", "A skin you own: awp asiimov");
    $("rkLike").setAttribute("aria-label", L("Bir skine uyanları bul", "Find skins that match a skin"));
    window.SkinAra.attach($("rkLike"), $("rkLikeList"), (r) => {
        like = { name: r.market_hash_name, base_name: r.base_name, image: r.image, colours: [] };
        paintPicker();
        load();
    });
    document.addEventListener("cs2:currency", () => { if (started) load(); });

    paintPicker();
    let started = false;
    document.querySelector('.main-nav [data-tab="colours"]')?.addEventListener("click", () => {
        if (started) return;
        started = true;
        load();
    });
})();
