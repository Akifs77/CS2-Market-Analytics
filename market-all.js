/* =========================================================
   SKINPULSE - TÜM SKİNLER
   ---------------------------------------------------------
   market.html'de script.js / extras.js'den SONRA yüklenir.
   1) Akıllı arama: #searchInput'a resimli otomatik tamamlama,
      yazım hatası toleransı, takma adlar (kelebek, deagle...),
      aşınma (fn/mw/ft/ww/bs) ve StatTrak (st) kısaltmaları.
   2) Tüm Skinler tablosu: Skinport satış özetinden her skin için
      fiyat, 24s/7G/30G değişim, hacim, likidite, 30 günlük tahmin
      ve sinyal. Filtre, sıralama, sayfalama.
   3) Skin analiz penceresi: tek skinin detayı + talep üzerine
      Steam geçmişiyle derin analiz (grafik, model tahmini).
   4) Genel Bakış'ta "Tüm Piyasa" özeti (yükselen/düşen, en çok
      kazanan/kaybeden, en çok işlem gören).
   Backend uç noktaları: /market/search, /market/all,
   /market/movers, /market/skin, /market/status, /market/refresh
========================================================= */

(function () {
    "use strict";

    const API = (typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000").replace(/\/$/, "");
    const RECENT_KEY = "cs2RecentSearches";
    const FILTER_KEY = "cs2AllSkinsFilters";

    const T = s => (window.t ? window.t(s) : s);
    const LOCALE = (window.I18N && window.I18N.locale) || "tr-TR";
    const $ = id => document.getElementById(id);
    const IS_EN = !!(window.I18N && window.I18N.lang === "en");
    // Sözlükte olmayan yeni metinler: iki dil yan yana yazılır.
    const L = (tr, en) => (IS_EN ? en : tr);

    const WEAR_SHORT = {
        "Factory New": "FN", "Minimal Wear": "MW", "Field-Tested": "FT",
        "Well-Worn": "WW", "Battle-Scarred": "BS"
    };

    function esc(value) {
        return String(value ?? "").replace(/[&<>"']/g, ch => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
        })[ch]);
    }

    function money(value) {
        if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
        if (typeof window.formatPrice === "function") return window.formatPrice(Number(value));
        return "$" + Number(value).toFixed(2);
    }

    function pct(value, digits = 1) {
        if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
        const n = Number(Number(value).toFixed(digits)) || 0;     // önce yuvarla: "-0.0%" yazmasın
        return `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;
    }

    function pctClass(value) {
        if (value === null || value === undefined) return "ma-muted";
        if (value > 0.05) return "ma-up";
        if (value < -0.05) return "ma-down";
        return "ma-muted";
    }

    function num(value) {
        // Bilinmeyen sayı (null) 0 değildir
        return value === null || value === undefined ? "—" : Number(value || 0).toLocaleString(LOCALE);
    }

    function ago(iso) {
        if (!iso) return "—";
        const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
        if (minutes < 1) return T("az önce");
        if (minutes < 60) return `${minutes} ${T("dk önce")}`;
        const hours = Math.round(minutes / 60);
        if (hours < 48) return `${hours} ${T("sa önce")}`;
        return `${Math.round(hours / 24)} ${T("gün önce")}`;
    }

    function debounce(fn, wait) {
        let timer = null;
        return (...args) => {
            clearTimeout(timer);
            timer = setTimeout(() => fn(...args), wait);
        };
    }

    async function getJSON(path, options) {
        const response = await fetch(API + path, options);
        if (!response.ok) {
            let detail = "";
            try { detail = (await response.json()).detail || ""; } catch (e) { /* boş */ }
            const error = new Error(detail || `HTTP ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return response.json();
    }

    // Ziyaretçiye gösterilen hata metni. Sunucunun ham mesajı (kurulum komutu,
    // istisna metni) burada bilerek gösterilmez; gerekirse konsola yazılır.
    function backendHint(error) {
        if (error && error.message) console.info("SkinPulse:", error.status || "", error.message);
        if (error && error.status === 403) {
            return T("Bu işlem herkese açık sitede kapalı.");
        }
        if (error && error.status === 429) {
            return L("Çok hızlı istek geldi. Birkaç saniye sonra tekrar dene.", "Too many requests. Try again in a few seconds.");
        }
        if (error && error.status === 404 && IS_LOCAL_SITE) {
            return T("Yeni özellik için backend'i yeniden başlatın (python -m uvicorn main:app --reload).");
        }
        if (error && !error.status) {
            return L("Sunucuya ulaşılamadı. Bağlantını kontrol edip tekrar dene.", "Could not reach the server. Check your connection and try again.");
        }
        return L("Piyasa verisi şu an alınamıyor. Biraz sonra tekrar dene.", "Market data is not available right now. Try again in a little while.");
    }

    // Sunucunun last_error alanı için sade metin (ham hata gösterilmez).
    function staleHint(status) {
        if (!status || !status.last_error) return "";
        const own = status.last_error_text;       // sunucunun ziyaretçi için yazdığı iki dilli metin
        if (own && own.tr && own.en) return L(own.tr, own.en);
        return status.count
            ? L("yeni fiyatlar şu an alınamıyor, son kayıtlı fiyatlar gösteriliyor", "new prices are not available right now, showing the last saved ones")
            : L("Piyasa verisi şu an alınamıyor. Biraz sonra tekrar dene.", "Market data is not available right now. Try again in a little while.");
    }

    // Skinin arama motorlarına açık fiyat sayfası (server/seo.py ile aynı kısaltma kuralı).
    function skinPage(baseName) {
        const slug = String(baseName || "").replace(/[★™|]/g, " ").normalize("NFKD").replace(/[^\x00-\x7f]/g, "")
            .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "skin";
        return `${API}${IS_EN ? "/en" : ""}/skin/${slug}`;
    }

    // Satırdaki skin bağlantısı: düz tıklama pencereyi açar, Ctrl/orta tuş sayfayı yeni sekmede açar.
    function opensWindow(event) {
        const link = event.target.closest("a.ma-link");
        if (!link) return true;
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.button) return false;
        event.preventDefault();
        return true;
    }

    // ---------- tablo başlıkları (Tüm Skinler + Kasalar) ----------

    const COLS = ["name", "price", "24h", "7d", "30d", "vol", "fc", "sig", "last"];

    function setupHeads(head) {
        if (!head) return;
        head.querySelectorAll("th").forEach((th, i) => {
            th.scope = "col";
            if (COLS[i]) th.classList.add("ma-c-" + COLS[i]);
            if (!th.dataset.sort || th.querySelector("button")) return;
            const button = document.createElement("button");
            button.type = "button";
            button.className = "ma-th-btn";
            while (th.firstChild) button.appendChild(th.firstChild);
            th.appendChild(button);
        });
    }

    function paintHeads(head, key, order) {
        head?.querySelectorAll("th[data-sort]").forEach(th => {
            const on = th.dataset.sort === key;
            th.classList.toggle("sorted", on);
            th.dataset.order = on ? order : "";
            th.setAttribute("aria-sort", on ? (order === "asc" ? "ascending" : "descending") : "none");
        });
    }

    // Başlıktan seçilen sıralama kutuda yoksa (ör. satışı azdan çoğa) kutu boş kalmasın.
    function paintSort(select, value) {
        if (!select) return;
        let extra = select.querySelector("option[data-from-head]");
        if (extra && extra.value !== value) { extra.remove(); extra = null; }
        if (!extra && !Array.from(select.options).some(o => o.value === value)) {
            extra = new Option(L("Sütun başlığına göre", "By column header"), value);
            extra.dataset.fromHead = "1";
            select.add(extra);
        }
        select.value = value;
    }

    // Telefonda gizlenen sütunların özeti: adın altındaki ve fiyatın altındaki küçük satır.
    const phoneSub = r => `<span class="ma-m"> · ${num(r.volume_30d)} ${L("satış", "sales")}</span>`;
    const phoneChange = r => `<small class="ma-m ma-m-ch ${pctClass(r.change_7d)}">${esc(T("7G"))} ${pct(r.change_7d)}</small>`;

    const SIGNAL = {
        cheap: { label: "Ucuz görünüyor", cls: "ma-sig-cheap" },
        neutral: { label: "Nötr", cls: "ma-sig-neutral" },
        expensive: { label: "Pahalı görünüyor", cls: "ma-sig-exp" },
        unknown: { label: "Veri az", cls: "ma-sig-unknown" }
    };
    const LIQ = { high: "Yüksek", medium: "Orta", low: "Düşük", none: "Satış yok" };
    const CONF = { high: "güven yüksek", medium: "güven orta", low: "güven düşük" };
    const VARIANT_LABEL = { normal: "", stattrak: "StatTrak™", souvenir: "Souvenir" };

    function signalBadge(sig) {
        const meta = SIGNAL[(sig && sig.key) || "unknown"] || SIGNAL.unknown;
        return `<span class="ma-sig ${meta.cls}">${esc(T(meta.label))}</span>`;
    }

    function displayName(row) {
        return row.market_hash_name || row.base_name || "";
    }

    function steamLink(name) {
        return `https://steamcommunity.com/market/listings/730/${encodeURIComponent(name)}`;
    }

    // --------------------------------------------------
    // 1) AKILLI ARAMA (otomatik tamamlama)
    // --------------------------------------------------

    const search = {
        input: null,
        box: null,
        items: [],
        active: -1,
        lastQuery: "",
        controller: null
    };

    function recentList() {
        try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]").slice(0, 6); }
        catch (e) { return []; }
    }

    function rememberSearch(text) {
        const value = String(text || "").trim();
        if (value.length < 2) return;
        const list = recentList().filter(x => x.toLowerCase() !== value.toLowerCase());
        list.unshift(value);
        try { localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 6))); } catch (e) { /* boş */ }
    }

    function trackedMatches(query) {
        if (typeof allItems === "undefined" || !Array.isArray(allItems) || !query) return [];
        const words = norm(query).split(" ").filter(Boolean);      // İ/ı ve tire farkı takılmasın
        if (!words.length) return [];
        return allItems.filter(item => {
            const name = norm(`${item.market_hash_name || ""} ${item.name || ""}`);
            return words.every(w => WEAR_WORD[w]
                ? (item.wear || item.market_hash_name || "").includes(WEAR_WORD[w])
                : name.includes(w === "st" ? "stattrak" : w));
        }).slice(0, 3);
    }

    // Takip listesi kartlarını da akıllı filtrele (aşınma kısaltması, tire, sıra farkı).
    const WEAR_WORD = { fn: "Factory New", mw: "Minimal Wear", ft: "Field-Tested", ww: "Well-Worn", bs: "Battle-Scarred" };
    const norm = text => String(text || "").replace(/[İIı]/g, "i").toLowerCase().replace(/[™★|()]/g, " ").replace(/-/g, "").replace(/\s+/g, " ").trim();

    function filterTrackedCards(query) {
        if (typeof allItems === "undefined" || typeof displayItems !== "function") return;
        const words = norm(query).split(" ").filter(Boolean);
        if (!words.length) return;
        try {
            filteredItems = allItems.filter(item => {
                const hay = norm(`${item.market_hash_name || ""} ${item.name || ""} ${item.weapon || ""}`);
                return words.every(w => {
                    if (WEAR_WORD[w]) return (item.wear || item.market_hash_name || "").includes(WEAR_WORD[w]);
                    if (w === "st") return hay.includes("stattrak");
                    return hay.includes(w);
                });
            });
            displayItems();
        } catch (e) { /* script.js değişkenleri yoksa sessiz geç */ }
    }

    function highlight(name, query) {
        let html = esc(name);
        const words = String(query || "").toLowerCase().split(/\s+/).filter(w => w.length >= 2);
        if (!words.length) return html;
        // Tek geçiş: ikinci kelime, ilkinin eklediği <mark> etiketini ya da &amp; kodunu bozmasın.
        const safe = words.map(w => esc(w).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
        html = html.replace(new RegExp(`(&(?:amp|lt|gt|quot|#39);)|(${safe})`, "ig"),
            (all, entity, hit) => (hit ? `<mark>${hit}</mark>` : all));
        return html;
    }

    function renderDropdown(query, data, error) {
        const box = search.box;
        if (!box) return;
        search.items = [];
        let html = "";

        if (!query) {
            const recent = recentList();
            if (recent.length) {
                html += `<div class="ma-dd-group">${esc(T("Son aramalar"))}</div>`;
                recent.forEach(text => {
                    search.items.push({ type: "recent", text });
                    html += `<button type="button" class="ma-dd-item ma-dd-recent" data-index="${search.items.length - 1}">
                        <span class="ma-dd-icon">↺</span><span data-no-i18n>${esc(text)}</span></button>`;
                });
            }
            html += `<div class="ma-dd-hint">${esc(T("İpucu: 'ak redline ft', 'st awp asiimov', 'kelebek fade', 'deagle blaze' gibi yazabilirsin."))}</div>`;
            box.innerHTML = html;
            search.active = -1;
            showDropdown();
            return;
        }

        const tracked = trackedMatches(query);
        if (tracked.length) {
            html += `<div class="ma-dd-group">${esc(T("Takip ettiklerin"))}</div>`;
            tracked.forEach(item => {
                search.items.push({ type: "tracked", id: item.id });
                const image = typeof getSkinImage === "function" ? getSkinImage(item) : item.image_url;
                html += `<button type="button" class="ma-dd-item" data-index="${search.items.length - 1}">
                    <span class="ma-dd-img">${image ? `<img src="${esc(smallSkinImage(image))}" alt="" loading="lazy">` : ""}</span>
                    <span class="ma-dd-main"><span class="ma-dd-name" data-no-i18n>${highlight(item.market_hash_name || item.name, query)}</span>
                    <span class="ma-dd-sub">${esc(T("Takipte"))} · ${esc(T("detay sayfası"))}</span></span>
                    <span class="ma-dd-price">${money(item.price)}</span></button>`;
            });
        }

        if (error) {
            html += `<div class="ma-dd-empty">${esc(backendHint(error))}</div>`;
        } else if (data) {
            const results = data.results || [];
            if (results.length) {
                html += `<div class="ma-dd-group">${esc(T("Tüm skinler"))}${data.wear ? ` · ${esc(data.wear)}` : ""}${data.variant && data.variant !== "normal" ? ` · ${esc(VARIANT_LABEL[data.variant])}` : ""}</div>`;
            }
            results.forEach(r => {
                search.items.push({ type: "skin", name: r.market_hash_name, base: r.base_name });
                const chips = (r.wears || []).map(w =>
                    `<span class="ma-chip ${w.market_hash_name === r.market_hash_name ? "active" : ""}" data-name="${esc(w.market_hash_name)}" title="${esc(w.wear)} · ${esc(money(w.price))}">${esc(w.short)}</span>`
                ).join("");
                const variant = r.variant && r.variant !== "normal" ? `<span class="ma-tag">${esc(VARIANT_LABEL[r.variant])}</span>` : "";
                html += `<button type="button" class="ma-dd-item" data-index="${search.items.length - 1}" style="--rarity:${esc(r.rarity_color || "#555")}">
                    <span class="ma-dd-img">${r.image ? `<img src="${esc(smallSkinImage(r.image))}" alt="" loading="lazy">` : ""}</span>
                    <span class="ma-dd-main">
                        <span class="ma-dd-name" data-no-i18n>${variant}${highlight(r.base_name, query)}</span>
                        <span class="ma-dd-sub"><span data-no-i18n>${esc(r.weapon || "")}${r.rarity ? " · " + esc(r.rarity) : ""}</span>${r.tracked_id ? ` · <b>${esc(T("Takipte"))}</b>` : ""}</span>
                        <span class="ma-dd-chips">${chips}</span>
                    </span>
                    <span class="ma-dd-right">
                        <span class="ma-dd-price">${r.market_hash_name ? money(r.price) : `<small>${esc(T("satış yok"))}</small>`}</span>
                        ${r.wear ? `<small class="ma-muted" data-no-i18n>${esc(WEAR_SHORT[r.wear] || r.wear)}</small>` : ""}
                        ${r.change_7d !== null && r.change_7d !== undefined ? `<small class="${pctClass(r.change_7d)}">${esc(T("7G"))} ${pct(r.change_7d)}</small>` : ""}
                    </span></button>`;
            });
            if (!results.length && !tracked.length) {
                html += `<div class="ma-dd-empty">${esc(T("Eşleşen skin bulunamadı. Farklı yazmayı dene."))}</div>`;
            }
            html += `<button type="button" class="ma-dd-footer" data-action="table">${esc(T("Tüm sonuçları tabloda göster"))} <kbd>Enter</kbd></button>`;
        } else {
            html += `<div class="ma-dd-empty">${esc(T("Aranıyor..."))}</div>`;
        }

        box.innerHTML = html;
        search.active = -1;
        showDropdown();
    }

    function showDropdown() {
        search.box.hidden = false;
        search.input.setAttribute("aria-expanded", "true");
        search.input.removeAttribute("aria-activedescendant");
        search.box.querySelectorAll(".ma-dd-item").forEach((b, i) => {
            b.id = "maDd" + i;
            b.setAttribute("role", "option");
            b.setAttribute("aria-selected", "false");
        });
    }

    const fetchSuggestions = debounce(async query => {
        if (search.controller) search.controller.abort();
        search.controller = new AbortController();
        try {
            const data = await getJSON(`/market/search?q=${encodeURIComponent(query)}&limit=7`, {
                signal: search.controller.signal
            });
            if (query === search.lastQuery) renderDropdown(query, data, null);
        } catch (error) {
            if (error.name === "AbortError") return;
            if (query === search.lastQuery) renderDropdown(query, null, error);
        }
    }, 180);

    function closeDropdown() {
        if (search.box) search.box.hidden = true;
        search.input?.setAttribute("aria-expanded", "false");
        search.input?.removeAttribute("aria-activedescendant");
        search.active = -1;
        search.lastQuery = null;      // yoldaki öneri cevabı kapanan listeyi geri açmasın
    }

    function chooseItem(index) {
        const item = search.items[index];
        if (!item) return;
        if (item.type === "recent") {
            search.input.value = item.text;
            search.input.dispatchEvent(new Event("input", { bubbles: true }));
            search.input.focus();
            return;
        }
        rememberSearch(search.input.value);
        closeDropdown();
        if (item.type === "tracked") {
            window.location.href = `item.html?id=${Number(item.id)}`;
            return;
        }
        if (item.type === "skin") {
            if (item.name) openSkin(item.name);
            else applyTableQuery(item.base);
        }
    }

    function moveActive(step) {
        if (search.box && search.box.hidden) { openDropdown(); return; }
        const buttons = search.box ? [...search.box.querySelectorAll(".ma-dd-item")] : [];
        if (!buttons.length) return;
        if (search.active < 0 && step < 0) search.active = 0;      // ↑ ile sondan başla
        search.active = (search.active + step + buttons.length) % buttons.length;
        buttons.forEach((b, i) => {
            b.classList.toggle("active", i === search.active);
            b.setAttribute("aria-selected", String(i === search.active));
        });
        search.input.setAttribute("aria-activedescendant", buttons[search.active].id);
        buttons[search.active].scrollIntoView({ block: "nearest" });
    }

    function openDropdown() {
        search.lastQuery = search.input.value.trim();
        if (search.lastQuery) fetchSuggestions(search.lastQuery);
        renderDropdown(search.lastQuery, null, null);
    }

    function setupSearch() {
        const input = $("searchInput");
        if (!input) return;
        search.input = input;
        input.setAttribute("autocomplete", "off");
        input.setAttribute("spellcheck", "false");
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "false");
        input.setAttribute("aria-controls", "maDropdown");
        input.placeholder = T("Skin ara: ak redline ft, st awp asiimov, kelebek fade...");

        const area = input.closest(".search-area") || input.parentElement;
        area.classList.add("ma-search-host");

        const box = document.createElement("div");
        box.className = "ma-dropdown";
        box.id = "maDropdown";
        box.setAttribute("role", "listbox");
        box.setAttribute("aria-label", T("Tüm skinler"));
        box.hidden = true;
        area.appendChild(box);
        search.box = box;

        const clear = document.createElement("button");
        clear.type = "button";
        clear.className = "ma-clear";
        clear.title = T("Temizle");
        clear.setAttribute("aria-label", clear.title);
        clear.textContent = "✕";
        clear.hidden = true;
        input.insertAdjacentElement("afterend", clear);
        clear.addEventListener("click", () => {
            input.value = "";
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.focus();
        });

        input.addEventListener("input", () => {
            const query = input.value.trim();
            clear.hidden = !query;
            search.lastQuery = query;
            if (!query) {
                renderDropdown("", null, null);
            } else {
                renderDropdown(query, null, null);
                fetchSuggestions(query);
            }
            filterTrackedCards(query);
            tableQueryFromSearch(query);
        });

        input.addEventListener("focus", openDropdown);
        input.addEventListener("blur", closeDropdown);      // Tab ile çıkınca liste açık kalmasın

        input.addEventListener("keydown", event => {
            if (event.key === "ArrowDown") { event.preventDefault(); moveActive(1); }
            else if (event.key === "ArrowUp") { event.preventDefault(); moveActive(-1); }
            else if (event.key === "Escape" && !box.hidden) { event.preventDefault(); closeDropdown(); }
            else if (event.key === "Enter") {
                event.preventDefault();
                if (search.active >= 0) {
                    const button = search.box.querySelectorAll(".ma-dd-item")[search.active];
                    chooseItem(Number(button.dataset.index));
                } else {
                    rememberSearch(input.value);
                    closeDropdown();
                    applyTableQuery(input.value.trim(), true);
                }
            }
        });

        box.addEventListener("mousedown", event => event.preventDefault()); // input odağı kaybolmasın
        box.addEventListener("click", event => {
            const chip = event.target.closest(".ma-chip[data-name]");
            if (chip) {
                rememberSearch(input.value);
                closeDropdown();
                openSkin(chip.dataset.name);
                return;
            }
            if (event.target.closest("[data-action=table]")) {
                rememberSearch(input.value);
                closeDropdown();
                applyTableQuery(input.value.trim(), true);
                return;
            }
            const button = event.target.closest(".ma-dd-item");
            if (button) chooseItem(Number(button.dataset.index));
        });

        document.addEventListener("click", event => {
            if (!area.contains(event.target)) closeDropdown();
        });

        // Klavye kısayolu: "/" ile aramaya odaklan.
        document.addEventListener("keydown", event => {
            if (event.ctrlKey || event.metaKey || event.altKey || window.SPDialog?.isOpen()) return;      // pencere açıkken arka plan değişmesin
            if (event.key === "/" && !/input|textarea|select/i.test(document.activeElement?.tagName || "") && !document.activeElement?.isContentEditable) {
                const marketTab = document.querySelector('[data-tab="market"]');
                if (marketTab && !$("tab-market")?.classList.contains("active")) marketTab.click();
                event.preventDefault();
                input.focus();
            }
        });
    }

    // --------------------------------------------------
    // 2) TÜM SKİNLER TABLOSU
    // --------------------------------------------------

    const table = {
        state: {
            q: "", wear: "", variant: "normal", category: "", rarity: "", signal: "", trend: "",
            min_price: "", max_price: "", min_volume: "1", sort: "importance", order: "desc", page: 1, page_size: 25
        },
        loading: false,
        controller: null
    };

    function loadSavedFilters() {
        try {
            const saved = JSON.parse(localStorage.getItem(FILTER_KEY) || "{}");
            Object.keys(table.state).forEach(key => {
                if (key in saved && key !== "q" && key !== "page") table.state[key] = saved[key];
            });
            // Eski kayıtlarda varsayılan sıralama "volume" idi; yeni varsayılan: önce önemli skinler.
            if (!saved.v2 && table.state.sort === "volume") table.state.sort = "importance";
        } catch (e) { /* boş */ }
    }

    function saveFilters() {
        try { localStorage.setItem(FILTER_KEY, JSON.stringify({ ...table.state, v2: true })); } catch (e) { /* boş */ }
    }

    const tableQueryFromSearch = debounce(query => {
        table.state.q = query;
        table.state.page = 1;
        syncPanelSearch();
        loadTable();
    }, 350);

    // Tüm Skinler panelinin kendi arama kutusu (#maSearch): sadece bu tabloyu filtreler.
    function syncPanelSearch() {
        const box = $("maSearch");
        if (box && document.activeElement !== box && box.value.trim() !== table.state.q) box.value = table.state.q;
        const clear = $("maSearchClear");
        if (clear) clear.hidden = !(box && box.value);
    }

    function setupPanelSearch() {
        const box = $("maSearch");
        if (!box) return;
        const clear = $("maSearchClear");
        const run = debounce(() => {
            const query = box.value.trim();
            if (query === table.state.q) return;
            table.state.q = query;
            table.state.page = 1;
            loadTable();
        }, 300);
        box.addEventListener("input", () => {
            if (clear) clear.hidden = !box.value;
            const hint = $("maSearchHint");
            if (hint && box.value.trim()) hint.textContent = T("Aranıyor...");
            run();
        });
        box.addEventListener("keydown", event => {
            if (event.key === "Enter") {
                event.preventDefault();
                table.state.q = box.value.trim();
                table.state.page = 1;
                loadTable();
            } else if (event.key === "Escape" && box.value) {
                event.preventDefault();
                box.value = "";
                box.dispatchEvent(new Event("input", { bubbles: true }));
            }
        });
        clear?.addEventListener("click", () => {
            box.value = "";
            box.dispatchEvent(new Event("input", { bubbles: true }));
            box.focus();
        });
        syncPanelSearch();
    }

    function applyTableQuery(query, scroll) {
        table.state.q = query || "";
        table.state.page = 1;
        if (search.input && search.input.value.trim() !== table.state.q) search.input.value = table.state.q;
        syncPanelSearch();
        loadTable();
        if (scroll) $("allSkinsPanel")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function syncControls() {
        const s = table.state;
        const set = (id, value) => { const el = $(id); if (el) el.value = value; };
        set("maWear", s.wear);
        set("maVariant", s.variant);
        set("maCategory", s.category);
        set("maRarity", s.rarity);
        set("maSignal", s.signal);
        set("maTrend", s.trend);
        // Kutular seçili para birimini gösterir; süzgeç her zaman USD saklanır.
        const rate = fxRate();
        const shown = v => (v === "" || v == null ? "" : String(+(Number(v) * rate).toFixed(2)));
        [["maMinPrice", s.min_price, "Min"], ["maMaxPrice", s.max_price, "Max"]].forEach(([id, value, label]) => {
            const el = $(id);
            if (!el) return;
            if (document.activeElement !== el) el.value = shown(value);
            el.placeholder = `${label} ${rate !== 1 ? "₺" : "$"}`;
            el.setAttribute("aria-label", label === "Min" ? L("En düşük fiyat", "Lowest price") : L("En yüksek fiyat", "Highest price"));
        });
        set("maMinVolume", s.min_volume);
        paintSort($("maSort"), `${s.sort}:${s.order}`);
        document.querySelectorAll("#maWearChips [data-wear]").forEach(b =>
            { b.classList.toggle("active", b.dataset.wear === s.wear); b.setAttribute("aria-pressed", String(b.dataset.wear === s.wear)); });
        syncFilterToggle();
    }

    // Telefonda süzgeçler tek "Filtrele" düğmesinin arkasında durur (market-all.css).
    let filterToggle = null;

    function activeFilterCount() {
        return Object.keys(FILTER_DEFAULTS).filter(k => k !== "sort" && k !== "order"
            && String(table.state[k] ?? "") !== FILTER_DEFAULTS[k]).length;
    }

    function syncFilterToggle() {
        if (!filterToggle) return;
        const n = activeFilterCount();
        filterToggle.innerHTML = `${esc(L("Filtrele", "Filter"))}${n ? ` <b class="ma-filter-count">${n}</b>` : ""}`;
        filterToggle.setAttribute("aria-label", n ? L(`Filtrele, ${n} filtre açık`, `Filter, ${n} active`) : L("Filtrele", "Filter"));
    }

    function setupFilterToggle() {
        const box = document.querySelector("#allSkinsPanel .ma-filters");
        if (!box) return;
        filterToggle = document.createElement("button");
        filterToggle.type = "button";
        filterToggle.className = "ma-btn-ghost ma-filter-toggle";
        filterToggle.setAttribute("data-no-i18n", "");
        filterToggle.setAttribute("aria-expanded", "false");
        filterToggle.addEventListener("click", () => {
            const open = box.classList.toggle("open");
            filterToggle.setAttribute("aria-expanded", String(open));
        });
        box.prepend(filterToggle);
        syncFilterToggle();
    }

    function setupTable() {
        const panel = $("allSkinsPanel");
        if (!panel) return;
        loadSavedFilters();
        setupHeads($("maTableHead"));
        setupFilterToggle();
        syncControls();
        setupPanelSearch();
        $("maCount")?.setAttribute("role", "status");
        // title yalnız fareyle görünür: seçim kutularının adı ekran okuyucuya da ulaşsın
        panel.querySelectorAll(".ma-filters select[title]").forEach(s => s.setAttribute("aria-label", s.title));

        const bind = (id, key, isNumber) => {
            const el = $(id);
            if (!el) return;
            el.addEventListener(el.tagName === "INPUT" ? "input" : "change", debounce(() => {
                if (key === "variant") table.variantChosen = true;
                table.state[key] = !key.endsWith("_price") ? el.value
                    : el.value !== "" && Number(el.value) >= 0 ? String(+(Number(el.value) / fxRate()).toFixed(4)) : "";
                table.state.page = 1;
                syncControls();
                saveFilters();
                loadTable();
            }, el.tagName === "INPUT" ? 400 : 0));
        };
        bind("maWear", "wear");
        bind("maVariant", "variant");
        bind("maCategory", "category");
        bind("maRarity", "rarity");
        bind("maSignal", "signal");
        bind("maTrend", "trend");
        bind("maMinPrice", "min_price");
        bind("maMaxPrice", "max_price");
        bind("maMinVolume", "min_volume");

        $("maSort")?.addEventListener("change", event => {
            const [sort, order] = event.target.value.split(":");
            table.state.sort = sort;
            table.state.order = order;
            table.state.page = 1;
            saveFilters();
            loadTable();
        });

        $("maWearChips")?.addEventListener("click", event => {
            const button = event.target.closest("[data-wear]");
            if (!button) return;
            table.state.wear = table.state.wear === button.dataset.wear ? "" : button.dataset.wear;
            table.state.page = 1;
            syncControls();
            saveFilters();
            loadTable();
        });

        $("maReset")?.addEventListener("click", () => {
            table.variantChosen = false;
            Object.assign(table.state, {
                wear: "", variant: "normal", category: "", rarity: "", signal: "", trend: "",
                min_price: "", max_price: "", min_volume: "1", sort: "importance", order: "desc", page: 1
            });
            syncControls();
            saveFilters();
            loadTable();
        });

        $("maRefresh")?.addEventListener("click", refreshMarket);

        $("maTableBody")?.addEventListener("click", event => {
            if (event.target.closest("[data-retry]")) { loadTable(); return; }
            const row = event.target.closest("tr[data-name]");
            if (row && opensWindow(event)) openSkin(row.dataset.name);
        });

        $("maTableHead")?.addEventListener("click", event => {
            const th = event.target.closest("th[data-sort]");
            if (!th) return;
            const key = th.dataset.sort;
            if (table.state.sort === key) {
                table.state.order = table.state.order === "desc" ? "asc" : "desc";
            } else {
                table.state.sort = key;
                table.state.order = key === "name" ? "asc" : "desc";
            }
            table.state.page = 1;
            syncControls();
            saveFilters();
            loadTable();
        });

        $("maPager")?.addEventListener("click", event => {
            const button = event.target.closest("[data-page]");
            if (!button || button.disabled) return;
            table.state.page = Number(button.dataset.page);
            loadTable();
            $("allSkinsPanel")?.scrollIntoView({ behavior: "smooth", block: "start" });
        });

        loadTable();
    }

    // "st awp asiimov": tür aramada yazıyorsa ve ziyaretçi tür seçmediyse varsayılan
    // "Normal" gönderilmez; türü sunucu arama metninden okur.
    function typeFromSearch() {
        const s = table.state;
        return s.variant === FILTER_DEFAULTS.variant && !table.variantChosen
            && /(^|\s)(st|stat|stattrak™?|souvenir|hat[ıi]ra)(?=\s|$)/i.test(String(s.q || ""));
    }

    function queryString() {
        const params = new URLSearchParams();
        const skipVariant = typeFromSearch();
        Object.entries(table.state).forEach(([key, value]) => {
            if (key === "variant" && skipVariant) return;
            if (value !== "" && value !== null && value !== undefined) params.set(key, value);
        });
        // En düşük, en yüksekten büyük yazıldıysa boş liste yerine ikisinin arası (özet panelindeki gibi)
        const { min_price: lo, max_price: hi } = table.state;
        if (lo !== "" && hi !== "" && Number(lo) > Number(hi)) { params.set("min_price", hi); params.set("max_price", lo); }
        return params.toString();
    }

    async function loadTable() {
        const body = $("maTableBody");
        if (!body) return;
        if (table.controller) table.controller.abort();
        const controller = table.controller = new AbortController();
        $("allSkinsPanel")?.classList.add("ma-loading");
        // Ücretsiz sunucu uykudan uyanırken ilk yanıt uzun sürebilir: boş ekran yerine söyle.
        const slow = setTimeout(() => {
            const cell = body.querySelector(".ma-empty");
            if (cell) cell.textContent = L("Sunucu uyanıyor, ilk açılış bir dakikayı bulabilir...", "The server is waking up, the first load can take up to a minute...");
        }, 6000);

        try {
            const data = await getJSON(`/market/all?${queryString()}`, { signal: controller.signal });
            renderTable(data);
            // Tür kutusu, tablonun gerçekten gösterdiği türü yazsın
            if ($("maVariant")) $("maVariant").value = typeFromSearch() && data.variant ? data.variant : table.state.variant;
            renderStatus(data.status);
            loadedOnce = true;
        } catch (error) {
            if (error.name === "AbortError") return;
            body.innerHTML = `<tr><td colspan="9" class="ma-empty">${esc(backendHint(error))}<br><button type="button" class="ma-btn-sm ma-retry" data-retry>${esc(L("Tekrar dene", "Try again"))}</button></td></tr>`;
            $("maPager").innerHTML = "";
            $("maCount").textContent = "";
            if ($("maStatus") && !loadedOnce) $("maStatus").textContent = "";     // hata tabloda yazıyor, "Yükleniyor" kalmasın
        } finally {
            clearTimeout(slow);
            if (table.controller === controller) $("allSkinsPanel")?.classList.remove("ma-loading");
        }
    }

    function renderStatus(status) {
        const el = $("maStatus");
        if (!el || !status) return;
        let text = `${num(status.count)} ${T("eşya")} · ${T("Kaynak")}: Skinport · ${T("güncellendi")} ${ago(status.fetched_at)}`;
        if (status.last_error) text += ` · ${staleHint(status)}`;
        if (status.listings_state === "kept") text += ` · ${L("ilanlar", "listings from")} ${ago(status.listings_fetched_at)}`;
        else if (status.listings_state === "missing" && status.count) text += ` · ${L("ilan bilgisi şu an yok", "listing data unavailable")}`;
        el.textContent = text;
        el.title = status.steam_cookie
            ? T("Skin penceresindeki derin analiz Steam geçmişini kullanır.")
            : T(IS_LOCAL_SITE
                ? ".env içinde Steam çerezi yok: derin analiz kendi günlük kayıtlarımızla yapılır."
                : "Derin analiz sitenin kendi günlük kayıtlarıyla yapılır.");
        const note = $("maBrotliNote");
        if (note) note.hidden = !IS_LOCAL_SITE || !!status.brotli || status.count > 0;
    }

    function forecastCell(fc) {
        if (!fc || !fc.d30) return `<span class="ma-muted">—</span>`;
        const d = fc.d30;
        return `<span class="${pctClass(d.change)}">${pct(d.change)}</span>
            <small class="ma-muted">${money(d.low)}–${money(d.high)}</small>`;
    }

    function renderTable(data) {
        const body = $("maTableBody");
        const rows = data.rows || [];
        if (data.page) table.state.page = data.page;      // sunucu son sayfaya çektiyse
        $("maCount").textContent = `${num(data.total)} ${T("sonuç")}`;
        const hint = $("maSearchHint");
        if (hint) hint.textContent = table.state.q ? `${num(data.total)} ${T("sonuç")}` : "";

        paintHeads($("maTableHead"), table.state.sort, table.state.order);

        if (!rows.length) {
            const st = data.status || {};
            if (st.count === 0) scheduleRetry();
            const empty = st.count === 0
                ? (st.last_error && !st.loading
                    ? staleHint(st)
                    : T("Tüm skin verisi ilk kez yükleniyor, birkaç saniye içinde gelecek..."))
                : T("Bu filtrelerle skin bulunamadı.");
            body.innerHTML = `<tr><td colspan="9" class="ma-empty">${esc(empty)}</td></tr>`;
        } else {
            body.innerHTML = rows.map(r => `
                <tr data-name="${esc(r.market_hash_name)}" style="--rarity:${esc(r.rarity_color || "#555")}">
                    <td class="ma-c-name"><div class="ma-skin">
                        <span class="ma-thumb">${r.image ? `<img src="${esc(smallSkinImage(r.image))}" alt="" loading="lazy">` : ""}</span>
                        <span class="ma-skin-text">
                            <b data-no-i18n>${r.variant !== "normal" ? `<span class="ma-tag">${esc(VARIANT_LABEL[r.variant])}</span>` : ""}<a class="ma-link" href="${esc(skinPage(r.base_name))}" title="${esc(r.base_name)}">${esc(r.base_name)}</a></b>
                            <small data-no-i18n>${esc(r.wear || "")}${r.weapon ? `<span class="ma-d"> · ${esc(r.weapon)}</span>` : ""}${phoneSub(r)}</small>
                        </span>
                        ${r.tracked_id ? `<span class="ma-tracked" title="${esc(T("Takipte"))}">★</span>` : ""}
                    </div></td>
                    <td class="ma-num ma-c-price"><b>${money(r.price)}</b>${r.price_basis === "listing" ? `<small class="ma-ask">${esc(L("ilan", "asking"))}</small>` : ""}${phoneChange(r)}</td>
                    <td class="ma-num ma-c-24h ${pctClass(r.change_24h)}">${pct(r.change_24h)}</td>
                    <td class="ma-num ma-c-7d ${pctClass(r.change_7d)}">${pct(r.change_7d)}</td>
                    <td class="ma-num ma-c-30d ${pctClass(r.change_30d)}">${pct(r.change_30d)}</td>
                    <td class="ma-num ma-c-vol">${num(r.volume_30d)}<small class="ma-muted ma-liq-${esc(r.liquidity)}">${esc(T(LIQ[r.liquidity] || ""))}</small></td>
                    <td class="ma-num ma-fc ma-c-fc">${forecastCell(r.forecast)}</td>
                    <td class="ma-c-sig">${signalBadge(r.signal)}</td>
                    <td class="ma-c-last"><button type="button" class="ma-btn-sm" aria-label="${esc(T("Analiz"))}: ${esc(r.market_hash_name)}">${esc(T("Analiz"))}</button></td>
                </tr>`).join("");
        }

        const pager = $("maPager");
        const page = data.page;
        const pages = data.pages;
        const buttons = [];
        const add = (p, label, disabled, active, name) => buttons.push(
            `<button type="button" data-page="${p}" ${disabled ? "disabled" : ""} class="${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} aria-label="${esc(name || L(`Sayfa ${label}`, `Page ${label}`))}">${label}</button>`);
        add(page - 1, "‹", page <= 1, false, L("Önceki sayfa", "Previous page"));
        const from = Math.max(1, page - 2);
        const to = Math.min(pages, page + 2);
        if (from > 1) { add(1, "1"); if (from > 2) buttons.push(`<span>…</span>`); }
        for (let p = from; p <= to; p++) add(p, String(p), false, p === page);
        if (to < pages) { if (to < pages - 1) buttons.push(`<span>…</span>`); add(pages, String(pages)); }
        add(page + 1, "›", page >= pages, false, L("Sonraki sayfa", "Next page"));
        pager.innerHTML = pages > 1 ? buttons.join("") : "";
    }

    // Veri ilk kez yüklenirken tabloyu ve özeti birkaç kez otomatik tazele.
    let retryCount = 0;
    let retryTimer = null;
    function scheduleRetry() {
        if (retryTimer || retryCount >= 12) return;
        retryCount += 1;
        retryTimer = setTimeout(() => {
            retryTimer = null;
            loadTable();
            loadPulse();
        }, 5000);
    }

    async function refreshMarket() {
        const button = $("maRefresh");
        if (button) { button.disabled = true; button.textContent = T("Yükleniyor..."); }
        try {
            await getJSON("/market/refresh", { method: "POST" });
            await Promise.all([loadTable(), loadPulse()]);
        } catch (error) {
            const el = $("maStatus");
            if (el) el.textContent = backendHint(error);
        } finally {
            if (button) { button.disabled = false; button.textContent = T("YENİLE"); }
        }
    }

    // --------------------------------------------------
    // 3) SKİN ANALİZ PENCERESİ
    // --------------------------------------------------

    let modal = null;
    let modalChart = null;
    let modalName = null;

    function ensureModal() {
        if (modal) return modal;
        modal = document.createElement("div");
        modal.className = "ma-modal";
        modal.id = "skinAnalysisModal";
        modal.hidden = true;
        modal.innerHTML = `
            <div class="ma-modal-card" role="dialog" aria-modal="true">
                <button type="button" class="ma-modal-close" title="${esc(T("Kapat"))}" aria-label="${esc(T("Kapat"))}">✕</button>
                <div class="ma-modal-body" id="maModalBody"></div>
            </div>`;
        document.body.appendChild(modal);
        modal.addEventListener("click", event => {
            if (event.target === modal || event.target.closest(".ma-modal-close")) closeSkin();
            const sib = event.target.closest("[data-sibling]");
            if (sib) openSkin(sib.dataset.sibling);
            const track = event.target.closest("[data-track]");
            if (track) trackSkin(track);
            const deep = event.target.closest("[data-deep-refresh]");
            if (deep) loadDeep(modalName, true);
        });
        modal.addEventListener("toggle", event => {
            // Steam tahmini ayrıntıda açılınca grafiğe kesikli tahmin çizgisi eklenir
            if (event.target.id === "maDeepFc" && deepChart) drawDeepChart(deepChart.series, event.target.open ? deepChart.preds : []);
        }, true);
        return modal;
    }

    function closeSkin() {
        if (!modal) return;
        modal.hidden = true;
        window.SPDialog?.close(modal);
        if (modalChart) { modalChart.destroy(); modalChart = null; }
        modalName = null;
    }

    async function openSkin(name) {
        if (!name) return;
        ensureModal();
        modalName = name;
        deepChart = null;
        modal.hidden = false;
        window.SPDialog?.open(modal, { label: name, onClose: closeSkin, hash: "#skin=" + encodeURIComponent(name) });
        modal.scrollTop = 0;
        const body = $("maModalBody");
        body.innerHTML = `<div class="ma-empty">${esc(T("Yükleniyor..."))}</div>`;
        try {
            const data = await getJSON(`/market/skin?name=${encodeURIComponent(name)}&lang=${fxLang()}`);
            if (modalName !== name) return;
            renderSkin(data);
            if (window.ForecastExplain && data.forecast_explain) showExplain("maFcMore", data.forecast_explain, data.market && data.market.forecast);
            // kolaylik.js: son bakılanlar + favori yıldızı için haber ver
            try {
                const mk = data.market || {}, inf = data.info || {};
                document.dispatchEvent(new CustomEvent("cs2:skin-rendered", { detail: {
                    name: data.market_hash_name || name, image: mk.image || inf.image || "",
                    tracked_id: data.tracked_id || mk.tracked_id || null,
                    price: mk.price, change: mk.change_7d, color: mk.rarity_color || inf.rarity_color || ""
                } }));
            } catch (e) { /* olay gönderilemezse sorun değil */ }
            loadDeep(name, false);
        } catch (error) {
            if (modalName !== name) return;
            body.innerHTML = `<div class="ma-empty">${esc(error.status === 404 && String(error.message).includes("Skin") ? T("Skin bulunamadı.") : backendHint(error))}
                ${error.status === 404 ? "" : `<br><button type="button" class="ma-btn-sm ma-retry" data-sibling="${esc(name)}">${esc(L("Tekrar dene", "Try again"))}</button>`}</div>`;
        }
    }

    function statBox(label, value, sub, cls) {
        return `<div class="ma-stat"><span>${esc(T(label))}</span><b class="${cls || ""}">${value}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
    }

    // ---------- tahmin kutusu (skin + kasa penceresi) ----------

    const RANK = ["low", "medium", "high"];
    const DEPTH = {
        high: ["veri çok", "plenty of data"], medium: ["veri orta", "some data"], low: ["veri az", "little data"]
    };

    // %90 aralığın genişliği (fiyata oranı). Veri bol olsa da aralık genişse tahmin kesin değildir.
    function rangeWidth(d) {
        return d && d.price > 0 && d.high != null && d.low != null ? (d.high - d.low) / d.price : 0;
    }

    // ForecastExplain'e verilen aralık: geniş aralık orada da güveni düşürür.
    function rangeOf(fc) {
        return fc && fc.d30 ? { low: fc.d30.low, high: fc.d30.high, dataDepth: fc.data_depth } : undefined;
    }

    function trustKey(fc, explain) {
        // Kutudaki düzey, ayrıntıdaki panelle aynı kuraldan gelsin (forecast-explain.js)
        if (window.ForecastExplain && ForecastExplain.assess && explain && explain.confidence) {
            const level = ForecastExplain.assess(explain, rangeOf(fc)).key;
            const own = RANK.includes(fc.confidence) ? fc.confidence : "low";
            return RANK[Math.min(RANK.indexOf(own), RANK.indexOf(level))];
        }
        const width = rangeWidth(fc.d30);
        const cap = explain && explain.confidence && RANK.includes(explain.confidence.key)
            ? explain.confidence.key : width > 0.8 ? "low" : width > 0.4 ? "medium" : "high";
        const own = RANK.includes(fc.confidence) ? fc.confidence : "low";
        return RANK[Math.min(RANK.indexOf(own), RANK.indexOf(cap))];
    }

    // Fiyatın hangi pazardan ve hangi türden geldiği (satış / ilan / faz ortalaması).
    function priceSource(m) {
        if (m.price_basis === "listing") return L("Skinport ilan fiyatı: satıcının istediği tutar, gerçekleşmiş satış değil", "Skinport asking price: what the seller wants, not a completed sale");
        if (m.price_basis === "phases") return L("Skinport satış fiyatı, fazların satış payına göre ortalaması", "Skinport sale price, average of the phases by share of sales");
        return L("Skinport satış fiyatı", "Skinport sale price");
    }

    // Doppler gibi fazlı skinler: fazlar ayrı fiyatlanır, tek sayı yanıltıcı olur.
    function phaseBox(m) {
        if (!Array.isArray(m.phases) || !m.phases.length) return "";
        return `<section class="ma-phases">
            <h4>${esc(L("Faz fiyatları", "Prices by phase"))}</h4>
            <ul>${m.phases.map(p => `<li><span data-no-i18n>${esc(p.version)}</span><b>${money(p.price)}</b><small>${num(p.volume_90d)} ${esc(L("satış, 90 gün", "sales, 90 days"))}</small></li>`).join("")}</ul>
            <p class="ma-note">${esc(L("Yukarıdaki fiyat, fazların satış payına göre ortalamasıdır. Elindeki fazın kendi fiyatına bak.", "The price above is an average by each phase's share of sales. Check the price of the phase you have."))}</p>
        </section>`;
    }

    function forecastBox(fc, explain) {
        if (!fc || !fc.d30) return `<p class="ma-muted">${esc(T("Tahmin için yeterli satış yok."))}</p>`;
        const row = (days, d) => d ? `
            <div class="ma-fc-row"><span>${days} ${esc(T("gün"))}</span><b>${money(d.price)}</b><span class="${pctClass(d.change)}">${pct(d.change)}</span><small>${money(d.low)} – ${money(d.high)}</small></div>` : "";
        const depth = DEPTH[fc.data_depth];
        return `${row(7, fc.d7)}${row(30, fc.d30)}
            <small class="ma-muted">${esc(T("%90 aralık"))} · ${esc(T(CONF[trustKey(fc, explain)]))}${depth ? ` · ${esc(L(depth[0], depth[1]))}` : ""}</small>
            ${rangeWidth(fc.d30) > 0.6 ? `<p class="ma-fc-wide">${esc(L("Aralık geniş: fiyat iki yöne de belirgin oynayabilir. Ortadaki sayıyı kesin kabul etme.", "Wide range: the price can move a lot in either direction. Do not treat the middle number as certain."))}</p>` : ""}`;
    }

    // "Bu tahmin neye dayanıyor?" paneli kapalı bir ayrıntı kutusunda durur.
    function showExplain(boxId, explain, fc) {
        const box = $(boxId);
        const host = box && box.querySelector(".fx-wrap");
        if (!host || !window.ForecastExplain) return;
        ForecastExplain.render(host, explain, rangeOf(fc));
        box.hidden = false;
    }

    const FACTOR_LABEL = {
        vs30: "30 günlük medyana göre",
        vs90: "90 günlük medyana göre",
        forecast: "30 günlük trend tahmini"
    };

    function renderSkin(d) {
        const m = d.market;
        const info = d.info || {};
        const image = (m && m.image) || info.image;
        const color = (m && m.rarity_color) || info.rarity_color || "#555";
        const tracked = m && m.tracked_id;
        const fc = m && m.forecast;

        const siblings = (d.siblings || []).map(s => `
            <button type="button" class="ma-sib ${s.market_hash_name === d.market_hash_name ? "active" : ""}" ${s.market_hash_name === d.market_hash_name ? 'aria-current="true"' : ""} data-sibling="${esc(s.market_hash_name)}">
                <span data-no-i18n>${s.variant !== "normal" ? (s.variant === "stattrak" ? "ST " : "SV ") : ""}${esc(s.wear_short || s.wear || "—")}</span>
                <b>${money(s.price)}</b>
                <small class="${pctClass(s.change_7d)}">${pct(s.change_7d)}</small>
            </button>`).join("");

        const factors = m && m.signal ? m.signal.factors.map(f => `
            <li><span>${esc(T(FACTOR_LABEL[f.key] || f.key))}</span>
                <b class="${pctClass(f.value)}">${pct(f.value)}</b>
                <small>${f.points > 0 ? "+" : ""}${f.points} ${esc(T("puan"))}</small></li>`).join("") : "";

        const canTrack = !!d.wear;
        const trackName = d.variant === "stattrak"
            ? (d.base_name.startsWith("★ ") ? "★ StatTrak™ " + d.base_name.slice(2) : "StatTrak™ " + d.base_name)
            : d.variant === "souvenir" ? "Souvenir " + d.base_name : d.base_name;

        $("maModalBody").innerHTML = `
            <div class="ma-hero" style="--rarity:${esc(color)}">
                <div class="ma-hero-img">${image ? `<img src="${esc(image)}" alt="">` : ""}</div>
                <div class="ma-hero-text">
                    <span class="ma-eyebrow" data-no-i18n>${esc(info.weapon || "")}${info.category ? " · " + esc(info.category) : ""}${info.rarity ? " · " + esc(info.rarity) : ""}</span>
                    <h2 data-no-i18n>${esc(d.market_hash_name)}</h2>
                    <div class="ma-hero-price">
                        <b>${money(m && m.price)}</b>
                        ${m ? `<span class="${pctClass(m.change_7d)}">${esc(T("7G"))} ${pct(m.change_7d)}</span>` : ""}
                        ${m ? signalBadge(m.signal) : ""}
                    </div>
                    ${m ? `<small class="ma-src">${esc(priceSource(m))}</small>` : ""}
                    <div class="ma-hero-actions">
                        ${tracked
                            ? `<a class="ma-btn" href="item.html?id=${Number(tracked)}">${esc(T("Detay sayfasını aç"))} →</a>`
                            : canTrack ? `<button type="button" class="ma-btn" data-track data-name="${esc(trackName)}" data-wear="${esc(d.wear)}" data-image="${esc(image || "")}" data-weapon="${esc(info.weapon || "")}" data-rarity="${esc(info.rarity || "")}">★ ${esc(T("Takibe al"))}</button>` : ""}
                        <a class="ma-btn ma-btn-ghost" href="${steamLink(d.market_hash_name)}" target="_blank" rel="noopener">Steam Market ↗</a>
                        ${m ? `<a class="ma-btn ma-btn-ghost" href="https://skinport.com/market?search=${encodeURIComponent(d.market_hash_name)}" target="_blank" rel="noopener">Skinport ↗</a>` : ""}
                    </div>
                    <small class="ma-muted" id="maTrackMsg"></small>
                </div>
            </div>

            ${siblings ? `<div class="ma-sibs">${siblings}</div>` : ""}
            ${d.siblings && d.siblings.length ? `<a class="ma-page-link" href="${esc(skinPage(d.base_name))}">${esc(L("Bütün aşınmaların fiyat sayfası", "Price page for every wear"))} →</a>` : ""}
            ${m ? phaseBox(m) : ""}

            ${m ? `
            <div class="ma-stats">
                ${statBox("Son 24 saat", pct(m.change_24h), `${num(m.volume_24h)} ${esc(T("satış"))}`, pctClass(m.change_24h))}
                ${statBox("7 gün", pct(m.change_7d), `${num(m.volume_7d)} ${esc(T("satış"))}`, pctClass(m.change_7d))}
                ${statBox("30 gün", pct(m.change_30d), `${num(m.volume_30d)} ${esc(T("satış"))}`, pctClass(m.change_30d))}
                ${statBox("30 gün aralığı", `${money(m.range_30d[0])} – ${money(m.range_30d[1])}`, m.range_30d_trimmed ? esc(T("tek seferlik uç satışlar hariç")) : (m.volatility !== null ? `${esc(T("oynaklık"))} ~${m.volatility}%` : ""))}
                ${statBox("Likidite", esc(T(LIQ[m.liquidity] || "—")), m.listings == null ? esc(L("ilan bilgisi yok", "no listing data")) : `${num(m.listings)} ${esc(T("ilan"))} · ${esc(T("en ucuz"))} ${money(m.min_price)}`)}
                ${statBox("90 gün medyanı", money(m.avg_90d), `${num(m.volume_90d)} ${esc(T("satış"))}`)}
            </div>

            <div class="ma-grid2">
                <div class="ma-box" id="maMainFc">
                    <h4>${esc(L("Fiyat tahmini", "Price forecast"))} <small class="ma-muted">${esc(L("Skinport satışlarından", "from Skinport sales"))}</small></h4>
                    ${forecastBox(fc, d.forecast_explain)}
                </div>
                <div class="ma-box">
                    <h4>${esc(T("Sinyal"))} ${signalBadge(m.signal)} <small class="ma-muted">${esc(T("puan"))} ${m.signal.score}</small></h4>
                    <ul class="ma-factors">${factors || `<li class="ma-muted">${esc(T("Yeterli veri yok."))}</li>`}</ul>
                </div>
            </div>
            <details class="ma-more" id="maFcMore" hidden>
                <summary>${esc(L("Bu tahmin neye dayanıyor?", "What is this forecast based on?"))}</summary>
                <div class="fx-wrap" id="maFcExplain"></div>
            </details>` : `<p class="ma-empty">${esc(T("Bu skin son 90 günde Skinport'ta satılmamış."))}</p>`}

            <div class="ma-box ma-deep" id="maDeep">
                <h4>${esc(L("Fiyat geçmişi", "Price history"))} <small class="ma-muted" id="maDeepSource"></small>
                    <button type="button" class="ma-btn-sm" data-deep-refresh title="${esc(T("Steam'den yeniden çek"))}" aria-label="${esc(T("Steam'den yeniden çek"))}">↻</button></h4>
                <div id="maDeepBody" class="ma-muted" role="status">${esc(T("Fiyat geçmişi yükleniyor..."))}</div>
                <div class="ma-chart-wrap" hidden><canvas id="maDeepChart" role="img" aria-label="${esc(L("Fiyat geçmişi grafiği", "Price history chart"))}"></canvas></div>
                <details class="ma-more" id="maDeepFc" hidden>
                    <summary></summary>
                    <p class="ma-note"></p>
                    <div class="fx-wrap"></div>
                </details>
            </div>

            <p class="ma-disclaimer">${esc(T("Fiyatlar Skinport satışlarından (USD) gelir ve Steam fiyatından farklı olabilir. Tahminler geçmiş verilere dayalı istatistiksel tahminlerdir; yatırım tavsiyesi değildir."))}</p>`;
    }

    function fxLang() {
        return window.ForecastExplain ? ForecastExplain.lang() : "tr";
    }

    let deepSeq = 0;

    async function loadDeep(name, refresh) {
        const body = $("maDeepBody");
        if (!body) return;
        const seq = ++deepSeq;
        body.textContent = T("Fiyat geçmişi yükleniyor...");
        try {
            const data = await getJSON(`/market/skin?name=${encodeURIComponent(name)}&history=1&lang=${fxLang()}${refresh ? "&refresh=1" : ""}`);
            if (modalName !== name || seq !== deepSeq) return;
            renderDeep(data.history);
        } catch (error) {
            if (modalName === name && seq === deepSeq) body.textContent = backendHint(error);
        }
    }

    function renderDeep(h) {
        const body = $("maDeepBody");
        const source = $("maDeepSource");
        if (!h || !h.points) {
            const reason = h && h.status === "no_cookie"
                ? T(IS_LOCAL_SITE
                    ? "Uzun geçmiş için .env dosyasına Steam çerezi (STEAM_LOGIN_SECURE) ekleyin. Çerez yoksa site her gün kendi kaydını tutar; birkaç gün sonra burada grafik oluşur."
                    : "Bu skin için uzun geçmiş henüz yok. Site her gün kendi kaydını tutar; birkaç gün sonra burada grafik oluşur.")
                : h && String(h.status || "").startsWith("error")
                    ? L("Steam geçmişi şu an alınamadı. Biraz sonra ↻ ile tekrar dene.", "Steam history is not available right now. Try ↻ again in a little while.")
                    : T("Bu skin için henüz fiyat geçmişi yok.");
            body.textContent = reason;
            const wrap = $("maDeepChart")?.parentElement;
            if (wrap) wrap.hidden = true;
            return;
        }

        if (source) {
            source.textContent = h.source === "steam"
                ? `· Steam · ${num(h.points)} ${T("gün")}`
                : `· ${T("günlük kayıtlar")} · ${num(h.points)} ${T("gün")}`;
        }

        const metrics = h.metrics || {};
        const ind = metrics.indicators || {};
        const fc = h.forecast || {};
        const sig = h.signal || {};
        const preds = fc.predictions || [];
        const last = preds.length ? preds[preds.length - 1] : null;

        const chips = [];
        const addChip = (label, value, cls) => chips.push(`<div class="ma-stat"><span>${esc(T(label))}</span><b class="${cls || ""}">${value}</b></div>`);
        if (ind.change_365d_percent !== undefined && ind.change_365d_percent !== null) addChip("1 yıl", pct(ind.change_365d_percent), pctClass(ind.change_365d_percent));
        if (ind.change_90d_percent !== undefined && ind.change_90d_percent !== null) addChip("90 gün", pct(ind.change_90d_percent), pctClass(ind.change_90d_percent));
        if (ind.rsi_14 !== undefined && ind.rsi_14 !== null) addChip("RSI (14)", Number(ind.rsi_14).toFixed(0));
        if (ind.all_time_high) addChip("Zirve", money(ind.all_time_high));
        if (sig.label) addChip("Sinyal (geçmiş)", esc(T(sig.label)));
        const steam = h.source === "steam";
        if (fc.current_price) {
            const day = fc.last_date ? new Date(fc.last_date + "T12:00:00").toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" }) : "";
            chips.unshift(`<div class="ma-stat"><span>${esc(steam ? L("Steam fiyatı", "Steam price") : L("Kayıtlı son fiyat", "Last recorded price"))}</span><b>${money(fc.current_price)}</b>${day ? `<small>${esc(day)}</small>` : ""}</div>`);
        }

        body.innerHTML = chips.length ? `<div class="ma-stats ma-stats-sm">${chips.join("")}</div>` : "";
        if (fc.message && !fc.success) body.innerHTML += `<p class="ma-muted">${esc(T(fc.message))}</p>`;

        // Pencerede tek ana tahmin vardır (Skinport satışları). Geçmişten gelen ikinci
        // tahmin başka bir pazarın fiyatıdır: ayrıntıda, kaynağı yazılı olarak durur.
        const box = $("maDeepFc");
        const change = last && fc.current_price ? (last.predicted_price / fc.current_price - 1) * 100 : null;
        if (box) box.hidden = !(fc.success && last);
        if (box && !box.hidden) {
            box.querySelector("summary").innerHTML = `${esc(steam
                ? L("Steam fiyatı için ayrı tahmin", "Separate forecast for the Steam price")
                : L("Günlük kayıtlardan ayrı tahmin", "Separate forecast from daily records"))}
                <span class="ma-muted">30 ${esc(T("gün"))}: ${money(last.predicted_price)} <span class="${pctClass(change)}">${pct(change)}</span></span>`;
            box.querySelector(".ma-note").textContent = steam
                ? L("Steam ve Skinport ayrı pazarlardır, fiyatları aynı değildir. Bu tahmin Steam satış geçmişinden, yukarıdaki ana tahmin Skinport satışlarından hesaplanır.",
                    "Steam and Skinport are separate markets with different prices. This forecast comes from Steam sales history, the main one above from Skinport sales.")
                : L("Bu tahmin sitenin kendi günlük kayıtlarından, yukarıdaki ana tahmin Skinport satış özetinden hesaplanır.",
                    "This forecast comes from the site's own daily records, the main one above from the Skinport sales summary.");
            if (fc.explanation && window.ForecastExplain) {
                ForecastExplain.render(box.querySelector(".fx-wrap"), fc.explanation,
                    { low: last.lower_bound, high: last.upper_bound, dataDepth: fc.data_depth });
            }
            if (!$("maMainFc")) box.open = true;      // Skinport satışı yoksa tek tahmin budur
        }
        deepChart = { series: h.series || [], preds };
        drawDeepChart(deepChart.series, box && box.open ? preds : []);
    }

    let deepChart = null;

    function drawDeepChart(series, preds) {
        const canvas = $("maDeepChart");
        const wrap = canvas && canvas.parentElement;
        if (!canvas || typeof Chart === "undefined" || !series.length) {
            if (wrap) wrap.hidden = !series.length;
            return;
        }
        wrap.hidden = false;
        if (modalChart) modalChart.destroy();

        const labels = series.map(p => p.date).concat(preds.map(p => p.date));
        const pad = arr => new Array(series.length).fill(null).concat(arr);
        const lastPrice = series[series.length - 1].price;
        const fcLine = preds.length ? new Array(series.length - 1).fill(null).concat([lastPrice], preds.map(p => p.predicted_price)) : [];
        const css = getComputedStyle(document.documentElement);
        const yellow = (css.getPropertyValue("--t-yellow") || "#f5c518").trim();
        const muted = (css.getPropertyValue("--t-muted") || "#8a94a3").trim();

        modalChart = new Chart(canvas, {
            type: "line",
            data: {
                labels,
                datasets: [
                    { label: T("Fiyat"), data: series.map(p => p.price).concat(preds.map(() => null)), borderColor: yellow, backgroundColor: "rgba(245,197,24,0.08)", fill: true, pointRadius: 0, borderWidth: 1.6, tension: 0.15 },
                    { label: T("Tahmin"), data: fcLine, borderColor: "#3fa7ff", borderDash: [5, 4], pointRadius: 0, borderWidth: 1.6, fill: false },
                    { label: T("Üst sınır"), data: pad(preds.map(p => p.upper_bound)), borderColor: "rgba(63,167,255,0.25)", pointRadius: 0, borderWidth: 1, fill: false },
                    { label: T("Alt sınır"), data: pad(preds.map(p => p.lower_bound)), borderColor: "rgba(63,167,255,0.25)", backgroundColor: "rgba(63,167,255,0.10)", pointRadius: 0, borderWidth: 1, fill: "-1" }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: { labels: { color: muted, boxWidth: 12, filter: item => item.datasetIndex < 2 } },
                    tooltip: { callbacks: { label: ctx => ctx.raw === null ? null : `${ctx.dataset.label}: ${money(ctx.raw)}` } }
                },
                scales: {
                    x: { ticks: { color: muted, maxTicksLimit: 8 }, grid: { display: false } },
                    y: { ticks: { color: muted, callback: v => money(v) }, grid: { color: "rgba(128,128,128,0.12)" } }
                }
            }
        });
    }

    async function trackSkin(button) {
        const msg = $("maTrackMsg");
        button.disabled = true;
        try {
            const result = await getJSON("/watchlist", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name: button.dataset.name,
                    wear: button.dataset.wear,
                    image_url: button.dataset.image || null,
                    weapon: button.dataset.weapon || null,
                    rarity: button.dataset.rarity || null
                })
            });
            if (msg) msg.textContent = T("Takip listesine eklendi.");
            const id = result.item && result.item.id;
            if (id) {
                button.outerHTML = `<a class="ma-btn" href="item.html?id=${Number(id)}">${esc(T("Detay sayfasını aç"))} →</a>`;
            }
            if (typeof loadItems === "function") { try { loadItems(); } catch (e) { /* boş */ } }
        } catch (error) {
            button.disabled = false;
            if (msg) msg.textContent = error.status === 409 ? T("Bu skin zaten takip listesinde.") : backendHint(error);
        }
    }

    // --------------------------------------------------
    // 4) GENEL BAKIŞ: TÜM PİYASA ÖZETİ
    // --------------------------------------------------

    function moverList(rows, valueKey) {
        if (!rows || !rows.length) return `<li class="ma-muted">—</li>`;
        return rows.map(r => `
            <li data-name="${esc(r.market_hash_name)}" title="${esc(r.market_hash_name)}" style="--rarity:${esc(r.rarity_color || "#555")}">
                <span class="ma-thumb ma-thumb-sm">${r.image ? `<img src="${esc(smallSkinImage(r.image))}" alt="" loading="lazy">` : ""}</span>
                <span class="ma-mv-name" data-no-i18n>${r.variant === "stattrak" ? "ST " : ""}<a class="ma-link" href="${esc(skinPage(r.base_name))}">${esc(r.base_name)}</a> <small>${esc(r.wear_short || "")}</small></span>
                <span class="ma-mv-val">${valueKey === "volume"
                    ? `${num(r.volume_30d)}<small> ${esc(T("satış"))}</small>`
                    : `<span class="${pctClass(r.change_7d)}">${pct(r.change_7d)}</span>`}
                    <small>${money(r.price)}</small></span>
            </li>`).join("");
    }

    let loadedOnce = false;      // tablo en az bir kez geldi
    let pulseSeq = 0;

    async function loadPulse() {
        const panel = $("marketPulse");
        if (!panel) return;
        const seq = ++pulseSeq;      // fiyat aralığı hızlı değişince eski cevap yenisini ezmesin
        try {
            const range = getPulseRange();
            const qs = new URLSearchParams({ limit: "5" });
            if (range.min != null) qs.set("min_price", String(range.min));
            if (range.max != null) qs.set("max_price", String(range.max));
            const data = await getJSON("/market/movers?" + qs.toString());
            if (seq !== pulseSeq) return;
            if (!data.total) scheduleRetry();
            $("mpTotal").textContent = data.total ? num(data.total) : "…";
            $("mpTotalSub").textContent = `${num(data.skins)} ${T("farklı skin")} · ${T("güncellendi")} ${ago(data.fetched_at)}`;
            $("mpBreadth").innerHTML = `<span class="ma-up">▲ ${num(data.up)}</span> <span class="ma-sep">/</span> <span class="ma-down">▼ ${num(data.down)}</span>`;
            const liquid = Math.max(1, data.liquid);
            const bar = $("mpBreadthBar");
            if (bar) {
                bar.children[0].style.width = `${(data.up / liquid) * 100}%`;
                bar.children[1].style.width = `${(data.flat / liquid) * 100}%`;
                bar.children[2].style.width = `${(data.down / liquid) * 100}%`;
            }
            $("mpMedian").innerHTML = `<span class="${pctClass(data.median_change_7d)}">${pct(data.median_change_7d, 2)}</span>`;
            $("mpCheap").textContent = num(data.signals.cheap || 0);
            $("mpCheapSub").textContent = `${num(data.signals.expensive || 0)} ${T("pahalı görünen")}`;
            fillPulseRange();
            $("mpGainers").innerHTML = moverList(data.gainers);
            $("mpLosers").innerHTML = moverList(data.losers);
            $("mpTraded").innerHTML = moverList(data.most_traded, "volume");
            $("mpNote").textContent = "";
        } catch (error) {
            if (seq !== pulseSeq) return;
            // İlk yüklemede hata olursa listeler "Yükleniyor..." yazısında kalmasın
            ["mpGainers", "mpLosers", "mpTraded"].forEach(id => {
                if (!$(id).querySelector("[data-name]")) $(id).innerHTML = `<li class="ma-muted">–</li>`;
            });
            $("mpNote").textContent = backendHint(error);
        }
    }

    // Yükselen / düşen listeleri için fiyat aralığı (USD olarak saklanır,
    // TL modundaysa kutular TL gösterir).
    const PULSE_RANGE_KEY = "cs2PulseRange";

    function fxRate() {
        const c = window.cs2Currency;
        return c && typeof c.active === "function" && c.active() ? Number(c.rate) : 1;
    }

    function getPulseRange() {
        try {
            const r = JSON.parse(localStorage.getItem(PULSE_RANGE_KEY) || "{}");
            const clean = v => (v === null || v === undefined || v === "" || !(Number(v) >= 0) ? null : Number(v));
            return { min: clean(r.min), max: clean(r.max) };
        } catch {
            return { min: null, max: null };
        }
    }

    function fillPulseRange() {
        const range = getPulseRange();
        const rate = fxRate();
        const show = v => (v == null ? "" : String(+(v * rate).toFixed(2)));
        const minInput = $("mpMin");
        const maxInput = $("mpMax");
        if (!minInput || !maxInput) return;
        if (document.activeElement !== minInput) minInput.value = show(range.min);
        if (document.activeElement !== maxInput) maxInput.value = show(range.max);
        document.querySelectorAll("#mpRange .mp-cur").forEach(el => { el.textContent = rate !== 1 ? "₺" : "$"; });
        const clear = $("mpRangeClear");
        if (clear) clear.hidden = range.min == null && range.max == null;
    }

    function setupPulseRange() {
        const minInput = $("mpMin");
        const maxInput = $("mpMax");
        if (!minInput || !maxInput) return;
        let timer = null;
        const read = input => {
            const v = Number(String(input.value).replace(",", "."));
            return input.value === "" || !(v >= 0) ? null : v / fxRate();
        };
        const apply = () => {
            let min = read(minInput);
            let max = read(maxInput);
            if (min != null && max != null && min > max) [min, max] = [max, min];
            try { localStorage.setItem(PULSE_RANGE_KEY, JSON.stringify({ min, max })); } catch (e) { /* boş */ }
            const clear = $("mpRangeClear");
            if (clear) clear.hidden = min == null && max == null;
            loadPulse();
        };
        [minInput, maxInput].forEach(input => {
            input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(apply, 500); });
            input.addEventListener("keydown", e => { if (e.key === "Enter") { clearTimeout(timer); apply(); } });
        });
        $("mpRangeClear")?.addEventListener("click", () => {
            minInput.value = "";
            maxInput.value = "";
            apply();
        });
        fillPulseRange();
    }

    function setupPulse() {
        const panel = $("marketPulse");
        if (!panel) return;
        setupPulseRange();
        panel.addEventListener("click", event => {
            const li = event.target.closest("li[data-name]");
            if (li && opensWindow(event)) openSkin(li.dataset.name);
            if (event.target.closest("[data-goto-all]")) {
                document.querySelector('[data-tab="market"]')?.click();
                setTimeout(() => $("allSkinsPanel")?.scrollIntoView({ behavior: "smooth" }), 50);
            }
        });
        loadPulse();
        // Genel bakışa her dönüşte (ve 15 dk'da bir) tazele.
        document.querySelector('[data-tab="overview"]')?.addEventListener("click", loadPulse);
        setInterval(loadPulse, 15 * 60 * 1000);
    }

    // --------------------------------------------------
    // 5) HAFTANIN SKİNLERİ + ÖNE ÇIKAN SKİNLER
    // --------------------------------------------------

    const WEEKLY_LABELS = {
        star: "Haftanın yıldızı",
        drop: "Haftanın düşüşü",
        popular: "En popüler",
        deal: "Fırsat adayı",
        knife: "Haftanın bıçağı",
        gloves: "Haftanın eldiveni",
        hype: "İlgi patlaması",
        premium: "En pahalı satış",
        month: "Ayın yükseleni",
        budget: "Bütçe dostu yükselen",
        steady: "En istikrarlı"
    };

    function weeklyReason(c) {
        const fill = (text, value) => T(text).replace("{x}", value);
        switch (c.key) {
            case "star":
            case "drop":
                return fill("bu hafta {x} satış", num(c.volume_7d));
            case "popular":
                return fill("Bu hafta {x} satış", num(c.volume_7d));
            case "deal":
                return fill("Ortalamalarının altında · puan {x}", `+${Number(c.value).toFixed(2)}`);
            case "knife":
            case "gloves":
                return fill("30 günde {x} satış", num(c.volume_30d));
            case "hype":
                return fill("Satış hızı normalin {x} katı", Number(c.value).toFixed(1) + L("", "x"));
            case "premium":
                return T("Bu hafta satılan en pahalı skin");
            case "month":
                return fill("30 günde {x}", pct(c.change_30d));
            case "budget":
                return fill("$5 altı, bu hafta {x} satış", num(c.volume_7d));
            case "steady":
                return fill("30 günlük oynaklık %{x}", Number(c.volatility || 0).toFixed(1));
            default:
                return "";
        }
    }

    // Mini fiyat çizgisi: 90g → 30g → 7g medyanı → şimdi (+ kesikli 30 günlük tahmin).
    function sparkSvg(points, forecastPct, compact) {
        if (!Array.isArray(points)) return "";
        const vals = points.map(v => (v === null || v === undefined ? null : Number(v)));
        const known = vals.filter(v => Number.isFinite(v) && v > 0);
        if (known.length < 2) return "";
        const last = vals[vals.length - 1];
        const fc = Number.isFinite(Number(forecastPct)) && forecastPct !== null && last
            ? last * (1 + Number(forecastPct) / 100) : null;
        const all = fc ? known.concat(fc) : known;
        let lo = Math.min(...all), hi = Math.max(...all);
        if (hi - lo < hi * 0.01) { lo *= 0.995; hi *= 1.005; }
        const W = 120, H = compact ? 22 : 34, pad = 3;
        const steps = fc ? vals.length : vals.length - 1;
        const x = i => pad + (i * (W - pad * 2)) / steps;
        const y = v => pad + (1 - (v - lo) / (hi - lo)) * (H - pad * 2);
        const pts = vals.map((v, i) => (Number.isFinite(v) && v > 0 ? [x(i), y(v)] : null)).filter(Boolean);
        const line = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
        const first = known[0];
        const dir = last > first * 1.005 ? "up" : last < first * 0.995 ? "down" : "flat";
        const area = `${line}L${pts[pts.length - 1][0].toFixed(1)},${H}L${pts[0][0].toFixed(1)},${H}Z`;
        const lp = pts[pts.length - 1];
        const fcLine = fc ? `<path class="ws-spark-fc" d="M${lp[0].toFixed(1)},${lp[1].toFixed(1)}L${x(vals.length).toFixed(1)},${y(fc).toFixed(1)}"/>` : "";
        return `<svg class="ws-spark ws-spark-${dir}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
                <path class="ws-spark-area" d="${area}"/><path class="ws-spark-line" d="${line}"/>${fcLine}
                <circle cx="${lp[0].toFixed(1)}" cy="${lp[1].toFixed(1)}" r="2.2"/></svg>`;
    }

    // Haftanın listesi: her satır bir skin; neden listede olduğu adının altında yazar.
    function weeklyRow(c) {
        const label = T(WEEKLY_LABELS[c.key] || c.key);
        const showFc = c.forecast_30d !== null && c.forecast_30d !== undefined && c.forecast_conf !== "low";
        return `
            <div role="button" tabindex="0" class="ws-row" data-name="${esc(c.market_hash_name)}">
                <span class="ws-row-img">${c.image ? `<img src="${esc(smallSkinImage(c.image))}" alt="" loading="lazy" decoding="async" width="64" height="48">` : ""}</span>
                <span class="ws-row-name"><b data-no-i18n>${esc(c.base_name)} <small>${esc(c.wear_short || "")}</small></b>
                    <span>${esc(label)} · ${esc(weeklyReason(c))}</span></span>
                <span class="ws-row-spark">${sparkSvg(c.spark, null, true)}</span>
                <span class="ws-row-num ws-row-price">${money(c.price)}</span>
                <span class="ws-row-num ${pctClass(c.change_7d)}">${pct(c.change_7d)}</span>
                <span class="ws-row-num ws-row-fc ${showFc ? pctClass(c.forecast_30d) : "ma-muted"}">${showFc ? pct(c.forecast_30d) : "–"}</span>
            </div>`;
    }

    function weeklyHead() {
        return `<div class="ws-row ws-row-head" aria-hidden="true"><span></span><span>${esc(T("Skin"))}</span>
            <span class="ws-row-spark">${esc(T("90 gün"))}</span><span class="ws-row-num">${esc(T("Fiyat"))}</span>
            <span class="ws-row-num">${esc(T("7G"))}</span><span class="ws-row-num ws-row-fc">${esc(T("30G tahmin"))}</span></div>`;
    }

    function importantChip(c, index) {
        return `
            <div role="button" tabindex="0" class="ws-chip" data-name="${esc(c.market_hash_name)}" style="--rarity:${esc(c.rarity_color || "#555")}">
                <span class="ws-chip-rank">${index + 1}</span>
                <span class="ma-thumb ma-thumb-sm">${c.image ? `<img src="${esc(smallSkinImage(c.image))}" alt="" loading="lazy" decoding="async">` : ""}</span>
                <span class="ws-chip-text"><span data-no-i18n>${esc(c.base_name)} <small>${esc(c.wear_short || "")}</small></span>
                <small>${money(c.price)} · <span class="${pctClass(c.change_7d)}">${pct(c.change_7d)}</span></small></span>
                <span class="ws-chip-spark">${sparkSvg(c.spark, null, true)}</span>
            </div>`;
    }

    const CATEGORY_TR = { Rifles: "Tüfekler", Pistols: "Tabancalar", SMGs: "Hafif makineliler", Heavy: "Ağır silahlar",
        Knives: "Bıçaklar", Gloves: "Eldivenler", Equipment: "Ekipman" };

    function pulseStrip(p) {
        if (!p) return "";
        const cat = (x, cls) => x ? `<span class="ws-pulse-item"><small>${esc(T(cls === "up" ? "En güçlü kategori" : "En zayıf kategori"))}</small><b>${esc(T(CATEGORY_TR[x.name] || x.name))} <span class="${pctClass(x.change_7d)}">${pct(x.change_7d)}</span></b></span>` : "";
        const total = (p.up || 0) + (p.down || 0);
        const upShare = total ? Math.round((p.up / total) * 100) : 50;
        return `
            <span class="ws-pulse-item ws-pulse-breadth"><small>${esc(T("Yükselen / düşen (7G)"))}</small>
                <b><span class="ma-up">${num(p.up)}</span> / <span class="ma-down">${num(p.down)}</span></b>
                <span class="ws-breadth" title="${upShare}%"><span style="width:${upShare}%"></span></span></span>
            <span class="ws-pulse-item"><small>${esc(T("Medyan değişim (7G)"))}</small><b class="${pctClass(p.median_change_7d)}">${pct(p.median_change_7d)}</b></span>
            <span class="ws-pulse-item"><small>${esc(T("Bu hafta satış"))}</small><b>${num(p.sales_7d)}</b></span>
            <span class="ws-pulse-item"><small>${esc(T("İşlem gören skin"))}</small><b>${num(p.traded_7d)}</b></span>
            ${p.best_category && p.best_category.change_7d > 0 ? cat(p.best_category, "up") : ""}${p.worst_category && p.worst_category.change_7d < 0 ? cat(p.worst_category, "down") : ""}`;
    }

    let weeklyData = null;
    let weeklyTimer = null;
    let weeklyTries = 0;

    function renderWeekly(data) {
        const fmt = iso => new Date(iso + "T00:00:00").toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
        $("wsWeek").textContent = `${T("{x}. hafta").replace("{x}", data.week)} · ${fmt(data.week_start)} – ${fmt(data.week_end)}`;
        const pulse = $("wsPulse");
        if (pulse) pulse.innerHTML = pulseStrip(data.pulse);
        $("wsCards").removeAttribute("aria-busy");
        $("wsCards").innerHTML = weeklyHead() + data.cards.map(weeklyRow).join("");
        $("wsImportant").innerHTML = (data.important || []).map(importantChip).join("");
        $("wsNote").textContent = `${T("Skinport satış verisinden otomatik seçilir")} · ${T("çizgi: 90 gün, 30 gün ve 7 gün medyanı, şimdi")} · ${T("güncellendi")} ${ago(data.fetched_at)}`;
    }

    async function loadWeekly() {
        const panel = $("weeklySkins");
        if (!panel) return;
        try {
            const data = await getJSON("/market/weekly");
            if (!data.cards || !data.cards.length) {
                $("wsCards").innerHTML = `<div class="ma-muted">${esc(T("Tüm skin verisi ilk kez yükleniyor, birkaç saniye içinde gelecek..."))}</div>`;
                scheduleRetry();
                clearTimeout(weeklyTimer);
                if (++weeklyTries <= 12) weeklyTimer = setTimeout(loadWeekly, 6000);
                return;
            }
            weeklyData = data;
            renderWeekly(data);
        } catch (error) {
            if (weeklyData) { $("wsNote").textContent = backendHint(error); return; }
            $("wsCards").removeAttribute("aria-busy");
            $("wsCards").innerHTML = `<p class="ma-muted">${esc(backendHint(error))}</p><button type="button" class="ma-btn-sm" data-ws-retry>${esc(L("Tekrar dene", "Try again"))}</button>`;
        }
    }

    function setupWeekly() {
        const panel = $("weeklySkins");
        if (!panel) return;
        panel.addEventListener("click", event => {
            const item = event.target.closest("[data-name]");
            if (item) openSkin(item.dataset.name);
            if (event.target.closest("[data-goto-all]")) {
                document.querySelector('[data-tab="market"]')?.click();
                setTimeout(() => $("allSkinsPanel")?.scrollIntoView({ behavior: "smooth" }), 50);
            }
        });
        panel.addEventListener("click", event => { if (event.target.closest("[data-ws-retry]")) loadWeekly(); });
        panel.addEventListener("keydown", event => {
            const item = event.target.closest("[data-name]");
            if (item && (event.key === "Enter" || event.key === " ")) {
                event.preventDefault();
                openSkin(item.dataset.name);
            }
        });
        loadWeekly();
        setInterval(loadWeekly, 30 * 60 * 1000);
    }

    // --------------------------------------------------
    // BAŞLAT
    // --------------------------------------------------

    function init() {
        setupSearch();
        setupTable();
        setupPulse();
        setupWeekly();
        // USD/TL değişince bu dosyanın çizdiği fiyatlar da yenilensin (önceden $ kalıyordu).
        document.addEventListener("cs2:currency", () => { syncControls(); loadTable(); loadPulse(); if (weeklyData) renderWeekly(weeklyData); else loadWeekly(); });
        // item.html'den veya paylaşılan linkten #skin=... ile gelinirse pencereyi aç
        openFromHash();
        // Sayfa açıkken adres değişirse (link, ileri tuşu) pencere açılır; kapatmayı SPDialog yapar.
        window.addEventListener("hashchange", openFromHash);
    }

    function openFromHash() {
        if (!location.hash.startsWith("#skin=")) return;
        let name = location.hash.slice(6);
        try { name = decodeURIComponent(name); } catch (e) { /* bozuk bağlantı: olduğu gibi dene */ }
        if (!name || name === modalName) return;
        const tab = document.querySelector('[data-tab="market"]');
        if (tab && !tab.classList.contains("active")) tab.click();
        openSkin(name);
    }

    // pratik.js: hazır / kayıtlı filtre setleri bu ikisini kullanır.
    const FILTER_DEFAULTS = {
        wear: "", variant: "normal", category: "", rarity: "", signal: "", trend: "",
        min_price: "", max_price: "", min_volume: "1", sort: "importance", order: "desc"
    };
    function getFilters() {
        const out = {};
        Object.keys(FILTER_DEFAULTS).forEach(k => { out[k] = table.state[k]; });
        return out;
    }
    function applyFilters(preset) {
        const clean = {};
        table.variantChosen = false;
        Object.keys(FILTER_DEFAULTS).forEach(k => {
            if (preset && preset[k] != null) clean[k] = String(preset[k]);
        });
        Object.assign(table.state, FILTER_DEFAULTS, clean, { page: 1 });
        syncControls();
        saveFilters();
        loadTable();
    }

    window.MarketAll = {
        openSkin, reload: loadTable, refresh: refreshMarket, getFilters, applyFilters,
        // cases.js / pros.js aynı parçaları kullanır
        ui: { L, errorText: backendHint, staleHint, setupHeads, paintHeads, paintSort, forecastBox, priceSource, phoneSub, phoneChange, skinPage }
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
