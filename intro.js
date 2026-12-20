/* =========================================================
   SKINPULSE - TANITIM SAYFASI (intro.js)
   config.js'ten SONRA yüklenir (API_URL, IS_LOCAL_SITE ...).

   - Hero arama kutusu: /market/search ile anında öneri; seçilen
     skin piyasa ekranında kendi penceresiyle açılır (#skin=...).
   - "Bu hafta piyasada" tahtası: /market/movers (yükselen, düşen,
     en çok satılan) + /market/mood (piyasa havası).
   - Son 7 gün özeti cümlesi ve yükselen/düşen oranı çubuğu.
   - Takip edilen skin endeksi grafiği: /analytics/overview.
   Backend kapalıysa sayfa yine düzgün görünür; sadece canlı
   rakamlar yerine bilgi notu çıkar.
========================================================= */

(function () {
    "use strict";

    const $ = (id) => document.getElementById(id);
    const T = (text) => (typeof window.t === "function" ? window.t(text) : text);
    const isEn = () => (document.documentElement.lang || "").toLowerCase().startsWith("en");

    /* ---------- Tema düğmesi (market sayfasıyla aynı anahtar) ---------- */

    $("introTheme").addEventListener("click", () => {
        const light = document.documentElement.dataset.theme !== "light";
        if (light) document.documentElement.dataset.theme = "light";
        else delete document.documentElement.dataset.theme;
        try { localStorage.setItem("cs2Theme", light ? "light" : "dark"); } catch (e) {}
        renderPulse(lastIndex); // grafik renkleri temaya uysun
    });

    /* ---------- Menü: kaydırınca arka plan ---------- */

    const nav = $("introNav");
    const onScroll = () => nav.classList.toggle("scrolled", window.scrollY > 10);
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();

    // Yüklenemeyen skin görseli kırık simge yerine boş kalsın.
    document.addEventListener("error", (e) => {
        const img = e.target;
        if (img && img.tagName === "IMG" && img.closest(".iv-board, .iv-results")) img.style.visibility = "hidden";
    }, true);

    /* ---------- Yardımcılar ---------- */

    const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

    function money(v, digits) {
        if (v === null || v === undefined || !isFinite(v)) return "--";
        const d = digits ?? (v >= 1000 ? 0 : 2);
        return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    }

    function pct(v, digits = 1) {
        if (v === null || v === undefined || !isFinite(v)) return "--";
        return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(digits) + "%";
    }

    const int = (v) => Number(v || 0).toLocaleString(isEn() ? "en-US" : "tr-TR");
    const trendClass = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");

    function esc(text) {
        return String(text ?? "").replace(/[&<>"']/g, (c) => (
            { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
        ));
    }

    // Steam görselleri yalnızca https olarak kabul edilir.
    const safeImg = (url) => (typeof url === "string" && /^https:\/\//.test(url) ? url : "");

    async function getJson(path, ms = 9000, signal) {
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), ms);
        if (signal) signal.addEventListener("abort", () => ctrl.abort(), { once: true });
        try {
            const res = await fetch(`${API_URL}${path}`, { signal: ctrl.signal });
            if (!res.ok) throw new Error(res.status);
            return await res.json();
        } finally {
            clearTimeout(timer);
        }
    }

    const skinUrl = (mhn) => `market.html#skin=${encodeURIComponent(mhn)}`;

    function ago(iso) {
        const t = Date.parse(iso || "");
        if (!isFinite(t)) return null;
        const min = Math.max(0, Math.round((Date.now() - t) / 60000));
        if (min < 2) return T("Fiyatlar az önce güncellendi");
        if (min < 60) return T(`Fiyatlar ${min} dakika önce güncellendi`);
        const h = Math.round(min / 60);
        if (h < 48) return T(`Fiyatlar ${h} saat önce güncellendi`);
        return T(`Fiyatlar ${Math.round(h / 24)} gün önce güncellendi`);
    }

    /* =====================================================
       ARAMA
    ===================================================== */

    const form = $("ivSearch");
    const input = $("ivSearchInput");
    const list = $("ivResults");
    let results = [];
    let active = -1;
    let searchCtrl = null;
    let timer = null;

    function closeResults() {
        list.hidden = true;
        input.setAttribute("aria-expanded", "false");
        input.removeAttribute("aria-activedescendant");
        active = -1;
    }

    function setActive(i) {
        const items = list.querySelectorAll("[role=option]");
        items.forEach((el, k) => el.setAttribute("aria-selected", k === i ? "true" : "false"));
        active = i;
        if (items[i]) {
            input.setAttribute("aria-activedescendant", items[i].id);
            items[i].scrollIntoView({ block: "nearest" });
        }
    }

    function renderResults(query) {
        if (!results.length) {
            list.innerHTML = `<li class="iv-res-empty">${esc(T("Bu aramayla eşleşen skin bulunamadı. Silah adını veya skin adının bir kısmını yaz."))}</li>`;
        } else {
            list.innerHTML = results.map((r, i) => {
                const img = safeImg(r.image);
                const range = r.price_min != null && r.price_max != null && r.price_max > r.price_min
                    ? `${money(r.price_min)} – ${money(r.price_max)}` : money(r.price);
                const chg = r.change_7d;
                return `<li role="option" id="ivRes${i}" aria-selected="false" data-i="${i}">
                    <span class="iv-res-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy">` : ""}</span>
                    <span class="iv-res-name" data-no-i18n>${esc(r.base_name || r.market_hash_name)}
                        <small style="--rc:${/^#[0-9a-f]{6}$/i.test(r.rarity_color || "") ? r.rarity_color : "transparent"}">${esc(r.rarity || "")}</small></span>
                    <span class="iv-res-price">${range}</span>
                    <span class="iv-res-chg ${trendClass(chg)}">${chg == null ? "" : pct(chg)}</span>
                </li>`;
            }).join("");
        }
        list.hidden = false;
        input.setAttribute("aria-expanded", "true");
        active = -1;
        list.dataset.q = query;
    }

    async function runSearch(query) {
        if (searchCtrl) searchCtrl.abort();
        searchCtrl = new AbortController();
        try {
            const data = await getJson(`/market/search?q=${encodeURIComponent(query)}&limit=6`, 8000, searchCtrl.signal);
            if (input.value.trim() !== query) return;
            results = data.results || [];
            renderResults(query);
        } catch (err) {
            if (err && err.name === "AbortError") return;
            results = [];
            list.innerHTML = `<li class="iv-res-empty">${esc(T("Arama şu an yapılamadı. Piyasa ekranındaki tabloyu kullanabilirsin."))}</li>`;
            list.hidden = false;
        }
    }

    function openResult(i) {
        const r = results[i];
        if (!r) return;
        location.href = skinUrl(r.market_hash_name || r.base_name);
    }

    input.addEventListener("input", () => {
        clearTimeout(timer);
        const q = input.value.trim();
        if (q.length < 2) { closeResults(); return; }
        timer = setTimeout(() => runSearch(q), 160);
    });

    input.addEventListener("keydown", (e) => {
        if (list.hidden) return;
        const n = results.length;
        if (e.key === "ArrowDown" && n) { e.preventDefault(); setActive((active + 1) % n); }
        else if (e.key === "ArrowUp" && n) { e.preventDefault(); setActive((active - 1 + n) % n); }
        else if (e.key === "Escape") { closeResults(); }
    });

    list.addEventListener("mousedown", (e) => e.preventDefault()); // odak kutuda kalsın
    list.addEventListener("click", (e) => {
        const li = e.target.closest("[role=option]");
        if (li) openResult(Number(li.dataset.i));
    });

    input.addEventListener("blur", () => setTimeout(closeResults, 120));
    input.addEventListener("focus", () => { if (results.length && input.value.trim().length >= 2) renderResults(input.value.trim()); });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const q = input.value.trim();
        if (!q) { input.focus(); return; }
        if (active >= 0) { openResult(active); return; }
        if (results.length && list.dataset.q === q) { openResult(0); return; }
        await runSearch(q);
        if (results.length) openResult(0);
    });

    document.querySelectorAll(".iv-try button[data-q]").forEach((btn) => {
        btn.addEventListener("click", () => {
            input.value = btn.dataset.q;
            input.focus();
            runSearch(input.value.trim());
        });
    });

    /* =====================================================
       BU HAFTA PİYASADA (tahta)
    ===================================================== */

    let movers = null;
    let currentList = "gainers";

    function renderBoard() {
        const board = $("ivBoard");
        const rows = (movers && movers[currentList]) || [];
        if (!rows.length) {
            board.innerHTML = `<li class="iv-board-empty">${esc(T("Bu liste için yeterli satış verisi yok."))}</li>`;
            return;
        }
        board.innerHTML = rows.slice(0, 6).map((r) => {
            const img = safeImg(r.image);
            const wear = r.wear_short ? ` <small>${esc(r.wear_short)}</small>` : "";
            const st = r.variant === "stattrak" ? '<small class="st">ST</small> ' : "";
            const extra = currentList === "most_traded"
                ? `<span class="iv-vol">${esc(T(`${int(r.volume_30d)} satış`))}</span>` : "";
            return `<li><a href="${esc(skinUrl(r.market_hash_name))}">
                <span class="iv-b-img">${img ? `<img src="${esc(img)}" alt="" loading="lazy" width="64" height="48">` : ""}</span>
                <span class="iv-b-name" data-no-i18n>${st}${esc(r.base_name)}${wear}</span>
                <span class="iv-b-price">${money(r.price)}${extra}</span>
                <span class="iv-b-chg ${trendClass(r.change_7d)}">${pct(r.change_7d)}</span>
            </a></li>`;
        }).join("");
    }

    document.querySelectorAll(".iv-tabs [data-list]").forEach((btn) => {
        btn.addEventListener("click", () => {
            currentList = btn.dataset.list;
            document.querySelectorAll(".iv-tabs [data-list]").forEach((b) =>
                b.setAttribute("aria-selected", b === btn ? "true" : "false"));
            renderBoard();
        });
    });

    function renderBreadth(m) {
        const up = m.up || 0, down = m.down || 0, flat = m.flat || 0;
        const total = up + down + flat;
        const text = $("ivBreadthText");
        if (!total) { text.textContent = T("Son 7 gün için yeterli satış verisi yok."); return; }
        const med = m.median_change_7d;
        // Tek cümle; sayılar ayrı renkte (i18n kalıbı cümlenin tamamını çevirir).
        text.innerHTML = "";
        const sentence = T(`Son 7 günde satışı olan ${int(total)} skinin ${int(up)} tanesi yükseldi, ${int(down)} tanesi düştü. Ortanca değişim ${pct(med, 2)}.`);
        const nums = [int(up), int(down), pct(med, 2)];
        sentence.split(new RegExp("(" + nums.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")")).forEach((piece) => {
            if (!piece) return;
            if (piece === int(up)) text.appendChild(Object.assign(document.createElement("b"), { className: "up", textContent: piece }));
            else if (piece === int(down)) text.appendChild(Object.assign(document.createElement("b"), { className: "down", textContent: piece }));
            else if (piece === pct(med, 2)) text.appendChild(Object.assign(document.createElement("b"), { className: trendClass(med), textContent: piece }));
            else text.appendChild(document.createTextNode(piece));
        });
        const bar = $("ivBreadthBar");
        bar.querySelector(".up").style.flexGrow = up;
        bar.querySelector(".flat").style.flexGrow = flat;
        bar.querySelector(".down").style.flexGrow = down;
        bar.classList.add("ready");
    }

    function renderMood(mood) {
        if (!mood || !isFinite(mood.score)) return;
        const names = {
            extreme_fear: "Aşırı korku", fear: "Korku", neutral: "Nötr", greed: "Coşku", extreme_greed: "Aşırı coşku",
        };
        $("ivMoodFill").style.width = `${Math.max(2, Math.min(100, mood.score))}%`;
        $("ivMoodText").textContent = `${T(names[mood.level] || "Nötr")} · ${Math.round(mood.score)}/100`;
        $("ivMood").hidden = false;
    }

    async function loadBoard() {
        try {
            movers = await getJson("/market/movers?limit=6&min_volume=30&min_price=3");
            renderBoard();
            renderBreadth(movers);
            const status = ago(movers.fetched_at);
            $("ivStatusText").textContent = status
                ? `${status} · ${T(`${int(movers.total)} fiyat`)}`
                : T(`${int(movers.total)} skin fiyatı`);
            $("ivStatus").classList.add("live");
        } catch (err) {
            showOffline();
            return;
        }
        getJson("/market/mood").then(renderMood).catch(() => {});
    }

    /* =====================================================
       TAKİP EDİLEN SKİN ENDEKSİ
    ===================================================== */

    let lastIndex = null;

    function renderPulse(index) {
        lastIndex = index;
        const svg = $("pulseChart");
        if (!index || index.length < 2) return;
        const W = 600, H = 200, pad = 12;
        const vals = index.map((p) => p.v);
        const min = Math.min(...vals, 100), max = Math.max(...vals, 100);
        const span = max - min || 1;
        const y = (v) => pad + (1 - (v - min) / span) * (H - pad * 2);
        const pts = vals.map((v, i) => [(i / (vals.length - 1)) * W, y(v)]);
        const line = pts.map(([x, yy], i) => `${i ? "L" : "M"}${x.toFixed(1)},${yy.toFixed(1)}`).join(" ");
        const area = `${line} L${W},${H} L0,${H} Z`;
        const up = vals[vals.length - 1] >= 100;
        const color = up ? css("--i-green") : css("--i-red");
        svg.innerHTML = `
            <line class="base" x1="0" x2="${W}" y1="${y(100)}" y2="${y(100)}"/>
            <path class="area" d="${area}" fill="${color}" fill-opacity="0.10"/>
            <path class="line" d="${line}" stroke="${color}"/>
            <circle cx="${pts[pts.length - 1][0]}" cy="${pts[pts.length - 1][1]}" r="4" fill="${color}"/>`;
    }

    function renderPulseText(data) {
        const s = data.stats || {};
        const b = data.breadth || {};
        $("brUp").textContent = b.rising ?? "-";
        $("brFlat").textContent = b.flat ?? "-";
        $("brDown").textContent = b.falling ?? "-";
        const idx = s.index_change_percent;
        if (idx !== null && idx !== undefined) {
            $("pulseHeadline").textContent = T(`Endeks 30 günde ${pct(idx, 2)}`);
            const parts = [];
            if (s.index_members) parts.push(T(`${s.index_members} skinin ortak fiyat endeksi`));
            if (s.average_volatility) parts.push(T(`ortalama oynaklık %${s.average_volatility}`));
            if (parts.length) $("pulseText").textContent = parts.join(", ") + ".";
        }
    }

    async function loadPulse() {
        try {
            const data = await getJson("/analytics/overview?days=30");
            renderPulseText(data);
            renderPulse(data.index);
        } catch (err) {
            if (typeof IS_LOCAL_SITE !== "undefined" && !IS_LOCAL_SITE && typeof PUBLIC_OFFLINE_TEXT !== "undefined") {
                $("pulseOffline").textContent = PUBLIC_OFFLINE_TEXT;
            }
            $("pulseOffline").hidden = false;
        }
    }

    function showOffline() {
        const hint = typeof offlineHint === "function"
            ? offlineHint("Canlı fiyatlar için backend'i başlat (python -m uvicorn main:app --reload).")
            : T("Canlı fiyatlar şu an alınamadı.");
        $("ivStatusText").textContent = hint;
        $("ivBoard").innerHTML = `<li class="iv-board-empty"></li>`;
        $("ivBoard").firstChild.textContent = hint;
        $("ivBreadthText").textContent = "";
    }

    /* Bot bağlantısı: sunucu başka bir bot adı verdiyse onu kullan. */
    async function loadBotLink() {
        try {
            const s = await getJson("/bot/status", 6000);
            const url = s && s.telegram && s.telegram.url;
            if (url && /^https:\/\/t\.me\/[A-Za-z0-9_]{3,64}$/.test(url)) $("ivTgLink").href = url;
        } catch (e) { /* önemli değil */ }
    }

    if (typeof API_URL === "undefined") showOffline();
    else {
        loadBoard();
        loadPulse();
        loadBotLink();
    }
})();
