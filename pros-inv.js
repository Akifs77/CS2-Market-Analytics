/* =========================================================
   SKINPULSE - DERİN STEAM ENVANTER ANALİZİ (pros-inv.js)
   E-sporcular > "Steam envanterini analiz et" sonucunu çizer.
   Veri: GET /pros/inventory (server/pros.py + server/inventory_insights.py)
   pros.js varsa sonucu buraya devreder (window.ProsInventory.render).
   Sekmeler: Özet · Eşyalar · Dağılım · Öneriler
========================================================= */

(function () {
    "use strict";

    const T = s => (window.t ? window.t(s) : s);
    const LOCALE = (window.I18N && window.I18N.locale) || "tr-TR";

    const GROUP_LABEL = {
        knife: "Bıçak", gloves: "Eldiven", rifle: "Tüfek", pistol: "Tabanca", smg: "SMG",
        heavy: "Ağır silah", case: "Kasa", sticker: "Çıkartma", agent: "Ajan", other: "Diğer",
        weapon: "Silah skinleri", rest: "Diğerleri"
    };
    const VARIANT_LABEL = { normal: "Normal", stattrak: "StatTrak™", souvenir: "Souvenir" };
    const LIQ_LABEL = { high: "Yüksek", medium: "Orta", low: "Düşük", none: "Satış yok" };
    const WEAR_LABEL = { FN: "Factory New", MW: "Minimal Wear", FT: "Field-Tested", WW: "Well-Worn", BS: "Battle-Scarred", none: "Aşınmasız" };
    const SIGNAL = {
        cheap: { label: "Ucuz görünüyor", cls: "ma-sig-cheap" },
        neutral: { label: "Nötr", cls: "ma-sig-neutral" },
        expensive: { label: "Pahalı görünüyor", cls: "ma-sig-exp" }
    };
    const ACTION = {
        sell: { label: "Satmayı düşün", cls: "pi-act-sell" },
        hold: { label: "Tut", cls: "pi-act-hold" },
        watch: { label: "İzle", cls: "pi-act-watch" },
        none: { label: "—", cls: "pi-act-none" }
    };
    const REASON = {
        sig_expensive: "30/90 günlük ortalamasının üstünde",
        sig_cheap: "30/90 günlük ortalamasının altında",
        fc_down: "30 günlük tahmin düşüş",
        fc_up: "30 günlük tahmin yükseliş",
        ran_up: "son 30 günde çok yükseldi",
        fell_hard: "son 30 günde çok düştü",
        illiquid: "az işlem görüyor, satması zor olabilir",
        volatile: "fiyatı çok oynak"
    };
    const RISK_LABEL = { low: "Düşük", medium: "Orta", high: "Yüksek" };

    // Arayüz durumu (yeniden çizimlerde korunur)
    const ui = { tab: "summary", group: "all", q: "", sort: "total", dir: -1, moves: "7d" };

    // ---------- yardımcılar ----------
    const L = (tr, en) => (window.I18N && window.I18N.lang === "en" ? en : tr);
    // Türkçe klavyeden gelen İ/ı aramayı bozmasın
    const fold = text => String(text || "").replace(/[İIı]/g, "i").toLowerCase();
    function esc(value) {
        return String(value ?? "").replace(/[&<>"']/g, ch => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
        })[ch]);
    }
    function ok(v) { return v !== null && v !== undefined && Number.isFinite(Number(v)); }
    function money(value) {
        if (!ok(value)) return "—";
        if (typeof window.formatPrice === "function") return window.formatPrice(Number(value));
        return "$" + Number(value).toFixed(2);
    }
    function pct(value, digits = 1) {
        if (!ok(value)) return "—";
        const n = Number(Number(value).toFixed(digits)) || 0;     // önce yuvarla: "-0.0%" yazmasın
        return `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;
    }
    function cls(value) {
        if (!ok(value)) return "ma-muted";
        return value > 0.05 ? "ma-up" : value < -0.05 ? "ma-down" : "ma-muted";
    }
    function num(value) { return Number(value || 0).toLocaleString(LOCALE); }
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
    function shortDate(iso) {
        if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return iso || "—";
        return new Date(iso + "T12:00:00Z").toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
    }
    function sig(key) {
        const m = SIGNAL[key];
        return m ? `<span class="ma-sig ${m.cls}">${esc(T(m.label))}</span>` : `<span class="ma-muted">—</span>`;
    }
    function act(key) {
        const m = ACTION[key] || ACTION.none;
        return `<span class="pi-act ${m.cls}">${esc(T(m.label))}</span>`;
    }
    function itemAttrs(i) {
        if (i.in_market) return `data-skin="${esc(i.market_hash_name)}"`;
        if (i.is_case) return `data-case="${esc(i.market_hash_name)}"`;
        return "";
    }
    function img(i, cl = "pi-img") {
        return `<span class="${cl}" style="--rarity:${esc(i.rarity_color || "#555")}">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : ""}</span>`;
    }
    function floatText(f) { return ok(f) ? Number(f).toFixed(f < 0.01 ? 5 : 4) : "—"; }

    function bars(list, labelFn, opts = {}) {
        if (!list || !list.length) return `<p class="ma-muted">—</p>`;
        return `<div class="pi-bars">${list.map(g => `
            <div class="pi-bar-row" title="${esc(num(g.count))} ${esc(T("eşya"))}">
                <span class="pi-bar-label" ${opts.raw ? "data-no-i18n" : ""}>${esc(labelFn(g))}</span>
                <div class="pi-bar"><i style="width:${Math.max(1.5, g.share)}%"></i></div>
                <b>${money(g.value)}</b><small>%${dec(g.share)}</small>
            </div>`).join("")}</div>`;
    }

    // ---------- bölümler ----------

    function kpis(d, pf) {
        const v = pf.value;
        const risk = pf.risk;
        const c = pf.concentration;
        return `
        <div class="pi-kpis">
            <div class="pi-kpi pi-kpi-main">
                <span>${esc(T("TOPLAM DEĞER"))}</span>
                <b>${money(v.now)}</b>
                <small><span class="${cls(v.change_7d ?? d.change_7d)}">${pct(v.change_7d ?? d.change_7d)}</span> ${esc(T("7G"))} · <span class="${cls(v.change_30d)}">${pct(v.change_30d)}</span> ${esc(T("30G"))}</small>
            </div>
            <div class="pi-kpi">
                <span>${esc(T("SATINCA ELE GEÇEN"))}</span>
                <b>${money(v.net_skinport)}</b>
                <small>Skinport · Steam ${money(v.net_steam)}</small>
            </div>
            <div class="pi-kpi">
                <span>${esc(T("30 GÜNLÜK TAHMİN"))}</span>
                <b>${money(v.forecast_30d)}</b>
                <small class="${cls(v.forecast_30d_change)}">${pct(v.forecast_30d_change)}</small>
            </div>
            <div class="pi-kpi">
                <span>${esc(T("RİSK"))}</span>
                <b class="pi-risk pi-risk-${esc(risk.level)}">${esc(T(RISK_LABEL[risk.level] || risk.level))}</b>
                <small>${esc(T("oynaklık"))} ${ok(risk.volatility) ? "%" + dec(risk.volatility) : "—"} · ${esc(T("satması zor"))} %${dec(risk.illiquid_share)}</small>
            </div>
            <div class="pi-kpi">
                <span>${esc(T("ÇEŞİTLİLİK"))}</span>
                <b>${c.diversification}/100</b>
                <small>${esc(T("en büyük eşya"))} %${dec(c.top1)} · ${esc(T("ilk 5"))} %${dec(c.top5)}</small>
            </div>
            <div class="pi-kpi">
                <span>${esc(T("EŞYA"))}</span>
                <b>${num(d.item_count)}</b>
                <small>${num(d.unique_count)} ${esc(T("farklı"))} · ${num(d.unpriced_count)} ${esc(T("fiyatsız"))}</small>
            </div>
        </div>`;
    }

    function timeline(d, pf) {
        const v = pf.value;
        const pts = [
            { label: "90 gün önce", value: v.d90 },
            { label: "30 gün önce", value: v.d30 },
            { label: "7 gün önce", value: v.d7 },
            { label: "Dün", value: v.h24 },
            { label: "Bugün", value: v.now, now: true },
            { label: "7 gün sonra (tahmin)", value: v.forecast_7d, fc: true },
            { label: "30 gün sonra (tahmin)", value: v.forecast_30d, fc: true }
        ].filter(p => ok(p.value));
        const max = Math.max(...pts.map(p => p.value)) || 1;
        const min = Math.min(...pts.map(p => p.value));
        const floor = Math.max(0, min - (max - min) * 0.6);
        const cols = pts.map(p => {
            const h = Math.max(6, ((p.value - floor) / (max - floor || 1)) * 100);
            const ch = v.now ? (v.now / p.value - 1) * 100 : null;
            return `<div class="pi-tl-col ${p.now ? "now" : ""} ${p.fc ? "fc" : ""}" title="${esc(T(p.label))}: ${esc(money(p.value))}">
                <small class="pi-tl-val">${money(p.value)}</small>
                <div class="pi-tl-bar"><i style="height:${h}%"></i></div>
                <span>${esc(T(p.label))}</span>
                ${!p.now && !p.fc && ok(ch) ? `<em class="${cls(ch)}">${pct(ch)} ${esc(T("o günden bu yana"))}</em>` : ""}
            </div>`;
        }).join("");
        const hist = (d.value_history || []);
        let histHtml = "";
        if (hist.length >= 2) {
            const w = 560, h = 90;
            const vals = hist.map(x => x.value);
            const hi = Math.max(...vals), lo = Math.min(...vals);
            const xy = hist.map((x, k) => [k / (hist.length - 1) * w, h - 8 - ((x.value - lo) / ((hi - lo) || 1)) * (h - 16)]);
            const path = xy.map((p, k) => `${k ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
            const first = hist[0], last = hist[hist.length - 1];
            histHtml = `
            <div class="pi-hist">
                <h4>${esc(T("Kaydedilen değer geçmişi"))} <small>${esc(shortDate(first.day))} → ${esc(shortDate(last.day))} · ${hist.length} ${esc(T("kayıt"))} · <span class="${cls((last.value / first.value - 1) * 100)}">${pct((last.value / first.value - 1) * 100)}</span></small></h4>
                <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" class="pi-hist-svg" role="img" aria-label="${esc(T("Kaydedilen değer geçmişi"))}">
                    <path d="${path} L${w},${h} L0,${h} Z" class="pi-hist-fill"></path>
                    <path d="${path}" class="pi-hist-line"></path>
                </svg>
            </div>`;
        } else {
            histHtml = `<p class="ma-note">${esc(T("Bu profil her analiz edildiğinde günün değeri kaydedilir; birkaç gün sonra burada gerçek değer grafiği oluşur."))}</p>`;
        }
        return `
        <div class="pi-card">
            <h4>${esc(T("Bu eşyalar zaman içinde ne ederdi?"))} <small>${esc(T("şu anki eşyalarla, geçmiş ortalama fiyatlardan"))}</small></h4>
            <div class="pi-tl">${cols}</div>
            ${histHtml}
        </div>`;
    }

    function moverList(list, empty) {
        if (!list || !list.length) return `<p class="ma-muted pi-empty-sm">${esc(T(empty))}</p>`;
        return `<div class="pi-movers">${list.map(m => `
            <button type="button" class="pi-mover" ${m.in_market ? `data-skin="${esc(m.market_hash_name)}"` : ""}>
                ${img(m, "pi-img pi-img-sm")}
                <span class="pi-mover-name" data-no-i18n>${esc(m.market_hash_name)}${m.count > 1 ? ` ×${m.count}` : ""}</span>
                <span class="pi-mover-num"><b class="${cls(m.impact)}">${m.impact > 0 ? "+" : ""}${money(m.impact)}</b><small class="${cls(m.change)}">${pct(m.change)}</small></span>
            </button>`).join("")}</div>`;
    }

    function signalSplit(pf) {
        const s = pf.signals;
        const total = (s.cheap + s.neutral + s.expensive + s.unknown) || 1;
        const part = (key, label, c) => s[key] > 0 ? `<i class="${c}" style="width:${s[key] / total * 100}%" title="${esc(T(label))}: ${esc(money(s[key]))}"></i>` : "";
        const legend = (key, label, c) => `<span><i class="${c}"></i>${esc(T(label))} <b>${money(s[key])}</b></span>`;
        return `
        <div class="pi-card">
            <h4>${esc(T("Fiyat sinyaline göre envanter"))} <small>${esc(T("değerin ne kadarı ucuz / pahalı bölgede"))}</small></h4>
            <div class="pi-split">${part("cheap", "Ucuz görünüyor", "pi-c-cheap")}${part("neutral", "Nötr", "pi-c-neutral")}${part("expensive", "Pahalı görünüyor", "pi-c-exp")}${part("unknown", "Sinyal yok", "pi-c-unk")}</div>
            <div class="pi-legend">${legend("cheap", "Ucuz görünüyor", "pi-c-cheap")}${legend("neutral", "Nötr", "pi-c-neutral")}${legend("expensive", "Pahalı görünüyor", "pi-c-exp")}${legend("unknown", "Sinyal yok", "pi-c-unk")}</div>
        </div>`;
    }

    function extras(d, pf) {
        const e = pf.extras;
        const rows = [];
        if (e.locked_count) rows.push(`<li><b>${num(e.locked_count)}</b> ${esc(T("eşya takas kilidinde"))} (${money(e.locked_value)})${e.next_unlock ? ` · ${esc(T("ilk açılış"))} ${esc(shortDate(e.next_unlock))}` : ""}</li>`);
        if (e.stattrak_count) rows.push(`<li><b>${num(e.stattrak_count)}</b> StatTrak™ ${esc(T("eşya"))} (${money(e.stattrak_value)})</li>`);
        if (e.stickers) rows.push(`<li>${esc(T("Silahlarda"))} <b>${num(e.stickers)}</b> ${esc(T("çıkartma var (fiyata dahil değil)"))}</li>`);
        if (e.float_known) {
            rows.push(`<li><b>${num(e.float_known)}</b> ${esc(T("eşyanın float değeri biliniyor"))}${e.best_float ? ` · ${esc(T("aralığına göre en iyi float"))}: <span data-no-i18n>${esc(e.best_float.market_hash_name)}</span> (${floatText(e.best_float.float)})` : ""}</li>`);
        }
        const c = pf.concentration;
        rows.push(`<li>${esc(T("Değerin"))} %${dec(c.top1)} ${esc(T("tek bir eşyada"))}; ${esc(T("etkin eşya sayısı"))} <b>${c.effective_items}</b></li>`);
        return `<div class="pi-card"><h4>${esc(T("Öne çıkanlar"))}</h4><ul class="pi-facts">${rows.join("")}</ul></div>`;
    }

    function summaryTab(d, pf) {
        const key = ui.moves;
        return `
        ${timeline(d, pf)}
        <div class="pi-grid2">
            <div class="pi-card">
                <h4>${esc(T("En çok kazandıranlar"))}
                    <span class="pi-toggle"><button type="button" data-moves="7d" class="${key === "7d" ? "active" : ""}">${esc(T("7G"))}</button><button type="button" data-moves="30d" class="${key === "30d" ? "active" : ""}">${esc(T("30G"))}</button></span></h4>
                ${moverList(pf["gainers_" + key], "Yükselen eşya yok.")}
            </div>
            <div class="pi-card">
                <h4>${esc(T("En çok kaybettirenler"))}</h4>
                ${moverList(pf["losers_" + key], "Düşen eşya yok.")}
            </div>
        </div>
        <div class="pi-grid2">
            ${signalSplit(pf)}
            ${extras(d, pf)}
        </div>`;
    }

    // --- Eşyalar tablosu ---
    const SORTS = {
        total: i => i.total || 0, price: i => i.price || 0, share: i => i.total || 0,
        ch24: i => i.change_24h ?? -999, ch7: i => i.change_7d ?? -999, ch30: i => i.change_30d ?? -999,
        fc30: i => i.forecast_30d ?? -999, float: i => i.float ?? 9, name: i => i.market_hash_name,
        count: i => i.count
    };

    function visibleItems(d) {
        let list = d.items;
        if (ui.group === "priced") list = list.filter(i => i.total);
        else if (ui.group === "stattrak") list = list.filter(i => i.variant === "stattrak");
        else if (ui.group === "locked") list = list.filter(i => i.trade_lock);
        else if (ui.group !== "all") list = list.filter(i => i.group === ui.group);
        const q = fold(ui.q.trim());
        if (q) list = list.filter(i => fold(i.market_hash_name + " " + (i.collection || "") + " " + (i.stickers || []).join(" ") + " " + (i.name_tag || "")).includes(q));
        const f = SORTS[ui.sort] || SORTS.total;
        const dir = ui.dir;
        return [...list].sort((a, b) => {
            const x = f(a), y = f(b);
            if (typeof x === "string") return dir * x.localeCompare(y);
            return dir * (x - y);
        });
    }

    function badges(i) {
        const out = [];
        if (i.variant === "stattrak") out.push(`<span class="pi-b pi-b-st">ST™</span>`);
        if (i.variant === "souvenir") out.push(`<span class="pi-b pi-b-sv">SV</span>`);
        if (i.stickers && i.stickers.length) out.push(`<span class="pi-b" title="${esc(i.stickers.join(", "))}">${i.stickers.length} ${esc(L("çıkartma", i.stickers.length === 1 ? "sticker" : "stickers"))}</span>`);
        if (i.charms && i.charms.length) out.push(`<span class="pi-b" title="${esc(i.charms.join(", "))}">${esc(L("süs", "charm"))}</span>`);
        if (i.name_tag) out.push(`<span class="pi-b" title="${esc(T("İsim etiketi"))}: ${esc(i.name_tag)}">“${esc(Array.from(i.name_tag).length > 14 ? Array.from(i.name_tag).slice(0, 13).join("") + "…" : i.name_tag)}”</span>`);
        if (i.trade_lock) out.push(`<span class="pi-b pi-b-lock" title="${esc(T("Takas kilidi"))}">${esc(shortDate(i.trade_lock))}</span>`);
        return out.join("");
    }

    function itemRow(i, total) {
        const share = i.total && total ? (i.total / total * 100) : null;
        const sub = [i.rarity, i.collection].filter(Boolean).join(" · ");
        const floatCell = ok(i.float)
            ? `<span class="pi-float" title="${esc(T("Aşınma aralığındaki yeri: 0 en iyi, 100 en kötü"))}">${floatText(i.float)}<i style="--p:${i.float_rank ?? 50}%"></i></span>`
            : `<span class="ma-muted">—</span>`;
        const reasons = (i.advice && i.advice.reasons || []).map(r => T(REASON[r] || r)).join(", ");
        return `
        <tr ${itemAttrs(i)} ${i.in_market || i.is_case ? 'tabindex="0"' : ""} class="${i.total ? "" : "pi-row-off"}" style="--rarity:${esc(i.rarity_color || "transparent")}">
            <td class="pi-c-name"><div class="pi-item">${img(i, "pi-img pi-img-sm")}
                <div class="pi-item-text"><b data-no-i18n>${esc(i.market_hash_name)}</b>
                <small data-no-i18n>${esc(sub || i.type || "")}</small>
                <small class="ma-m">${[i.count > 1 ? `×${num(i.count)}` : "", i.count > 1 && i.price ? (i.price_approx ? "~" : "") + money(i.price) : "", ok(i.float) ? `Float ${floatText(i.float)}` : ""].filter(Boolean).join(" · ")}</small>
                <span class="pi-badges">${badges(i)}</span></div></div></td>
            <td class="ma-num">${i.count > 1 ? "×" + i.count : "1"}</td>
            <td class="ma-num">${i.price ? (i.price_approx ? "~" : "") + money(i.price) : `<span class="ma-muted">${esc(T(i.marketable ? "fiyat yok" : "satılamaz"))}</span>`}</td>
            <td class="ma-num pi-c-total"><b>${i.total ? money(i.total) : "—"}</b>${i.total ? `<small class="ma-m ma-m-ch ${cls(i.change_7d)}">${esc(T("7G"))} ${pct(i.change_7d)}</small>` : ""}</td>
            <td class="ma-num">${share !== null ? "%" + dec(share.toFixed(share < 1 ? 2 : 1)) : "—"}</td>
            <td class="ma-num ${cls(i.change_24h)}">${pct(i.change_24h)}</td>
            <td class="ma-num ${cls(i.change_7d)}">${pct(i.change_7d)}</td>
            <td class="ma-num ${cls(i.change_30d)}">${pct(i.change_30d)}</td>
            <td class="ma-num ${cls(i.forecast_30d)}">${pct(i.forecast_30d)}</td>
            <td class="ma-liq-${esc(i.liquidity || "none")}">${i.liquidity ? esc(T(LIQ_LABEL[i.liquidity])) : "—"}${ok(i.sell_days) && i.sell_days >= 1 ? `<small class="pi-days">~${i.sell_days < 10 ? i.sell_days : Math.round(i.sell_days)} ${esc(T("gün"))}</small>` : ""}</td>
            <td>${floatCell}</td>
            <td>${i.total ? sig(i.signal) : ""}</td>
            <td title="${esc(reasons)}">${i.total ? act(i.advice && i.advice.action) : ""}</td>
        </tr>`;
    }

    function itemsTab(d) {
        const groups = {};
        d.items.forEach(i => { groups[i.group] = (groups[i.group] || 0) + i.count; });
        const chips = [["all", "Tümü", d.item_count], ["priced", "Fiyatlı", d.priced_count]]
            .concat(Object.keys(groups).sort((a, b) => groups[b] - groups[a]).map(g => [g, GROUP_LABEL[g] || g, groups[g]]));
        if (d.items.some(i => i.variant === "stattrak")) chips.push(["stattrak", "StatTrak™", d.items.filter(i => i.variant === "stattrak").reduce((s, i) => s + i.count, 0)]);
        if (d.items.some(i => i.trade_lock)) chips.push(["locked", "Kilitli", d.items.filter(i => i.trade_lock).reduce((s, i) => s + i.count, 0)]);
        const list = visibleItems(d);
        const th = (key, label, right = true) => `<th data-pisort="${key}" class="${key === "total" ? "pi-c-total" : key === "name" ? "pi-c-name" : ""} ${ui.sort === key ? "sorted" : ""} ${right ? "ma-num" : ""}" data-order="${ui.dir < 0 ? "desc" : "asc"}" scope="col" aria-sort="${ui.sort === key ? (ui.dir < 0 ? "descending" : "ascending") : "none"}"><button type="button" class="ma-th-btn">${esc(T(label))}</button></th>`;
        return `
        <div class="pi-filters">
            <div class="pi-chips">${chips.map(([k, label, n]) => `<button type="button" class="ma-chip ${ui.group === k ? "active" : ""}" data-pigroup="${esc(k)}">${esc(T(label))} <small>${num(n)}</small></button>`).join("")}</div>
            <input type="search" class="pi-search" id="piSearch" placeholder="${esc(T("Eşya, koleksiyon, çıkartma ara..."))}" aria-label="${esc(T("Eşya, koleksiyon, çıkartma ara..."))}" value="${esc(ui.q)}">
        </div>
        <div class="ma-table-wrap pi-table-wrap">
            <table class="ma-table pi-table">
                <thead><tr>
                    ${th("name", "Eşya adı", false)}${th("count", "Adet")}${th("price", "Fiyat")}${th("total", "Toplam")}${th("share", "Pay")}
                    ${th("ch24", "24S")}${th("ch7", "7G")}${th("ch30", "30G")}${th("fc30", "30G tahmin")}
                    <th>${esc(T("Likidite"))}</th>${th("float", "Float", false)}<th>${esc(T("Sinyal"))}</th><th>${esc(T("Öneri"))}</th>
                </tr></thead>
                <tbody>${list.map(i => itemRow(i, d.total_value)).join("") || `<tr><td colspan="13" class="ma-muted">${esc(T("Filtreye uyan eşya yok."))}</td></tr>`}</tbody>
            </table>
        </div>
        <p class="ma-note">${esc(T("Satıra tıklayınca skinin fiyat analizi açılır. Float, Steam veriyorsa gösterilir; çıkartma ve desen fiyata dahil değildir. Gün: elindeki adedin günlük satış hızına göre kabaca satılma süresi."))}${d.has_floats ? "" : " " + esc(T("Bu envanter için Steam float bilgisi vermedi."))}</p>`;
    }

    function breakdownTab(d, pf) {
        const c = pf.concentration;
        return `
        <div class="pi-grid2">
            <div class="pi-card"><h4>${esc(T("Kategori"))}</h4>${bars(pf.by_slot.map(g => g), g => T(GROUP_LABEL[g.key] || g.key))}
                <h4 class="pi-h-gap">${esc(T("Eşya türü"))}</h4>${bars(d.breakdown.map(g => ({ ...g, key: g.group })), g => T(GROUP_LABEL[g.key] || g.key))}</div>
            <div class="pi-card"><h4>${esc(T("Silah"))}</h4>${bars(pf.by_weapon, g => g.key === "rest" ? `${T("Diğerleri")} (${g.n})` : g.key === "other" ? T("Silah değil") : g.key, { raw: true })}</div>
        </div>
        <div class="pi-grid2">
            <div class="pi-card"><h4>${esc(T("Nadirlik"))}</h4>${bars(pf.by_rarity, g => g.key === "rest" ? `${T("Diğerleri")} (${g.n})` : g.key === "other" ? T("Bilinmiyor") : g.key, { raw: true })}</div>
            <div class="pi-card"><h4>${esc(T("Aşınma"))}</h4>${bars(pf.by_wear, g => T(WEAR_LABEL[g.key] || g.key))}
                <h4 class="pi-h-gap">${esc(T("Tür"))}</h4>${bars(pf.by_variant, g => VARIANT_LABEL[g.key] || g.key, { raw: true })}</div>
        </div>
        <div class="pi-grid2">
            <div class="pi-card"><h4>${esc(T("Likidite"))} <small>${esc(T("ne kadar kolay satılır"))}</small></h4>${bars(pf.by_liquidity, g => T(LIQ_LABEL[g.key] || g.key))}</div>
            <div class="pi-card"><h4>${esc(T("Koleksiyon"))}</h4>${bars(pf.by_collection, g => g.key === "rest" ? `${T("Diğerleri")} (${g.n})` : g.key === "other" ? T("Koleksiyonsuz") : g.key, { raw: true })}</div>
        </div>
        <div class="pi-card">
            <h4>${esc(T("Yoğunlaşma"))}</h4>
            <div class="pi-conc">
                <div><span>${esc(T("en büyük eşya"))}</span><b>%${dec(c.top1)}</b></div>
                <div><span>${esc(T("İlk 5 eşya"))}</span><b>%${dec(c.top5)}</b></div>
                <div><span>${esc(T("İlk 10 eşya"))}</span><b>%${dec(c.top10)}</b></div>
                <div><span>${esc(T("etkin eşya sayısı"))}</span><b>${c.effective_items}</b></div>
                <div><span>${esc(T("Çeşitlilik puanı"))}</span><b>${c.diversification}/100</b></div>
            </div>
            <p class="ma-note">${esc(T("Etkin eşya sayısı: değer eşit dağılsaydı kaç eşyaya denk gelirdi. Düşükse envanterin değeri birkaç eşyaya bağlı demektir; o eşyaların fiyatı düşerse toplam da sert düşer."))}</p>
        </div>`;
    }

    function ideaList(list, empty) {
        if (!list || !list.length) return `<p class="ma-muted pi-empty-sm">${esc(T(empty))}</p>`;
        return `<div class="pi-ideas">${list.map(i => `
            <button type="button" class="pi-idea" ${i.in_market ? `data-skin="${esc(i.market_hash_name)}"` : ""}>
                ${img(i, "pi-img pi-img-sm")}
                <span class="pi-idea-text"><b data-no-i18n>${esc(i.market_hash_name)}${i.count > 1 ? ` ×${i.count}` : ""}</b>
                    <small>${i.reasons.map(r => esc(T(REASON[r] || r))).join(" · ")}</small></span>
                <span class="pi-idea-num"><b>${money(i.total)}</b><small class="${cls(i.forecast_30d)}">${esc(T("30G tahmin"))} ${pct(i.forecast_30d)}</small></span>
            </button>`).join("")}</div>`;
    }

    function adviceTab(d, pf) {
        const av = pf.advice_value || {};
        const v = pf.value;
        return `
        <div class="pi-advice-sum">
            <div class="pi-kpi"><span>${esc(T("SATMAYI DÜŞÜN"))}</span><b class="ma-down">${money(av.sell || 0)}</b></div>
            <div class="pi-kpi"><span>${esc(T("TUT"))}</span><b class="ma-up">${money(av.hold || 0)}</b></div>
            <div class="pi-kpi"><span>${esc(T("İZLE"))}</span><b>${money(av.watch || 0)}</b></div>
            <div class="pi-kpi"><span>${esc(T("7 GÜNLÜK TAHMİN"))}</span><b>${money(v.forecast_7d)}</b><small class="${cls(v.forecast_7d_change)}">${pct(v.forecast_7d_change)}</small></div>
        </div>
        <div class="pi-grid2">
            <div class="pi-card pi-card-sell"><h4>${esc(T("Satmayı düşünebileceklerin"))} <small>${esc(T("pahalı bölgede ve/veya düşüş bekleniyor"))}</small></h4>${ideaList(pf.sell_ideas, "Şu an pahalı görünen eşya yok.")}</div>
            <div class="pi-card pi-card-hold"><h4>${esc(T("Tutmaya değer görünenler"))} <small>${esc(T("ucuz bölgede ve/veya yükseliş bekleniyor"))}</small></h4>${ideaList(pf.hold_ideas, "Belirgin fırsat yok.")}</div>
        </div>
        <div class="pi-card"><h4>${esc(T("Dikkat edilmesi gerekenler"))} <small>${esc(T("az işlem gören veya çok oynak"))}</small></h4>${ideaList(pf.watch_ideas, "Dikkat gerektiren eşya yok.")}</div>
        <p class="ma-note">${esc(T("Öneriler yalnızca fiyat geçmişine dayanan basit kurallardır (30/90 günlük ortalamaya göre konum, 30 günlük tahmin, likidite, oynaklık). Yatırım tavsiyesi değildir; float, desen ve çıkartma değeri hesaba katılmaz."))}</p>`;
    }

    // ---------- ana çizim ----------

    function render(d, box, opts = {}) {
        const prof = d.profile || {};
        const pf = d.portfolio || { empty: true };
        const head = `
            <div class="pr-inv-head">
                ${prof.avatar ? `<img class="pr-avatar" src="${esc(prof.avatar)}" alt="">` : ""}
                <div>
                    <h3><span data-no-i18n>${esc(prof.persona || d.steam_id)}</span>
                        ${d.pro ? `<span class="pr-pro-badge">PRO · <span data-no-i18n>${esc(d.pro.name)}</span></span>` : ""}</h3>
                    <small class="ma-muted">${esc(T("Envanter"))} ${ago(d.fetched_at)} ${esc(T("çekildi"))} · <a href="${esc(d.profile_url)}/inventory/" target="_blank" rel="noopener">${esc(T("Steam'de aç"))}</a></small>
                    ${d.stale ? `<small class="pr-stale">${esc(T("Steam şu an yoğun, son kaydedilen sonuç gösteriliyor."))}</small>` : ""}
                </div>
                <button type="button" class="ma-btn-sm" id="prInvRefresh">${esc(T("YENİLE"))}</button>
            </div>`;
        if (pf.empty) {
            box.innerHTML = head + `<div class="ma-empty">${esc(T("Bu envanterde fiyatı bilinen eşya yok."))}</div>`;
            return;
        }
        const tabs = [["summary", "Özet"], ["items", "Eşyalar"], ["breakdown", "Dağılım"], ["advice", "Öneriler"]];
        const body = ui.tab === "items" ? itemsTab(d) : ui.tab === "breakdown" ? breakdownTab(d, pf)
            : ui.tab === "advice" ? adviceTab(d, pf) : summaryTab(d, pf);
        box.innerHTML = `${head}
            ${kpis(d, pf)}
            <div class="pi-tabs" role="tablist">${tabs.map(([k, label]) => `<button type="button" role="tab" aria-selected="${ui.tab === k}" class="pi-tab ${ui.tab === k ? "active" : ""}" data-pitab="${k}" id="piTab-${k}" aria-controls="piBody" tabindex="${ui.tab === k ? 0 : -1}"><span data-no-i18n>${esc(T(label))}</span>${k === "items" ? ` <small>${num(d.unique_count)}</small>` : ""}</button>`).join("")}</div>
            <div class="pi-body" id="piBody" role="tabpanel" aria-labelledby="piTab-${ui.tab}">${body}</div>
            <p class="ma-note">${esc(T("Değer, Skinport'taki güncel satış fiyatlarıyla hesaplanır. Float, Doppler fazı ve çıkartmalar hesaba katılmaz; satılamayan eşyalar (madalya, rozet) toplam değere dahil değildir."))} ${esc(T("Geçmiş değerler, bugünkü eşyaların o tarihlerdeki ortalama fiyatlarıyla hesaplanır (o gün envanterde ne olduğu bilinmez)."))}</p>`;
        if (opts.focusSearch) {
            const s = box.querySelector("#piSearch");
            if (s) { s.focus(); s.setSelectionRange(s.value.length, s.value.length); }
        }
    }

    // Olaylar: kutuya bir kez bağlanır; veri değişince pros.js render'ı yeniden çağırır.
    let bound = null;
    let current = null;
    function bind(box) {
        if (bound === box) return;
        bound = box;
        // Kutu baştan çizilir: klavye odağı ve yana kaydırma aynı yerde kalsın
        const again = selector => {
            const left = box.querySelector(".pi-table-wrap")?.scrollLeft || 0;
            render(current, box);
            const wrap = box.querySelector(".pi-table-wrap");
            if (wrap) wrap.scrollLeft = left;
            box.querySelector(selector)?.focus({ preventScroll: true });
        };
        box.addEventListener("click", event => {
            const tab = event.target.closest("[data-pitab]");
            if (tab) { ui.tab = tab.dataset.pitab; again(`[data-pitab="${ui.tab}"]`); return; }
            const g = event.target.closest("[data-pigroup]");
            if (g) { ui.group = g.dataset.pigroup; again(`[data-pigroup="${CSS.escape(ui.group)}"]`); return; }
            const mv = event.target.closest("[data-moves]");
            if (mv) { ui.moves = mv.dataset.moves; again(`[data-moves="${ui.moves}"]`); return; }
            const th = event.target.closest("[data-pisort]");
            if (th) {
                const key = th.dataset.pisort;
                if (ui.sort === key) ui.dir = -ui.dir;
                else { ui.sort = key; ui.dir = key === "name" || key === "float" ? 1 : -1; }
                again(`[data-pisort="${key}"] button`);
            }
        });
        box.addEventListener("keydown", event => {
            const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
            const on = event.target.closest("[data-pitab]");
            if (on && step) {
                const list = [...box.querySelectorAll("[data-pitab]")];
                event.preventDefault();
                list[(list.indexOf(on) + step + list.length) % list.length].click();
                return;
            }
            const row = event.target.closest("tr[data-skin], tr[data-case]");
            if (row && event.target === row && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); row.click(); }
        });
        let timer = null;
        box.addEventListener("input", event => {
            if (event.target.id !== "piSearch") return;
            ui.q = event.target.value;
            clearTimeout(timer);
            timer = setTimeout(() => render(current, box, { focusSearch: true }), 150);
        });
    }

    window.ProsInventory = {
        render(d, box, opts) {
            if (!d || !box) return;
            if (opts && opts.fresh) Object.assign(ui, { tab: "summary", group: "all", q: "", sort: "total", dir: -1 });
            current = d;
            bind(box);
            render(d, box, opts);
        }
    };
})();
