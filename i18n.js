/* =========================================================
   SKINPULSE - DİL (TR / EN)
   ---------------------------------------------------------
   <head> içinde, i18n-dict.js'den SONRA yüklenir.
   - Seçili dil localStorage "cs2Lang" içinde tutulur ("tr" | "en").
   - Sayfadaki metinler (HTML + JS'in sonradan eklediği metinler)
     i18n-dict.js'deki [Türkçe, İngilizce] çiftlerine göre otomatik
     çevrilir. Kaynak metin hangi dilde yazılmış olursa olsun,
     seçili dile çevrilir.
   - JS içinde: t("Türkçe metin") -> seçili dildeki karşılığı.
   - Çevrilmemesi gereken alanlara data-no-i18n eklenir
     (ör. AI sohbet mesajları, skin adları).
   - Grafik (canvas) yazıları için Chart.js eklentisi kayıtlıdır.
========================================================= */

(function () {
    "use strict";

    const STORE_KEY = "cs2Lang";
    let lang = "tr";
    try {
        const saved = localStorage.getItem(STORE_KEY);
        if (saved === "en" || saved === "tr") lang = saved;
    } catch (e) { /* localStorage kapalı olabilir */ }

    document.documentElement.lang = lang;
    document.documentElement.dataset.lang = lang;

    const IDX = lang === "tr" ? 0 : 1;

    // ---------- yardımcılar ----------

    // Büyük/küçük harf ve Türkçe i/ı farkını yok sayan anahtar.
    function fold(s) {
        return s
            .replace(/[İIı]/g, "i")
            .toLowerCase()
            .replace(/\s+/g, " ")
            .trim();
    }

    function foldPart(s) {
        return s.replace(/[İIı]/g, "i").toLowerCase().replace(/\s+/g, " ");
    }

    // Baştaki/sondaki noktalama ve sembolleri ayır: "← Back to Market" -> ["← ", "Back to Market", ""]
    const EDGE_RE = /^([\s·:|•▲▼▶★☆⌕←→↻✓✕×⚠\uFE0F+\-–—(\[]*)([\s\S]*?)([\s·:|•…\.!?:)\]→]*)$/;

    function splitEdges(s) {
        const m = EDGE_RE.exec(s);
        if (!m) return ["", s, ""];
        return [m[1], m[2], m[3]];
    }

    function isUpper(s) {
        if (!/[A-Za-zÇĞİÖŞÜçğıöşü]{2,}/.test(s)) return false;
        return s === s.toLocaleUpperCase("tr") || s === s.toUpperCase();
    }

    function upper(s) {
        return lang === "tr" ? s.toLocaleUpperCase("tr") : s.toUpperCase();
    }

    // ---------- sözlük ----------

    const exact = new Map();     // fold(metin) -> [tr, en]
    const patterns = [];         // { re, pair, names }

    function escapeRe(s) {
        return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }

    // "{n} gözlem" -> /^([-+]?[\d.,]+) gözlem$/i
    function compile(template) {
        const names = [];
        let src = "";
        let last = 0;
        const re = /\{(\w+)\}/g;
        let m;
        while ((m = re.exec(template))) {
            src += escapeRe(foldPart(template.slice(last, m.index)));
            const name = m[1];
            names.push(name);
            if (name.startsWith("n")) src += "([-+−]?[$₺%]?[\\d.,]+[%kKmM]?)";
            else src += "(.+?)";
            last = m.index + m[0].length;
        }
        src += escapeRe(foldPart(template.slice(last)));
        const literal = template.replace(/\{\w+\}/g, "").trim().length;
        return { re: new RegExp("^" + src + "$", "d"), names, literal };
    }

    // Aynı adlı yer tutucular ("{x} ... {x}") sırayla x, x__2, x__3 olur.
    function uniqueNames(t) {
        const seen = {};
        return t.replace(/\{(\w+)\}/g, (_, n) => {
            seen[n] = (seen[n] || 0) + 1;
            return seen[n] === 1 ? "{" + n + "}" : "{" + n + "__" + seen[n] + "}";
        });
    }

    function addPair(tr, en) {
        if (!tr || !en) return;
        tr = uniqueNames(tr);
        en = uniqueNames(en);
        const pair = [tr, en];
        if (/\{\w+\}/.test(tr)) {
            const a = compile(splitEdges(tr)[1]);
            const b = compile(splitEdges(en)[1]);
            patterns.push({ re: a.re, names: a.names, pair, side: 0, literal: a.literal });
            patterns.push({ re: b.re, names: b.names, pair, side: 1, literal: b.literal });
            return;
        }
        const ktr = fold(splitEdges(tr)[1]);
        const ken = fold(splitEdges(en)[1]);
        if (!exact.has(ktr)) exact.set(ktr, pair);
        if (!exact.has(ken)) exact.set(ken, pair);
    }

    (window.I18N_PAIRS || []).forEach(p => addPair(p[0], p[1]));

    // Daha uzun sabit metni olan kalıp önce denensin
    // ("Steam geçmişi: {x} → {x2} ({n} gün)" > "Steam geçmişi: {x} → {x2}").
    patterns.sort((a, b) => b.literal - a.literal);

    function fill(template, values) {
        return template.replace(/\{(\w+)\}/g, (_, k) =>
            values[k] !== undefined ? values[k] : "{" + k + "}"
        );
    }

    // Bir metnin (kenar sembolleri hariç) karşılığını bul. Bulamazsa null.
    function lookupCore(core) {
        if (!core) return null;
        const key = fold(core);
        const hit = exact.get(key);
        if (hit) {
            let out = splitEdges(hit[IDX])[1];
            if (isUpper(core)) out = upper(out);
            return out;
        }
        // fold() uzunluğu korur, böylece eşleşen parçaları orijinal metinden kesebiliriz.
        const norm = core.replace(/\s+/g, " ").trim();
        for (const p of patterns) {
            const m = p.re.exec(key);
            if (!m) continue;
            const values = {};
            p.names.forEach((n, i) => {
                const [st, en] = m.indices[i + 1];
                let v = norm.slice(st, en);
                if (!n.startsWith("n")) v = translate(v);
                values[n] = v;
            });
            let out = fill(splitEdges(p.pair[IDX])[1], values);
            if (isUpper(core)) out = upper(out);
            return out;
        }
        return null;
    }

    // " | " ayırıcı değil: skin adları ("AK-47 | Redline") bölünüp yanlışlıkla çevrilmesin.
    const SEP_RE = /( · | — | – |: )/;

    function translate(text) {
        if (text === null || text === undefined) return text;
        const s = String(text);
        // İngilizcede yüzde işareti sona gelir: "%6.25" -> "6.25%"
        if (lang === "en") {
            const pm = /^(\s*[+\-−]?)%([\d.,]+)(\s*)$/.exec(s);
            if (pm) return pm[1] + pm[2] + "%" + pm[3];
        }
        if (!/[A-Za-zÇĞİÖŞÜçğıöşü]/.test(s)) return s;

        const [pre, core, post] = splitEdges(s);
        const direct = lookupCore(core);
        if (direct !== null) return pre + direct + post;

        // Parçalı çeviri: "Seçilen model: X · 7 gün"
        if (SEP_RE.test(core)) {
            const parts = core.split(SEP_RE);
            let changed = false;
            const out = parts.map((part, i) => {
                if (i % 2 === 1) return part;
                const r = translate(part);
                if (r !== part) changed = true;
                return r;
            });
            if (changed) return pre + out.join("") + post;
        }
        return s;
    }

    // ---------- DOM ----------

    const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE", "NOSCRIPT", "CANVAS", "SVG"]);
    const ATTRS = ["placeholder", "title", "aria-label", "alt", "data-tooltip"];

    function skipped(el) {
        for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
            if (SKIP_TAGS.has(e.tagName.toUpperCase())) return true;
            if (e.hasAttribute("data-no-i18n")) return true;
        }
        return false;
    }

    // ---------- büyük harf yumuşatma ----------
    // Tamamı BÜYÜK HARF yazılmış arayüz metinleri ("TAHMİN OLUŞTUR") cümle
    // düzenine çevrilir ("Tahmin oluştur"). Kısaltmalar (USD, RSI, 30G...)
    // ve özel adlar korunur. Kapatmak için: <html data-case="upper">.
    const KEEP_UPPER = new Set(("USD TL TRY EUR RSI CSV ATH AI CS2 CS FN MW FT WW BS EV SMA EMA " +
        "API ID URL MAE RMSE MAPE VAC IEM PGL BLAST ESL AWP AK-47 M4A4 M4A1-S USP-S P250 " +
        "MP7 MP9 MP5-SD UMP-45 SSG SG AUG MAC-10 P90 CZ75-AUTO XM1014 G3SG1 SCAR-20 PP-BIZON MAG-7 " +
        "P2000 R8 HLTV NAVI G2 FAZE MOUZ").split(" "));
    const PROPER = { steam: "Steam", skinport: "Skinport", major: "Major", valve: "Valve",
        doppler: "Doppler", holt: "Holt", counter: "Counter", strike: "Strike" };
    // â/î/û da kelimenin parçası ("KÂR" -> "Kâr"; önceden "KÂr" oluyordu).
    const WORD_RE = /[A-Za-z0-9ÇĞİÖŞÜçğıöşüÂÎÛâîû][A-Za-z0-9ÇĞİÖŞÜçğıöşüÂÎÛâîû\-]*/g;

    function soften(text) {
        if (document.documentElement.dataset.case === "upper") return text;
        const loc = lang === "tr" ? "tr" : "en";
        let first = true;
        return text.replace(WORD_RE, w => {
            let out;
            const up = w.toLocaleUpperCase(loc);
            if (KEEP_UPPER.has(up) || KEEP_UPPER.has(w.toUpperCase())) out = w;
            else if (/\d/.test(w)) out = w;
            else {
                const low = w.toLocaleLowerCase(loc);
                out = PROPER[low] || PROPER[w.toLowerCase()] || low;
                if (first) out = out.charAt(0).toLocaleUpperCase(loc) + out.slice(1);
            }
            first = false;
            return out;
        });
    }

    function shouldSoften(s) {
        const core = splitEdges(s)[1];
        if (!/[A-Za-zÇĞİÖŞÜçğıöşü]{3,}/.test(core)) return false;
        return core === core.toLocaleUpperCase("tr") || core === core.toUpperCase();
    }

    function translateTextNode(node) {
        const v = node.nodeValue;
        if (!v || !v.trim()) return;
        const parent = node.parentElement;
        if (!parent || skipped(parent)) return;
        let r = translate(v);
        if (shouldSoften(r)) r = soften(r);
        if (r !== v) node.nodeValue = r;
    }

    function translateAttrs(el) {
        if (skipped(el)) return;
        for (const a of ATTRS) {
            const v = el.getAttribute(a);
            if (v) {
                const r = translate(v);
                if (r !== v) el.setAttribute(a, r);
            }
        }
        if (el.tagName === "INPUT" && (el.type === "button" || el.type === "submit") && el.value) {
            const r = translate(el.value);
            if (r !== el.value) el.value = r;
        }
    }

    function walk(root) {
        if (!root) return;
        if (root.nodeType === 3) { translateTextNode(root); return; }
        if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
        if (root.nodeType === 1) {
            if (skipped(root)) return;
            translateAttrs(root);
        }
        const tw = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
            acceptNode(n) {
                if (n.nodeType === 1) {
                    if (SKIP_TAGS.has(n.tagName.toUpperCase()) || n.hasAttribute("data-no-i18n")) return NodeFilter.FILTER_REJECT;
                    return NodeFilter.FILTER_ACCEPT;
                }
                return NodeFilter.FILTER_ACCEPT;
            }
        });
        let n;
        while ((n = tw.nextNode())) {
            if (n.nodeType === 3) translateTextNode(n);
            else translateAttrs(n);
        }
    }

    function translateTitle() {
        const r = translate(document.title);
        if (r !== document.title) document.title = r;
    }

    const observer = new MutationObserver(muts => {
        for (const m of muts) {
            if (m.type === "characterData") translateTextNode(m.target);
            else if (m.type === "attributes") translateAttrs(m.target);
            else m.addedNodes.forEach(walk);
        }
    });

    observer.observe(document.documentElement, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: ATTRS
    });

    // ---------- tarayıcı diyalogları ----------
    const nativeAlert = window.alert.bind(window);
    const nativeConfirm = window.confirm.bind(window);
    const nativePrompt = window.prompt.bind(window);
    window.alert = msg => nativeAlert(translate(msg));
    window.confirm = msg => nativeConfirm(translate(msg));
    window.prompt = (msg, def) => nativePrompt(translate(msg), def);

    // ---------- Chart.js ----------
    function translateChart(chart) {
        try {
            const data = chart.config.data || {};
            (data.datasets || []).forEach(ds => {
                if (typeof ds.label === "string") ds.label = translate(ds.label);
            });
            if (Array.isArray(data.labels)) {
                data.labels = data.labels.map(l => typeof l === "string" ? translate(l) : l);
            }
            const opts = chart.config.options || {};
            const title = opts.plugins && opts.plugins.title;
            if (title && typeof title.text === "string") title.text = translate(title.text);
            Object.values(opts.scales || {}).forEach(sc => {
                if (sc && sc.title && typeof sc.title.text === "string") sc.title.text = translate(sc.title.text);
            });
        } catch (e) { /* grafik çevirisi kritik değil */ }
    }

    const chartPlugin = {
        id: "cs2i18n",
        beforeUpdate(chart) { translateChart(chart); },
        beforeTooltipDraw(chart, args) {
            const tip = args.tooltip;
            if (!tip) return;
            if (Array.isArray(tip.title)) tip.title = tip.title.map(translate);
            if (Array.isArray(tip.body)) tip.body.forEach(b => { if (Array.isArray(b.lines)) b.lines = b.lines.map(translate); });
            if (Array.isArray(tip.footer)) tip.footer = tip.footer.map(translate);
        }
    };

    function registerChartPlugin() {
        if (window.Chart && typeof window.Chart.register === "function" && !registerChartPlugin.done) {
            window.Chart.register(chartPlugin);
            registerChartPlugin.done = true;
        }
    }

    // ---------- dil düğmesi ----------
    function setLang(next) {
        if (next !== "tr" && next !== "en") return;
        try { localStorage.setItem(STORE_KEY, next); } catch (e) { /* yoksay */ }
        // Grafikler ve sayılar yeniden çizilsin diye sayfayı yenile.
        location.reload();
    }

    function buildToggle() {
        if (document.getElementById("langToggle")) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "langToggle";
        btn.className = "lang-toggle";
        btn.setAttribute("data-no-i18n", "");
        btn.title = lang === "tr" ? "Switch to English" : "Türkçe'ye geç";
        btn.setAttribute("aria-label", btn.title);
        btn.innerHTML = '<span class="' + (lang === "tr" ? "on" : "") + '">TR</span><span class="' + (lang === "en" ? "on" : "") + '">EN</span>';
        btn.addEventListener("click", () => setLang(lang === "tr" ? "en" : "tr"));

        const tools = document.getElementById("headerTools");      // market + detay
        const intro = document.getElementById("introTheme");       // tanıtım sayfası
        if (tools) {
            btn.classList.add("x-tool-btn");
            tools.insertBefore(btn, document.getElementById("themeToggle"));
        } else if (intro) {
            btn.classList.add("i-theme", "i-lang");
            intro.parentNode.insertBefore(btn, intro);
        } else {
            const header = document.querySelector(".site-header, header");
            if (header) header.appendChild(btn); else document.body.prepend(btn);
        }
    }

    function injectStyle() {
        const css =
            ".lang-toggle{display:inline-flex;align-items:center;gap:3px;font-weight:700;font-size:12px;letter-spacing:.05em;cursor:pointer}" +
            ".lang-toggle span{opacity:.4;transition:opacity .15s}" +
            ".lang-toggle span.on{opacity:1;color:var(--t-yellow,var(--i-yellow,#f5c518))}" +
            ".lang-toggle:hover span{opacity:.75}.lang-toggle:hover span.on{opacity:1}" +
            ".i-theme.i-lang{width:auto;padding:0 12px}.i-theme.i-lang:hover{transform:none}";
        const st = document.createElement("style");
        st.id = "i18nStyle";
        st.textContent = css;
        document.head.appendChild(st);
    }

    function onReady() {
        walk(document.body);
        translateTitle();
        registerChartPlugin();
        injectStyle();
        // Diğer betikler (extras.js) üst bar düğmelerini kurduktan sonra yerleş.
        setTimeout(buildToggle, 0);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", onReady);
    } else {
        onReady();
    }
    window.addEventListener("load", registerChartPlugin);

    // ---------- dışa açılanlar ----------
    window.I18N = {
        lang,
        locale: lang === "tr" ? "tr-TR" : "en-US",
        t: translate,
        set: setLang,
        // Biçimli: I18N.f("{n} gözlem", {n: 5})
        f(template, values) { return translate(fill(template, values || {})); },
        registerChartPlugin,
        // Metin sözlükte var mı? (geliştirme/test için)
        known(text) {
            const [, core] = splitEdges(String(text));
            if ((window.I18N_KEEP || []).some(re => re.test(core))) return true;
            if (lookupCore(core) !== null) return true;
            if (SEP_RE.test(core)) return core.split(SEP_RE).every((p, i) => i % 2 === 1 || !/[A-Za-zÇĞİÖŞÜçğıöşü]{2,}/.test(p) || lookupCore(splitEdges(p)[1]) !== null);
            return false;
        }
    };
    window.t = translate;
})();
