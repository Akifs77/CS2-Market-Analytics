/* SkinPulse çeviri denetimi (bağımlılık yok, sadece Node).
   i18n-dict.js + i18n.js'i sahte bir tarayıcı ortamında çalıştırır; HTML ve JS
   dosyalarındaki arayüz metinlerini iki dile çevirip eksikleri JSON olarak yazar.
   Kullanım: node tests/araclar/ceviri_tara.cjs [proje klasörü] [--liste] */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const root = path.resolve(process.argv.slice(2).find(a => !a.startsWith("--")) || path.join(__dirname, "../.."));
// --sozluk=klasör: i18n dosyalarını başka klasörden al (bir çalışma kopyasını taramak için).
const dictRoot = path.resolve((process.argv.find(a => a.startsWith("--sozluk=")) || "").slice(9) || root);
const read = f => fs.readFileSync(path.join(root, f), "utf8");

// opt: { path, saved, languages, native, noindex, search }
function load(opt = {}) {
    const store = Object.assign({}, opt.saved ? { cs2Lang: opt.saved } : {});
    const session = Object.assign({}, opt.session);
    const nav = [];
    const doc = {
        readyState: "loading", title: "", documentElement: { dataset: {}, lang: "tr" }, body: null,
        addEventListener() {}, getElementById: () => null,
        querySelector: s => (s.includes("robots") && opt.noindex ? { content: "noindex" } : null),
    };
    const area = o => ({ getItem: k => (k in o ? o[k] : null), setItem: (k, v) => { o[k] = String(v); }, removeItem: k => { delete o[k]; } });
    const loc = { pathname: opt.path || "/market.html", search: opt.search || "", hash: "", protocol: "https:",
        assign: u => nav.push(u), replace: u => nav.push(u), reload: () => nav.push("reload") };
    const win = {
        document: doc, location: loc, console, localStorage: area(store), sessionStorage: area(session),
        navigator: { languages: opt.languages || ["tr-TR"], language: (opt.languages || ["tr-TR"])[0] },
        alert() {}, confirm() {}, prompt() {}, addEventListener() {}, setTimeout,
        MutationObserver: class { observe() {} }, NodeFilter: {}, SP_NATIVE: opt.native,
    };
    win.window = win;
    vm.createContext(win);
    vm.runInContext(fs.readFileSync(path.join(dictRoot, "i18n-dict.js"), "utf8"), win);
    vm.runInContext(fs.readFileSync(path.join(dictRoot, "i18n.js"), "utf8"), win);
    return { I18N: win.I18N, win, store, session, nav, lang: doc.documentElement.lang };
}

const TR = /[çğışöüÇĞİŞÖÜ]/;
const decode = s => s.replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&times;/g, "×");
const clean = s => decode(s).replace(/\s+/g, " ").trim();

function htmlTexts(src) {
    src = src.replace(/<!--[\s\S]*?-->/g, "").replace(/<(script|style|code|noscript)\b[\s\S]*?<\/\1>/gi, "");
    const head = /<title>([^<]*)<\/title>/.exec(src);
    const out = head ? [clean(head[1])] : [];
    const body = src.slice(src.indexOf("<body"))
        .replace(/<(\w+)[^>]*\bdata-no-i18n\b[^>]*>[\s\S]*?<\/\1>/g, "");
    for (const m of body.matchAll(/>([^<>]+)</g)) out.push(clean(m[1]));
    for (const m of body.matchAll(/\s(?:placeholder|title|aria-label|alt|data-tooltip)="([^"]+)"/g)) out.push(clean(m[1]));
    return out.filter(t => /[A-Za-zÇĞİÖŞÜçğıöşü]{2,}/.test(t));
}

// Basit JS sözcük çözümleyici: yorumları atlar, metin sabitlerini verir.
function jsStrings(src) {
    const out = [];
    let i = 0, prev = "";
    const n = src.length;
    while (i < n) {
        const c = src[i];
        if (c === "/" && src[i + 1] === "/") { while (i < n && src[i] !== "\n") i++; continue; }
        if (c === "/" && src[i + 1] === "*") { i = src.indexOf("*/", i + 2) + 2 || n; continue; }
        if (c === "/" && /[=(,:;!&|?{}\n[]/.test(prev || "\n")) {      // düzenli ifade
            let cls = false; i++;
            while (i < n && (src[i] !== "/" || cls)) { if (src[i] === "\\") i++; else if (src[i] === "[") cls = true; else if (src[i] === "]") cls = false; i++; }
            i++; prev = "/"; continue;
        }
        if (c === '"' || c === "'") {
            let s = ""; const at = i; i++;
            while (i < n && src[i] !== c) { if (src[i] === "\\") { s += src[i + 1] === "n" ? "\n" : src[i + 1]; i += 2; } else s += src[i++]; }
            i++; out.push({ s, at }); prev = c; continue;
        }
        if (c === "`") {
            let s = ""; const at = i; i++;
            while (i < n && src[i] !== "`") {
                if (src[i] === "\\") { s += src[i + 1]; i += 2; }
                else if (src[i] === "$" && src[i + 1] === "{") {
                    let d = 1, st = i + 2; i += 2;
                    while (i < n && d) {
                        if (src[i] === "`") { i++; let dd = 0; while (i < n && (src[i] !== "`" || dd)) { if (src[i] === "\\") i++; else if (src[i] === "$" && src[i + 1] === "{") dd++; else if (src[i] === "}" && dd) dd--; i++; } }
                        else if (src[i] === '"' || src[i] === "'") { const q = src[i++]; while (i < n && src[i] !== q) { if (src[i] === "\\") i++; i++; } }
                        else if (src[i] === "{") d++; else if (src[i] === "}") d--;
                        i++;
                    }
                    out.push(...jsStrings(src.slice(st, i - 1)).map(x => ({ s: x.s, at: st + x.at })));
                    s += "\u0001";
                } else s += src[i++];
            }
            i++; out.push({ s, at, tpl: true }); prev = "`"; continue;
        }
        if (!/\s/.test(c)) prev = c;
        i++;
    }
    return out;
}

const HTML = ["index.html", "market.html", "item.html", "404.html"];
// Kendi iki dilli metnini içeren ya da arayüz metni olmayan dosyalar.
const SKIP_JS = new Set(["i18n.js", "i18n-dict.js", "sw.js", "pwa.js", "config.js", "events.js",
    "forecast-explain.js", "sp-polish.js", "sw-register.js"]);

// Konum, kapanmamış bir L( ya da ipText( çağrısının içinde mi?
function insidePair(src, at) {
    const from = Math.max(0, at - 500), win = src.slice(from, at);
    for (const m of win.matchAll(/\b(?:L|ipText)\(/g)) {
        const rest = win.slice(m.index + m[0].length).replace(/"(?:[^"\\]|\\.)*"/g, "").replace(/`(?:[^`\\]|\\.)*`/g, "");
        if (rest.split("(").length >= rest.split(")").length && !/;\s*\n/.test(rest)) return true;
    }
    return false;
}

// Sözlükte kalıbı var ama kaynakta parça parça birleştirildiği için tek başına eşleşmeyenler.
const PIECES = new Set(["Sinyal alınamadı. {x}({x})", "+ {x} canlı kayıt)"]);

function scan() {
    const { I18N } = load({ saved: "en" });
    const missing = [];
    const seen = new Set();
    const check = (file, text, line) => {
        for (const v of [text.replace(/\u0001/g, "7"), text.replace(/\u0001/g, "AK-47 | Redline")]) {
            const out = I18N.t(v);
            if (!TR.test(out)) return;
        }
        if (PIECES.has(text.replace(/\u0001/g, "{x}"))) return;
        const key = file + "|" + text;
        if (seen.has(key)) return;
        seen.add(key);
        missing.push({ file, line, text: text.replace(/\u0001/g, "{x}") });
    };
    for (const f of HTML) if (fs.existsSync(path.join(root, f))) for (const t of htmlTexts(read(f))) {
        if (!I18N.known(t) || TR.test(I18N.t(t))) missing.push({ file: f, text: t });
    }
    for (const f of fs.readdirSync(root).filter(f => f.endsWith(".js") && !SKIP_JS.has(f))) {
        const src = read(f);
        const all = jsStrings(src);
        for (let k = 0; k < all.length; k++) {
            const { s, at } = all[k];
            // İki dili yan yana yazan yerler: L("Türkçe", "English"), ipText(...) ve konsol iletileri.
            const before = src.slice(Math.max(0, at - 60), at);
            if (insidePair(src, at) || /console\.\w+\([^()]*$/.test(before) || /(lang|LANG|EN|en)\b[^;\n]*\?[^;]*$/.test(src.slice(Math.max(0, at - 160), at))) continue;
            const line = src.slice(0, at).split("\n").length;
            const parts = s.includes("<") ? [...("<x>" + s + "<x>").matchAll(/>([^<>]+)</g)].map(m => m[1])
                .concat([...s.matchAll(/\s(?:placeholder|title|aria-label|alt)="([^"]+)"/g)].map(m => m[1])) : [s];
            for (const p of parts) { const t = clean(p).replace(/\{(n\w*|p|u|d|e|c)\}/g, "7"); if (TR.test(t)) check(f, t, line); }
        }
    }
    return missing;
}

module.exports = { load, scan, htmlTexts, jsStrings };
if (require.main === module) {
    const m = scan();
    if (process.argv.includes("--liste")) m.forEach(x => console.log(`${x.file}${x.line ? ":" + x.line : ""}  ${x.text}`));
    else console.log(JSON.stringify(m));
}
