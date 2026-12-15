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
            .replace(/"/g, "&quot;");
    }

    // Çok küçük ve güvenli bir markdown: **kalın**, _italik satır_, "- " maddeler.
    function render(text) {
        const lines = esc(text).split("\n");
        let html = "";
        let inList = false;
        for (const raw of lines) {
            let line = raw.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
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

    function save() {
        try {
            sessionStorage.setItem(STORE_KEY, JSON.stringify(state.messages.slice(-MAX_KEEP)));
        } catch (_) { /* depolama kapalıysa önemli değil */ }
    }

    function load() {
        try {
            const data = JSON.parse(sessionStorage.getItem(STORE_KEY) || "[]");
            return Array.isArray(data) ? data : [];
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
    }, `<span class="ai-fab-icon">AI</span><span class="ai-fab-text">CS2 AI</span>`);

    const panel = el("section", {
        class: "ai-panel",
        role: "dialog",
        "aria-label": "CS2 AI asistanı",
        hidden: ""
    }, `
        <header class="ai-head">
            <div>
                <strong>CS2 AI</strong>
                <span class="ai-mode" id="aiMode">...</span>
            </div>
            <div class="ai-head-actions">
                <button type="button" class="ai-icon-btn" id="aiClear" title="Sohbeti temizle">⟲</button>
                <button type="button" class="ai-icon-btn" id="aiClose" title="Kapat" aria-label="Kapat">✕</button>
            </div>
        </header>
        <div class="ai-context" id="aiContext"></div>
        <div class="ai-log" id="aiLog" aria-live="polite"></div>
        <div class="ai-chips" id="aiChips"></div>
        <form class="ai-form" id="aiForm" autocomplete="off">
            <textarea id="aiInput" rows="1" maxlength="1000"
                placeholder="Soru sor ya da skin adı yaz..." title="Enter: gönder, Shift+Enter: yeni satır"></textarea>
            <button type="submit" id="aiSend" aria-label="Gönder">➤</button>
        </form>
        <footer class="ai-foot">Geçmiş verilere dayalı yorumdur, yatırım tavsiyesi değildir. Fiyatlar USD.</footer>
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
            badge.title = st.reason || "Claude kapalı";
        }
    }

    function bubble(msg) {
        // Mesaj metni sözlükle çevrilmez: sunucu zaten seçili dilde cevap verir.
        const node = el("div", { class: `ai-msg ai-${msg.role}`, "data-no-i18n": "" });
        node.innerHTML = msg.role === "user" ? `<p>${esc(msg.content)}</p>` : render(msg.content);
        if (msg.role === "assistant" && (msg.source || msg.notice)) {
            const meta = el("div", { class: "ai-meta" });
            const src = msg.source === "claude" ? "Claude" : tr("kural motoru · ücretsiz");
            meta.innerHTML = esc(src) + (msg.notice ? ` · <span class="ai-notice">${esc(msg.notice)}</span>` : "");
            node.appendChild(meta);
        }
        return node;
    }

    function redraw() {
        log.innerHTML = "";
        let last = null;
        for (const msg of state.messages) last = log.appendChild(bubble(msg));
        // Uzun cevapların başı görünsün: son mesajın üstüne kaydır.
        log.scrollTop = last && last.offsetHeight > log.clientHeight
            ? last.offsetTop - log.offsetTop - 8
            : log.scrollHeight;
    }

    function drawChips() {
        const box = $("aiChips");
        box.innerHTML = "";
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

    function setBusy(busy) {
        state.busy = busy;
        $("aiSend").disabled = busy;
        panel.querySelectorAll(".ai-chip").forEach((c) => { c.disabled = busy; });
        const old = log.querySelector(".ai-typing");
        if (old) old.remove();
        if (busy) {
            log.appendChild(el("div", { class: "ai-msg ai-assistant ai-typing" },
                "<span></span><span></span><span></span>"));
            log.scrollTop = log.scrollHeight;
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
    }

    async function intro() {
        setBusy(true);
        try {
            const skin = currentSkin();
            const q = `?lang=${LANG}` + (ITEM_ID !== null ? `&item_id=${ITEM_ID}` : "")
                + (skin ? `&skin=${encodeURIComponent(skin)}` : "");
            const r = await fetch(`${API_URL}/assistant/explain${q}`);
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const data = await r.json();
            state.messages.push({
                role: "assistant", content: data.reply, source: "rules", intro: true,
                facts: data.facts || [], ctxKey: data.ctx_key || null
            });
            state.suggestions = data.suggestions || [];
            drawChips();
        } catch (error) {
            state.messages.push({
                role: "assistant",
                content: tr(offlineHint("Sunucuya ulaşamadım. Backend açık mı? (python -m uvicorn main:app --reload)")),
                source: "rules"
            });
        }
        setBusy(false);
        save();
        redraw();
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
        if (!message || state.busy) return;

        // Sunucuya yalnızca gerçek soru-cevaplar gider (giriş özeti hariç).
        const history = state.messages
            .filter((m) => !m.intro && !m.error)
            .slice(-20)
            .map((m) => ({ role: m.role, content: String(m.content).slice(0, 8000) }));

        state.messages.push({ role: "user", content: message });
        redraw();
        input.value = "";
        autosize();
        setBusy(true);
        if (window.spTrack) window.spTrack("ai-soru");

        try {
            const r = await postChat({
                    message,
                    item_id: ITEM_ID,
                    history,
                    lang: LANG,
                    skin: currentSkin(),
                    focus: ITEM_ID === null ? state.focus : null,
                    seen: seenFacts(),
                    seen_map: seenMap()
            });
            if (!r.ok) {
                const detail = await r.json().catch(() => ({}));
                throw new Error(typeof detail.detail === "string" ? detail.detail : `HTTP ${r.status}`);
            }
            const data = await r.json();
            state.messages.push({
                role: "assistant",
                content: data.reply,
                source: data.source,
                notice: data.notice || null,
                facts: data.facts || [],
                ctxKey: data.ctx_key || null
            });
            if (ITEM_ID === null && !currentSkin()) {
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
            state.messages.push({
                role: "assistant",
                content: tr("Cevap alınamadı: {x}").replace("{x}", error.message),
                source: "rules",
                error: true
            });
        }

        setBusy(false);
        save();
        redraw();
        input.focus();
    }

    /* ---------------- olaylar ---------------- */

    function autosize() {
        input.style.height = "auto";
        input.style.height = Math.min(input.scrollHeight, 120) + "px";
    }

    async function open() {
        panel.hidden = false;
        fab.classList.add("ai-fab-hidden");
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
        input.focus();
    }

    function close() {
        panel.hidden = true;
        fab.classList.remove("ai-fab-hidden");
        fab.focus();
    }

    fab.addEventListener("click", open);
    $("aiClose").addEventListener("click", close);
    $("aiClear").addEventListener("click", async () => {
        if (state.busy) return;
        state.messages = [];
        state.focus = null;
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
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            ask(input.value);
        }
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && !panel.hidden) close();
    });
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
