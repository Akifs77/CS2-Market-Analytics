/* =========================================================
   SKINPULSE - YAPAY ZEKA ASİSTANI (ai.js)
   Sağ alttaki "CS2 AI" düğmesi sohbet panelini açar.
   - Detay sayfasında o skin hakkında, ana sayfada tüm piyasa
     hakkında konuşur.
   - Panel açılınca ücretsiz anlık özet (kural motoru) gelir;
     sorular .env'de anahtar varsa Claude'a, yoksa kural motoruna gider.
   config.js'ten SONRA yüklenmelidir. Kaldırmak için HTML'lerdeki
   ai.js / ai.css satırlarını silmek yeterli.
========================================================= */

(function () {
    "use strict";

    const ITEM_ID = (() => {
        const id = new URLSearchParams(window.location.search).get("id");
        const onItemPage = /item\.html$/i.test(window.location.pathname);
        return onItemPage && id && /^\d+$/.test(id) ? Number(id) : null;
    })();

    // Seçili dil (i18n.js). Asistan cevapları bu dilde gelir.
    const LANG = (window.I18N && I18N.lang) || "tr";
    const tr = (s) => (window.I18N ? I18N.t(s) : s);
    const L = (trText, enText) => (LANG === "en" ? enText : trText);

    // Soruların site dışındaki yapay zekaya (Anthropic / Claude) gönderilmesine izin:
    // "yes" | "no" | null (henüz sorulmadı). İzin yoksa istek mode:"rules" ile gider ve
    // sunucu soruyu dışarı göndermez.
    const CONSENT_KEY = "cs2AiConsent";
    let consentMemory = null;   // depolama kapalıysa (gizli pencere) bu sayfa boyunca geçerli

    function getConsent() {
        try { return localStorage.getItem(CONSENT_KEY) || consentMemory; } catch (_) { return consentMemory; }
    }

    function setConsent(value) {
        consentMemory = value;
        try {
            if (value) localStorage.setItem(CONSENT_KEY, value);
            else localStorage.removeItem(CONSENT_KEY);
        } catch (_) { /* önemli değil */ }
        drawConsentLink();
    }

    // Dokunmatik ekranda yazı kutusuna kendiliğinden odaklanmak klavyeyi açıp cevabı kapatır.
    const touch = () => !!(window.matchMedia && window.matchMedia("(pointer: coarse)").matches);

    // Sohbet geçmişi dile göre ayrı tutulur (dil değişince eski dildeki cevaplar karışmasın).
    const STORE_KEY = `cs2AiChat:${ITEM_ID ?? "market"}:${LANG}`;
    const FOCUS_KEY = `${STORE_KEY}:focus`;
    const MAX_KEEP = 30;

    // Piyasa sayfasında açık skin penceresi (#skin=...) varsa asistan o skin hakkında konuşur.
    function currentSkin() {
        if (ITEM_ID !== null) return null;
        const hash = window.location.hash || "";
        if (!hash.startsWith("#skin=")) return null;
        try { return decodeURIComponent(hash.slice(6)) || null; } catch (_) { return null; }
    }

    const QUICK_ITEM = [
            "Bu tahmini açıkla",
            "Tahmin ne kadar güvenilir?",
            "Sinyal ne diyor, almak mantıklı mı?",
            "Riskleri neler?",
            "Fiyat neden bu kadar oynadı?",
            "Aşınmalar arasında hangisi mantıklı?"
        ];

    const QUICK = ITEM_ID !== null
        ? [
            "Bu tahmini açıkla",
            "Tahmin ne kadar güvenilir?",
            "Sinyal ne diyor, almak mantıklı mı?",
            "Riskleri neler?",
            "Fiyat neden bu kadar oynadı?",
            "Aşınmalar arasında hangisi mantıklı?"
        ]
        : [
            "Piyasayı özetle",
            "Hangi skin ucuz görünüyor?",
            "Bu hafta en çok yükselenler",
            "100 dolara ne alınır?",
            "En riskli skin hangisi?",
            "30 günlük tahminleri karşılaştır"
        ];

    let state = { messages: [], status: null, busy: false, opened: false, focus: null, suggestions: [] };

    // Skin sayfasında ya da açık skin penceresinde başka bir skine geçildiyse ("peki awp asiimov?")
    // devam soruları onu izlesin. Yalnızca o sayfa/pencere için geçerlidir.
    let pageFocus = null;   // { page, skin }
    const pageKey = () => (ITEM_ID !== null ? `item:${ITEM_ID}` : currentSkin());

    function currentFocus() {
        const page = pageKey();
        if (page === null) return state.focus;
        return pageFocus && pageFocus.page === page ? pageFocus.skin : null;
    }

    function loadFocus() {
        try { return sessionStorage.getItem(FOCUS_KEY) || null; } catch (_) { return null; }
    }

    function saveFocus() {
        try {
            if (state.focus) sessionStorage.setItem(FOCUS_KEY, state.focus);
            else sessionStorage.removeItem(FOCUS_KEY);
        } catch (_) { /* önemli değil */ }
    }

    // Daha önce söylenen bilgi anahtarları: sunucu aynı şeyleri tekrar etmesin diye.
    function seenFacts() {
        const out = [];
        for (const m of state.messages) {
            if (m.role === "assistant" && Array.isArray(m.facts)) out.push(...m.facts);
        }
        return out.slice(-300);
    }

    // Aynı bilgi listesi skin skin ayrı: başka skinde söylenen bilgi bu skin için "tekrar" sayılmasın.
    function seenMap() {
        const map = {};
        let keys = 0;
        for (const m of state.messages) {
            if (m.role !== "assistant" || !Array.isArray(m.facts) || !m.ctxKey) continue;
            if (!map[m.ctxKey]) {
                if (keys >= 30) continue;
                map[m.ctxKey] = [];
                keys += 1;
            }
            map[m.ctxKey].push(...m.facts);
        }
        for (const k of Object.keys(map)) map[k] = map[k].slice(-300);
        return map;
    }

    /* ---------------- yardımcılar ---------------- */

    function esc(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    // Karşılaştırma cevabının başlığı: "**A** vs **B**" ya da "Sırayla: A, B, C". Sütun adlarını döndürür.
    function compareHead(line) {
        const pair = line.match(/^\*\*(.+?)\*\* vs \*\*(.+?)\*\*$/);
        if (pair) return [pair[1], pair[2]];
        const many = line.match(/^(?:Sırayla|In order): (.+)$/);
        return many ? many[1].split(", ") : null;
    }

    // Çok küçük ve güvenli bir markdown: **kalın**, _italik satır_, "- " maddeler ve karşılaştırma tablosu.
    // Metin önce kaçışlanır (esc); aşağıda eklenen etiketler dışında hiçbir HTML oluşmaz.
    function render(text) {
        const lines = esc(text).split("\n");
        const strong = (t) => t.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
        let html = "";
        let inList = false;
        for (let i = 0; i < lines.length; i += 1) {
            const cols = compareHead(lines[i].trim());
            if (cols) {
                const rows = [];
                while (i + 1 < lines.length) {
                    const cell = lines[i + 1].match(/^- ([^:]+): (.+)$/);
                    const values = cell ? cell[2].split(" | ") : [];
                    if (values.length !== cols.length) break;
                    rows.push(`<tr><th scope="row">${cell[1]}</th>${values.map((v) => `<td>${strong(v)}</td>`).join("")}</tr>`);
                    i += 1;
                }
                if (rows.length) {
                    if (inList) { html += "</ul>"; inList = false; }
                    html += `<div class="ai-table-wrap"><table class="ai-table"><thead><tr><td></td>${cols.map((c) =>
                        `<th scope="col">${c}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
                    continue;
                }
            }
            let line = strong(lines[i]);
            if (/^_.+_$/.test(line.trim())) {
                line = `<em>${line.trim().slice(1, -1)}</em>`;
            }
            const bullet = line.match(/^\s*[-•]\s+(.*)$/);
            if (bullet) {
                if (!inList) { html += "<ul>"; inList = true; }
                html += `<li>${bullet[1]}</li>`;
                continue;
            }
            if (inList) { html += "</ul>"; inList = false; }
            html += line.trim() === "" ? "<div class=\"ai-gap\"></div>" : `<p>${line}</p>`;
        }
        if (inList) html += "</ul>";
        return html;
    }

    const plain = (text) => String(text || "").replace(/\*\*/g, "").replace(/^_(.+)_$/gm, "$1");

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (_) { /* izin yok ya da güvenli olmayan adres: eski yol */ }
        const box = el("textarea", { readonly: "", "aria-hidden": "true", class: "ai-copy-box" });
        box.value = text;
        panel.appendChild(box);
        box.select();
        let ok = false;
        try { ok = document.execCommand("copy"); } catch (_) { /* desteklenmiyor */ }
        box.remove();
        return ok;
    }

    const money = (v) => "$" + Number(v).toLocaleString(LANG === "en" ? "en-US" : "tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    // Sunucunun bazı hataları iki dillidir ("Türkçe cümle. / English sentence."): seçili dildeki yarısı gösterilir.
    function oneLanguage(text) {
        const parts = String(text).split(/(?<=[.!?…])\s+\/\s+/);
        return parts.length === 2 ? parts[LANG === "en" ? 1 : 0] : String(text);
    }

    function save() {
        try {
            sessionStorage.setItem(STORE_KEY, JSON.stringify(state.messages.slice(-MAX_KEEP)));
        } catch (_) { /* depolama kapalıysa önemli değil */ }
    }

    function load() {
        try {
            const data = JSON.parse(sessionStorage.getItem(STORE_KEY) || "[]");
            return Array.isArray(data)
                ? data.filter((m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
                : [];
        } catch (_) {
            return [];
        }
    }

    function el(tag, attrs = {}, html = "") {
        const node = document.createElement(tag);
        for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
        if (html) node.innerHTML = html;
        return node;
    }

    /* ---------------- arayüz ---------------- */

    const fab = el("button", {
        class: "ai-fab",
        type: "button",
        "aria-label": "CS2 AI asistanını aç",
        title: "CS2 AI: tahminleri ve skinleri açıklar"
    }, `<span class="ai-fab-icon">AI</span><span class="ai-fab-text">${esc(L("Soru sor", "Ask"))}</span>`);

    const panel = el("section", {
        class: "ai-panel",
        role: "dialog",
        tabindex: "-1",
        "aria-label": "CS2 AI asistanı",
        hidden: ""
    }, `
        <header class="ai-head">
            <div>
                <strong>CS2 AI</strong>
                <span class="ai-mode" id="aiMode">...</span>
            </div>
            <div class="ai-head-actions">
                <button type="button" class="ai-icon-btn" id="aiClear" title="Sohbeti temizle" aria-label="Sohbeti temizle"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13"/></svg></button>
                <button type="button" class="ai-icon-btn" id="aiClose" title="Kapat" aria-label="Kapat"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
            </div>
        </header>
        <div class="ai-context" id="aiContext"></div>
        <div class="ai-log" id="aiLog" role="log" aria-live="polite" tabindex="0" data-no-i18n
            aria-label="${esc(L("Sohbet", "Conversation"))}"></div>
        <div class="ai-consent" id="aiConsent" role="group" aria-labelledby="aiConsentTitle" data-no-i18n hidden></div>
        <div class="ai-chips" id="aiChips"></div>
        <form class="ai-form" id="aiForm" autocomplete="off">
            <textarea id="aiInput" rows="1" maxlength="1000" enterkeyhint="send"
                aria-label="${esc(L("Sorunu yaz", "Type your question"))}"
                placeholder="Soru sor ya da skin adı yaz..." title="Enter: gönder, Shift+Enter: yeni satır"></textarea>
            <button type="submit" id="aiSend" aria-label="Gönder"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg></button>
        </form>
        <footer class="ai-foot">Geçmiş verilere dayalı yorumdur, yatırım tavsiyesi değildir. Fiyatlar USD.</footer>
        <button type="button" class="ai-consent-link" id="aiConsentLink" data-no-i18n hidden></button>
    `);

    document.body.append(fab, panel);

    const $ = (id) => panel.querySelector(`#${id}`);
    const log = $("aiLog");
    const input = $("aiInput");

    function setContextLabel() {
        const box = $("aiContext");
        if (ITEM_ID === null) {
            const skin = currentSkin() || state.focus;
            box.textContent = skin
                ? tr("Konu: {x}").replace("{x}", skin)
                : tr("Konu: tüm piyasa ve takip ettiğin skinler");
            return;
        }
        const nameEl = document.getElementById("itemName");
        const name = nameEl && nameEl.textContent.trim();
        box.textContent = tr("Konu: {x}").replace("{x}", name && !/loading|yükleniyor/i.test(name) ? name : tr("bu skin"));
    }

    function setMode() {
        const badge = $("aiMode");
        const st = state.status;
        if (!st) {
            badge.textContent = "bağlantı yok";
            badge.className = "ai-mode ai-mode-off";
            badge.title = offlineHint("Backend'e ulaşılamadı. python -m uvicorn main:app --reload çalışıyor mu?");
            return;
        }
        if (st.claude_enabled) {
            badge.textContent = "Claude";
            badge.className = "ai-mode ai-mode-claude";
            badge.title = `Model: ${st.model} · bugün ${st.used_today}/${st.daily_limit} istek`;
        } else {
            badge.textContent = "kural motoru";
            badge.className = "ai-mode ai-mode-rules";
            badge.title = L("Cevapları sitenin kendi verisinden, ücretsiz kural motoru yazar.",
                "Answers come from the site's own data, written by its free rule engine.");
        }
    }

    function bubble(msg) {
        // Mesaj metni sözlükle çevrilmez: sunucu zaten seçili dilde cevap verir.
        const node = el("div", { class: `ai-msg ai-${msg.role}${msg.error ? " ai-error" : ""}`, "data-no-i18n": "" });
        node.innerHTML = msg.role === "user" ? `<p>${esc(msg.content)}</p>` : render(msg.content);
        if (msg.role !== "assistant") return node;
        if (msg.error) {
            const again = el("button", { type: "button", class: "ai-btn ai-retry" }, esc(L("Tekrar dene", "Try again")));
            again.addEventListener("click", () => retry(msg));
            node.appendChild(again);
            return node;
        }
        const action = msg.action && typeof msg.action === "object" ? msg.action : null;
        if (action && action.type === "create_alert") node.appendChild(alertCard(msg));
        if (action && action.type === "list_alerts") node.appendChild(alertList());
        const meta = el("div", { class: "ai-meta" });
        const src = msg.source === "claude" ? "Claude" : tr("kural motoru · ücretsiz");
        meta.innerHTML = `<span>${esc(src)}${msg.notice ? ` · <span class="ai-notice">${esc(msg.notice)}</span>` : ""}</span>`;
        const label = L("Kopyala", "Copy");
        const copy = el("button", { type: "button", class: "ai-copy", "aria-label": L("Cevabı kopyala", "Copy answer") }, esc(label));
        copy.addEventListener("click", async () => {
            const ok = await copyText(plain(msg.content));
            copy.textContent = ok ? L("Kopyalandı", "Copied") : L("Kopyalanamadı", "Couldn't copy");
            setTimeout(() => { copy.textContent = label; }, 1800);
        });
        meta.appendChild(copy);
        node.appendChild(meta);
        return node;
    }

    // Kullanıcı yukarıda eski bir cevabı okuyorsa kaydırma konumuna dokunulmaz.
    const atEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight < 60;

    function showEnd(last) {
        // Uzun cevapların başı görünsün: son mesajın üstüne kaydır.
        log.scrollTop = last && last.offsetHeight > log.clientHeight
            ? last.offsetTop - log.offsetTop - 8
            : log.scrollHeight;
    }

    function redraw() {
        log.innerHTML = "";
        let last = null;
        for (const msg of state.messages) last = log.appendChild(bubble(msg));
        showEnd(last);
    }

    // Yeni mesaj eklenir; eskiler yeniden çizilmez (ekran okuyucu baştan okumaz, sayfa zıplamaz).
    function add(msg, follow = true) {
        state.messages.push(msg);
        const node = log.appendChild(bubble(msg));
        if (follow) showEnd(node);
        save();
    }

    // Yarım kalan soru: hata mesajı ve soru silinip aynı soru yeniden sorulur.
    function retry(msg) {
        if (state.busy) return;
        const at = state.messages.indexOf(msg);
        if (at < 0) return;
        const question = msg.retry;
        const before = state.messages[at - 1];
        const from = question && before && before.role === "user" && before.content === question ? at - 1 : at;
        state.messages.splice(from, at - from + 1);
        redraw();
        save();
        if (question) ask(question);
        else intro();
    }

    /* ---------------- fiyat alarmı ---------------- */

    const alertsHref = "market.html#alerts";

    // Alarmlar bölümüne giden bağlantı; telefonda tam ekran panel bölümü örtmesin diye kapanır.
    function alertsLink(text, href = alertsHref) {
        const link = el("a", { class: "ai-link", href }, esc(text));
        link.addEventListener("click", () => { if (fullscreen()) close(); });
        return link;
    }

    const goal = (a) => a.condition === "above"
        ? L(`${money(a.target_price)} ya da üstü`, `${money(a.target_price)} or more`)
        : L(`${money(a.target_price)} ya da altı`, `${money(a.target_price)} or lower`);

    // Sunucunun hazırladığı öneri. Alarm yalnızca buradaki düğmeye basınca, sitenin /alerts isteğiyle kurulur.
    function alertCard(msg) {
        const a = msg.action;
        const name = String(a.item_name || a.market_hash_name || "");
        const card = el("div", { class: "ai-card", role: "group", "aria-label": L("Fiyat alarmı önerisi", "Price alert proposal") });
        card.innerHTML = `
            <div class="ai-card-name">${esc(name)}</div>
            <dl>
                <div><dt>${esc(L("Haber ver", "Alert at"))}</dt><dd>${esc(goal(a))}</dd></div>
                ${Number(a.current_price) > 0 ? `<div><dt>${esc(L("Hazırlanırken", "When prepared"))}</dt><dd>${esc(money(a.current_price))}${a.price_source ? ` (${esc(a.price_source)})` : ""}</dd></div>` : ""}
            </dl>
            <div class="ai-card-actions"></div>
            <p class="ai-card-status" role="status"></p>`;
        const actions = card.querySelector(".ai-card-actions");
        const status = card.querySelector(".ai-card-status");

        function paint() {
            const st = a.state || "ready";
            card.dataset.state = st;
            actions.innerHTML = "";
            status.textContent = a.note || "";
            if (st === "ready" || st === "failed" || st === "saving") {
                const ok = el("button", { type: "button", class: "ai-btn ai-btn-main" }, esc(st === "saving" ? L("Kuruluyor...", "Creating...")
                    : st === "failed" ? L("Tekrar dene", "Try again") : L("Alarmı kur", "Create alert")));
                const no = el("button", { type: "button", class: "ai-btn" }, esc(L("Vazgeç", "Cancel")));
                ok.disabled = no.disabled = st === "saving";
                ok.addEventListener("click", create);
                no.addEventListener("click", () => set("cancelled", L("Alarm kurulmadı.", "No alert was created.")));
                actions.append(ok, no);
            }
            if (st === "done" || st === "exists" || st === "unknown") actions.append(alertsLink(L("Alarmlarımı aç", "Open my alerts")));
        }
        let mine = false;
        function set(state_, note) {
            a.state = state_;
            a.note = note || "";
            const at = document.activeElement;
            mine = card.contains(at) || (mine && at === log);   // "Kuruluyor..." sırasında düğmeler kapalı, odak sohbette bekler
            paint();
            save();
            if (mine) (actions.querySelector("button:not(:disabled), a") || log).focus({ preventScroll: true });
        }
        card.replace = () => {
            if (["ready", "failed"].includes(a.state || "ready")) set("replaced", L("Yerine aşağıda yeni öneri var.", "Replaced by the newer proposal below."));
        };

        async function create() {
            if (a.state === "saving") return;
            set("saving", "");
            const ctrl = window.AbortController ? new AbortController() : null;
            const timer = ctrl ? setTimeout(() => ctrl.abort(), 30000) : null;
            try {
                const skin = Number(a.item_id) > 0 ? { item_id: Number(a.item_id) } : { market_hash_name: String(a.market_hash_name) };
                const r = await fetch(`${API_URL}/alerts`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ ...skin, condition: a.condition, target_price: Number(a.target_price) }),
                    signal: ctrl ? ctrl.signal : undefined
                });
                const data = await r.json().catch(() => ({}));
                if (r.status === 409) {
                    set("exists", L("Bu alarm zaten kurulu, ikincisi eklenmedi.", "You already have this alert, so no second one was added."));
                } else if (!r.ok) {
                    const why = typeof data.detail === "string" ? oneLanguage(tr(data.detail)) : `HTTP ${r.status}`;
                    set("failed", L(`Alarm kurulamadı: ${why}`, `The alert wasn't created: ${why}`));
                } else {
                    set("done", data.triggered_now
                        ? L("Alarm kuruldu ve hemen çaldı: fiyat zaten hedefteydi.", "Alert created and it went off right away: the price already met the target.")
                        : L("Alarm kuruldu.", "Alert created."));
                    // Tarayıcı kipinde public-store.js kendisi duyurur; sunucu kipinde açık listeler burada tazelenir.
                    if (!(window.CS2Store && window.CS2Store.browserMode)) {
                        if (window.SPAlarm && window.SPAlarm.refresh) window.SPAlarm.refresh();
                        else document.dispatchEvent(new CustomEvent("cs2:alerts-changed"));
                    }
                    if (data.triggered_now && window.cs2Notify && window.cs2Notify.poll) window.cs2Notify.poll();
                }
            } catch (_) {   // cevap gelmedi: istek sunucuya ulaşmış olabilir, kurulmadı denemez
                set("unknown", L("Cevap alınamadı. Alarmın kurulup kurulmadığını Alarmlar bölümünden kontrol et.",
                    "No answer came back. Check under Alerts whether it was created."));
            } finally {
                if (timer) clearTimeout(timer);
            }
        }
        if (a.state === "saving") { a.state = "unknown"; a.note = L("Sayfa yenilenirken sonuç alınamadı. Alarmlar bölümünden kontrol et.", "The page reloaded before the result arrived. Check under Alerts."); }
        paint();
        return card;
    }

    // Ziyaretçinin alarmları kendi tarayıcısındadır: orada okunur, sohbete ve sunucuya gitmez.
    async function readAlerts() {
        if (window.CS2Store && window.CS2Store.browserMode) {
            const data = JSON.parse(localStorage.getItem("cs2PubAlerts") || "[]");
            return Array.isArray(data) ? data : [];
        }
        const r = await fetch(`${API_URL}/alerts`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
    }

    function alertList() {
        const box = el("div", { class: "ai-card" }, `<p class="ai-card-status">${esc(L("Alarmların okunuyor...", "Reading your alerts..."))}</p>`);
        readAlerts().then((all) => {
            const follow = atEnd();
            const rank = (x) => (x.triggered_at ? 2 : x.is_active ? 0 : 1);
            const rows = all.filter((x) => x && Number(x.target_price) > 0).sort((x, y) => rank(x) - rank(y));
            const names = [L("aktif", "active"), L("duraklatıldı", "paused"), L("çaldı", "triggered")];
            box.innerHTML = rows.length
                ? `<ul class="ai-alerts">${rows.slice(0, 8).map((x) => `<li><strong>${esc(x.item_name || x.market_hash_name || `#${x.item_id}`)}</strong>
                    <span>${esc(goal(x))} · ${esc(names[rank(x)])}</span></li>`).join("")}</ul>`
                : `<p class="ai-card-status">${esc(L("Henüz alarmın yok.", "You have no alerts yet."))}</p>`;
            if (rows.length > 8) box.appendChild(el("p", { class: "ai-card-status" }, esc(L(`ve ${rows.length - 8} alarm daha`, `and ${rows.length - 8} more`))));
            box.appendChild(alertsLink(L("Alarmlarımı aç", "Open my alerts")));
            if (follow) log.scrollTop = log.scrollHeight;
        }).catch(() => {
            box.innerHTML = `<p class="ai-card-status">${esc(L("Alarmların okunamadı.", "Your alerts couldn't be read."))}</p>`;
            box.appendChild(alertsLink(L("Alarmlarımı aç", "Open my alerts")));
        });
        return box;
    }

    function drawChips() {
        const box = $("aiChips");
        box.innerHTML = "";
        box.scrollLeft = 0;
        // Sunucunun önerdiği (henüz konuşulmamış) sorular varsa onlar, yoksa varsayılanlar.
        const server = (state.suggestions || []).slice(0, 4);
        const defaults = (currentSkin() ? QUICK_ITEM : QUICK).map(tr);
        const list = server.length ? server : defaults;
        for (const q of list) {
            const chip = el("button", { type: "button", class: "ai-chip", "data-no-i18n": "" });
            chip.textContent = q;
            chip.addEventListener("click", () => ask(q));
            box.appendChild(chip);
        }
    }

    let slowTimer = null;
    function setBusy(busy) {
        state.busy = busy;
        $("aiSend").disabled = busy;
        panel.querySelectorAll(".ai-chip").forEach((c) => { c.disabled = busy; });
        log.setAttribute("aria-busy", String(busy));
        clearTimeout(slowTimer);
        const old = log.querySelector(".ai-typing");
        if (old) old.remove();
        if (busy) {
            const wait = log.appendChild(el("div", { class: "ai-msg ai-assistant ai-typing" },
                `<i></i><i></i><i></i><span class="ai-wait">${esc(L("Cevap hazırlanıyor", "Preparing the answer"))}</span>`));
            log.scrollTop = log.scrollHeight;
            slowTimer = setTimeout(() => {   // ücretsiz barındırmada sunucu uykudan uyanıyor olabilir
                wait.classList.add("ai-slow");
                wait.querySelector(".ai-wait").textContent = L("Sunucu uyanıyor olabilir, birkaç saniye daha...", "The server may be waking up, a few more seconds...");
            }, 4000);
        }
    }

    /* ---------------- sunucu ---------------- */

    async function fetchStatus() {
        try {
            const r = await fetch(`${API_URL}/assistant/status?lang=${LANG}`);
            state.status = r.ok ? await r.json() : null;
        } catch (_) {
            state.status = null;
        }
        setMode();
        drawConsentLink();
    }

    /* ---------------- dış yapay zeka izni ---------------- */

    // Alt satırdaki küçük bağlantı: verilen karar her zaman görülebilir ve değiştirilebilir.
    function drawConsentLink() {
        const link = panel.querySelector("#aiConsentLink");
        const choice = getConsent();
        link.hidden = !(state.status && state.status.claude_enabled && choice);
        link.textContent = choice === "yes"
            ? L("Sorular Claude'a (Anthropic) gönderiliyor. Kapat", "Questions are sent to Claude (Anthropic). Turn off")
            : L("Claude kapalı, sorular dışarı gönderilmiyor. Değiştir", "Claude is off, questions stay on this site. Change");
    }

    // İlk soru sitenin sunucusundan dışarı çıkmadan önce sorulur. Karar: "yes" | "no" | null (vazgeçti).
    let consentDone = null;
    function askConsent() {
        const box = $("aiConsent");
        box.innerHTML = `
            <strong id="aiConsentTitle">${esc(L("Sorun Claude'a gönderilsin mi?", "Send your question to Claude?"))}</strong>
            <p>${esc(L(
                "Kabul edersen soruların ve bu sohbetteki son mesajlar, cevap yazması için site dışındaki Claude yapay zekâsına (Anthropic şirketi) gönderilir. Adın ve hesabın gönderilmez; soruna kişisel bilgi yazma.",
                "If you agree, your questions and the recent messages in this chat are sent to Claude, an AI service outside this site run by Anthropic, to write the answer. Your name and account are not sent; please don't type personal information."))}</p>
            <p>${esc(L(
                "Kabul etmezsen cevabı sitenin kendi ücretsiz kural motoru verir. Kararını buradan sonra da değiştirebilirsin.",
                "If you don't, the site's own free rule engine answers instead. You can change this later here."))}</p>
            <div class="ai-consent-actions">
                <button type="button" class="ai-consent-btn" data-consent="no">${esc(L("Göndermeden cevapla", "Answer without sending"))}</button>
                <button type="button" class="ai-consent-btn" data-consent="yes">${esc(L("Kabul et", "Agree"))}</button>
            </div>`;
        box.hidden = false;
        box.querySelector("[data-consent]").focus();
        return new Promise((resolve) => {
            consentDone = (value) => {
                consentDone = null;
                box.hidden = true;
                box.innerHTML = "";
                if (value) setConsent(value);
                resolve(value);
            };
            box.querySelectorAll("[data-consent]").forEach((b) =>
                b.addEventListener("click", () => consentDone && consentDone(b.dataset.consent)));
        });
    }

    // Bu soru hangi yolla cevaplanacak? "auto" yalnızca açık izin varsa. null: ziyaretçi vazgeçti.
    async function chooseMode() {
        if (!state.status) await fetchStatus();
        if (!state.status || !state.status.claude_enabled) return "rules";
        const choice = getConsent() || await askConsent();
        if (!choice) return null;
        return choice === "yes" ? "auto" : "rules";
    }

    function intro() {
        state.opening = loadIntro().finally(() => { state.opening = null; });
        return state.opening;
    }

    async function loadIntro() {
        setBusy(true);
        try {
            const skin = currentSkin();
            const q = `?lang=${LANG}` + (ITEM_ID !== null ? `&item_id=${ITEM_ID}` : "")
                + (skin ? `&skin=${encodeURIComponent(skin)}` : "");
            const r = await fetch(`${API_URL}/assistant/explain${q}`);
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const data = await r.json();
            setBusy(false);
            add({
                role: "assistant", content: data.reply, source: "rules", intro: true,
                facts: data.facts || [], ctxKey: data.ctx_key || null
            });
            state.suggestions = data.suggestions || [];
            drawChips();
        } catch (error) {
            setBusy(false);
            add({
                role: "assistant",
                content: tr(offlineHint("Sunucuya ulaşamadım. Backend açık mı? (python -m uvicorn main:app --reload)")),
                source: "rules",
                error: true
            });
        }
        save();
    }

    // Sunucu uykudan uyanırken (ücretsiz barındırma) ilk istek 502/503 ya da ağ hatası
    // verebilir: bir kez kısa bekleyip tekrar dene. 45 sn'de cevap yoksa vazgeç.
    async function postChat(payload) {
        const once = async () => {
            const ctrl = window.AbortController ? new AbortController() : null;
            const timer = ctrl ? setTimeout(() => ctrl.abort(), 45000) : null;
            try {
                return await fetch(`${API_URL}/assistant/chat`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                    signal: ctrl ? ctrl.signal : undefined
                });
            } finally {
                if (timer) clearTimeout(timer);
            }
        };
        try {
            const r = await once();
            if (r.status !== 502 && r.status !== 503 && r.status !== 504) return r;
        } catch (error) {
            if (error && error.name === "AbortError") throw new Error(LANG === "en" ? "the server took too long, please try again"
                                                                           : "sunucu çok geç cevap verdi, tekrar dener misin?");
        }
        await new Promise((res) => setTimeout(res, 1500));
        return once();
    }

    async function ask(text) {
        const message = String(text || "").trim();
        if (!message || state.choosing) return;
        if (state.busy) {
            if (!state.opening) return;
            // Açılış özeti yüklenirken yazılan soru kaybolmasın: özet bitince sorulur.
            state.choosing = true;
            try { await state.opening; } finally { state.choosing = false; }
            if (state.busy) return;
        }

        state.choosing = true;
        let mode;
        try { mode = await chooseMode(); } finally { state.choosing = false; }
        if (!mode || state.busy) {   // karar vermeden kapattı: yazdığı kaybolmasın
            input.value = message;
            autosize();
            return;
        }

        // Sunucuya yalnızca gerçek soru-cevaplar gider (giriş özeti hariç).
        const history = state.messages
            .filter((m) => !m.intro && !m.error)
            .slice(-20)
            .map((m) => ({ role: m.role, content: String(m.content).slice(0, 8000) }));

        add({ role: "user", content: message });
        input.value = "";
        autosize();
        setBusy(true);
        if (window.spTrack) window.spTrack("ai-soru");
        const askedOn = pageKey();

        try {
            const r = await postChat({
                    message,
                    mode,
                    item_id: ITEM_ID,
                    history,
                    lang: LANG,
                    skin: currentSkin(),
                    focus: currentFocus(),
                    seen: seenFacts(),
                    seen_map: seenMap()
            });
            if (!r.ok) {
                const detail = await r.json().catch(() => ({}));
                throw new Error(typeof detail.detail === "string" ? oneLanguage(detail.detail) : `HTTP ${r.status}`);
            }
            const data = await r.json();
            const follow = atEnd();
            setBusy(false);
            if (data.action && data.action.type === "create_alert") {
                log.querySelectorAll(".ai-card").forEach((c) => c.replace && c.replace());   // eski öneri yanlışlıkla onaylanmasın
            }
            add({
                role: "assistant",
                content: data.reply,
                source: data.source,
                notice: data.notice || null,
                facts: data.facts || [],
                ctxKey: data.ctx_key || null,
                action: data.action || null
            }, follow);
            if (askedOn !== null) {
                if (data.skin) pageFocus = { page: askedOn, skin: data.skin };
            } else if (!currentSkin()) {
                // Piyasa sayfasında adı geçen skin hatırlanır: "peki riskleri?" gibi devam soruları için.
                if (data.skin) state.focus = data.skin;
                saveFocus();
                setContextLabel();
            }
            state.suggestions = data.suggestions || [];
            drawChips();
            if (data.source === "claude" && state.status) {
                state.status.used_today = (state.status.used_today || 0) + 1;
                setMode();
            }
        } catch (error) {
            setBusy(false);
            add({
                role: "assistant",
                retry: message,
                content: tr("Cevap alınamadı: {x}").replace("{x}", error instanceof TypeError
                    ? L("sunucuya bağlanılamadı. İnternetini kontrol edip tekrar dene.", "couldn't reach the server. Check your connection and try again.")
                    : error.message),
                source: "rules",
                error: true
            });
        }

        save();
        if (panel.hidden) return;
        if (!touch()) input.focus();
        else if (!panel.contains(document.activeElement)) panel.focus();
    }

    /* ---------------- olaylar ---------------- */

    function autosize() {
        input.style.height = "auto";
        input.style.height = Math.min(input.scrollHeight, 120) + "px";
    }

    // Telefonda ekran klavyesi açılınca sayfa yüksekliği değişmez, yalnızca görünen alan küçülür:
    // panel o alana sığdırılır ki yazı kutusu klavyenin altında kalmasın.
    const vv = window.visualViewport;
    function fitViewport() {
        if (!vv || panel.hidden) return;
        if (vv.scale > 1.01) return;   // iki parmakla yakınlaştırırken boyutla oynama
        panel.style.setProperty("--ai-vh", `${Math.round(vv.height)}px`);
        panel.style.setProperty("--ai-top", `${Math.round(vv.offsetTop)}px`);
        panel.classList.toggle("ai-kb", window.innerHeight - vv.height > 120);
    }
    if (vv) {
        vv.addEventListener("resize", fitViewport);
        vv.addEventListener("scroll", fitViewport);
    }

    // Düğme tablo satırlarını ve fiyatları örtmesin: aşağı kaydırırken çekilir, yukarı kaydırınca
    // ve sayfanın başında/sonunda geri gelir. Klavye odağı üzerindeyken ya da panel açıkken çekilmez.
    let lastY = window.scrollY;
    function placeFab() {
        const y = Math.max(0, window.scrollY);
        const end = document.documentElement.scrollHeight - window.innerHeight;
        if (y < 80 || y > end - 24 || !panel.hidden || document.activeElement === fab) {
            fab.classList.remove("ai-fab-away");
        } else if (Math.abs(y - lastY) < 8) {
            return;   // parmak titremesi yön sayılmaz
        } else {
            fab.classList.toggle("ai-fab-away", y > lastY);
        }
        lastY = y;
    }
    window.addEventListener("scroll", placeFab, { passive: true });
    fab.addEventListener("focus", placeFab);

    let returnTo = null;

    async function open() {
        if (panel.hidden) {
            const from = document.activeElement;
            returnTo = from && from !== document.body && from !== fab ? from : null;
        }
        panel.hidden = false;
        document.documentElement.classList.add("ai-open");
        fab.classList.add("ai-fab-hidden");
        fab.tabIndex = -1;
        fitViewport();
        // Odak hemen panele geçer; ağ cevabını beklemez.
        (touch() ? panel : input).focus({ preventScroll: true });
        setContextLabel();
        if (!state.opened) {
            state.opened = true;
            state.messages = load();
            state.focus = loadFocus();
            setContextLabel();
            drawChips();
            redraw();
            // Durum ve giriş özeti birbirini beklemesin: ikisi aynı anda istenir.
            await Promise.all([fetchStatus(), state.messages.length ? null : intro()]);
        }
    }

    function close() {
        if (consentDone) consentDone(null);
        panel.hidden = true;
        document.documentElement.classList.remove("ai-open");
        fab.classList.remove("ai-fab-hidden", "ai-fab-away");
        fab.tabIndex = 0;
        (returnTo && returnTo.isConnected ? returnTo : fab).focus({ preventScroll: true });
        returnTo = null;
    }

    // Tam ekran (telefon) panelde Tab arkadaki sayfaya kaçmasın.
    const fullscreen = () => !!(window.matchMedia && window.matchMedia("(max-width: 480px), (max-height: 480px) and (pointer: coarse)").matches);
    panel.addEventListener("keydown", (e) => {
        if (e.key !== "Tab" || !fullscreen()) return;
        const items = [...panel.querySelectorAll("button, textarea, a[href], .ai-log")].filter((n) => !n.disabled && n.offsetParent !== null);
        if (!items.length) return;
        const first = items[0], last = items[items.length - 1];
        const at = document.activeElement;
        if (e.shiftKey && (at === first || at === panel)) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
    });

    fab.addEventListener("click", open);
    $("aiClose").addEventListener("click", close);
    $("aiConsentLink").addEventListener("click", async () => {
        if (getConsent() === "yes") { setConsent("no"); return; }   // izni geri almak tek dokunuş
        if (!state.choosing) {
            state.choosing = true;
            try { await askConsent(); } finally { state.choosing = false; }
            if (!panel.hidden) (touch() ? panel : input).focus();
        }
    });
    $("aiClear").addEventListener("click", async () => {
        if (state.busy) return;
        if (consentDone) consentDone(null);
        state.messages = [];
        state.focus = null;
        pageFocus = null;
        state.suggestions = [];
        saveFocus();
        save();
        setContextLabel();
        drawChips();
        redraw();
        await intro();
    });
    $("aiForm").addEventListener("submit", (e) => {
        e.preventDefault();
        ask(input.value);
    });
    input.addEventListener("input", autosize);
    input.addEventListener("keydown", (e) => {
        if (e.key === "ArrowUp" && !input.value) {   // son soruyu düzeltip yeniden sormak için
            const last = [...state.messages].reverse().find((m) => m.role === "user");
            if (last) {
                e.preventDefault();
                input.value = last.content;
                autosize();
            }
        }
        if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
            e.preventDefault();
            ask(input.value);
        }
    });
    document.addEventListener("keydown", (e) => {
        // Yakalama aşamasında: Escape önce asistanı kapatır, arkadaki skin penceresi açık kalır.
        if (e.key !== "Escape" || panel.hidden) return;
        const at = document.activeElement;
        if (at && !panel.contains(at) && at.closest('[role="dialog"], [aria-modal="true"]')) return;   // odak başka bir pencerede
        e.preventDefault();
        e.stopImmediatePropagation();
        close();
    }, true);
    // Skin penceresi açılıp kapanınca (#skin=... değişir) konu etiketi ve hazır sorular güncellenir.
    // market-all.js history.replaceState kullandığı için hashchange gelmez; panel açıkken hafifçe kontrol edilir.
    let lastSkin = currentSkin();
    function watchSkin() {
        const now = currentSkin();
        if (now === lastSkin) return;
        lastSkin = now;
        if (now) state.suggestions = [];
        setContextLabel();
        drawChips();
    }
    window.addEventListener("hashchange", watchSkin);
    setInterval(() => { if (state.opened && !panel.hidden) watchSkin(); }, 1000);

    // Diğer betiklerden kullanmak için: CS2AI.ask("soru")
    window.CS2AI = {
        open,
        ask: async (q) => { await open(); return ask(q); }
    };
})();
