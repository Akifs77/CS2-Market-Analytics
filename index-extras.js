/* =========================================================
   SKINPULSE - ANA SAYFA EKLERİ (index-extras.js)
   script.js ve extras.js'ten SONRA yüklenir.
   - 1 Skin Explorer: tek tıkla ekleme, "takipte" durumu, geçmiş aktarımı takibi
   - 3 Envanter: alış fiyatı, güncel değer, kâr/zarar
   - 6 Market Watch kartlarında sinyal rozetleri
========================================================= */

(function () {
    "use strict";

    function esc(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    async function api(endpoint, options = {}) {
        const response = await fetch(`${API_URL}${endpoint}`, {
            ...options,
            headers: { "Content-Type": "application/json", ...(options.headers || {}) }
        });
        const data = await response.json().catch(() => null);
        if (!response.ok) throw new Error(data?.detail || `API hatası: ${response.status}`);
        return data;
    }

    const toast = (...args) => window.cs2Toast?.(...args);

    /* ---------------- 1) SKIN EXPLORER ---------------- */

    function trackedItemFor(name, wear) {
        if (!name || !wear || typeof allItems === "undefined") return null;
        const key = `${name} (${wear})`;
        return allItems.find(item => item.market_hash_name === key) || null;
    }

    function updateCardState(card) {
        const index = Number(card.querySelector(".add-watchlist-button")?.dataset.catalogIndex);
        const item = typeof filteredCatalogItems !== "undefined" ? filteredCatalogItems[index] : null;
        const wear = card.querySelector(".catalog-wear-select")?.value;
        const button = card.querySelector(".add-watchlist-button");
        if (!item || !button) return;

        let link = card.querySelector(".x-open-tracked");
        const tracked = trackedItemFor(item.name, wear);

        if (tracked) {
            button.hidden = true;
            if (!link) {
                link = document.createElement("a");
                link.className = "x-open-tracked";
                button.after(link);
            }
            link.href = `item.html?id=${Number(tracked.id)}`;
            link.textContent = "✓ TAKİPTE · ANALİZİ AÇ";
            card.classList.add("x-tracked");
        } else {
            button.hidden = false;
            if (!button.disabled || button.textContent.trim() === "ADDED") {
                button.disabled = !wear;
                button.textContent = "＋ TEK TIKLA TAKİBE EKLE";
            }
            link?.remove();
            card.classList.remove("x-tracked");
        }
    }

    function refreshExplorerCards() {
        document.querySelectorAll("#skinCatalogGrid .catalog-card").forEach(updateCardState);
    }

    if (typeof window.displayExplorerItems === "function") {
        const originalDisplayExplorer = window.displayExplorerItems;
        window.displayExplorerItems = function (...args) {
            const result = originalDisplayExplorer.apply(this, args);
            refreshExplorerCards();
            return result;
        };
    }

    document.addEventListener("change", event => {
        if (event.target.matches?.("#skinCatalogGrid .catalog-wear-select")) {
            updateCardState(event.target.closest(".catalog-card"));
        }
    });

    if (typeof window.saveCatalogItem === "function") {
        const originalSave = window.saveCatalogItem;
        window.saveCatalogItem = async function (item, wear, button, fromModal = false) {
            const before = new Set((allItems || []).map(row => row.id));
            await originalSave.call(this, item, wear, button, fromModal);
            const added = (allItems || []).find(row => !before.has(row.id));
            refreshExplorerCards();
            if (added) {
                toast(`<b>${esc(added.market_hash_name || added.name)}</b> takibe eklendi.<br>` +
                    `Güncel fiyat ve Steam geçmişi arka planda getiriliyor...`, "success", 8000);
                watchHistoryImport(added);
            }
        };
    }

    // Yeni skinin geçmişi gelene kadar birkaç kez kontrol et.
    async function watchHistoryImport(item, attempt = 0) {
        if (attempt > 12) {
            toast(`${esc(item.name)} için geçmiş henüz gelmedi. .env çerezi tanımlı mı? ` +
                `Detay sayfasındaki "Steam geçmişini aktar" düğmesini deneyebilirsin.`, "warn", 10000);
            return;
        }
        await new Promise(resolve => setTimeout(resolve, attempt === 0 ? 6000 : 8000));
        try {
            const status = await api("/history-import/status");
            if (!status.cookie_configured) {
                toast(`Steam geçmişi için .env dosyasında STEAM_LOGIN_SECURE gerekli. ` +
                    `Şimdilik sadece canlı fiyat toplanacak.`, "warn", 10000);
                return;
            }
            const row = (status.items || []).find(entry => Number(entry.id) === Number(item.id));
            if (row && row.days > 0) {
                toast(`<b>${esc(item.name)}</b>: ${row.days} günlük Steam geçmişi geldi ` +
                    `(${esc(row.first_date)} → ${esc(row.last_date)}). ` +
                    `<a href="item.html?id=${Number(item.id)}">Analizi aç →</a>`, "success", 12000);
                if (typeof loadItems === "function") loadItems();
                return;
            }
        } catch { /* tekrar dene */ }
        watchHistoryImport(item, attempt + 1);
    }

    /* ---------------- 6) MARKET WATCH SİNYAL ROZETLERİ ---------------- */

    let signalCache = null;
    let signalFetchedAt = 0;
    let signalLoading = null;

    async function getSignals() {
        if (signalCache && Date.now() - signalFetchedAt < 10 * 60 * 1000) return signalCache;
        if (!signalLoading) {
            signalLoading = api("/signals")
                .then(data => {
                    signalCache = data || {};
                    signalFetchedAt = Date.now();
                    return signalCache;
                })
                .catch(() => ({}))
                .finally(() => { signalLoading = null; });
        }
        return signalLoading;
    }

    async function decorateMarketCards() {
        const signals = await getSignals();
        document.querySelectorAll("#itemContainer .item-card").forEach(card => {
            const link = card.querySelector(".item-detail-link");
            const id = link ? new URL(link.href, location.href).searchParams.get("id") : null;
            const signal = id ? signals[id] : null;
            const anchor = card.querySelector(".item-change");
            if (!signal || !anchor || signal.label_key === "unknown" || card.querySelector(".x-mini-signal")) return;
            const badge = document.createElement("span");
            badge.className = `x-mini-signal x-signal-${signal.label_key}`;
            badge.textContent = signal.label_key === "neutral" ? "Sinyal: Nötr" : signal.label;
            badge.title = `Sinyal puanı ${signal.score} (−4 pahalı … +4 ucuz). Yatırım tavsiyesi değildir.`;
            anchor.after(badge);
        });
    }

    if (typeof window.displayItems === "function") {
        const originalDisplayItems = window.displayItems;
        window.displayItems = function (...args) {
            const result = originalDisplayItems.apply(this, args);
            decorateMarketCards();
            return result;
        };
    }

    /* ---------------- 3) ENVANTER ---------------- */

    const INV = { entries: [], loaded: false };

    function money(value) {
        return value === null || value === undefined ? "--" : formatPrice(value);
    }

    function signedMoney(value) {
        if (value === null || value === undefined) return "--";
        const n = Number(value);
        return (n > 0 ? "+" : n < 0 ? "−" : "") + formatPrice(Math.abs(n));
    }

    function pnlClass(value) {
        return value > 0 ? "x-pos" : value < 0 ? "x-neg" : "x-flat";
    }

    function populateInventorySelect() {
        const select = document.getElementById("invItem");
        if (!select || typeof allItems === "undefined") return;
        const current = select.value;
        select.innerHTML = `<option value="">Skin seç</option>` + allItems.map(item =>
            `<option value="${Number(item.id)}">${esc(item.market_hash_name || item.name)}</option>`
        ).join("");
        if (current) select.value = current;
    }

    async function loadInventory() {
        populateInventorySelect();
        try {
            const data = await api("/inventory");
            INV.entries = data.entries || [];
            INV.summary = data.summary || {};
            INV.loaded = true;
            renderInventory();
        } catch (error) {
            document.getElementById("invBody").innerHTML =
                `<tr><td colspan="8" class="x-muted">Envanter yüklenemedi: ${esc(String(error.message).replace(/\.+$/, ""))}. ` +
                `${IS_LOCAL_SITE ? "Backend'i yeniden başlattın mı?" : ""}</td></tr>`;
        }
    }

    function renderInventory() {
        const s = INV.summary || {};
        const set = (id, value) => { const node = document.getElementById(id); if (node) node.textContent = value; };

        set("invCost", money(s.total_cost));
        set("invUnits", s.positions ? `${s.positions} kalem · ${s.units} adet` : "Henüz kayıt yok");
        // Hiçbir kalemin fiyatı bilinmiyorsa değer 0 değil, bilinmiyordur.
        const unknown = s.positions > 0 && s.missing_prices >= s.positions;
        set("invValue", unknown ? "--" : money(s.total_value));
        set("invNet", unknown ? "--" : money(s.net_value_after_fee));

        const pnl = document.getElementById("invPnl");
        if (pnl) {
            pnl.textContent = signedMoney(unknown ? null : s.total_pnl);
            pnl.className = pnlClass(unknown ? 0 : s.total_pnl);
        }
        const pnlPct = document.getElementById("invPnlPct");
        if (pnlPct) {
            pnlPct.textContent = s.total_pnl_percent !== null && s.total_pnl_percent !== undefined
                ? `${s.total_pnl_percent > 0 ? "+" : ""}${s.total_pnl_percent.toFixed(2)}%` +
                  (s.missing_prices ? ` · ${s.missing_prices} kalemin fiyatı yok` : "")
                : unknown ? `${s.missing_prices} kalemin fiyatı yok` : " ";
            pnlPct.className = pnlClass(s.total_pnl_percent);
        }
        const netPnl = document.getElementById("invNetPnl");
        if (netPnl && s.positions) {
            netPnl.textContent = `Kesinti sonrası K/Z: ${signedMoney(unknown ? null : s.net_pnl_after_fee)}`;
            netPnl.className = pnlClass(unknown ? 0 : s.net_pnl_after_fee);
        }

        const body = document.getElementById("invBody");
        if (!body) return;

        if (!INV.entries.length) {
            body.innerHTML = `<tr><td colspan="8" class="x-muted">Henüz envanter kaydı yok. Yukarıdaki formdan ilk skinini ekle.</td></tr>`;
            return;
        }

        body.innerHTML = INV.entries.map(entry => `
            <tr>
                <td data-label="Skin">
                    <a href="item.html?id=${Number(entry.item_id)}" class="x-inv-name">
                        ${esc(entry.item_name)}${entry.wear ? ` <small>(${esc(entry.wear)})</small>` : ""}
                    </a>
                    ${entry.buy_date || entry.note ? `<small class="x-muted">${esc(entry.buy_date || "")}${entry.buy_date && entry.note ? " · " : ""}${esc(entry.note || "")}</small>` : ""}
                </td>
                <td data-label="Adet">${Number(entry.quantity)}</td>
                <td data-label="Alış">${money(entry.buy_price)}</td>
                <td data-label="Güncel">${money(entry.current_price)}</td>
                <td data-label="Maliyet">${money(entry.cost)}</td>
                <td data-label="Değer">${money(entry.value)}</td>
                <td data-label="Kâr / Zarar" class="${pnlClass(entry.pnl)}">
                    ${signedMoney(entry.pnl)}
                    ${entry.pnl_percent !== null && entry.pnl_percent !== undefined ? `<small>${entry.pnl_percent > 0 ? "+" : ""}${entry.pnl_percent.toFixed(1)}%</small>` : ""}
                </td>
                <td class="x-row-actions">
                    <button type="button" class="x-ghost" data-inv-edit="${Number(entry.id)}" >Düzenle</button>
                    <button type="button" class="x-ghost x-danger" data-inv-delete="${Number(entry.id)}" title="Sil">✕</button>
                </td>
            </tr>
        `).join("");
    }

    function resetForm() {
        document.getElementById("invForm").reset();
        document.getElementById("invEditId").value = "";
        document.getElementById("invSubmit").textContent = "EKLE";
        document.getElementById("invCancel").hidden = true;
        document.getElementById("invPriceCurrency").value =
            window.cs2Currency?.mode === "TRY" ? "TRY" : "USD";
    }

    async function submitInventory(event) {
        event.preventDefault();
        const message = document.getElementById("invMessage");
        const itemId = Number(document.getElementById("invItem").value);
        const quantity = Number(document.getElementById("invQty").value);
        let price = Number(document.getElementById("invPrice").value);
        const currency = document.getElementById("invPriceCurrency").value;

        if (!itemId || !(quantity >= 1) || !(price > 0)) {
            setMessage("invMessage", "Skin, adet ve alış fiyatını doldur.", "error");
            return;
        }

        if (currency === "TRY") {
            const rate = window.cs2Currency?.rate;
            if (!rate) {
                setMessage("invMessage", "Kur alınamadı; alış fiyatını USD olarak gir.", "error");
                return;
            }
            price = Math.round((price / rate) * 100) / 100;
        }

        const payload = {
            item_id: itemId,
            quantity: Math.floor(quantity),
            buy_price: price,
            buy_date: document.getElementById("invDate").value || null,
            note: document.getElementById("invNote").value.trim() || null
        };

        const editId = document.getElementById("invEditId").value;

        try {
            await api(editId ? `/inventory/${editId}` : "/inventory", {
                method: editId ? "PUT" : "POST",
                body: JSON.stringify(payload)
            });
            setMessage("invMessage",
                editId ? "Kayıt güncellendi." :
                `Envantere eklendi${currency === "TRY" ? ` (alış ${formatUsd(price)} olarak kaydedildi)` : ""}.`,
                "success");
            resetForm();
            loadInventory();
        } catch (error) {
            setMessage("invMessage", error.message, "error");
        }
        if (message) message.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }

    function startEdit(id) {
        const entry = INV.entries.find(row => Number(row.id) === Number(id));
        if (!entry) return;
        populateInventorySelect();
        document.getElementById("invEditId").value = entry.id;
        document.getElementById("invItem").value = entry.item_id;
        document.getElementById("invQty").value = entry.quantity;
        document.getElementById("invPrice").value = entry.buy_price;
        document.getElementById("invPriceCurrency").value = "USD";
        document.getElementById("invDate").value = entry.buy_date || "";
        document.getElementById("invNote").value = entry.note || "";
        document.getElementById("invSubmit").textContent = "KAYDET";
        document.getElementById("invCancel").hidden = false;
        document.getElementById("invForm").scrollIntoView({ block: "center", behavior: "smooth" });
    }

    async function deleteEntry(id, button) {
        const entry = INV.entries.find(row => Number(row.id) === Number(id));
        if (!entry) return;
        // İki aşamalı onay: ilk tıklamada düğme "Emin misin?" olur.
        if (!button.classList.contains("x-confirm")) {
            button.classList.add("x-confirm");
            button.textContent = "Sil?";
            setTimeout(() => {
                button.classList.remove("x-confirm");
                button.textContent = "✕";
            }, 3000);
            return;
        }
        try {
            await api(`/inventory/${id}`, { method: "DELETE" });
            setMessage("invMessage", `${entry.item_name} envanterden silindi.`, "success");
            loadInventory();
        } catch (error) {
            setMessage("invMessage", error.message, "error");
        }
    }

    function initInventory() {
        const form = document.getElementById("invForm");
        if (!form) return;

        form.addEventListener("submit", submitInventory);
        document.getElementById("invCancel").addEventListener("click", resetForm);
        document.getElementById("invBody").addEventListener("click", event => {
            const edit = event.target.closest("[data-inv-edit]");
            const del = event.target.closest("[data-inv-delete]");
            if (edit) startEdit(edit.dataset.invEdit);
            if (del) deleteEntry(del.dataset.invDelete, del);
        });

        document.querySelectorAll('[data-tab="inventory"]').forEach(button => {
            button.addEventListener("click", loadInventory);
        });

        resetForm();
    }

    // Skin listesi yenilenince formdaki seçenekleri de güncelle.
    if (typeof window.loadItems === "function") {
        const originalLoadItems = window.loadItems;
        window.loadItems = async function (...args) {
            const result = await originalLoadItems.apply(this, args);
            populateInventorySelect();
            refreshExplorerCards();
            return result;
        };
    }

    document.addEventListener("cs2:currency", () => {
        if (INV.loaded) renderInventory();
        resetFormCurrencyIfEmpty();
    });

    function resetFormCurrencyIfEmpty() {
        const price = document.getElementById("invPrice");
        if (price && !price.value) {
            document.getElementById("invPriceCurrency").value =
                window.cs2Currency?.mode === "TRY" ? "TRY" : "USD";
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initInventory);
    } else {
        initInventory();
    }
})();
