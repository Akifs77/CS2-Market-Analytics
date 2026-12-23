/* =========================================================
   SKINPULSE - ALARM EKRANI (alarm.js)
   skin-picker.js'den SONRA yüklenir (market.html).
   - Alarm formu: güncel fiyat, hızlı hedefler, canlı açıklama
   - Alarm listesi: süz, sırala, yerinde düzenle, duraklat, geri alınabilir sil
   - Bildirim durumu: alarm, site kapalıyken de ulaşır mı?
   - window.SPAlarm.open(...) ve /market.html?alarm=...#alerts

   Hedef fiyat her zaman USD saklanır. Bildirimi yalnızca extras.js
   (cs2Notify) gösterir; burada ikinci bir uyarı yolu yoktur.
   Metinler Türkçe yazılır, i18n.js sayfada çevirir.
========================================================= */

(function () {
    "use strict";

    const UNDO_MS = 7000;
    const NOTE_MAX = 80;

    const $ = id => document.getElementById(id);
    const T = s => (window.t ? window.t(s) : s);
    const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));
    const locale = () => (window.I18N ? window.I18N.locale : "tr-TR");

    /* ---------------- HESAP (saf işlevler) ---------------- */

    const price = v => (v !== null && v !== "" && Number(v) > 0 && Number.isFinite(Number(v)) ? Number(v) : null);

    function stateOf(a) {
        if (a.triggered_at) return "triggered";
        return Number(a.is_active) ? "active" : "paused";
    }

    // Sunucudaki kuralla aynı: eşitlik de hedefe ulaşmış sayılır.
    function isMet(condition, now, target) {
        return condition === "below" ? now <= target : now >= target;
    }

    // Hedefe kadar gereken değişim, güncel fiyatın yüzdesi. Hedefteyse 0, fiyat bilinmiyorsa null.
    function gapPct(condition, now, target) {
        if (!price(now) || !price(target)) return null;
        return isMet(condition, now, target) ? 0 : Math.abs(target - now) / now * 100;
    }

    // Çubuk (0-100). Başlangıç fiyatı biliniyorsa yolun ne kadarı alındı,
    // bilinmiyorsa iki fiyatın birbirine oranı.
    function progress(a) {
        const now = price(a.current_price), target = price(a.target_price), start = price(a.start_price);
        if (stateOf(a) === "triggered") return 100;
        if (!now || !target) return null;
        if (isMet(a.condition, now, target)) return 100;
        const ratio = start && !isMet(a.condition, start, target)
            ? (start - now) / (start - target)
            : Math.min(now, target) / Math.max(now, target);
        return Math.max(0, Math.min(99, ratio * 100));
    }

    // Yüzdeden hedef: kuruşa hedefin "öbür tarafına" yuvarlanır ki ucuz skinde hemen tetiklenmesin.
    function targetFor(now, pct) {
        const cents = now * (1 + pct / 100) * 100;
        return Math.max(1, pct < 0 ? Math.floor(cents + 1e-6) : Math.ceil(cents - 1e-6)) / 100;
    }

    /* ---------------- YAZI ---------------- */

    const usd = v => "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const inTry = () => Boolean(window.cs2Currency && window.cs2Currency.active());
    const shown = v => (price(v) ? (inTry() ? window.formatPrice(v) : usd(v)) : "--");
    const pct = v => "%" + Number(v).toLocaleString(locale(), { maximumFractionDigits: v < 1 ? 2 : 1 });
    const when = iso => {
        const d = new Date(iso);
        return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });
    };

    // Formlardaki canlı cümle. { met, text } döner.
    function describe({ price: now, condition, target }) {
        const goal = price(target), cur = price(now), below = condition === "below";
        if (!goal) return { met: false, text: "" };
        if (!cur) {
            return { met: false, text: T(below
                ? `Güncel fiyat bilinmiyor; ${usd(goal)} altına düşünce haber veririm.`
                : `Güncel fiyat bilinmiyor; ${usd(goal)} üstüne çıkınca haber veririm.`) };
        }
        if (isMet(condition, cur, goal)) {
            return { met: true, text: T(`Bu hedef zaten geçilmiş: şu an ${usd(cur)}. Alarm kurulur kurulmaz tetiklenir.`) };
        }
        const gap = pct(gapPct(condition, cur, goal));
        return { met: false, text: T(below
            ? `Şu an ${usd(cur)}; ${usd(goal)} altına düşünce haber veririm (${gap} düşmesi gerekiyor).`
            : `Şu an ${usd(cur)}; ${usd(goal)} üstüne çıkınca haber veririm (${gap} yükselmesi gerekiyor).`) };
    }

    /* ---------------- SUNUCU ---------------- */

    async function request(path, options = {}) {
        const response = await fetch(`${API_URL}${path}`, {
            ...options,
            headers: { "Content-Type": "application/json" }
        });
        let data = null;
        try { data = await response.json(); } catch (e) { /* gövde yok */ }
        if (!response.ok) {
            const error = new Error(httpErrorText(response.status, data?.detail));
            error.status = response.status;
            throw error;
        }
        return data;
    }
    const send = (method, path, body) => request(path, { method, body: body ? JSON.stringify(body) : undefined });

    /* ---------------- LİSTENİN DURUMU ---------------- */

    let alerts = null;          // null: henüz yüklenmedi
    let failed = null;          // son yükleme hatası
    let filter = "all";
    let sort = "near";
    let editing = null;         // { id, rearm }
    let undo = null;            // silinmeyi bekleyenler: { ids, bulk, timer, node }
    let changes = 0;            // değişiklik sayacı: eski cevap yeni durumu ezmesin

    const sameId = (a, b) => String(a) === String(b);
    const byId = id => (alerts || []).find(a => sameId(a.id, id));
    const visible = () => (alerts || []).filter(a => !undo || !undo.ids.has(String(a.id)));
    const nameOf = a => a.item_name || a.market_hash_name || `#${a.item_id}`;

    let inflight = null, again = false, timer = null;

    function refresh() {
        if (inflight) { again = true; return inflight; }
        inflight = (async () => {
            do {
                again = false;
                const seen = changes;
                try {
                    const list = await request("/alerts");
                    if (seen !== changes) { again = true; continue; }
                    alerts = Array.isArray(list) ? list : [];
                    failed = null;
                } catch (error) {
                    console.error("Alarmlar yüklenemedi:", error);
                    failed = error;
                }
            } while (again);
        })().finally(() => { inflight = null; render(); });
        return inflight;
    }

    function refreshSoon() {
        clearTimeout(timer);
        timer = setTimeout(refresh, 400);
    }

    // Sunucunun döndürdüğü alarmı listeye işle; geri kalanı birazdan tazelenir.
    function put(alert, oldId) {
        changes += 1;
        const list = (alerts || []).filter(a => !sameId(a.id, alert.id) && !sameId(a.id, oldId ?? alert.id));
        const old = byId(oldId ?? alert.id) || {};
        alerts = [{ ...old, ...alert }, ...list];
        render();
        refreshSoon();
        if (alert.triggered_now) window.cs2Notify?.poll();
    }

    /* ---------------- LİSTE ---------------- */

    const STATES = [["all", "Tümü"], ["active", "Aktif"], ["paused", "Duraklatıldı"], ["triggered", "Tetiklendi"]];
    const RANK = { active: 0, paused: 1, triggered: 2 };

    function ordered(list) {
        const newest = (a, b) => String(b.triggered_at || b.created_at || "").localeCompare(String(a.triggered_at || a.created_at || ""));
        if (sort === "new") return list.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
        const gap = a => gapPct(a.condition, a.current_price, a.target_price) ?? Infinity;
        return list.sort((a, b) => {
            const sa = stateOf(a), sb = stateOf(b);
            if (sa !== sb) return RANK[sa] - RANK[sb];
            if (sa === "triggered") return newest(a, b);
            const d = gap(a) - gap(b);
            return d && !Number.isNaN(d) ? d : newest(a, b);
        });
    }

    function distanceText(a, state) {
        if (state === "triggered") return "Hedefe ulaştı";
        const gap = gapPct(a.condition, a.current_price, a.target_price);
        if (gap === null) return "Güncel fiyat bekleniyor";
        if (gap === 0) return state === "paused" ? "Fiyat şu an hedefte" : "Fiyat hedefte, sonraki kontrolde tetiklenir";
        return a.condition === "below" ? `${pct(gap)} düşmesi gerekiyor` : `${pct(gap)} yükselmesi gerekiyor`;
    }

    function viewHTML(a) {
        const state = stateOf(a), below = a.condition === "below";
        const bar = progress(a), start = price(a.start_price);
        const text = distanceText(a, state);
        const showStart = state !== "triggered" && start && !isMet(a.condition, start, a.target_price);
        const label = STATES.find(s => s[0] === state)[1];
        const name = nameOf(a);
        const button = (act, caption, extra = "") =>
            `<button type="button" class="sa-btn ${extra}" data-act="${act}" aria-label="${esc(T(caption))}: ${esc(name)}">${caption}</button>`;
        const fired = state === "triggered";
        const stamp = fired ? a.triggered_at : a.created_at;

        return `
            <div class="sa-main">
                <h4><a class="alert-skin-link" href="${esc(window.SkinRef.href(a))}" data-no-i18n>${esc(name)}</a></h4>
                <p class="sa-meta"><b class="sa-state">${label}</b>
                    <span>${fired ? "Tetiklenme" : "Kuruldu"} <time datetime="${esc(stamp)}" data-no-i18n>${esc(when(stamp))}</time></span></p>
                ${a.note ? `<p class="sa-note" data-no-i18n>${esc(a.note)}</p>` : ""}
            </div>
            <dl class="sa-prices">
                <div><dt>${below ? "Altına düşünce" : "Üstüne çıkınca"}</dt>
                    <dd title="${esc(usd(a.target_price))}"><i class="${below ? "sa-down" : "sa-up"}" aria-hidden="true">${below ? "▼" : "▲"}</i> ${esc(shown(a.target_price))}</dd></div>
                ${fired && a.triggered_price != null
                    ? `<div><dt>Tetiklendiği fiyat</dt><dd>${esc(shown(a.triggered_price))}</dd></div>`
                    : `<div><dt>Güncel fiyat</dt><dd>${esc(shown(a.current_price))}</dd></div>`}
            </dl>
            <div class="sa-way">
                <div class="sa-bar" role="progressbar" aria-label="${esc(T("Hedefe yakınlık"))}" aria-valuemin="0" aria-valuemax="100"
                    ${bar === null ? "" : `aria-valuenow="${Math.round(bar)}"`} aria-valuetext="${esc(T(text))}"><i style="width:${(bar ?? 0).toFixed(1)}%"></i></div>
                <p>${esc(text)}</p>
                ${showStart ? `<small>Kurulduğunda ${esc(shown(start))}</small>` : ""}
            </div>
            <div class="sa-actions">
                ${fired ? button("rearm", "Tekrar kur") : button("edit", "Düzenle") + button("toggle", state === "paused" ? "Devam ettir" : "Duraklat")}
                ${button("delete", "Sil", "sa-danger")}
            </div>`;
    }

    function editorHTML(a, rearm) {
        const id = esc(a.id);
        return `
            <div class="sa-edit-grid">
                <div class="alert-input-group"><label for="saCond${id}">Koşul</label>
                    <select id="saCond${id}" data-f="condition">
                        <option value="below"${a.condition === "below" ? " selected" : ""}>Altına düşünce</option>
                        <option value="above"${a.condition === "above" ? " selected" : ""}>Üstüne çıkınca</option>
                    </select></div>
                <div class="alert-input-group"><label for="saTarget${id}">HEDEF FİYAT (USD)</label>
                    <input id="saTarget${id}" data-f="target" type="number" inputmode="decimal" min="0.01" step="0.01" value="${esc(a.target_price)}"></div>
                ${rearm ? "" : `<div class="alert-input-group sa-grow"><label for="saNote${id}">Not (isteğe bağlı)</label>
                    <input id="saNote${id}" data-f="note" type="text" maxlength="${NOTE_MAX}" value="${esc(a.note || "")}"></div>`}
                <div class="sa-edit-actions">
                    <button type="submit" class="sa-btn sa-strong">${rearm ? "Tekrar kur" : "Kaydet"}</button>
                    <button type="button" class="sa-btn" data-act="cancel">Vazgeç</button>
                </div>
            </div>
            <p class="sa-live" data-live aria-live="polite"></p>`;
    }

    const cards = new Map();     // alarm no -> { node, view, sig }

    function cardFor(a) {
        const key = String(a.id);
        let card = cards.get(key);
        if (!card) {
            const node = document.createElement("li");
            node.className = "sa-card";
            node.dataset.id = key;
            node.innerHTML = `<div class="sa-view"></div><p class="sa-error" role="alert"></p>`;
            card = { node, view: node.firstElementChild, error: node.lastElementChild, sig: "" };
            cards.set(key, card);
        }
        const html = viewHTML(a);
        if (card.sig !== html) {
            // Düzenleme formu bu bölümün dışında durur: yenileme yazılanı silmez.
            const act = card.view.contains(document.activeElement) ? document.activeElement.dataset.act : null;
            card.view.innerHTML = html;
            card.sig = html;
            card.node.dataset.state = stateOf(a);
            if (act) (card.view.querySelector(`[data-act="${act}"]`) || card.view.querySelector("button"))?.focus({ preventScroll: true });
        }
        const open = editing && sameId(editing.id, a.id);
        let form = card.node.querySelector("form");
        if (open && !form) {
            form = document.createElement("form");
            form.className = "sa-edit";
            form.noValidate = true;
            form.innerHTML = editorHTML(a, editing.rearm);
            card.view.after(form);
            updateEditor(form, a);
        } else if (!open && form) form.remove();
        else if (open) updateEditor(form, a);
        card.node.classList.toggle("is-editing", Boolean(open));
        return card.node;
    }

    function render() {
        document.dispatchEvent(new CustomEvent("cs2:alarm-list", { detail: { alerts: alerts ? visible() : null, failed: Boolean(failed) } }));
        const box = $("alertsContainer");
        if (!box) return;

        const list = visible();
        const counts = { all: list.length, active: 0, paused: 0, triggered: 0 };
        list.forEach(a => { counts[stateOf(a)] += 1; });
        const tools = $("alarmTools");
        if (tools) {
            tools.hidden = !list.length;
            tools.querySelectorAll("[data-filter]").forEach(b => {
                b.setAttribute("aria-pressed", String(b.dataset.filter === filter));
                b.querySelector("i").textContent = counts[b.dataset.filter];
            });
            $("alarmClearFired").hidden = !counts.triggered;
        }
        box.setAttribute("aria-busy", String(!alerts && !failed));

        if (!alerts) {
            if (failed) {
                box.innerHTML = `<div class="sa-empty"><b>Alarmlar yüklenemedi.</b><p>${esc(errorText(failed))}</p>
                    <button type="button" class="sa-btn" data-act="retry">Tekrar dene</button></div>`;
            }
            return;
        }

        const rows = ordered(list.filter(a => filter === "all" || stateOf(a) === filter || (editing && sameId(editing.id, a.id))));
        for (const key of cards.keys()) if (!byId(key)) cards.delete(key);

        if (!rows.length) {
            box.innerHTML = list.length
                ? `<div class="sa-empty"><b>Bu durumda alarm yok.</b>
                    <button type="button" class="sa-btn" data-act="show-all">Tümünü göster</button></div>`
                : `<div class="sa-empty"><b>Henüz alarmın yok.</b>
                    <p>Yukarıdan bir skin ve hedef fiyat seç; fiyat oraya gelince haber vereyim.</p></div>`;
            return;
        }

        let ul = box.querySelector(":scope > ul");
        if (!ul) {
            box.innerHTML = `<p class="sa-stale" role="status" hidden></p><ul class="sa-list"></ul>`;
            ul = box.lastElementChild;
        }
        const stale = box.firstElementChild;
        stale.hidden = !failed;
        stale.textContent = failed ? "Liste yenilenemedi, son bilinen hali gösteriliyor." : "";

        // Yalnızca yeri değişen kartlar taşınır; taşınan karttaki odak geri verilir.
        const focused = ul.contains(document.activeElement) ? document.activeElement : null;
        rows.forEach((a, i) => {
            const node = cardFor(a);
            if (ul.children[i] !== node) ul.insertBefore(node, ul.children[i] || null);
        });
        while (ul.children.length > rows.length) ul.lastElementChild.remove();
        if (focused && focused.isConnected && document.activeElement !== focused) focused.focus({ preventScroll: true });
    }

    /* ---------------- KART İŞLEMLERİ ---------------- */

    const cardError = (id, text) => { const c = cards.get(String(id)); if (c) c.error.textContent = text ? T(text) : ""; };

    async function run(id, job) {
        const node = cards.get(String(id))?.node;
        if (!node || node.dataset.busy) return;
        node.dataset.busy = "1";
        node.setAttribute("aria-busy", "true");
        cardError(id, "");
        try { await job(); } catch (error) { cardError(id, errorText(error)); }
        delete node.dataset.busy;
        node.removeAttribute("aria-busy");
    }

    function editorValues(form) {
        const value = name => form.querySelector(`[data-f="${name}"]`)?.value;
        return { condition: value("condition"), target_price: price(value("target")), note: (value("note") || "").trim() || null };
    }

    function updateEditor(form, a) {
        const v = editorValues(form);
        const info = describe({ price: a.current_price, condition: v.condition, target: v.target_price });
        const live = form.querySelector("[data-live]");
        if (live.textContent !== info.text) live.textContent = info.text;
        live.classList.toggle("is-warn", info.met);
    }

    function openEditor(id, rearm) {
        editing = { id, rearm };
        render();
        const input = cards.get(String(id))?.node.querySelector('[data-f="target"]');
        input?.focus();
        input?.select();
    }

    function closeEditor() {
        const id = editing?.id;
        editing = null;
        cardError(id, "");
        render();
        cards.get(String(id))?.view.querySelector("button")?.focus({ preventScroll: true });
    }

    function saveEditor(form) {
        const { id, rearm } = editing;
        const v = editorValues(form);
        if (!v.target_price) {
            cardError(id, "Geçerli bir hedef fiyat gir.");
            form.querySelector('[data-f="target"]').focus();
            return;
        }
        run(id, async () => {
            const path = `/alerts/${encodeURIComponent(id)}`;
            const saved = rearm
                ? await send("POST", `${path}/rearm`, { condition: v.condition, target_price: v.target_price })
                : await send("PATCH", path, v);
            editing = null;
            put(saved, id);
            focusCard(saved.id);
        });
    }

    const focusCard = id => cards.get(String(id))?.view.querySelector("button")?.focus({ preventScroll: true });

    function rearm(a) {
        if (isMet(a.condition, price(a.current_price) ?? NaN, a.target_price)) {
            openEditor(a.id, true);
            cardError(a.id, "Fiyat hâlâ bu hedefte. Yeni bir hedef seç.");
            return;
        }
        run(a.id, async () => {
            try {
                const fresh = await send("POST", `/alerts/${encodeURIComponent(a.id)}/rearm`, {});
                put(fresh, a.id);
                focusCard(fresh.id);
            } catch (error) {
                if (error.status !== 409) throw error;
                openEditor(a.id, true);      // hedef hâlâ geçilmiş: yenisini seçtir
                throw error;
            }
        });
    }

    function onListClick(event) {
        const button = event.target.closest("[data-act]");
        if (!button) return;
        const act = button.dataset.act;
        if (act === "retry") { failed = null; showLoading(); refresh(); return; }
        if (act === "show-all") { setFilter("all"); return; }
        const id = button.closest(".sa-card")?.dataset.id;
        const a = byId(id);
        if (!a) return;
        if (act === "edit") openEditor(a.id, false);
        else if (act === "cancel") closeEditor();
        else if (act === "rearm") rearm(a);
        else if (act === "delete") remove([a.id], event.detail === 0);
        else if (act === "toggle") {
            run(a.id, async () => put(await send("PATCH", `/alerts/${encodeURIComponent(a.id)}`, { is_active: stateOf(a) === "paused" ? 1 : 0 })));
        }
    }

    function setFilter(value) { filter = value; render(); }

    /* ---------------- SİLME (geri alınabilir) ---------------- */

    // Kart hemen gizlenir, sunucudan süre dolunca silinir. Yeni bir silme öncekini kesinleştirir.
    function remove(ids, keyboard, bulk) {
        commit();
        if (editing && ids.some(id => sameId(id, editing.id))) editing = null;
        undo = { ids: new Set(ids.map(String)), bulk: Boolean(bulk) };
        const mine = undo;
        showUndo(mine, ids.length > 1 ? `${ids.length} alarm silindi` : "Alarm silindi", keyboard);
        render();
    }

    function showUndo(entry, text, keyboard) {
        let box = $("cs2ToastBox");
        if (!box) {
            box = document.createElement("div");
            box.id = "cs2ToastBox";
            box.className = "x-toast-box";
            box.setAttribute("aria-live", "polite");
            document.body.appendChild(box);
        }
        const node = document.createElement("div");
        node.className = "x-toast sa-undo";
        node.innerHTML = `<span>${esc(text)}</span><button type="button" class="sa-btn">Geri al</button>`;
        box.appendChild(node);
        entry.node = node;
        const wait = () => { clearTimeout(entry.timer); entry.timer = setTimeout(commit, UNDO_MS); };
        const hold = () => clearTimeout(entry.timer);
        // Üstündeyken ya da odaktayken süre işlemez.
        node.addEventListener("pointerenter", hold);
        node.addEventListener("pointerleave", wait);
        node.addEventListener("focusin", hold);
        node.addEventListener("focusout", wait);
        node.querySelector("button").addEventListener("click", () => {
            if (undo !== entry) return;
            clearTimeout(entry.timer);
            undo = null;
            node.remove();
            render();
            focusCard([...entry.ids][0]);
        });
        wait();
        if (keyboard) node.querySelector("button").focus();
    }

    // leaving: sayfa kapanıyor, cevap beklenmez.
    async function commit(leaving) {
        if (!undo) return;
        const entry = undo;
        clearTimeout(entry.timer);
        const hadFocus = entry.node.contains(document.activeElement);
        entry.node.remove();
        const options = leaving === true ? { method: "DELETE", keepalive: true } : { method: "DELETE" };
        // Beklerken yeni alarm tetiklendiyse toplu silme onu da götürürdü.
        const others = (alerts || []).some(a => stateOf(a) === "triggered" && !entry.ids.has(String(a.id)));
        const paths = entry.bulk && !others ? ["/alerts?state=triggered"]
            : [...entry.ids].map(id => `/alerts/${encodeURIComponent(id)}`);
        const jobs = paths.map(path => request(path, options).catch(error => {
            if (error.status !== 404) throw error;       // zaten silinmiş
        }));
        changes += 1;
        alerts = (alerts || []).filter(a => !entry.ids.has(String(a.id)));
        undo = null;
        if (leaving === true) return;
        render();
        if (hadFocus) $("alarmListTitle")?.focus({ preventScroll: true });
        const failures = (await Promise.allSettled(jobs)).filter(r => r.status === "rejected");
        if (failures.length) window.cs2Toast?.(`<b>${esc(T("Alarm silinemedi"))}</b><br>${esc(T(errorText(failures[0].reason)))}`, "error");
        refreshSoon();
    }

    /* ---------------- FORM ---------------- */

    let picked = null;          // { ref, label, price }
    let warned = false;         // "hedef zaten geçilmiş" uyarısı gösterildi mi

    function trackedItem(ref) {
        try {
            const id = String(ref).startsWith("id:") ? Number(ref.slice(3)) : 0;
            return id && typeof allItems !== "undefined" ? allItems.find(i => Number(i.id) === id) || null : null;
        } catch (e) { return null; }
    }

    function formMessage(text, type) {
        const p = $("alertMessage");
        if (!p) return;
        p.textContent = text || "";
        p.className = "alert-message" + (type ? ` sa-${type}` : "");
    }

    function updateForm() {
        const input = $("alertTargetPrice"), cond = $("alertCondition"), live = $("alertNow");
        if (!input || !cond || !live) return;
        const now = price(picked?.price), target = price(input.value);

        document.querySelectorAll("#alertChips button").forEach(b => {
            const p = Number(b.dataset.pct);
            b.disabled = !now;
            b.setAttribute("aria-pressed", String(Boolean(now && target === targetFor(now, p) && cond.value === (p < 0 ? "below" : "above"))));
        });

        const eq = $("alertTargetEq");
        if (eq) eq.textContent = target && inTry() ? `≈ ${window.formatPrice(target)}` : "";
        const nowBox = $("alertCurrent");
        if (nowBox) {
            nowBox.hidden = !picked;
            nowBox.querySelector("b").textContent = now ? usd(now) + (inTry() ? ` (≈ ${window.formatPrice(now)})` : "") : "--";
            nowBox.querySelector("small").textContent = !picked ? "" : picked.ref.startsWith("id:") ? "Steam fiyatı ya da tahmini" : "Skinport fiyatı";
        }

        const info = picked ? describe({ price: now, condition: cond.value, target }) : { met: false, text: "" };
        const text = info.text || (picked ? "Hedef fiyatı yaz ya da hazır yüzdelerden birini seç."
            : "Takip edilen skinlerde Steam fiyatı ya da tahmini, diğerlerinde Skinport fiyatı izlenir.");
        if (live.dataset.text !== text) { live.dataset.text = text; live.textContent = text; }
        live.classList.toggle("is-warn", info.met);
        if (!info.met) warned = false;
        const submitButton = $("createAlertButton");
        const label = info.met && warned ? "Yine de kur" : "ALARM OLUŞTUR";
        if (submitButton && submitButton.dataset.label !== label) { submitButton.dataset.label = label; submitButton.textContent = label; }
        return info;
    }

    function formChanged() { warned = false; formMessage(""); updateForm(); }

    // script.js'teki createAlert buraya bağlıdır.
    async function submit() {
        const button = $("createAlertButton"), input = $("alertTargetPrice");
        if (!input || button?.disabled) return;
        const skin = window.SkinRef?.body($("alertItem")?.value);
        const target = price(input.value);
        input.setAttribute("aria-invalid", "false");
        if (!skin) { formMessage("Önce bir skin seç.", "bad"); $("alertItemSearch")?.focus(); return; }
        if (!target) {
            formMessage("Geçerli bir hedef fiyat gir.", "bad");
            input.setAttribute("aria-invalid", "true");
            input.focus();
            return;
        }
        if (updateForm()?.met && !warned) {
            warned = true;
            updateForm();
            formMessage("Hedefi değiştir ya da yine de kurmak için düğmeye bir kez daha bas.", "bad");
            return;
        }

        button.disabled = true;
        try {
            await commit();
            const note = $("alertNote")?.value.trim();
            const made = await send("POST", "/alerts", {
                ...skin, condition: $("alertCondition").value, target_price: target, ...(note ? { note } : {})
            });
            input.value = "";
            if ($("alertNote")) $("alertNote").value = "";
            warned = false;
            if (filter !== "all" && filter !== stateOf(made)) filter = "all";
            put(made);
            updateForm();
            formMessage(made.triggered_now ? "Alarm kuruldu ve hemen tetiklendi: fiyat zaten hedefte." : "Alarm kuruldu.", "ok");
        } catch (error) {
            formMessage(errorText(error), "bad");
        } finally {
            button.disabled = false;
        }
    }

    /* ---------------- BAŞKA YERDEN AÇMA ---------------- */

    async function lookupPrice(ref) {
        try {
            if (ref.startsWith("id:")) {
                const item = trackedItem(ref) || (await request("/items")).find(i => `id:${i.id}` === ref);
                if (!item) return null;
                const now = typeof getItemPrice === "function" ? getItemPrice(item) : item.price;
                return { label: item.name, price: price(now) };
            }
            const data = await request(`/market/search?q=${encodeURIComponent(ref)}&limit=12`);
            const found = (data.results || []).flatMap(r => [r, ...(r.wears || [])]).find(r => r.market_hash_name === ref);
            return found ? { label: ref, price: price(found.price) } : null;
        } catch (e) { return null; }
    }

    async function open(options = {}) {
        const ref = options.item_id ? `id:${Number(options.item_id)}` : String(options.market_hash_name || "");
        window.SPDialog?.closeAll?.();
        const tab = document.querySelector('.main-nav [data-tab="alerts"]');
        if (tab && !$("tab-alerts")?.classList.contains("active")) tab.click();
        const input = $("alertTargetPrice");
        if (!input) return;
        if (ref) {
            const local = !window.CS2Store?.browserMode;
            if (local && !ref.startsWith("id:")) {
                formMessage("Yerelde yalnızca takip edilen skinler seçilebilir. Başka bir skin için önce onu takip listesine ekle.", "bad");
                return;
            }
            // Takip edilen skinde alarm Steam fiyatına bakar; çağıranın fiyatı Skinport olabilir.
            const known = !ref.startsWith("id:") && price(options.price) && options.item_name
                ? { label: options.item_name, price: price(options.price) } : await lookupPrice(ref);
            const label = known?.label || options.item_name || (ref.startsWith("id:") ? "" : ref);
            if (!label) { formMessage("Skin bulunamadı.", "bad"); return; }
            window.SkinPickers?.alert?.choose({ ref, label, price: known?.price ?? price(options.price) });
        }
        if (options.condition === "below" || options.condition === "above") $("alertCondition").value = options.condition;
        input.value = price(options.target_price) ? Number(options.target_price).toFixed(2) : "";
        formChanged();
        const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
        setTimeout(() => {
            $("alertForm")?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
            (ref ? input : $("alertItemSearch"))?.focus({ preventScroll: true });
        }, 80);
    }

    // /market.html?alarm=id:12#alerts — parametre okunur okunmaz adresten silinir.
    function takeAlarmParam() {
        try {
            const params = new URLSearchParams(location.search);
            const ref = (params.get("alarm") || "").trim().slice(0, 120);
            if (!params.has("alarm")) return "";
            params.delete("alarm");
            const rest = params.toString();
            history.replaceState(history.state, "", location.pathname + (rest ? "?" + rest : "") + "#alerts");
            return ref;
        } catch (e) { return ""; }
    }

    /* ---------------- BİLDİRİM DURUMU ---------------- */

    // Aboneliği pwa.js yapar ve başarılı olunca adresini bu anahtara yazar.
    function pushLinked() {
        try { return Boolean(localStorage.getItem("spPushEndpoint")) && localStorage.getItem("cs2PushOff") !== "1"; } catch (e) { return false; }
    }

    let linkTried = false;

    function statusInfo() {
        const app = window.SPApp, supported = "Notification" in window;
        if (!supported) {
            if (app?.canInstall?.()) {
                return ["off", "Site kapalıyken haber veremem.", "iPhone'da bildirim almak için siteyi ana ekrana ekle, oradan açıp bildirimleri aç.", "install", "Ana ekrana ekle"];
            }
            return ["off", "Site kapalıyken haber veremem.", "Bu tarayıcı bildirimleri desteklemiyor. Alarmlar yalnızca site açıkken sayfada görünür."];
        }
        if (Notification.permission === "denied") {
            return ["blocked", "Bildirimler tarayıcıda engellenmiş.", "Alarmlar yalnızca site açıkken sayfada görünür. Açmak için adres çubuğundaki kilit simgesine dokun, bu site için bildirimlere izin ver."];
        }
        if (Notification.permission !== "granted") {
            return ["off", "Site kapalıyken haber veremem.", "Alarmlar şu an yalnızca site açıkken sayfada görünür.", "enable", "BİLDİRİMLERİ AÇ"];
        }
        if (app?.push?.supported() && pushLinked()) {
            return ["on", "Site kapalıyken de haber veririm.", "Alarm tetiklenince bu cihaza bildirim gelir."];
        }
        return app?.push?.supported()
            ? ["off", "Şimdilik yalnızca site açıkken haber veririm.", "Bildirim izni var ama bu cihaz henüz bildirim sunucusuna bağlanmadı.", "link", linkTried ? "Tekrar dene" : "Bağlan"]
            : ["off", "Şimdilik yalnızca site açıkken haber veririm.", "Bu tarayıcı, site kapalıyken bildirim almayı desteklemiyor."];
    }

    function renderStatus() {
        const box = $("alarmStatus"), button = $("enableNotificationsButton");
        if (!box || !button) return;
        const [state, title, text, act, label] = statusInfo();
        const key = [state, title, text, act, label].join("|");
        if (box.dataset.key === key) return;
        box.dataset.key = key;
        box.dataset.state = state;
        box.querySelector("b").textContent = title;
        $("notificationMessage").textContent = text;
        button.hidden = !act;
        button.dataset.action = act || "";
        if (label) button.textContent = label;
    }

    async function statusAction() {
        const button = $("enableNotificationsButton");
        const act = button.dataset.action;
        button.disabled = true;
        try {
            if (act === "install") await window.SPApp?.install();
            else if (act === "enable") {
                await window.enableNotifications?.();
                // pwa.js aboneliği arkada başlattı: bitmesini bekle, sonucu göster.
                if ("Notification" in window && Notification.permission === "granted") await window.SPApp?.push?.sync();
            } else if (act === "link") await window.SPApp?.push?.enable(true);
        } catch (error) {
            console.warn("Bildirimler açılamadı:", error);
        }
        linkTried = true;
        button.disabled = false;
        renderStatus();
    }

    /* ---------------- BAŞLAT ---------------- */

    function showLoading() {
        const box = $("alertsContainer");
        if (box && !alerts) {
            box.setAttribute("aria-busy", "true");
            box.innerHTML = `<p class="sa-wait">Alarmlar yükleniyor...</p>${'<div class="sa-skeleton" aria-hidden="true"></div>'.repeat(3)}`;
        }
    }

    const wanted = takeAlarmParam();

    function init() {
        const form = $("alertForm"), box = $("alertsContainer");
        if (!form || !box) return;
        if (!alerts) showLoading();

        document.addEventListener("cs2:skin-picked", event => {
            if (event.detail?.kind !== "alert") return;
            picked = event.detail.item;
            formChanged();
        });
        form.addEventListener("submit", event => { event.preventDefault(); window.createAlert(); });
        $("alertTargetPrice").addEventListener("input", formChanged);
        $("alertCondition").addEventListener("change", formChanged);
        $("alertChips").addEventListener("click", event => {
            const chip = event.target.closest("[data-pct]");
            const now = price(picked?.price);
            if (!chip || !now) return;
            const p = Number(chip.dataset.pct);
            $("alertCondition").value = p < 0 ? "below" : "above";
            $("alertTargetPrice").value = targetFor(now, p).toFixed(2);
            formChanged();
        });

        box.addEventListener("click", onListClick);
        box.addEventListener("input", event => {
            const f = event.target.closest("form.sa-edit"), a = editing && byId(editing.id);
            if (f && a) { cardError(a.id, ""); updateEditor(f, a); }
        });
        box.addEventListener("submit", event => { event.preventDefault(); if (editing) saveEditor(event.target); });
        box.addEventListener("keydown", event => {
            if (event.key === "Escape" && event.target.closest("form.sa-edit")) { event.stopPropagation(); closeEditor(); }
        });
        $("alarmTools").addEventListener("click", event => {
            const b = event.target.closest("[data-filter]");
            if (b) setFilter(b.dataset.filter);
        });
        $("alarmSort").addEventListener("change", event => { sort = event.target.value; render(); });
        $("alarmClearFired").addEventListener("click", event => {
            const ids = visible().filter(a => stateOf(a) === "triggered").map(a => a.id);
            if (ids.length) remove(ids, event.detail === 0, true);
        });
        $("enableNotificationsButton").addEventListener("click", statusAction);

        // public-store.js, hesap eşitlemesi ya da telefon bildirimi listeyi değiştirdi.
        document.addEventListener("cs2:alerts-changed", refreshSoon);
        document.addEventListener("cs2:alerts-updated", refreshSoon);
        document.addEventListener("cs2:alerts-fired", () => {
            refreshSoon();
            if ($("tab-alerts")?.classList.contains("active")) window.loadNotificationHistory?.();
        });
        window.addEventListener("storage", event => {
            if (event.key === "cs2PubAlerts") refreshSoon();
            if (event.key === "spPushEndpoint") renderStatus();
        });
        document.addEventListener("cs2:currency", () => { updateForm(); render(); });
        window.addEventListener("pagehide", () => commit(true));

        document.addEventListener("cs2:notify-state", renderStatus);
        document.querySelector('.main-nav [data-tab="alerts"]')?.addEventListener("click", renderStatus);
        window.addEventListener("focus", renderStatus);
        navigator.permissions?.query?.({ name: "notifications" }).then(p => { p.onchange = renderStatus; }).catch(() => null);

        updateForm();
        renderStatus();
        if (wanted) {
            // Diğer betikler (sekmeler, seçici) kurulduktan sonra.
            setTimeout(() => open(wanted.startsWith("id:") ? { item_id: Number(wanted.slice(3)) || null } : { market_hash_name: wanted }), 0);
        }
    }

    window.SPAlarm = {
        open, submit, refresh, describe, remove, targetFor,
        calc: { stateOf, isMet, gapPct, progress }
    };

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();
