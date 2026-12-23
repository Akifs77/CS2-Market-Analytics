/* =========================================================
   SKINPULSE - E-SPORCU ENVANTERLERİ (pros.js)
   E-sporcular sekmesi: pro oyuncu kataloğu (el ile hazırlanmış
   liste, server/pro_data.py) + Steam envanter analizi.
   Backend: GET /pros, GET /pros/inventory (server/pros.py).
   Skine tıklayınca market-all.js'teki analiz penceresi açılır.
========================================================= */

(function () {
    "use strict";

    const API = (typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000").replace(/\/$/, "");
    const T = s => (window.t ? window.t(s) : s);
    const LOCALE = (window.I18N && window.I18N.locale) || "tr-TR";
    const $ = id => document.getElementById(id);
    const IS_LOCAL = typeof IS_LOCAL_SITE !== "undefined" ? IS_LOCAL_SITE : true;
    const LAST_KEY = "cs2ProLastProfile";
    const L = (tr, en) => (window.I18N && window.I18N.lang === "en" ? en : tr);

    const ROLE_LABEL = { AWP: "AWP", Rifle: "Tüfekçi" };
    const GROUP_LABEL = {
        knife: "Bıçak", gloves: "Eldiven", rifle: "Tüfek", pistol: "Tabanca", smg: "SMG",
        heavy: "Ağır silah", case: "Kasa", sticker: "Çıkartma", agent: "Ajan", other: "Diğer"
    };
    const SIGNAL = {
        cheap: { label: "Ucuz görünüyor", cls: "ma-sig-cheap" },
        neutral: { label: "Nötr", cls: "ma-sig-neutral" },
        expensive: { label: "Pahalı görünüyor", cls: "ma-sig-exp" }
    };

    // ---------- yardımcılar ----------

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
    function num(value) { return Number(value || 0).toLocaleString(LOCALE); }
    function flag(code) {
        if (!code || code.length !== 2 || code === "XK") return "";
        return String.fromCodePoint(...code.toUpperCase().split("").map(c => 0x1F1E6 + c.charCodeAt(0) - 65));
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
    async function getJSON(path) {
        const response = await fetch(API + path);
        if (!response.ok) {
            let body = {};
            try { body = await response.json(); } catch (e) { /* boş */ }
            const error = new Error(body.detail || `HTTP ${response.status}`);
            error.status = response.status;
            error.code = body.code;
            throw error;
        }
        return response.json();
    }
    function hint(error) {
        if (error && error.status === 404 && !error.code && IS_LOCAL) {
            return T("Yeni özellik için backend'i yeniden başlatın (python -m uvicorn main:app --reload).");
        }
        if (error && error.code) return T(error.message);      // sunucunun ziyaretçi için yazdığı metin
        if (error && error.message) console.info("SkinPulse:", error.status || "", error.message);
        if (error && !error.status) return L("Sunucuya ulaşılamadı. Bağlantını kontrol edip tekrar dene.", "Could not reach the server. Check your connection and try again.");
        if (error && error.status === 429) return L("Çok hızlı istek geldi. Birkaç saniye sonra tekrar dene.", "Too many requests. Try again in a few seconds.");
        return L("Veri şu an alınamıyor. Biraz sonra tekrar dene.", "Data is not available right now. Try again in a little while.");
    }
    function signalBadge(key) {
        const meta = SIGNAL[key];
        return meta ? `<span class="ma-sig ${meta.cls}">${esc(T(meta.label))}</span>` : "";
    }
    function openSkin(name) {
        if (name && window.MarketAll) window.MarketAll.openSkin(name);
    }

    // ---------- durum ----------

    let data = null;
    let loadedOnce = false;
    const filter = { role: "all", q: "", sort: "default", team: "all" };
    let invData = null;
    let invShowAll = false;
    let invSeq = 0;
    let priceTries = 0;
    // Türkçe klavyeden gelen İ/ı aramayı bozmasın
    const fold = text => String(text || "").replace(/[İIı]/g, "i").toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "");

    // ---------- pro kataloğu ----------

    async function loadPros() {
        loadedOnce = true;
        $("prStatus").textContent = T("Yükleniyor...");
        try {
            data = await getJSON("/pros");
            renderPopular();
            renderGrid();
            const updated = data.prices_updated_at ? `${T("fiyatlar")} ${ago(data.prices_updated_at)}` : T("fiyat verisi bekleniyor");
            $("prStatus").textContent = `${T("HLTV sıralaması")} ${data.ranking_date} · ${data.pros.length} ${T("oyuncu")} · ${updated}`;
            if (!data.prices_updated_at && ++priceTries <= 12) setTimeout(() => { if (!document.hidden) loadPros(); }, 8000);
            const sources = (data.sources || []).map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a>`).join(", ");
            $("prNote").innerHTML = `${esc(T("Liste maçlarda görülen skinlerden derlenir; prolar skinlerini sık değiştirir. Fiyatlar Skinport (USD), Doppler fazı, float ve çıkartmalar fiyata dahil değildir."))} ${esc(T("Kaynak"))}: ${sources}`;
            openFromHash();
        } catch (error) {
            $("prStatus").textContent = "";
            loadedOnce = false;       // sekmeye tekrar gelince yeniden denensin
            $("prGrid").innerHTML = `<div class="ma-empty">${esc(hint(error))}<br><button type="button" class="ma-btn-sm ma-retry" data-retry>${esc(L("Tekrar dene", "Try again"))}</button></div>`;
        }
    }

    function renderPopular() {
        const box = $("prPopular");
        if (!box) return;
        box.innerHTML = (data.popular || []).map(u => `
            <button type="button" class="ws-chip pr-pop" data-skin="${esc(u.open_name)}" style="--rarity:${esc(u.rarity_color || "#555")}">
                ${u.image ? `<img src="${esc(u.image)}" alt="" loading="lazy">` : ""}
                <span class="ws-chip-text">
                    <span data-no-i18n>${esc(u.base_name)}</span>
                    <small>${u.pros.length} ${esc(T("pro"))} · ${u.price_max > u.price_min ? `${money(u.price_min)} – ${money(u.price_max)}` : money(u.price_min ?? u.price)}</small>
                    <small class="pr-pop-names" data-no-i18n>${esc(u.pros.join(", "))}</small>
                </span>
            </button>`).join("") || `<span class="ma-muted">—</span>`;
    }

    function visiblePros() {
        let list = (data && data.pros) || [];
        if (filter.team !== "all") list = list.filter(p => p.team_id === filter.team);
        if (filter.role !== "all") list = list.filter(p => p.role === filter.role);
        const q = fold(filter.q.trim());
        if (q) list = list.filter(p => fold(p.name + " " + p.team + " " + p.country).includes(q));
        const [key, order] = filter.sort.split(":");
        const dir = order === "asc" ? 1 : -1;
        if (key === "value") list = [...list].sort((a, b) => dir * ((a.loadout_value || 0) - (b.loadout_value || 0)));
        if (key === "change") list = [...list].sort((a, b) => dir * ((a.loadout_change_7d ?? -999) - (b.loadout_change_7d ?? -999)));
        if (key === "name") list = [...list].sort((a, b) => a.name.localeCompare(b.name));
        return list;
    }

    function thumb(s, cls = "") {
        return `<span class="pr-thumb ${cls}" style="--rarity:${esc(s.rarity_color || "#555")}" title="${esc(s.base_name)}">
            ${s.image ? `<img src="${esc(s.image)}" alt="" loading="lazy">` : ""}</span>`;
    }

    function card(p) {
        const knife = p.skins.find(s => s.slot === "knife");
        const gloves = p.skins.find(s => s.slot === "gloves");
        const guns = p.skins.filter(s => s.slot === "weapon").slice(0, 4);
        return `
            <article class="pr-card" tabindex="0" role="button" data-pro="${esc(p.id)}">
                <header class="pr-card-head">
                    <div>
                        <h3 data-no-i18n>${esc(p.name)} <span class="pr-flag">${flag(p.country)}</span></h3>
                        <small><span data-no-i18n>${esc(p.team)}</span> · ${esc(T(ROLE_LABEL[p.role] || p.role))}</small>
                    </div>
                    <div class="pr-card-value">
                        <b>${money(p.loadout_value)}</b>
                        <small class="${pctClass(p.loadout_change_7d)}">${pct(p.loadout_change_7d)} ${esc(T("7G"))}</small>
                    </div>
                </header>
                <div class="pr-card-main">
                    ${knife ? thumb(knife, "pr-thumb-big") : ""}
                    ${gloves ? thumb(gloves, "pr-thumb-big") : ""}
                </div>
                <div class="pr-card-guns">${guns.map(s => thumb(s)).join("")}</div>
                <footer class="pr-card-foot">
                    <span>${p.skins.length} ${esc(T("skin"))}</span>
                    ${p.steam_id ? `<span class="pr-live">● ${esc(T("Steam profili var"))}</span>` : ""}
                </footer>
            </article>`;
    }

    function renderTeams() {
        const box = $("prTeams");
        if (!box || !data) return;
        const all = `<button type="button" class="pr-team ${filter.team === "all" ? "active" : ""}" data-team="all" aria-pressed="${filter.team === "all"}">
                <span class="pr-team-rank">HLTV</span><b>${esc(T("Tüm takımlar"))}</b>
                <small>${data.pros.length} ${esc(T("oyuncu"))}</small></button>`;
        box.innerHTML = all + (data.teams || []).map(t => `
            <button type="button" class="pr-team ${filter.team === t.id ? "active" : ""}" data-team="${esc(t.id)}" aria-pressed="${filter.team === t.id}">
                <span class="pr-team-rank">#${t.rank}</span>
                <b data-no-i18n>${esc(t.name)}</b>
                <small>${money(t.value)} <span class="${pctClass(t.change_7d)}">${pct(t.change_7d)}</span></small>
            </button>`).join("");
    }

    function renderGrid() {
        renderTeams();
        const list = visiblePros();
        const grid = $("prGrid");
        if (!list.length) {
            grid.innerHTML = `<div class="ma-empty">${esc(T("Aramaya uyan oyuncu yok."))}</div>`;
            return;
        }
        if (filter.sort !== "default") {
            grid.innerHTML = `<div class="pr-cards">${list.map(card).join("")}</div>`;
            return;
        }
        // Önerilen sıra: HLTV sırasıyla takım takım
        grid.innerHTML = (data.teams || []).map(t => {
            const members = list.filter(p => p.team_id === t.id);
            if (!members.length) return "";
            return `
            <section class="pr-team-block">
                <header class="pr-team-head">
                    <span class="pr-team-rank">#${t.rank}</span>
                    <h3 data-no-i18n>${esc(t.name)}</h3>
                    <small>${t.points} ${esc(T("HLTV puanı"))}</small>
                    <span class="pr-team-value">${esc(T("Takım değeri"))}: <b>${money(t.value)}</b>
                        <small class="${pctClass(t.change_7d)}">${pct(t.change_7d)} ${esc(T("7G"))}</small></span>
                </header>
                <div class="pr-cards">${members.map(card).join("")}</div>
            </section>`;
        }).join("");
    }

    // ---------- pro penceresi ----------

    let modal = null;
    function ensureModal() {
        if (modal) return;
        modal = document.createElement("div");
        modal.className = "ma-modal pr-modal";
        modal.id = "proModal";
        modal.hidden = true;
        modal.innerHTML = `
            <div class="ma-modal-card" role="dialog" aria-modal="true">
                <button type="button" class="ma-modal-close" title="${esc(T("Kapat"))}" aria-label="${esc(T("Kapat"))}">✕</button>
                <div class="ma-modal-body" id="prModalBody"></div>
            </div>`;
        document.body.appendChild(modal);
        modal.addEventListener("click", event => {
            if (event.target === modal || event.target.closest(".ma-modal-close")) { closePro(); return; }
            const skin = event.target.closest("[data-skin]");
            if (skin) { openSkin(skin.dataset.skin); return; }
            const live = event.target.closest("[data-live]");
            if (live) {
                closePro();
                $("prInvInput").value = live.dataset.live;
                analyze(live.dataset.live, false);
                $("prInvForm").scrollIntoView({ behavior: "smooth", block: "start" });
            }
        });
    }

    function closePro() {
        if (!modal) return;
        modal.hidden = true;
        window.SPDialog?.close(modal);
        current = null;
    }

    function skinTile(s) {
        const name = s.wear ? `${s.skin}` : s.skin;
        return `
            <button type="button" class="pr-skin" data-skin="${esc(s.open_name)}" style="--rarity:${esc(s.rarity_color || "#555")}">
                <span class="pr-skin-img">${s.image ? `<img src="${esc(s.image)}" alt="" loading="lazy">` : ""}</span>
                <span class="pr-skin-weapon" data-no-i18n lang="en">${esc(s.weapon)}</span>
                <span class="pr-skin-name" data-no-i18n>${esc(name)}${s.note ? ` <em>(${esc(s.note)})</em>` : ""}</span>
                <span class="pr-skin-meta">
                    <span data-no-i18n>${esc(s.wear_short || "")}</span>
                    <b>${s.price_approx ? "~" : ""}${money(s.price)}</b>
                    <small class="${pctClass(s.change_7d)}">${pct(s.change_7d)}</small>
                </span>
            </button>`;
    }

    let current = null;      // açık oyuncu

    // #pro=... adresi: ilk açılışta liste gelince, sonra da adres değişince (link, ileri tuşu)
    function openFromHash() {
        if (!location.hash.startsWith("#pro=")) return;
        let id = location.hash.slice(5);
        try { id = decodeURIComponent(id); } catch (e) { /* bozuk bağlantı */ }
        if (id === current) return;
        const tab = document.querySelector('.main-nav [data-tab="pros"]');
        if (tab && !tab.classList.contains("active")) tab.click();
        if (data) openPro(id); else if (!loadedOnce) loadPros();
    }

    function openPro(id) {
        const p = data && data.pros.find(x => x.id === id);
        if (!p) {
            // Listede olmayan oyuncunun linki: adres sekmeye dönsün
            if (data && location.hash.startsWith("#pro=")) history.replaceState(null, "", location.pathname + location.search + "#pros");
            return;
        }
        ensureModal();
        current = id;
        modal.hidden = false;
        window.SPDialog?.open(modal, { label: p.name, onClose: closePro, hash: "#pro=" + encodeURIComponent(id), home: "#pros" });
        modal.scrollTop = 0;
        const top = [...p.skins].filter(s => s.price).sort((a, b) => b.price - a.price)[0];
        const anyApprox = p.skins.some(s => s.price_approx);
        $("prModalBody").innerHTML = `
            <div class="pr-hero">
                <div class="pr-hero-text">
                    <span class="ma-eyebrow"><span data-no-i18n>${esc(p.team)}</span> · ${esc(T(ROLE_LABEL[p.role] || p.role))} · ${flag(p.country)}</span>
                    <h2 data-no-i18n>${esc(p.name)}</h2>
                    <div class="ma-hero-price">
                        <b>${money(p.loadout_value)}</b>
                        <span class="${pctClass(p.loadout_change_7d)}">${pct(p.loadout_change_7d)} ${esc(T("7G"))}</span>
                    </div>
                    <small class="ma-muted">${esc(T("Kullandığı skinlerin toplam güncel değeri"))}${top ? ` · ${esc(T("en değerlisi"))}: <span data-no-i18n>${esc(top.base_name)}</span>` : ""}</small>
                </div>
                <div class="ma-hero-actions">
                    ${p.steam_id ? `<button type="button" class="ma-btn" data-live="${esc(p.steam_id)}">${esc(T("CANLI ENVANTERİ ANALİZ ET"))}</button>
                    <a class="ma-btn-ghost ma-btn" href="https://steamcommunity.com/profiles/${esc(p.steam_id)}" target="_blank" rel="noopener">${esc(T("Steam profili"))}</a>` : `<small class="ma-muted">${esc(T("Bu oyuncunun Steam profili listede yok."))}</small>`}
                </div>
            </div>
            <h3 class="ws-sub">${esc(T("Kullandığı skinler"))} <small>${esc(T("skine tıklayınca fiyat analizi açılır"))}</small></h3>
            <div class="pr-skins">${p.skins.map(skinTile).join("")}</div>
            ${anyApprox ? `<p class="ma-note">${esc(T("~ işaretli fiyatlar: bu aşınmada satış yok, aynı skinin en çok satan hâlinin fiyatı gösterilir."))}</p>` : ""}
            <p class="ma-note">${esc(T("Canlı envanter, profil herkese açıksa oyuncunun şu anki Steam envanterini gösterir; maçta kullandığı skinlerden farklı olabilir."))}</p>`;
    }

    // ---------- Steam envanter analizi ----------

    async function analyze(profile, refresh) {
        profile = (profile || "").trim();
        if (!profile) { $("prInvInput").focus(); return; }
        const seq = ++invSeq;      // başka oyuncu istenirse son istek geçerli
        invShowAll = false;
        const box = $("prInvResult");
        const btn = $("prInvBtn");
        box.hidden = false;
        box.innerHTML = `<div class="ma-empty" role="status">${esc(T("Steam envanteri çekiliyor... (birkaç saniye sürebilir)"))}</div>`;
        btn.disabled = true;
        try {
            if (window.spTrack) window.spTrack("steam-envanter");
            const result = await getJSON(`/pros/inventory?profile=${encodeURIComponent(profile)}${refresh ? "&refresh=1" : ""}`);
            if (seq !== invSeq) return;
            invData = result;
            try { localStorage.setItem(LAST_KEY, profile); } catch (e) { /* özel mod */ }
            renderInventory({ fresh: !refresh });
        } catch (error) {
            if (seq !== invSeq) return;
            invData = null;
            box.innerHTML = `<div class="ma-empty pr-inv-error" role="alert">${esc(hint(error))}</div>`;
        } finally {
            if (seq === invSeq) btn.disabled = false;
        }
    }

    function renderInventory(opts) {
        const d = invData;
        const box = $("prInvResult");
        if (!d) return;
        // Derin analiz (pros-inv.js): sekmeli özet, eşya tablosu, dağılım, öneriler
        if (window.ProsInventory && d.portfolio) { window.ProsInventory.render(d, box, opts); return; }
        const prof = d.profile || {};
        const top = d.items.find(i => i.total);
        const items = invShowAll ? d.items : d.items.slice(0, 24);
        const bars = d.breakdown.map(g => `
            <div class="pr-bar-row">
                <span>${esc(T(GROUP_LABEL[g.group] || g.group))}</span>
                <div class="pr-bar"><i style="width:${Math.max(2, g.share)}%"></i></div>
                <b>${money(g.value)}</b><small>%${g.share}</small>
            </div>`).join("");
        box.innerHTML = `
            <div class="pr-inv-head">
                ${prof.avatar ? `<img class="pr-avatar" src="${esc(prof.avatar)}" alt="">` : ""}
                <div>
                    <h3><span data-no-i18n>${esc(prof.persona || d.steam_id)}</span>
                        ${d.pro ? `<span class="pr-pro-badge">PRO · <span data-no-i18n>${esc(d.pro.name)}</span></span>` : ""}</h3>
                    <small class="ma-muted">${esc(T("Envanter"))} ${ago(d.fetched_at)} ${esc(T("çekildi"))} · <a href="${esc(d.profile_url)}/inventory/" target="_blank" rel="noopener">${esc(T("Steam'de aç"))}</a></small>
                    ${d.stale ? `<small class="pr-stale">${esc(T("Steam şu an yoğun, son kaydedilen sonuç gösteriliyor."))}</small>` : ""}
                </div>
                <button type="button" class="ma-btn-sm" id="prInvRefresh">${esc(T("YENİLE"))}</button>
            </div>
            <div class="mp-kpis pr-inv-kpis">
                <div class="analytics-card"><span class="metric-label">${esc(T("TOPLAM DEĞER"))}</span><p>${money(d.total_value)}</p>
                    <small class="ov-sub ${pctClass(d.change_7d)}">${pct(d.change_7d)} ${esc(T("son 7 gün"))}</small></div>
                <div class="analytics-card"><span class="metric-label">${esc(T("EŞYA"))}</span><p>${num(d.item_count)}</p>
                    <small class="ov-sub">${num(d.unique_count)} ${esc(T("farklı"))} · ${num(d.unpriced_count)} ${esc(T("fiyatsız"))}</small></div>
                <div class="analytics-card"><span class="metric-label">${esc(T("EN DEĞERLİ"))}</span><p>${top ? money(top.price) : "—"}</p>
                    <small class="ov-sub" data-no-i18n>${top ? esc(top.market_hash_name) : "&nbsp;"}</small></div>
                <div class="analytics-card"><span class="metric-label">${esc(T("DAĞILIM"))}</span><div class="pr-bars">${bars || "—"}</div></div>
            </div>
            <div class="pr-inv-items">${items.map(i => `
                <button type="button" class="pr-item ${i.in_market || i.is_case ? "" : "pr-item-off"}" ${i.in_market ? `data-skin="${esc(i.market_hash_name)}"` : i.is_case ? `data-case="${esc(i.market_hash_name)}"` : ""} style="--rarity:${esc(i.rarity_color || "#555")}">
                    <span class="pr-skin-img">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : ""}</span>
                    <span class="pr-skin-name" data-no-i18n>${esc(i.market_hash_name)}</span>
                    <span class="pr-skin-meta">
                        ${i.count > 1 ? `<span>×${i.count}</span>` : ""}
                        <b ${i.price_approx ? `title="${esc(T("Faz bilinmiyor: en ucuz Doppler fazının fiyatı"))}"` : ""}>${i.total ? (i.price_approx ? "~" : "") + money(i.total) : esc(T(i.marketable ? "fiyat yok" : "satılamaz"))}</b>
                        ${i.change_7d !== null && i.change_7d !== undefined ? `<small class="${pctClass(i.change_7d)}">${pct(i.change_7d)}</small>` : ""}
                    </span>
                    ${signalBadge(i.signal)}
                </button>`).join("")}</div>
            ${d.items.length > 24 ? `<button type="button" class="ma-btn-sm pr-more" id="prInvMore">${esc(T(invShowAll ? "Daha az göster" : "Tümünü göster"))} (${d.items.length})</button>` : ""}
            <p class="ma-note">${esc(T("Değer, Skinport'taki güncel satış fiyatlarıyla hesaplanır. Float, Doppler fazı ve çıkartmalar hesaba katılmaz; satılamayan eşyalar (madalya, rozet) toplam değere dahil değildir."))}</p>`;
    }

    // ---------- olaylar ----------

    function init() {
        if (!$("prosPanel")) return;

        const paintRoles = () => $("prRoles").querySelectorAll("[data-role]").forEach(x => {
            x.classList.toggle("active", x.dataset.role === filter.role);
            x.setAttribute("aria-pressed", String(x.dataset.role === filter.role));
        });
        paintRoles();

        $("prGrid").addEventListener("click", event => {
            if (event.target.closest("[data-retry]")) { loadPros(); return; }
            const card = event.target.closest("[data-pro]");
            if (card) openPro(card.dataset.pro);
        });
        $("prGrid").addEventListener("keydown", event => {
            const card = event.target.closest("[data-pro]");
            if (card && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); openPro(card.dataset.pro); }
        });
        $("prPopular").addEventListener("click", event => {
            const chip = event.target.closest("[data-skin]");
            if (chip) openSkin(chip.dataset.skin);
        });
        $("prTeams").addEventListener("click", event => {
            const b = event.target.closest("[data-team]");
            if (!b) return;
            filter.team = filter.team === b.dataset.team ? "all" : b.dataset.team;
            renderGrid();
            // Düğmeler yeniden çizildi: klavye odağı aynı takımda kalsın
            Array.from($("prTeams").children).find(x => x.dataset.team === b.dataset.team)?.focus({ preventScroll: true });
        });
        $("prRoles").addEventListener("click", event => {
            const b = event.target.closest("[data-role]");
            if (!b) return;
            filter.role = b.dataset.role;
            paintRoles();
            renderGrid();
        });
        $("prSearch").addEventListener("input", event => { filter.q = event.target.value; renderGrid(); });
        $("prSort").addEventListener("change", event => { filter.sort = event.target.value; renderGrid(); });

        $("prInvForm").addEventListener("submit", event => {
            event.preventDefault();
            analyze($("prInvInput").value, false);
        });
        $("prInvResult").addEventListener("click", event => {
            if (event.target.closest("#prInvRefresh") && invData) { analyze(invData.steam_id, true); return; }
            if (event.target.closest("#prInvMore")) { invShowAll = !invShowAll; renderInventory(); return; }
            const skin = event.target.closest("[data-skin]");
            if (skin) { openSkin(skin.dataset.skin); return; }
            const kasa = event.target.closest("[data-case]");
            if (kasa && window.Cases) window.Cases.open(kasa.dataset.case);
        });
        try {
            const last = localStorage.getItem(LAST_KEY);
            if (last) $("prInvInput").value = last;
        } catch (e) { /* özel mod */ }

        document.querySelector('.main-nav [data-tab="pros"]')?.addEventListener("click", () => {
            if (!loadedOnce) loadPros();
        });
        document.addEventListener("cs2:currency", () => {
            if (data) { renderPopular(); renderGrid(); }
            if (invData) renderInventory();
        });

        if (location.hash === "#pros") document.querySelector('.main-nav [data-tab="pros"]')?.click();
        openFromHash();
        window.addEventListener("hashchange", openFromHash);
    }

    window.Pros = { open: openPro, analyze, reload: loadPros };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
