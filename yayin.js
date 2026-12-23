/* =========================================================
   SKINPULSE - SAYFA ALTI VE KİŞİSEL VERİ YEDEĞİ
   market.html ve item.html'de en son yüklenir.
   - Alt bilgi: veri kaynağı, son güncelleme, yasal not, GitHub
   - Verilerimi indir / yükle: favoriler, alarmlar, envanter,
     filtreler, dil ve tema tek bir JSON dosyasında
   Geri almak için: HTML'deki yayin.js ve yayin.css satırlarını silin.
========================================================= */

(function () {
    const T = (s) => (typeof window.t === "function" ? window.t(s) : s);
    const store = window.CS2Store || null;
    const REPO = "https://github.com/Akifs77/CS2-Market-Analytics";

    if (store && store.browserMode && !store.isAdmin()) {
        // Ziyaretçiler takip listesini değiştiremez: o butonları gizle.
        document.documentElement.classList.add("cs2-readonly");
    }

    function el(tag, attrs = {}, text) {
        const node = document.createElement(tag);
        for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
        if (text != null) node.textContent = text;
        return node;
    }

    function ago(minutes) {
        if (minutes == null || !isFinite(minutes)) return "—";
        if (minutes < 1) return T("az önce");
        if (minutes < 60) return T("{n} dk önce").replace("{n}", Math.round(minutes));
        const hours = minutes / 60;
        if (hours < 48) return T("{n} saat önce").replace("{n}", Math.round(hours));
        return T("{n} gün önce").replace("{n}", Math.round(hours / 24));
    }

    function buildFooter() {
        if (document.querySelector(".yy-footer")) return;
        const footer = el("footer", { class: "yy-footer" });

        const left = el("div", { class: "yy-col" });
        left.append(
            el("strong", {}, "SkinPulse"),
            el("span", { class: "yy-muted" }, T("Veriler: Skinport ve Steam Topluluk Pazarı. Yatırım tavsiyesi değildir. Valve ile bağlantısı yoktur."))
        );

        const mid = el("div", { class: "yy-col yy-status" });
        const dot = el("span", { class: "yy-dot", "aria-hidden": "true" });
        const status = el("span", { id: "yyDataStatus" }, T("Veri durumu kontrol ediliyor..."));
        mid.append(dot, status);

        const right = el("div", { class: "yy-col yy-actions" });
        const exportBtn = el("button", { type: "button", class: "yy-btn", title: T("Favoriler, alarmlar, envanter ve ayarlar tek dosyada") }, T("Verilerimi indir"));
        const importBtn = el("button", { type: "button", class: "yy-btn" }, T("Yedeği yükle"));
        const file = el("input", { type: "file", accept: "application/json,.json", hidden: "" });
        const link = el("a", { href: REPO, target: "_blank", rel: "noopener", class: "yy-link" }, "GitHub");
        // Sunucuda hazırlanan, Google'da görünen skin fiyat sayfaları (server/seo.py)
        const skinsLink = el("a", { href: "/skins", "data-sp-skins": "/skins", class: "yy-link" }, T("Tüm skin fiyatları"));
        right.append(exportBtn, importBtn, file, skinsLink, link);

        const note = el("p", { class: "yy-note", id: "yyNote" });
        if (store && store.browserMode) {
            paintNote(note);
            // Giriş/çıkış yapılınca (hesap.js) cümle de değişsin.
            document.addEventListener("cs2:account-changed", () => paintNote(note));
        }

        footer.append(left, mid, right, note);
        const main = document.querySelector("main");
        (main ? main.parentNode : document.body).insertBefore(footer, main ? main.nextSibling : null);

        exportBtn.addEventListener("click", exportData);
        importBtn.addEventListener("click", () => file.click());
        file.addEventListener("change", () => {
            if (file.files && file.files[0]) importData(file.files[0]);
            file.value = "";
        });
    }

    // Hesapla girildiyse kayıtlar sunucuda da durur: "sadece bu tarayıcıda" denmez.
    function paintNote(note) {
        note.classList.remove("yy-bad");
        note.textContent = window.CS2Account?.account()
            ? T("Favorilerin, alarmların ve envanterin bu tarayıcıda ve hesabında saklanır; giriş yaptığın cihazlarda aynıdır.")
            : T("Favorilerin, alarmların ve envanterin bu tarayıcıda saklanır. Başka cihaza taşımak için hesap aç ya da “Verilerimi indir” ile yedek al.");
    }

    function say(text, bad) {
        const note = document.getElementById("yyNote");
        if (!note) return;
        note.textContent = text;
        note.classList.toggle("yy-bad", Boolean(bad));
    }

    function exportData() {
        if (!store) return;
        const payload = store.exportAll();
        const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
        say(T("Yedek dosyası indirildi."));
        window.SPSave(blob, `skinpulse-yedek-${new Date().toISOString().slice(0, 10)}.json`,
            () => say(document.documentElement.lang === "en" ? "This device cannot save the file. Use the website in a browser to download your backup." : "Bu cihaz dosyayı kaydedemiyor. Yedeği almak için siteyi tarayıcıda aç.", true),
            () => say(""));
    }

    function importData(fileObj) {
        if (!store) return;
        if (fileObj.size > 2 * 1024 * 1024) { say(T("Bu dosya bir SkinPulse yedeği değil."), true); return; }
        const reader = new FileReader();
        reader.onload = () => {
            try {
                const count = store.importAll(JSON.parse(String(reader.result || "")));
                say(T("Yedek yüklendi ({n} ayar). Sayfa yenileniyor...").replace("{n}", count));
                setTimeout(() => window.location.reload(), 900);
            } catch {
                say(T("Bu dosya bir SkinPulse yedeği değil."), true);
            }
        };
        reader.readAsText(fileObj);
    }

    async function loadStatus() {
        const box = document.getElementById("yyDataStatus");
        const dot = document.querySelector(".yy-dot");
        if (!box || typeof API_URL !== "string") return;
        try {
            const response = await fetch(`${API_URL}/market/status`);
            if (!response.ok) throw new Error(String(response.status));
            const s = await response.json();
            // Çevrimdışıyken cevap önbellekten gelir: yaş, kaydedildiği an değil şimdiye göre hesaplanır.
            const age = s.fetched_at ? Math.max(0, (Date.now() - new Date(s.fetched_at).getTime()) / 60000) : s.age_minutes;
            const fresh = age != null && age < 90;
            box.textContent = s.count
                ? T("{n} skin · son güncelleme {x}").replace("{n}", Number(s.count).toLocaleString(document.documentElement.lang === "en" ? "en-US" : "tr-TR")).replace("{x}", ago(age))
                : (s.loading ? T("Piyasa verisi yükleniyor...") : T("Piyasa verisi henüz yok"));
            dot.classList.toggle("yy-ok", Boolean(s.count) && fresh);
            dot.classList.toggle("yy-warn", Boolean(s.count) && !fresh);
        } catch {
            box.textContent = T("Sunucuya ulaşılamadı");
            dot.classList.remove("yy-ok", "yy-warn");
        }
    }

    // Telegram / Discord botu açıksa alt bilgiye bağlantıları ekle (server/bots.py).
    async function loadBots() {
        const actions = document.querySelector(".yy-footer .yy-actions");
        if (!actions || typeof API_URL !== "string") return;
        try {
            const response = await fetch(`${API_URL}/bot/status`);
            if (!response.ok) return;
            const s = await response.json();
            const links = [];
            const tg = s.telegram || {};
            const dc = s.discord || {};
            const safe = (u) => typeof u === "string" && /^https:\/\/(t\.me|discord\.com|discord\.gg)\//.test(u);
            if (safe(tg.url)) links.push([tg.url, T("Telegram botu"), T("Fiyat alarmı ve günlük piyasa özeti Telegram'da")]);
            if (typeof tg.channel === "string" && /^@\w{4,64}$/.test(tg.channel)) {
                links.push(["https://t.me/" + tg.channel.slice(1), T("Telegram kanalı"), ""]);
            }
            if (safe(dc.invite)) links.push([dc.invite, T("Discord botu"), T("Sunucuna ekle: fiyat sorma, alarm ve günlük özet")]);
            if (safe(dc.server)) links.push([dc.server, T("Discord sunucusu"), ""]);
            const before = actions.querySelector("[data-sp-skins]");
            for (const [href, label, title] of links) {
                const a = el("a", { href, target: "_blank", rel: "noopener", class: "yy-link yy-bot" }, label);
                if (title) a.title = title;
                actions.insertBefore(a, before);
            }
        } catch { /* bot yoksa sessiz */ }
    }

    function start() {
        buildFooter();
        loadStatus();
        loadBots();
        setInterval(loadStatus, 5 * 60 * 1000);
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
})();
