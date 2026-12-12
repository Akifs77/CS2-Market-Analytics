/* =========================================================
   SKINPULSE - "BU TAHMİN NEYE DAYANIYOR?" PANELİ
   ---------------------------------------------------------
   Sunucunun tahmin yanıtındaki "explanation" alanını gösterir:
   etkenler ve ağırlıkları, güven puanı, yaklaşan olaylar
   (Major, kasa, güncelleme, Steam indirimi), skinin geçmiş
   olaylardaki tepkisi ve ayrıntılı dayanak.
   Metinler sunucudan seçili dilde gelir (lang=tr|en), bu yüzden
   panel data-no-i18n ile otomatik çeviriden muaf tutulur.
   Kullanım: ForecastExplain.render(elementOrId, explanation)
========================================================= */

(function () {
    "use strict";

    const LABELS = {
        tr: {
            title: "Bu tahmin neye dayanıyor?",
            conf: "Güven",
            expected: "Beklenen fiyat",
            trend: "Trend / model etkisi",
            events: "Olay etkisi",
            drivers: "Tahmini oluşturan etkenler",
            factor: "Etken", effect: "Etki", weight: "Ağırlık",
            confHow: "Güven puanı nasıl hesaplandı?",
            upcoming: "Tahmine katılan olaylar",
            nextOnly: "Yakındaki olaylar (bu tahminin süresi dışında)",
            noEvents: "Bu tahminin süresi içinde takvimde olay yok.",
            ongoing: "sürüyor", inDays: "{n} gün sonra", started: "başladı",
            history: "Bu skin geçmiş olaylarda ne yaptı?",
            historyNote: "Olay penceresindeki fiyat değişimi, skinin normal eğilimi çıkarılarak. Uç değerler ±%12 ile sınırlı.",
            times: "{n} olay", avg: "ortalama",
            basis: "Ayrıntılı dayanak",
            src: { measured: "skinin geçmişinden ölçüldü", blend: "ölçüm + genel eğilim", prior: "genel eğilim (varsayım)", model: "model", uncertainty: "sadece aralığı genişletir" },
            widen: "Olaylar yüzünden aralık %{n} genişletildi.",
            quick: "Hızlı tahmin (Skinport satış özetlerinden)",
            approx: "tarih yaklaşık",
            category: "Skin türü"
        },
        en: {
            title: "What is this forecast based on?",
            conf: "Confidence",
            expected: "Expected price",
            trend: "Trend / model effect",
            events: "Event effect",
            drivers: "Factors behind the forecast",
            factor: "Factor", effect: "Effect", weight: "Weight",
            confHow: "How was the confidence score calculated?",
            upcoming: "Events included in the forecast",
            nextOnly: "Nearby events (outside this forecast's horizon)",
            noEvents: "No calendar events within this forecast's horizon.",
            ongoing: "ongoing", inDays: "in {n} days", started: "started",
            history: "How did this skin react to past events?",
            historyNote: "Price change in the event window minus the skin's normal trend. Extremes capped at ±12%.",
            times: "{n} events", avg: "average",
            basis: "Detailed basis",
            src: { measured: "measured from this skin's history", blend: "measurement + general trend", prior: "general trend (assumption)", model: "model", uncertainty: "only widens the range" },
            widen: "The range was widened by {n}% because of events.",
            quick: "Quick forecast (from Skinport sales summaries)",
            approx: "approximate date",
            category: "Item type"
        }
    };

    const TYPE_ICON = { major: "M", case: "K", update: "G", sale: "S", market: "!" };

    function esc(value) {
        return String(value === null || value === undefined ? "" : value)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    function pct(v) {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
        const n = Number(v);
        return `${n > 0 ? "+" : ""}${n.toFixed(Math.abs(n) < 10 ? 1 : 0)}%`;
    }

    function cls(v) {
        const n = Number(v);
        if (!Number.isFinite(n) || Math.abs(n) < 0.05) return "fx-flat";
        return n > 0 ? "fx-up" : "fx-down";
    }

    function money(v) {
        if (v === null || v === undefined) return "—";
        if (typeof window.formatPrice === "function") {
            try { return window.formatPrice(v); } catch (e) { /* aşağıya düş */ }
        }
        return "$" + Number(v).toFixed(2);
    }

    function fill(text, n) { return String(text).replace("{n}", n); }

    function eventWhen(e, L) {
        if (e.ongoing) return `<span class="fx-tag fx-tag-live">${esc(L.ongoing)}</span>`;
        if (e.in_days < 0) return `<span class="fx-tag">${esc(L.started)}</span>`;
        return `<span class="fx-tag">${esc(fill(L.inDays, e.in_days))}</span>`;
    }

    function dateRange(e) {
        return e.end && e.end !== e.date ? `${e.date} – ${e.end}` : e.date;
    }

    function render(target, ex) {
        const el = typeof target === "string" ? document.getElementById(target) : target;
        if (!el) return;
        if (!ex) { el.innerHTML = ""; el.hidden = true; return; }
        el.hidden = false;
        const L = LABELS[ex.lang === "en" ? "en" : "tr"];
        const conf = ex.confidence || {};

        const drivers = (ex.drivers || []).map(d => `
            <tr>
                <td><b>${esc(d.name)}</b>${d.type ? ` <span class="fx-type fx-type-${esc(d.type)}">${esc(TYPE_ICON[d.type] || "•")}</span>` : ""}
                    <small>${esc(d.note || "")}</small>
                    <small class="fx-src">${esc(L.src[d.source] || d.source || "")}</small></td>
                <td class="fx-num ${cls(d.effect_percent)}">${pct(d.effect_percent)}</td>
                <td class="fx-weight"><div class="fx-bar"><i style="width:${Math.max(2, Math.min(100, Number(d.share_percent) || 0))}%"></i></div><span>${ex.lang === "en" ? Number(d.share_percent || 0).toFixed(0) + "%" : "%" + Number(d.share_percent || 0).toFixed(0)}</span></td>
            </tr>`).join("");

        const parts = (conf.parts || []).map(p => `
            <li><span>${esc(p.name)}</span>
                <div class="fx-bar fx-bar-sm"><i style="width:${p.max ? Math.round(p.points / p.max * 100) : 0}%"></i></div>
                <b>${Number(p.points).toFixed(0)}/${p.max}</b>
                <small>${esc(p.note || "")}</small></li>`).join("");

        const upcoming = ex.events_upcoming || [];
        let eventsHtml;
        if (upcoming.length) {
            eventsHtml = `<ul class="fx-events">${upcoming.map(e => `
                <li><span class="fx-type fx-type-${esc(e.type)}">${esc(TYPE_ICON[e.type] || "•")}</span>
                    <div><b>${esc(e.title)}</b> ${eventWhen(e, L)}
                        <small>${esc(e.type_label)} · ${esc(dateRange(e))}${e.approx ? " · " + esc(L.approx) : ""}</small>
                        ${e.reason ? `<small>${esc(e.reason)}</small>` : ""}</div>
                    <span class="fx-num ${cls(e.type === "update" ? 0 : e.applied_percent)}">${e.type === "update" ? "±" : pct(e.applied_percent)}</span></li>`).join("")}</ul>`;
        } else {
            const next = (ex.events_next || []).filter(e => !e.ongoing);
            eventsHtml = `<p class="fx-muted">${esc(L.noEvents)}</p>` + (next.length ? `
                <small class="fx-muted">${esc(L.nextOnly)}:</small>
                <ul class="fx-events fx-events-sm">${next.map(e => `
                    <li><span class="fx-type fx-type-${esc(e.type)}">${esc(TYPE_ICON[e.type] || "•")}</span>
                        <div><b>${esc(e.title)}</b> ${eventWhen(e, L)}<small>${esc(e.type_label)} · ${esc(dateRange(e))}</small></div></li>`).join("")}</ul>` : "");
        }
        if (ex.band_widening_percent > 0) {
            eventsHtml += `<small class="fx-muted">${esc(fill(L.widen, Number(ex.band_widening_percent).toFixed(0)))}</small>`;
        }

        const hist = ex.event_history || [];
        const histHtml = hist.length ? `
            <h4>${esc(L.history)}</h4>
            <table class="fx-table fx-hist"><tbody>${hist.map(h => `
                <tr><td><span class="fx-type fx-type-${esc(h.type)}">${esc(TYPE_ICON[h.type] || "•")}</span> ${esc(h.type_label)}
                        <small>${esc(fill(L.times, h.n))} · ${h.examples.map(x => `${esc(x.title)} ${pct(x.percent)}`).join(" · ")}</small></td>
                    <td class="fx-num ${cls(h.avg_percent)}">${esc(L.avg)} ${pct(h.avg_percent)}</td></tr>`).join("")}
            </tbody></table>
            <small class="fx-muted">${esc(L.historyNote)}</small>` : "";

        el.innerHTML = `
            <div class="fx-panel" data-no-i18n>
                <div class="fx-head">
                    <div>
                        <h3>${esc(L.title)}</h3>
                        ${ex.quick ? `<small class="fx-muted">${esc(L.quick)}</small>` : ""}
                    </div>
                    <div class="fx-conf fx-conf-${esc(conf.key || "low")}" title="${esc(L.confHow)}">
                        <b>${esc(conf.score)}</b><span>/100</span>
                        <small>${esc(L.conf)}: ${esc(conf.label || "")}</small>
                    </div>
                </div>
                <p class="fx-summary">${esc(ex.summary || "")}</p>
                <div class="fx-split">
                    <div><span>${esc(L.expected)}</span><b>${money(ex.expected_price)}</b><small class="${cls(ex.expected_change_percent)}">${pct(ex.expected_change_percent)}</small></div>
                    <div><span>${esc(L.trend)}</span><b class="${cls(ex.base_change_percent)}">${pct(ex.base_change_percent)}</b></div>
                    <div><span>${esc(L.events)}</span><b class="${cls(ex.event_change_percent)}">${pct(ex.event_change_percent)}</b></div>
                    ${ex.category ? `<div><span>${esc(L.category)}</span><b class="fx-cat">${esc(ex.category.label)}</b></div>` : ""}
                </div>

                <h4>${esc(L.drivers)}</h4>
                <table class="fx-table">
                    <thead><tr><th>${esc(L.factor)}</th><th>${esc(L.effect)}</th><th>${esc(L.weight)}</th></tr></thead>
                    <tbody>${drivers}</tbody>
                </table>

                <div class="fx-cols">
                    <div>
                        <h4>${esc(L.upcoming)}</h4>
                        ${eventsHtml}
                    </div>
                    <div>
                        <h4>${esc(L.confHow)}</h4>
                        <ul class="fx-parts">${parts}</ul>
                    </div>
                </div>

                ${histHtml}

                <details class="fx-basis">
                    <summary>${esc(L.basis)}</summary>
                    <ul>${(ex.basis || []).map(b => `<li>${esc(b)}</li>`).join("")}</ul>
                </details>
                ${(ex.caveats || []).length ? `<ul class="fx-caveats">${ex.caveats.map(c => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
            </div>`;
    }

    function lang() {
        return (window.I18N && window.I18N.lang === "en") ? "en" : "tr";
    }

    window.ForecastExplain = { render, lang };
})();
