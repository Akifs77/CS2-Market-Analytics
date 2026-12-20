/* =========================================================
   SKINPULSE - TELEGRAM BOTU BAĞLANTILARI
   Bot açıksa (/bot/status) sitede görünür:
   - Piyasa > Genel Bakış sağ sütun: "Telegram botu" kartı
   - Alarmlar sekmesi: "Alarmların Telegram'a da gelsin" şeridi
   - Skin penceresi ve skin sayfası: "Telegram'da alarm" düğmesi
     (bot o skinin fiyatıyla açılır: t.me/<bot>?start=s-<kısaltma>)
   - Tanıtım sayfası: son çağrıda "Telegram botu" düğmesi
   Bot kapalıysa hiçbir şey eklenmez.
   Geri almak için: HTML'deki telegram.js ve telegram.css satırlarını silin.
========================================================= */

(function () {
    const T = (s) => (typeof window.t === "function" ? window.t(s) : s);
    const API = typeof API_URL === "string" ? API_URL : "";
    const page = document.body ? document.body.getAttribute("data-page") || "" : "";
    let BOT = null;   // "https://t.me/SkinPulseTRBot"

    const ICON = '<svg viewBox="0 0 24 24" aria-hidden="true" class="tg-ic"><path d="M21.5 4.3 2.9 11.5c-1 .4-1 1.6.1 1.9l4.7 1.5 1.8 5.6c.3.8 1.3 1 1.9.4l2.6-2.5 4.9 3.6c.7.5 1.7.1 1.9-.7l3.2-15.2c.2-1.1-.8-2-1.9-1.6ZM9.9 14.3l-.4 4-1.4-4.5 9.6-6.2-7.8 6.7Z"/></svg>';

    function esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    }

    // server/seo.py slugify ile aynı kurallar
    function slugify(text) {
        let s = String(text || "").replace(/[★™|]/g, " ");
        s = s.normalize("NFKD").replace(/[^\x00-\x7f]/g, "");
        s = s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
        return s || "skin";
    }

    function skinLink(name) {
        if (!BOT) return null;
        const slug = slugify(name).slice(0, 62).replace(/-+$/, "");
        return slug.length >= 3 ? `${BOT}?start=s-${slug}` : BOT;
    }

    function linkButton(href, label, cls) {
        const a = document.createElement("a");
        a.href = href;
        a.target = "_blank";
        a.rel = "noopener";
        a.className = cls;
        a.setAttribute("data-no-i18n", "");
        a.innerHTML = `${ICON}<span>${esc(label)}</span>`;
        return a;
    }

    // ---------- Genel Bakış sağ sütun kartı ----------
    function sideCard() {
        const right = document.querySelector(".ov-side-right");
        if (!right || document.getElementById("tgCard")) return;
        const card = document.createElement("div");
        card.className = "kl-card tg-card";
        card.id = "tgCard";
        card.setAttribute("data-no-i18n", "");
        card.innerHTML = `
            <div class="kl-card-head">
                <h3>${esc(T("Telegram botu"))}</h3>
                <span class="kl-count">${esc(T("ücretsiz"))}</span>
            </div>
            <p class="tg-lead">${esc(T("Fiyat sor, alarm kur, her sabah piyasa özeti telefonuna gelsin."))}</p>
            <ul class="tg-examples">
                <li><code>/fiyat ak redline ft</code></li>
                <li><code>/alarm awp asiimov ft 95</code></li>
                <li><code>/gunluk</code> <span>${esc(T("her gün 10:00'da özet"))}</span></li>
            </ul>`;
        card.appendChild(linkButton(BOT, T("Telegram'da aç"), "tg-btn"));
        // Piyasa ruh hali kartının hemen altına (yoksa en üste)
        const place = () => {
            const mood = document.getElementById("vtMood");
            if (mood && mood.parentNode === right) mood.insertAdjacentElement("afterend", card);
            else right.insertBefore(card, right.firstChild);
        };
        if (document.getElementById("vtMood")) place();
        else setTimeout(place, 600);
    }

    // ---------- Alarmlar sekmesi şeridi ----------
    function alertsStrip() {
        const section = document.getElementById("alerts");
        if (!section || document.getElementById("tgAlertsStrip")) return;
        const strip = document.createElement("div");
        strip.className = "tg-strip";
        strip.id = "tgAlertsStrip";
        strip.setAttribute("data-no-i18n", "");
        strip.innerHTML = `
            <div class="tg-strip-text">
                <b>${esc(T("Alarmların Telegram'a da gelsin"))}</b>
                <span>${esc(T("Site kapalıyken bile: botta /alarm yaz, fiyat hedefe gelince mesaj atar."))}</span>
            </div>`;
        strip.appendChild(linkButton(BOT, T("Telegram'da alarm kur"), "tg-btn"));
        const desc = section.querySelector(".section-description");
        if (desc) desc.insertAdjacentElement("afterend", strip);
        else section.insertBefore(strip, section.firstChild);
    }

    // ---------- Skin penceresi / skin sayfası düğmesi ----------
    function skinButton(name) {
        const href = skinLink(name);
        if (!href) return null;
        const a = linkButton(href, T("Telegram'da alarm"), "tg-skin-btn");
        a.title = T("Bot bu skinin fiyatıyla açılır, oradan alarm kurabilirsin");
        return a;
    }

    function modalHooks() {
        document.addEventListener("cs2:skin-rendered", e => {
            const name = (e.detail || {}).name;
            if (!name || !BOT) return;
            setTimeout(() => {
                const actions = document.querySelector(".ma-modal:not([hidden]) .ma-hero-actions") || document.querySelector(".ma-hero-actions");
                if (!actions) return;
                const old = actions.querySelector(".tg-skin-btn");
                if (old) old.remove();
                const btn = skinButton(name);
                if (btn) actions.appendChild(btn);
            }, 30);
        });
    }

    async function itemButton() {
        const id = Number(new URLSearchParams(location.search).get("id"));
        if (!id) return;
        let item = null;
        try {
            const r = await fetch(`${API}/items/${id}`);
            if (!r.ok) return;
            item = await r.json();
        } catch (e) { return; }
        if (!item || !item.name) return;
        const name = item.wear ? `${item.name} (${item.wear})` : item.name;
        let tries = 0;
        const tick = () => {
            const tools = document.querySelector(".pr-item-tools");
            if (!tools && tries++ < 16) { setTimeout(tick, 250); return; }
            if (document.querySelector(".tg-skin-btn")) return;
            const btn = skinButton(name);
            if (!btn) return;
            if (tools) {
                const card = tools.querySelector(".vt-card-btn");
                if (card) card.insertAdjacentElement("afterend", btn);
                else tools.appendChild(btn);
            }
            else {
                const host = document.querySelector(".detail-info .lt-hero-meta") || document.getElementById("itemPrice");
                if (!host) return;
                const w = document.createElement("div");
                w.className = "pr-item-tools";
                w.appendChild(btn);
                host.insertAdjacentElement("afterend", w);
            }
        };
        tick();
    }

    // ---------- Tanıtım sayfası ----------
    function introButton() {
        const final = document.querySelector(".i-final");
        if (!final || final.querySelector(".tg-intro")) return;
        const a = linkButton(BOT, T("Telegram botu"), "i-btn i-btn-ghost i-btn-lg tg-intro");
        a.title = T("Fiyat alarmı ve günlük piyasa özeti Telegram'da");
        const wrap = document.createElement("div");
        wrap.className = "tg-intro-row";
        const primary = final.querySelector(".i-btn-primary");
        if (primary) {
            primary.insertAdjacentElement("beforebegin", wrap);
            wrap.append(primary, a);
        } else {
            final.appendChild(a);
        }
    }

    async function start() {
        try {
            const r = await fetch(`${API}/bot/status`);
            if (!r.ok) return;
            const s = await r.json();
            const url = (s.telegram || {}).url;
            if (!(s.telegram || {}).enabled || typeof url !== "string" || !/^https:\/\/t\.me\/\w{5,64}$/.test(url)) return;
            BOT = url;
        } catch (e) { return; }

        if (document.querySelector(".ov-side-right") || document.getElementById("alerts")) {
            sideCard();
            alertsStrip();
            modalHooks();
        }
        if (document.querySelector(".pr-item-tools, .detail-info") || /item/.test(page) || /item\.html/.test(location.pathname)) {
            itemButton();
        }
        if (document.querySelector(".i-final")) introButton();
    }

    window.SPTelegram = { slugify, skinLink: n => skinLink(n) };

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
})();
