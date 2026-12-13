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
            category: "Skin türü",
            scen: "Senaryolar (%90 aralık)", scenDays: "Süre", scenLow: "Kötü", scenExp: "Olası", scenHigh: "İyi",
            scenNote: "Kötü ve iyi senaryo aralığın uçlarıdır: fiyatın 10 seferden 9'unda bu ikisinin arasında kalması beklenir.",
            days: "{n} gün",
            why: "Model neden bunu söylüyor?",
            record: "Geçmiş karnesi",
            accMape: "Ortalama sapma", accNaive: "Sabit fiyat sapması", accDir: "Yön doğruluğu", accWin: "Sabit fiyatı geçtiği gün", accBand: "Aralık isabeti",
            accTest: "{n} test günü, her biri sadece o güne kadarki veriyle", accBandNote: "eski test günlerinden kurulan aralık yeni günlerde denendi",
            recMade: "Tahmin günü", recThen: "O gün fiyat", recPred: "Tahmin", recAct: "Gerçekleşen", recErr: "Sapma", recDir: "Yön",
            recNote: "Bu model geçmişte aynı süre için bu tahminleri verdi; sonra gerçek fiyatla karşılaştırıldı.",
            board: "Denenen tüm modeller", bModel: "Model", bMape: "Ort. sapma", bDir: "Yön", bWin: "Sabit fiyatı geçme",
            chosen: "seçildi",
            data: "Kullanılan veri", dSource: "Kaynak", dRange: "Tarih aralığı", dDays: "Kayıtlı gün", dUsed: "Modelde kullanılan",
            dFilled: "Son 1 yılda doldurulan gün", dLiq: "Likidite (30 gün)", dAge: "Son veri", dAgeVal: "{n} gün önce", dToday: "bugün",
            dSales: "günde ~{n} satış", dUsedVal: "son {n} gün",
            risks: "Dikkat edilmesi gerekenler"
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
            category: "Item type",
            scen: "Scenarios (90% range)", scenDays: "Horizon", scenLow: "Bad", scenExp: "Likely", scenHigh: "Good",
            scenNote: "Bad and good cases are the ends of the range: the price should stay between them 9 times out of 10.",
            days: "{n} days",
            why: "Why does the model say this?",
            record: "Track record",
            accMape: "Average miss", accNaive: "Constant-price miss", accDir: "Direction accuracy", accWin: "Beat constant price", accBand: "Range hit rate",
            accTest: "{n} test days, each using only data up to that day", accBandNote: "range built on older test days, checked on newer ones",
            recMade: "Made on", recThen: "Price then", recPred: "Forecast", recAct: "Actual", recErr: "Miss", recDir: "Direction",
            recNote: "Forecasts this model made in the past for the same horizon, compared with the real price afterwards.",
            board: "All models tried", bModel: "Model", bMape: "Avg. miss", bDir: "Direction", bWin: "Beat constant price",
            chosen: "chosen",
            data: "Data used", dSource: "Source", dRange: "Date range", dDays: "Recorded days", dUsed: "Used by the models",
            dFilled: "Filled days (last year)", dLiq: "Liquidity (30 days)", dAge: "Latest data", dAgeVal: "{n} days ago", dToday: "today",
            dSales: "~{n} sales/day", dUsedVal: "last {n} days",
            risks: "Things to watch"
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

    function pctPlain(v, en, digits) {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
        const n = Number(v).toFixed(digits || 0);
        return en ? n + "%" : "%" + n;
    }

    function detailSections(ex, L) {
        const en = ex.lang === "en";
        let html = "";

        const sc = ex.scenarios || [];
        if (sc.length) {
            html += `<h4>${esc(L.scen)}</h4>
                <table class="fx-table fx-scen">
                    <thead><tr><th>${esc(L.scenDays)}</th><th>${esc(L.scenLow)}</th><th>${esc(L.scenExp)}</th><th>${esc(L.scenHigh)}</th></tr></thead>
                    <tbody>${sc.map(r => `<tr>
                        <td><b>${esc(fill(L.days, r.days))}</b><small>${esc(r.date)}</small></td>
                        <td class="fx-num">${money(r.low)}<small class="${cls(r.low_percent)}">${pct(r.low_percent)}</small></td>
                        <td class="fx-num">${money(r.expected)}<small class="${cls(r.expected_percent)}">${pct(r.expected_percent)}</small></td>
                        <td class="fx-num">${money(r.high)}<small class="${cls(r.high_percent)}">${pct(r.high_percent)}</small></td>
                    </tr>`).join("")}</tbody>
                </table>
                <small class="fx-muted">${esc(L.scenNote)}</small>`;
        }

        const why = ex.model_why || [];
        if (why.length) {
            html += `<h4>${esc(L.why)}</h4><ul class="fx-why">${why.map(w => `<li>${esc(w)}</li>`).join("")}</ul>`;
        }

        const acc = ex.accuracy;
        const rec = ex.track_record || [];
        if (acc) {
            const band = acc.band || null;
            const chips = [
                [L.accMape, acc.mape_percent !== null && acc.mape_percent !== undefined ? pctPlain(acc.mape_percent, en, 1) : "—", ""],
                [L.accNaive, acc.naive_mape_percent !== null && acc.naive_mape_percent !== undefined ? pctPlain(acc.naive_mape_percent, en, 1) : "—", ""],
                [L.accDir, pctPlain(acc.direction_percent, en), ""],
                [L.accWin, pctPlain(acc.win_rate_percent, en), ""],
                [L.accBand, band ? pctPlain(band.coverage_percent, en) + (en ? " (target 90%)" : " (hedef %90)") : "—", band ? L.accBandNote : ""]
            ];
            html += `<h4>${esc(L.record)}</h4>
                <div class="fx-acc">${chips.map(c => `<div><span>${esc(c[0])}</span><b>${esc(c[1])}</b>${c[2] ? `<small>${esc(c[2])}</small>` : ""}</div>`).join("")}</div>
                <small class="fx-muted">${esc(fill(L.accTest, acc.test_points))} · ${esc(acc.test_start || "")} – ${esc(acc.test_end || "")}</small>`;
        }
        if (rec.length) {
            html += `<div class="fx-scroll"><table class="fx-table fx-rec">
                <thead><tr><th>${esc(L.recMade)}</th><th>${esc(L.recThen)}</th><th>${esc(L.recPred)}</th><th>${esc(L.recAct)}</th><th>${esc(L.recErr)}</th><th>${esc(L.recDir)}</th></tr></thead>
                <tbody>${rec.map(r => `<tr>
                    <td>${esc(r.made_on)}<small>→ ${esc(r.target_date)}</small></td>
                    <td class="fx-num">${money(r.price_then)}</td>
                    <td class="fx-num">${money(r.predicted)}</td>
                    <td class="fx-num">${money(r.actual)}</td>
                    <td class="fx-num ${Math.abs(Number(r.error_percent)) <= 5 ? "fx-up" : (Math.abs(Number(r.error_percent)) >= 15 ? "fx-down" : "")}">${pct(r.error_percent)}</td>
                    <td class="fx-num">${r.direction_hit === null || r.direction_hit === undefined ? "—" : (r.direction_hit ? '<span class="fx-up">✓</span>' : '<span class="fx-down">✗</span>')}</td>
                </tr>`).join("")}</tbody></table></div>
                <small class="fx-muted">${esc(L.recNote)}</small>`;
        }

        const board = ex.model_board || [];
        if (board.length) {
            html += `<details class="fx-basis fx-board"><summary>${esc(L.board)} (${board.length})</summary>
                <div class="fx-scroll"><table class="fx-table">
                <thead><tr><th>${esc(L.bModel)}</th><th>${esc(L.bMape)}</th><th>${esc(L.bDir)}</th><th>${esc(L.bWin)}</th></tr></thead>
                <tbody>${board.map(b => `<tr class="${b.chosen ? "fx-chosen" : ""}">
                    <td>${esc(b.name)}${b.chosen ? ` <span class="fx-tag fx-tag-live">${esc(L.chosen)}</span>` : ""}</td>
                    <td class="fx-num">${pctPlain(b.mape_percent, en, 1)}</td>
                    <td class="fx-num">${pctPlain(b.direction_percent, en)}</td>
                    <td class="fx-num">${pctPlain(b.win_rate_percent, en)}</td>
                </tr>`).join("")}</tbody></table></div></details>`;
        }

        const d = ex.data_info;
        if (d) {
            const src = (d.sources || []).map(x => `${x.label} (${fill(L.days, x.days)})`).join(" + ");
            const rows = [
                [L.dSource, src || "—"],
                [L.dRange, `${d.first_date} – ${d.last_date}`],
                [L.dDays, `${d.recorded_days} / ${d.calendar_days}`],
                [L.dUsed, d.used_days ? fill(L.dUsedVal, d.used_days) : "—"],
                [L.dFilled, d.filled_percent_last_year === null || d.filled_percent_last_year === undefined ? "—" : pctPlain(d.filled_percent_last_year, en)],
                [L.dLiq, (d.liquidity ? d.liquidity.label : "—") + (d.avg_daily_sales_30d !== null && d.avg_daily_sales_30d !== undefined ? " · " + fill(L.dSales, d.avg_daily_sales_30d) : "")],
                [L.dAge, d.age_days > 0 ? fill(L.dAgeVal, d.age_days) : L.dToday]
            ];
            html += `<h4>${esc(L.data)}</h4><dl class="fx-data">${rows.map(r => `<dt>${esc(r[0])}</dt><dd>${esc(r[1])}</dd>`).join("")}</dl>`;
        }

        const risks = ex.risks || [];
        if (risks.length) {
            html += `<h4>${esc(L.risks)}</h4><ul class="fx-risks">${risks.map(r => `<li>${esc(r)}</li>`).join("")}</ul>`;
        }
        return html;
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

                ${detailSections(ex, L)}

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
