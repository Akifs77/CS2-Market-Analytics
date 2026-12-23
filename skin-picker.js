/* =========================================================
   SKINPULSE - SKİN SEÇİCİ (arama çubuklu)
   Fiyat Geçmişi, Karşılaştır, Fiyat Alarmları, Hızlı alarm ve
   Envanterim formlarındaki seçiciler.
   Takip edilen skinler + tüm skinler (Skinport, ~16 bin) içinden
   arama yapılır; aşınma (FN/MW/FT...) çiplerinden biri seçilebilir.

   Seçilen değer gizli <input> içine yazılır:
     "id:<takip id>"  -> takip edilen skin
     "<market_hash_name>" -> herhangi bir skin
========================================================= */

(function () {
    "use strict";

    const T = s => (window.t ? window.t(s) : s);
    const $ = id => document.getElementById(id);

    const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));

    const money = value => {
        if (value == null || value === "" || isNaN(Number(value))) return "";
        return typeof window.formatPrice === "function"
            ? window.formatPrice(Number(value))
            : `$${Number(value).toFixed(2)}`;
    };

    function trackedItems() {
        try {
            return typeof allItems !== "undefined" && Array.isArray(allItems) ? allItems : [];
        } catch (e) {
            return [];
        }
    }

    function trackedImage(item) {
        try {
            if (typeof getSkinImage === "function") return getSkinImage(item) || "";
        } catch (e) { /* boş */ }
        return item.image_url || "";
    }

    function trackedPrice(item) {
        try {
            if (typeof getItemPrice === "function") {
                const p = getItemPrice(item);
                if (p != null && !isNaN(Number(p))) return Number(p);
            }
        } catch (e) { /* boş */ }
        const raw = item.current_price ?? item.price;
        const num = Number(String(raw ?? "").replace(/[^0-9.]/g, ""));
        return isFinite(num) && num > 0 ? num : null;
    }

    function normalize(text) {
        return String(text || "")
            .toLowerCase()
            .normalize("NFD").replace(/[̀-ͯ]/g, "")
            .replace(/[^a-z0-9ıüşğöç ]+/g, " ")
            .replace(/\s+/g, " ")
            .trim();
    }

    function debounce(fn, wait) {
        let timer;
        return (...args) => {
            clearTimeout(timer);
            timer = setTimeout(() => fn(...args), wait);
        };
    }

    // Kayıtlarda (alarm, envanter) skin ya takip numarasıyla ya da tam adıyla durur.
    window.SkinRef = {
        // seçici değeri -> sunucuya giden alan
        body(ref) {
            if (!ref) return null;
            return ref.startsWith("id:") ? { item_id: Number(ref.slice(3)) } : { market_hash_name: ref };
        },
        // kayıt -> seçici değeri
        of: rec => rec.item_id ? `id:${Number(rec.item_id)}` : (rec.market_hash_name || ""),
        // kayıt -> skinin sayfası
        href: rec => rec.item_id ? `item.html?id=${Number(rec.item_id)}`
            : `market.html#skin=${encodeURIComponent(rec.market_hash_name || "")}`
    };

    class SkinPicker {
        constructor(host, onPick, trackedOnly) {
            this.host = host;
            this.trackedOnly = Boolean(trackedOnly);
            this.picked = null;          // seçili skin (fiyatıyla)
            this.input = host.querySelector(".sp-input");
            this.hidden = host.querySelector("input[type=hidden]");
            this.onPick = onPick;
            this.items = [];
            this.active = -1;
            this.requestId = 0;
            this.label = "";

            host.classList.add("ma-search-host");
            this.input.setAttribute("autocomplete", "off");
            this.input.setAttribute("spellcheck", "false");
            this.input.placeholder = T("Skin ara: ak redline ft, kelebek fade...");

            this.box = document.createElement("div");
            this.box.className = "ma-dropdown sp-dropdown";
            this.box.hidden = true;
            host.appendChild(this.box);

            this.clear = document.createElement("button");
            this.clear.type = "button";
            this.clear.className = "sp-clear";
            this.clear.title = T("Temizle");
            this.clear.setAttribute("aria-label", this.clear.title);
            this.clear.textContent = "✕";
            this.clear.hidden = true;
            this.input.insertAdjacentElement("afterend", this.clear);

            this.fetchRemote = debounce(query => this.search(query), 200);
            this.bind();
        }

        bind() {
            this.input.addEventListener("focus", () => {
                this.input.select();
                this.render(this.input.value === this.label ? "" : this.input.value.trim());
            });

            this.input.addEventListener("input", () => {
                const query = this.input.value.trim();
                this.clear.hidden = !this.input.value;
                this.render(query);
            });

            this.input.addEventListener("keydown", event => {
                if (event.key === "ArrowDown") { event.preventDefault(); this.move(1); }
                else if (event.key === "ArrowUp") { event.preventDefault(); this.move(-1); }
                else if (event.key === "Escape") { this.close(); this.input.blur(); }
                else if (event.key === "Enter") {
                    event.preventDefault();
                    const index = this.active >= 0 ? this.active : 0;
                    if (this.items[index]) this.choose(this.items[index]);
                }
            });

            this.input.addEventListener("blur", () => {
                // Seçim yapmadan çıkılırsa son seçili skinin adı geri gelir.
                setTimeout(() => {
                    if (!this.host.contains(document.activeElement)) {
                        this.close();
                        this.input.value = this.label;
                        this.clear.hidden = !this.label;
                    }
                }, 150);
            });

            this.clear.addEventListener("click", () => {
                this.set("", "");
                if (this.onPick) this.onPick(null);
                this.input.focus();
                this.render("");
            });

            this.box.addEventListener("mousedown", event => event.preventDefault());
            this.box.addEventListener("click", event => {
                const chip = event.target.closest(".ma-chip[data-ref]");
                if (chip) {
                    this.choose({ ref: chip.dataset.ref, label: chip.dataset.label, price: Number(chip.dataset.price) || null });
                    return;
                }
                const button = event.target.closest(".ma-dd-item");
                if (button) this.choose(this.items[Number(button.dataset.index)]);
            });

            document.addEventListener("click", event => {
                if (!this.host.contains(event.target)) this.close();
            });
        }

        set(ref, label, price) {
            this.picked = ref ? { ref, label, price: price ?? null } : null;
            this.hidden.value = ref || "";
            this.label = label || "";
            this.input.value = this.label;
            this.clear.hidden = !this.label;
        }

        choose(item) {
            if (!item) return;
            this.set(item.ref, item.label, item.price);
            this.close();
            this.input.blur();
            if (this.onPick) this.onPick(item);
        }

        close() {
            this.box.hidden = true;
            this.active = -1;
        }

        move(step) {
            const buttons = [...this.box.querySelectorAll(".ma-dd-item")];
            if (!buttons.length) return;
            this.active = (this.active + step + buttons.length) % buttons.length;
            buttons.forEach((b, i) => b.classList.toggle("active", i === this.active));
            buttons[this.active].scrollIntoView({ block: "nearest" });
        }

        trackedMatches(query) {
            const words = normalize(query).split(" ").filter(Boolean);
            return trackedItems()
                .filter(item => {
                    const name = normalize(item.name);
                    return words.every(w => name.includes(w));
                })
                .slice(0, query ? 4 : 30)
                .map(item => ({
                    type: "tracked",
                    ref: `id:${Number(item.id)}`,
                    label: item.name,
                    name: item.name,
                    image: trackedImage(item),
                    price: trackedPrice(item)
                }));
        }

        render(query, remote) {
            const tracked = this.trackedMatches(query);
            const trackedNames = new Set(tracked.map(t => normalize(t.name)));
            const trackedIds = new Set(tracked.map(t => t.ref));

            const skins = (remote || [])
                .filter(r => r.market_hash_name)
                .filter(r => !(r.tracked_id && trackedIds.has(`id:${r.tracked_id}`)))
                .filter(r => !trackedNames.has(normalize(r.market_hash_name)))
                .map(r => ({
                    type: "skin",
                    ref: r.tracked_id ? `id:${r.tracked_id}` : r.market_hash_name,
                    label: r.market_hash_name,
                    name: r.base_name,
                    sub: [r.wear, r.weapon].filter(Boolean).join(" · "),
                    image: r.image,
                    rarity: r.rarity_color,
                    price: r.price,
                    wears: r.wears || [],
                    current: r.market_hash_name
                }));

            this.items = [...tracked, ...skins];
            this.active = -1;

            let html = "";
            if (tracked.length) {
                html += `<div class="ma-dd-group">${esc(T("Takip edilenler"))}</div>`;
                html += tracked.map((item, i) => this.rowHTML(item, i)).join("");
            }
            if (this.trackedOnly) {
                if (!tracked.length) html += `<div class="ma-dd-empty">${esc(T("Sonuç yok."))}</div>`;
                html += `<div class="ma-dd-hint">${esc(T("Yerelde yalnızca takip edilen skinler seçilebilir. Başka bir skin için önce onu takip listesine ekle."))}</div>`;
            } else if (query) {
                html += `<div class="ma-dd-group">${esc(T("Tüm skinler"))}</div>`;
                if (remote === undefined) {
                    html += `<div class="ma-dd-empty">${esc(T("Aranıyor..."))}</div>`;
                } else if (remote === null) {
                    html += `<div class="ma-dd-empty">${esc(T("Tüm skin listesi şu an yüklenemedi; takip edilenlerden seçebilirsin."))}</div>`;
                } else if (!skins.length) {
                    html += `<div class="ma-dd-empty">${esc(T("Sonuç yok. Farklı yazmayı dene (ör. ak redline ft)."))}</div>`;
                } else {
                    html += skins.map((item, i) => this.rowHTML(item, tracked.length + i)).join("");
                }
            } else {
                html += `<div class="ma-dd-hint">${esc(T("Tüm skinler için yazmaya başla (ör. awp asiimov, kelebek fade, st ak redline ft)."))}</div>`;
            }

            this.box.innerHTML = html;
            this.box.hidden = false;

            if (query && remote === undefined && !this.trackedOnly) this.fetchRemote(query);
        }

        rowHTML(item, index) {
            const image = item.image
                ? `<img src="${esc(item.image)}" alt="" loading="lazy" onerror="this.remove()">`
                : "";
            const chips = (item.wears || []).length > 1
                ? `<div class="ma-dd-chips">${item.wears.map(w => `
                    <span class="ma-chip${w.market_hash_name === item.current ? " active" : ""}"
                          data-ref="${esc(w.market_hash_name)}" data-label="${esc(w.market_hash_name)}" data-price="${esc(w.price ?? "")}"
                          title="${esc(w.wear)}${w.price ? " · " + esc(money(w.price)) : ""}">${esc(w.short || w.wear)}</span>`).join("")}</div>`
                : "";
            const sub = item.type === "tracked" ? "" : item.sub;
            return `
                <button type="button" class="ma-dd-item" data-index="${index}" style="--rarity:${esc(item.rarity || "transparent")}">
                    <span class="ma-dd-img">${image}</span>
                    <span class="ma-dd-main">
                        <span class="ma-dd-name" data-no-i18n>${esc(item.name)}</span>
                        <span class="ma-dd-sub">${esc(sub || "")}</span>
                        ${chips}
                    </span>
                    <span class="ma-dd-right"><span class="ma-dd-price">${esc(money(item.price))}</span></span>
                </button>`;
        }

        async search(query) {
            const id = ++this.requestId;
            let results = null;
            try {
                const response = await fetch(`${API_URL}/market/search?q=${encodeURIComponent(query)}&limit=12`);
                if (response.ok) results = (await response.json()).results || [];
            } catch (e) {
                results = null;
            }
            // Bu arada kullanıcı yazmaya devam ettiyse eski sonucu gösterme.
            if (id !== this.requestId || this.input.value.trim() !== query || this.box.hidden) return;
            this.render(query, results);
        }
    }

    function setup() {
        const pickers = {};
        document.querySelectorAll(".skin-picker[data-picker]").forEach(host => {
            const kind = host.dataset.picker;
            // Alarm ve envanter yerelde market.db'ye yazılır; orada yalnızca takip edilenler var.
            const stored = ["alert", "quick", "inventory"].includes(kind);
            pickers[kind] = new SkinPicker(host, item => {
                if (stored) {
                    document.dispatchEvent(new CustomEvent("cs2:skin-picked", { detail: { kind, item } }));
                    return;
                }
                if (!item) return;
                if (kind === "history" && typeof loadPriceHistory === "function") {
                    loadPriceHistory();
                }
                if ((kind === "compare1" || kind === "compare2") &&
                    $("compareItem1")?.value && $("compareItem2")?.value &&
                    typeof compareItems === "function") {
                    compareItems();
                }
            }, stored && !(window.CS2Store && window.CS2Store.browserMode));
        });
        window.SkinPickers = pickers;
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setup);
    } else {
        setup();
    }
})();
