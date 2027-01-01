/* =========================================================
   SKINPULSE - KASALAR (cases.js)
   Kasalar sekmesi: kasa piyasası özeti, öne çıkanlar, kasa
   tablosu ve kasa analiz penceresi (fiyat, tahmin, sinyal,
   kasa açma analizi, içerik, derin geçmiş grafiği).
   Backend: GET /cases, GET /cases/detail (server/cases.py).
   Görünüm market-all.css'teki ma-* sınıflarını kullanır,
   kasaya özel parçalar cases.css'te.
========================================================= */

(function () {
    "use strict";

    const API = (typeof API_URL !== "undefined" ? API_URL : "http://127.0.0.1:8000").replace(/\/$/, "");
    const FILTER_KEY = "cs2CasesFilters";
    const T = s => (window.t ? window.t(s) : s);
    const LOCALE = (window.I18N && window.I18N.locale) || "tr-TR";
    const $ = id => document.getElementById(id);
    const IS_LOCAL = typeof IS_LOCAL_SITE !== "undefined" ? IS_LOCAL_SITE : true;

    const SIGNAL = {
        cheap: { label: "Ucuz görünüyor", cls: "ma-sig-cheap" },
        neutral: { label: "Nötr", cls: "ma-sig-neutral" },
        expensive: { label: "Pahalı görünüyor", cls: "ma-sig-exp" },
        unknown: { label: "Veri az", cls: "ma-sig-unknown" }
    };
    const LIQ = { high: "Yüksek", medium: "Orta", low: "Düşük", none: "Satış yok" };
    const FACTOR_LABEL = {
        vs30: "30 günlük medyana göre",
        vs90: "90 günlük medyana göre",
        forecast: "30 günlük trend tahmini"
    };
    const TIER_LABEL = {
        "Mil-Spec Grade": "Mil-Spec", "Restricted": "Restricted", "Classified": "Classified",
        "Covert": "Covert", "rare": "Bıçak / Eldiven"
    };
    const TIER_COLOR = {
        "Mil-Spec Grade": "#4b69ff", "Restricted": "#8847ff", "Classified": "#d32ce6",
        "Covert": "#eb4b4b", "rare": "#e4ae39"
    };
    const KIND_LABEL = { case: "Silah kasası", capsule: "Kapsül", souvenir: "Hatıra paketi", other: "Diğer" };

    // ---------- yardımcılar ----------

    // Tahmin kutusu, tablo başlıkları ve hata metinleri market-all.js ile ortaktır.
    const UI = (window.MarketAll && window.MarketAll.ui) || {};
    const L = UI.L || (tr => tr);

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
    function num(value) { return value === null || value === undefined ? "—" : Number(value || 0).toLocaleString(LOCALE); }
    // Türkçede ondalık ayırıcı virgüldür: %79,92 (kasa sayfalarıyla aynı)
    const dec = value => (window.I18N && window.I18N.lang === "en" ? String(value) : String(value).replace(".", ","));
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
        return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), wait); };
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
    function hint(error) {
        if (error && error.status === 404 && IS_LOCAL) {
            return T("Yeni özellik için backend'i yeniden başlatın (python -m uvicorn main:app --reload).");
        }
        return UI.errorText ? UI.errorText(error) : T("Piyasa verisi alınamadı.");
    }
    function signalBadge(sig) {
        const meta = SIGNAL[(sig && sig.key) || "unknown"] || SIGNAL.unknown;
        return `<span class="ma-sig ${meta.cls}">${esc(T(meta.label))}</span>`;
    }
    function ratioCell(r) {
        if (r === null || r === undefined) return `<span class="ma-muted">—</span>`;
        const p = Math.round(r * 100);
        const cls = r >= 1 ? "ma-up" : r >= 0.6 ? "cs-mid" : "ma-down";
        return `<span class="${cls}" title="${esc(T("Kasa + anahtar için harcanan her 1$ karşılığında ortalama dönen değer"))}">%${p}</span>`;
    }
    function steamLink(name) {
        return `https://steamcommunity.com/market/listings/730/${encodeURIComponent(name)}`;
    }
    function yearOf(row) {
        return row.first_sale_date ? String(row.first_sale_date).slice(0, 4) : "";
    }

    // ---------- durum ----------

    const state = { kind: "case", q: "", sort: "importance", order: "desc" };
    let controller = null;
    let retryCount = 0;
    let retryTimer = null;
    let loadedOnce = false;

    function loadFilters() {
        try {
            const saved = JSON.parse(localStorage.getItem(FILTER_KEY) || "{}");
            if (saved.kind) state.kind = saved.kind;
            if (saved.sort) state.sort = saved.sort;
            if (saved.order) state.order = saved.order;
        } catch (e) { /* boş */ }
    }
    function saveFilters() {
        try {
            localStorage.setItem(FILTER_KEY, JSON.stringify({ kind: state.kind, sort: state.sort, order: state.order }));
        } catch (e) { /* boş */ }
    }
    function syncControls() {
        document.querySelectorAll("#csKinds [data-kind]").forEach(b => {
            b.classList.toggle("active", b.dataset.kind === state.kind);
            b.setAttribute("aria-pressed", String(b.dataset.kind === state.kind));
        });
        UI.paintSort?.($("csSort"), `${state.sort}:${state.order}`);
        UI.paintHeads?.($("csTableHead"), state.sort, state.order);
    }

    // ---------- liste ----------

    async function loadCases() {
        const body = $("csTableBody");
        if (!body) return;
        syncControls();      // seçim, cevap beklenmeden görünsün
        if (controller) controller.abort();
        const mine = controller = new AbortController();
        $("casesPanel")?.classList.add("ma-loading");
        const qs = new URLSearchParams({ kind: state.kind, sort: state.sort, order: state.order });
        if (state.q) qs.set("q", state.q);
        try {
            const data = await getJSON(`/cases?${qs}`, { signal: mine.signal });
            loadedOnce = true;
            renderSummary(data.summary || {}, data.status || {});
            renderHighlights(data.summary || {});
            renderKinds(data.kind_counts || {});
            renderTable(data);
            renderStatus(data.status || {});
        } catch (error) {
            if (error.name === "AbortError") return;
            body.innerHTML = `<tr><td colspan="9" class="ma-empty">${esc(hint(error))}<br><button type="button" class="ma-btn-sm ma-retry" data-retry>${esc(L("Tekrar dene", "Try again"))}</button></td></tr>`;
            $("csCount").textContent = "";
            if ($("csStatus") && !loadedOnce) $("csStatus").textContent = "";     // hata tabloda yazıyor
            if ($("csHighlights") && !loadedOnce) $("csHighlights").hidden = true;
        } finally {
            if (controller === mine) $("casesPanel")?.classList.remove("ma-loading");
        }
    }

    function scheduleRetry() {
        if (retryTimer || retryCount >= 12) return;
        retryCount += 1;
        retryTimer = setTimeout(() => { retryTimer = null; loadCases(); }, 6000);
    }

    function renderStatus(st) {
        const el = $("csStatus");
        if (!el) return;
        let text = `${num(st.count)} ${T("kasa/kapsül")} · ${T("Kaynak")}: Skinport · ${T("güncellendi")} ${ago(st.fetched_at || st.market_fetched_at)}`;
        if (st.last_error && UI.staleHint) text += ` · ${UI.staleHint(st)}`;
        el.textContent = text;
    }

    function renderKinds(counts) {
        document.querySelectorAll("#csKinds [data-kind]").forEach(b => {
            const k = b.dataset.kind;
            const n = k === "all" ? Object.values(counts).reduce((a, c) => a + c, 0) : counts[k];
            let badge = b.querySelector(".cs-count");
            if (!badge) {
                badge = document.createElement("small");
                badge.className = "cs-count";
                badge.setAttribute("data-no-i18n", "");
                b.appendChild(badge);
            }
            badge.textContent = n ? ` ${n}` : "";
        });
    }

    function renderSummary(s, st) {
        const set = (id, html, cls) => {
            const el = $(id);
            if (!el) return;
            el.innerHTML = html;
            if (cls !== undefined) el.className = cls;
        };
        set("csIndex7", pct(s.index_7d), pctClass(s.index_7d));
        set("csIndex30", `30G: <span class="${pctClass(s.index_30d)}">${pct(s.index_30d)}</span> · ${esc(T("hacim ağırlıklı medyan"))}`);
        set("csBreadth", `<span class="ma-up">${num(s.up)}</span> / <span class="ma-down">${num(s.down)}</span>`);
        const total = (s.up || 0) + (s.flat || 0) + (s.down || 0);
        const bar = $("csBreadthBar");
        if (bar && total) {
            const spans = bar.querySelectorAll("span");
            spans[0].style.width = `${(s.up / total) * 100}%`;
            spans[1].style.width = `${(s.flat / total) * 100}%`;
            spans[2].style.width = `${(s.down / total) * 100}%`;
        }
        set("csVolume", num(s.volume_30d));
        set("csVolumeSub", `${num(s.count)} ${esc(T("eşya"))} · ${esc(T("ilandaki toplam değer"))} ${s.market_value_listed > 0 ? money(s.market_value_listed) : "—"}`);
        set("csKey", money(s.key_price || st.key_price));
    }

    function highlightCard(label, r, extra) {
        if (!r) return "";
        return `
            <div role="button" tabindex="0" class="ws-card cs-card" data-case="${esc(r.market_hash_name)}">
                <span class="ws-label">${esc(T(label))}</span>
                <span class="ws-img">${r.image ? `<img src="${esc(r.image)}" alt="" loading="lazy">` : ""}</span>
                <span class="ws-name" data-no-i18n>${esc(r.market_hash_name)}</span>
                <span class="ws-price">${money(r.price)} <span class="${pctClass(r.change_7d)}">${pct(r.change_7d)}</span></span>
                <span class="ws-reason">${extra}</span>
            </div>`;
    }

    function renderHighlights(s) {
        const box = $("csHighlights");
        if (!box) return;
        const cards = [
            highlightCard("Haftanın yükseleni", s.gainer, `${esc(T("7 günde"))} ${pct(s.gainer && s.gainer.value)}`),
            highlightCard("Haftanın düşeni", s.loser, `${esc(T("7 günde"))} ${pct(s.loser && s.loser.value)}`),
            highlightCard("En çok işlem gören", s.traded, `${num(s.traded && s.traded.value)} ${esc(T("satış"))} · 30G`),
            s.ev_best
                ? highlightCard("Açma değeri en yüksek", s.ev_best, `${esc(T("ortalama dönüş"))} %${Math.round((s.ev_best.value || 0) * 100)}`)
                : highlightCard("En ucuz görünen", s.cheap, `${esc(T("sinyal puanı"))} ${s.cheap ? s.cheap.value : ""}`)
        ].filter(Boolean);
        box.innerHTML = cards.join("");
        box.hidden = !cards.length;
    }

    function forecastCell(fc) {
        if (!fc || !fc.d30) return `<span class="ma-muted">—</span>`;
        const d = fc.d30;
        return `<span class="${pctClass(d.change)}">${pct(d.change)}</span>
            <small class="ma-muted">${money(d.low)}–${money(d.high)}</small>`;
    }

    function renderTable(data) {
        const body = $("csTableBody");
        const rows = data.rows || [];
        $("csCount").textContent = `${num(data.total)} ${T("sonuç")}`;
        syncControls();
        if (!rows.length) {
            const st = data.status || {};
            let text;
            if (!st.count) {
                text = st.last_error && !st.loading
                    ? L("Kasa fiyatları şu an alınamıyor. Biraz sonra tekrar dene.", "Case prices are not available right now. Try again in a little while.")
                    : T("Kasa fiyatları ilk kez yükleniyor, birkaç saniye içinde gelecek...");
                scheduleRetry();
            } else {
                text = T("Bu filtrelerle kasa bulunamadı.");
            }
            body.innerHTML = `<tr><td colspan="9" class="ma-empty">${esc(text)}</td></tr>`;
            return;
        }
        body.innerHTML = rows.map(r => `
            <tr data-case="${esc(r.market_hash_name)}" tabindex="0">
                <td class="ma-c-name"><div class="ma-skin">
                    <span class="ma-thumb cs-thumb">${r.image ? `<img src="${esc(smallSkinImage(r.image))}" alt="" loading="lazy">` : ""}</span>
                    <span class="ma-skin-text">
                        <b data-no-i18n>${esc(r.market_hash_name)}</b>
                        <small><span class="ma-d">${esc(T(KIND_LABEL[r.kind] || ""))}${yearOf(r) ? ` · <span data-no-i18n>${esc(yearOf(r))}</span>` : ""}${r.listings ? ` · ${num(r.listings)} ${esc(T("ilan"))}` : ""}</span><span class="ma-m">${num(r.volume_30d)} ${L("satış", "sales")}${r.kind === "case" && r.ev_ratio != null ? ` · ${esc(L("açma değeri", "opening value"))} %${Math.round(r.ev_ratio * 100)}` : ""}</span></small>
                    </span>
                </div></td>
                <td class="ma-num ma-c-price"><b>${money(r.price)}</b>${UI.phoneChange ? UI.phoneChange(r) : ""}</td>
                <td class="ma-num ma-c-24h ${pctClass(r.change_24h)}">${pct(r.change_24h)}</td>
                <td class="ma-num ma-c-7d ${pctClass(r.change_7d)}">${pct(r.change_7d)}</td>
                <td class="ma-num ma-c-30d ${pctClass(r.change_30d)}">${pct(r.change_30d)}</td>
                <td class="ma-num ma-c-vol">${num(r.volume_30d)}<small class="ma-muted ma-liq-${esc(r.liquidity)}">${esc(T(LIQ[r.liquidity] || ""))}</small></td>
                <td class="ma-num ma-fc ma-c-fc">${forecastCell(r.forecast)}</td>
                <td class="ma-c-sig">${signalBadge(r.signal)}</td>
                <td class="ma-num ma-c-last">${r.kind === "case" ? ratioCell(r.ev_ratio) : `<span class="ma-muted">—</span>`}</td>
            </tr>`).join("");
    }

    // ---------- kasa penceresi ----------

    let modal = null;
    let chart = null;
    let current = null;

    function ensureModal() {
        if (modal) return modal;
        modal = document.createElement("div");
        modal.className = "ma-modal cs-modal";
        modal.id = "caseAnalysisModal";
        modal.hidden = true;
        modal.innerHTML = `
            <div class="ma-modal-card" role="dialog" aria-modal="true">
                <button type="button" class="ma-modal-close" title="${esc(T("Kapat"))}" aria-label="${esc(T("Kapat"))}">✕</button>
                <div class="ma-modal-body" id="csModalBody"></div>
            </div>`;
        document.body.appendChild(modal);
        modal.addEventListener("click", event => {
            if (event.target === modal || event.target.closest(".ma-modal-close")) { closeCase(); return; }
            const skin = event.target.closest("[data-skin]");
            if (skin && skin.dataset.skin && window.MarketAll) {
                closeCase();
                document.querySelector('.main-nav [data-tab="market"]')?.click();
                window.MarketAll.openSkin(skin.dataset.skin);
                return;
            }
            if (event.target.closest("[data-case-sim]")) { const name = current; closeCase(); window.CaseSim?.open(name); return; }
            if (event.target.closest("[data-case-retry]")) { openCase(current); return; }
            if (event.target.closest("[data-deep-refresh]")) loadDeep(current, true);
            const tab = event.target.closest("[data-cs-tab]");
            if (tab) showContents(tab.dataset.csTab);
        });
        // role="button" kutular Enter / boşluk ile de açılsın
        modal.addEventListener("keydown", event => {
            if ((event.key === "Enter" || event.key === " ") && event.target.matches("[role=button]")) { event.preventDefault(); event.target.click(); }
        });
        modal.addEventListener("toggle", event => {
            if (event.target.id === "csDeepFc" && deep) drawChart(deep.series, event.target.open ? deep.preds : []);
        }, true);
        return modal;
    }

    function closeCase() {
        if (!modal) return;
        modal.hidden = true;
        window.SPDialog?.close(modal);
        if (chart) { chart.destroy(); chart = null; }
        current = null;
    }

    async function openCase(name) {
        if (!name) return;
        ensureModal();
        current = name;
        deep = null;
        modal.hidden = false;
        window.SPDialog?.open(modal, { label: name, onClose: closeCase, hash: "#case=" + encodeURIComponent(name), home: "#cases" });
        modal.scrollTop = 0;
        const body = $("csModalBody");
        body.innerHTML = `<div class="ma-empty">${esc(T("Yükleniyor..."))}</div>`;
        try {
            const data = await getJSON(`/cases/detail?name=${encodeURIComponent(name)}`);
            if (current !== name) return;
            renderCase(data);
            loadDeep(name, false);
        } catch (error) {
            if (current !== name) return;
            body.innerHTML = `<div class="ma-empty">${esc(error.status === 404 ? T("Kasa bulunamadı.") : hint(error))}
                ${error.status === 404 ? "" : `<br><button type="button" class="ma-btn-sm ma-retry" data-case-retry>${esc(L("Tekrar dene", "Try again"))}</button>`}</div>`;
        }
    }

    function statBox(label, value, sub, cls) {
        return `<div class="ma-stat"><span>${esc(T(label))}</span><b class="${cls || ""}">${value}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
    }

    function openingBox(op, m) {
        if (!op || op.expected_value === undefined) return "";
        if (!op.breakdown) return "";
        const rows = op.breakdown.map(b => `
            <tr style="--rarity:${TIER_COLOR[b.tier] || "#555"}">
                <td><span class="cs-dot"></span>${b.tier === "rare" ? "★ " : ""}${esc(T(TIER_LABEL[b.tier] || b.tier))}</td>
                <td class="ma-num">%${dec(b.odds)}</td>
                <td class="ma-num">${b.count}</td>
                <td class="ma-num">${money(b.avg)}</td>
                <td class="ma-num ma-muted">${b.min !== null ? `${money(b.min)} – ${money(b.max)}` : "—"}</td>
                <td class="ma-num">${money(b.contribution)}</td>
            </tr>`).join("");
        const ev = op.expected_value;
        const verdict = op.ratio === null || op.ratio === undefined
            ? T("Bazı içerik skinlerinin fiyatı yok; beklenen değer eksik hesaplanır.")
            : op.ratio >= 1
                ? T("İçerik şu an maliyetinin üstünde görünüyor. Yine de sonuç tamamen şansa bağlıdır.")
                : T("Ortalamada her açılışta zarar edilir; kasa açmak bir yatırım değildir.");
        return `
            <div class="ma-box cs-open">
                <h4>${esc(T("Kasa açma analizi"))} <small class="ma-muted">(${esc(T("içerikteki skinlerin güncel fiyatlarıyla"))})</small></h4>
                <div class="ma-stats ma-stats-sm">
                    ${statBox("Maliyet", money(op.cost), `${esc(T("kasa"))} ${money(op.case_price)} + ${esc(T("anahtar"))} ${money(op.key_price)}`)}
                    ${statBox("Beklenen değer", ev !== null ? money(ev) : `~${money(op.partial_value)}`, ev === null ? `${esc(T("kapsama"))} %${dec(op.coverage)}` : esc(T("açılış başına ortalama")))}
                    ${statBox("Açma değeri", op.ratio !== null && op.ratio !== undefined ? `%${Math.round(op.ratio * 100)}` : "—", esc(T("harcanan 1$ başına dönen")), op.ratio >= 1 ? "ma-up" : "ma-down")}
                    ${statBox("Maliyeti çıkarma ihtimali", op.profit_chance !== null && op.profit_chance !== undefined ? `%${dec(op.profit_chance)}` : "—", esc(T("çıkan eşya maliyetten değerli")))}
                </div>
                <div class="ma-table-wrap cs-tier-wrap">
                    <table class="ma-table cs-tier-table">
                        <thead><tr>
                            <th>${esc(T("Nadirlik"))}</th><th class="ma-num">${esc(T("Şans"))}</th><th class="ma-num">${esc(T("Skin"))}</th>
                            <th class="ma-num">${esc(T("Ort. değer"))}</th><th class="ma-num">${esc(T("Aralık"))}</th><th class="ma-num">${esc(T("Katkı"))}</th>
                        </tr></thead>
                        <tbody>${rows}</tbody>
                    </table>
                </div>
                <p class="ma-muted cs-verdict">${esc(verdict)}</p>
                ${window.CaseSim && ev !== null && ev !== undefined ? `<button type="button" class="ma-btn-sm" data-case-sim data-no-i18n>${esc(L("Bu kasayı simülatörde aç", "Open this case in the simulator"))}</button>` : ""}
            </div>`;
    }

    function itemTile(it) {
        const color = it.color || TIER_COLOR[it.tier] || "#555";
        const clickable = it.open_name ? `role="button" tabindex="0" data-skin="${esc(it.open_name)}"` : "";
        return `
            <div class="cs-item ${it.open_name ? "" : "cs-item-off"}" style="--rarity:${esc(color)}" ${clickable}>
                <span class="cs-item-img">${it.image ? `<img src="${esc(it.image)}" alt="" loading="lazy">` : ""}</span>
                <span class="cs-item-name" data-no-i18n>${esc(it.name)}</span>
                <span class="cs-item-price">${it.value !== null && it.value !== undefined ? money(it.value) : "—"}
                    ${it.stattrak ? `<small class="ma-muted" title="StatTrak™">ST ${money(it.stattrak)}</small>` : ""}</span>
            </div>`;
    }

    let contentsData = null;
    function showContents(which) {
        const grid = $("csItems");
        if (!grid || !contentsData) return;
        document.querySelectorAll("[data-cs-tab]").forEach(b => {
            b.classList.toggle("active", b.dataset.csTab === which);
            b.setAttribute("aria-pressed", String(b.dataset.csTab === which));
        });
        const list = which === "rare" ? contentsData.rare_items : contentsData.items;
        grid.innerHTML = (list || []).map(itemTile).join("") || `<p class="ma-muted">${esc(T("İçerik bilgisi yok."))}</p>`;
    }

    function renderCase(d) {
        const m = d.market;
        const fc = m && m.forecast;
        const op = d.opening;
        contentsData = op;

        const factors = m && m.signal ? m.signal.factors.map(f => `
            <li><span>${esc(T(FACTOR_LABEL[f.key] || f.key))}</span>
                <b class="${pctClass(f.value)}">${pct(f.value)}</b>
                <small>${f.points > 0 ? "+" : ""}${f.points} ${esc(T("puan"))}</small></li>`).join("") : "";

        const hasRare = op && op.rare_items && op.rare_items.length;
        const contents = op && op.items && op.items.length ? `
            <div class="ma-box cs-contents">
                <h4>${esc(T("Kasanın içeriği"))}
                    <span class="ma-wear-chips cs-tabs">
                        <button type="button" data-cs-tab="items" class="active">${esc(T("Skinler"))} <small data-no-i18n>${op.items.length}</small></button>
                        ${hasRare ? `<button type="button" data-cs-tab="rare">★ ${esc(T("Nadir eşyalar"))} <small data-no-i18n>${op.rare_items.length}</small></button>` : ""}
                    </span>
                </h4>
                <div class="cs-items" id="csItems"></div>
                <small class="ma-muted">${esc(T("Değer: aşınma olasılıklarına göre ortalama fiyat (%10 StatTrak™ payıyla). Skine tıklayınca analizi açılır."))}</small>
            </div>` : "";

        $("csModalBody").innerHTML = `
            <div class="ma-hero cs-hero" style="--rarity:#e4ae39">
                <div class="ma-hero-img">${d.image ? `<img src="${esc(d.image)}" alt="">` : ""}</div>
                <div class="ma-hero-text">
                    <span class="ma-eyebrow">${esc(T(KIND_LABEL[d.kind] || ""))}${d.first_sale_date ? ` · ${esc(T("çıkış"))} <span data-no-i18n>${esc(String(d.first_sale_date).slice(0, 10))}</span>` : ""}${d.age_years ? ` · ${d.age_years} ${esc(T("yıllık"))}` : ""}</span>
                    <h2 data-no-i18n>${esc(d.market_hash_name)}</h2>
                    <div class="ma-hero-price">
                        <b>${money(m && m.price)}</b>
                        ${m ? `<span class="${pctClass(m.change_7d)}">${esc(T("7G"))} ${pct(m.change_7d)}</span>` : ""}
                        ${m ? signalBadge(m.signal) : ""}
                    </div>
                    ${m ? `<small class="ma-src">${esc(UI.priceSource ? UI.priceSource(m) : "")}</small>` : ""}
                    <div class="ma-hero-actions">
                        <a class="ma-btn ma-btn-ghost" href="${steamLink(d.market_hash_name)}" target="_blank" rel="noopener">Steam Market ↗</a>
                        <a class="ma-btn ma-btn-ghost" href="https://skinport.com/market?search=${encodeURIComponent(d.market_hash_name)}" target="_blank" rel="noopener">Skinport ↗</a>
                    </div>
                </div>
            </div>

            ${m ? `
            <div class="ma-stats">
                ${statBox("Son 24 saat", pct(m.change_24h), `${num(m.volume_24h)} ${esc(T("satış"))}`, pctClass(m.change_24h))}
                ${statBox("7 gün", pct(m.change_7d), `${num(m.volume_7d)} ${esc(T("satış"))}`, pctClass(m.change_7d))}
                ${statBox("30 gün", pct(m.change_30d), `${num(m.volume_30d)} ${esc(T("satış"))}`, pctClass(m.change_30d))}
                ${statBox("30 gün aralığı", `${money(m.range_30d[0])} – ${money(m.range_30d[1])}`, m.volatility !== null ? `${esc(T("oynaklık"))} ~${m.volatility}%` : "")}
                ${statBox("Likidite", esc(T(LIQ[m.liquidity] || "—")), m.listings == null ? esc(L("ilan bilgisi yok", "no listing data")) : `${num(m.listings)} ${esc(T("ilan"))} · ${esc(T("en ucuz"))} ${money(m.min_price)}`)}
                ${statBox("90 gün ortalama", money(m.avg_90d), `${num(m.volume_90d)} ${esc(T("satış"))}`)}
            </div>

            <div class="ma-grid2">
                <div class="ma-box">
                    <h4>${esc(L("Fiyat tahmini", "Price forecast"))} <small class="ma-muted">${esc(L("Skinport satışlarından", "from Skinport sales"))}</small></h4>
                    ${UI.forecastBox ? UI.forecastBox(fc, d.forecast_explain) : ""}
                </div>
                <div class="ma-box">
                    <h4>${esc(T("Sinyal"))} ${signalBadge(m.signal)} <small class="ma-muted">${esc(T("puan"))} ${m.signal.score}</small></h4>
                    <ul class="ma-factors">${factors || `<li class="ma-muted">${esc(T("Yeterli veri yok."))}</li>`}</ul>
                </div>
            </div>` : `<p class="ma-empty">${esc(T("Bu kasa son 90 günde Skinport'ta satılmamış."))}</p>`}

            ${d.kind === "case" ? openingBox(op, m) : ""}

            <div class="ma-box ma-deep" id="csDeep">
                <h4>${esc(L("Fiyat geçmişi", "Price history"))} <small class="ma-muted" id="csDeepSource"></small>
                    <button type="button" class="ma-btn-sm" data-deep-refresh title="${esc(T("Steam'den yeniden çek"))}" aria-label="${esc(T("Steam'den yeniden çek"))}">↻</button></h4>
                <div id="csDeepBody" class="ma-muted" role="status">${esc(T("Fiyat geçmişi yükleniyor..."))}</div>
                <div class="ma-chart-wrap" id="csChartWrap" hidden><canvas id="csDeepChart" role="img" aria-label="${esc(L("Fiyat geçmişi grafiği", "Price history chart"))}"></canvas></div>
                <details class="ma-more" id="csDeepFc" hidden>
                    <summary></summary>
                    <p class="ma-note"></p>
                </details>
            </div>

            ${contents}

            <p class="ma-disclaimer">${esc(T("Fiyatlar Skinport satışlarından (USD) gelir ve Steam fiyatından farklı olabilir. Tahminler geçmiş verilere dayalı istatistiksel tahminlerdir; yatırım tavsiyesi değildir."))}</p>`;
        showContents("items");
    }

    let deep = null;       // { series, preds }: grafiğe tahmin çizgisi ayrıntı açılınca eklenir

    let deepSeq = 0;

    async function loadDeep(name, refresh) {
        const body = $("csDeepBody");
        if (!body || !name) return;
        const seq = ++deepSeq;
        body.textContent = T("Fiyat geçmişi yükleniyor...");
        try {
            const data = await getJSON(`/cases/detail?name=${encodeURIComponent(name)}&history=1${refresh ? "&refresh=1" : ""}`);
            if (current !== name || seq !== deepSeq) return;
            renderDeep(data.history);
        } catch (error) {
            if (current === name && seq === deepSeq) body.textContent = hint(error);
        }
    }

    function renderDeep(h) {
        const body = $("csDeepBody");
        const source = $("csDeepSource");
        const wrap = $("csChartWrap");
        if (!h || !h.points) {
            body.textContent = h && String(h.status || "").startsWith("error")
                ? L("Steam geçmişi şu an alınamadı. Biraz sonra ↻ ile tekrar dene.", "Steam history is not available right now. Try ↻ again in a little while.")
                : T("Bu kasa için uzun geçmiş henüz yok. Site her gün kendi kaydını tutar; birkaç gün sonra burada grafik oluşur.");
            if (wrap) wrap.hidden = true;
            return;
        }
        if (source) {
            source.textContent = h.source === "steam"
                ? `· Steam · ${num(h.points)} ${T("gün")}`
                : `· ${T("günlük kayıtlar")} · ${num(h.points)} ${T("gün")}`;
        }
        const ind = (h.metrics || {}).indicators || {};
        const fc = h.forecast || {};
        const sig = h.signal || {};
        const preds = fc.predictions || [];
        const last = preds.length ? preds[preds.length - 1] : null;
        const chips = [];
        const add = (label, value, cls) => chips.push(`<div class="ma-stat"><span>${esc(T(label))}</span><b class="${cls || ""}">${value}</b></div>`);
        if (ind.change_365d_percent !== undefined && ind.change_365d_percent !== null) add("1 yıl", pct(ind.change_365d_percent), pctClass(ind.change_365d_percent));
        if (ind.change_90d_percent !== undefined && ind.change_90d_percent !== null) add("90 gün", pct(ind.change_90d_percent), pctClass(ind.change_90d_percent));
        if (ind.rsi_14 !== undefined && ind.rsi_14 !== null) add("RSI (14)", Number(ind.rsi_14).toFixed(0));
        if (ind.all_time_high) add("Zirve", money(ind.all_time_high));
        if (sig.label) add("Sinyal (geçmiş)", esc(T(sig.label)));
        body.innerHTML = chips.length ? `<div class="ma-stats ma-stats-sm">${chips.join("")}</div>` : "";
        if (fc.message && !fc.success) body.innerHTML += `<p class="ma-muted">${esc(T(fc.message))}</p>`;
        // İkinci tahmin (geçmişten) ayrıntıda: pencerede tek ana tahmin vardır.
        const box = $("csDeepFc");
        if (box) {
            box.hidden = !(fc.success && last);
            if (!box.hidden) {
                const steam = h.source === "steam";
                const change = fc.current_price ? (last.predicted_price / fc.current_price - 1) * 100 : null;
                box.querySelector("summary").innerHTML = `${esc(steam
                    ? L("Steam fiyatı için ayrı tahmin", "Separate forecast for the Steam price")
                    : L("Günlük kayıtlardan ayrı tahmin", "Separate forecast from daily records"))}
                    <span class="ma-muted">30 ${esc(T("gün"))}: ${money(last.predicted_price)} <span class="${pctClass(change)}">${pct(change)}</span></span>`;
                box.querySelector(".ma-note").textContent = `${L("Yukarıdaki ana tahmin Skinport satışlarından, bu tahmin geçmiş kayıtlardan hesaplanır. İki pazarın fiyatı aynı olmak zorunda değildir.",
                    "The main forecast above uses Skinport sales, this one uses the price history. Prices on the two markets can differ.")}${fc.model ? ` Model: ${T(fc.model)}.` : ""}`;
            }
        }
        deep = { series: h.series || [], preds };
        drawChart(deep.series, box && box.open ? preds : []);
    }

    function drawChart(series, preds) {
        const canvas = $("csDeepChart");
        const wrap = $("csChartWrap");
        if (!canvas || typeof Chart === "undefined" || !series.length) {
            if (wrap) wrap.hidden = !series.length;
            return;
        }
        wrap.hidden = false;
        if (chart) chart.destroy();
        const labels = series.map(p => p.date).concat(preds.map(p => p.date));
        const pad = arr => new Array(series.length).fill(null).concat(arr);
        const lastPrice = series[series.length - 1].price;
        const fcLine = preds.length ? new Array(series.length - 1).fill(null).concat([lastPrice], preds.map(p => p.predicted_price)) : [];
        const css = getComputedStyle(document.documentElement);
        const yellow = (css.getPropertyValue("--t-yellow") || "#f5c518").trim();
        const muted = (css.getPropertyValue("--t-muted") || "#8a94a3").trim();
        chart = new Chart(canvas, {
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

    async function refreshCases() {
        const button = $("csRefresh");
        if (button) { button.disabled = true; button.textContent = T("Yükleniyor..."); }
        try {
            await getJSON("/market/refresh", { method: "POST" });
        } catch (error) {
            const el = $("csStatus");
            if (el) el.textContent = hint(error);
        } finally {
            await loadCases();
            if (button) { button.disabled = false; button.textContent = T("YENİLE"); }
        }
    }

    // ---------- kurulum ----------

    function setup() {
        if (!$("casesPanel")) return;
        loadFilters();
        UI.setupHeads?.($("csTableHead"));
        syncControls();
        $("csCount")?.setAttribute("role", "status");
        $("csSearch")?.setAttribute("aria-label", L("Kasa ara", "Search cases"));
        $("csSort")?.setAttribute("aria-label", T("Sırala"));

        $("csKinds")?.addEventListener("click", event => {
            const b = event.target.closest("[data-kind]");
            if (!b) return;
            state.kind = b.dataset.kind;
            saveFilters();
            loadCases();
        });
        $("csSort")?.addEventListener("change", event => {
            const [sort, order] = event.target.value.split(":");
            state.sort = sort; state.order = order;
            saveFilters();
            loadCases();
        });
        $("csTableHead")?.addEventListener("click", event => {
            const th = event.target.closest("th[data-sort]");
            if (!th) return;
            const key = th.dataset.sort;
            state.order = state.sort === key && state.order === "desc" ? "asc" : (key === "name" ? "asc" : "desc");
            state.sort = key;
            saveFilters();
            loadCases();
        });
        $("csSearch")?.addEventListener("input", debounce(event => {
            state.q = event.target.value.trim();
            loadCases();
        }, 250));
        $("csRefresh")?.addEventListener("click", refreshCases);

        const open = event => {
            if (event.target.closest("[data-retry]")) { if (event.type === "click") loadCases(); return; }
            const el = event.target.closest("[data-case]");
            if (!el) return;
            if (event.type === "keydown") {
                if (event.key !== "Enter" && event.key !== " ") return;
                event.preventDefault();
            }
            openCase(el.dataset.case);
        };
        ["click", "keydown"].forEach(type => {
            $("csTableBody")?.addEventListener(type, open);
            $("csHighlights")?.addEventListener(type, open);
        });

        // Sekme ilk açıldığında yükle (sayfa açılışını yavaşlatmasın).
        document.querySelector('.main-nav [data-tab="cases"]')?.addEventListener("click", () => {
            if (!loadedOnce) loadCases();
        });
        document.addEventListener("cs2:currency", () => { if (loadedOnce) loadCases(); });

        if (location.hash === "#cases") showTab();
        openFromHash();
        // Sayfa açıkken adres #case=... olursa (link, ileri tuşu) pencere açılır
        window.addEventListener("hashchange", openFromHash);
    }

    function showTab() {
        const tab = document.querySelector('.main-nav [data-tab="cases"]');
        if (tab && !tab.classList.contains("active")) tab.click();
        if (!loadedOnce) loadCases();
    }

    function openFromHash() {
        if (!location.hash.startsWith("#case=")) return;
        let name = location.hash.slice(6);
        try { name = decodeURIComponent(name); } catch (e) { /* bozuk bağlantı */ }
        if (!name || name === current) return;
        showTab();
        openCase(name);
    }

    window.Cases = { open: openCase, reload: loadCases };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setup);
    } else {
        setup();
    }
})();
