/* =========================================================
   SKINPULSE - KASA AÇMA SİMÜLATÖRÜ (kasa-ac.js)
   market.html "Kasa aç" sekmesi. Zar tablosu GET /cases/drops'tan
   gelir (server/cases.py drop_table: Valve oranları + güncel fiyat);
   açılışlar tarayıcıda çekilir, hiçbir şey sunucuya yazılmaz.
========================================================= */
(function () {
    "use strict";
    const panel = document.getElementById("caseOpenPanel");
    if (!panel || !window.SkinAra || typeof API_URL === "undefined") return;

    const { L, esc, safeImg, money, en } = window.SkinAra;
    const $ = (id) => document.getElementById(id);
    const STORE = "cs2CaseSim";
    const STEAM_CUT = 1.15;
    const CROWD = 1000;
    const COLOR = { "Mil-Spec Grade": "#4b69ff", Restricted: "#8847ff", Classified: "#d32ce6", Covert: "#eb4b4b", rare: "#e4ae39" };
    const LABEL = { "Mil-Spec Grade": "Mil-Spec", Restricted: "Restricted", Classified: "Classified", Covert: "Covert", rare: L("Bıçak / eldiven", "Knife / gloves") };
    const num = (v) => Number(v).toLocaleString(en() ? "en-US" : "tr-TR");
    const percent = (v) => L(`%${num(Math.round(v))}`, `${num(Math.round(v))}%`);
    const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let table = null;        // seçili kasanın sonuçları: { cost, outcomes[], cumulative }
    let session = null;
    let chart = null;
    let spinning = null;     // dönen makaranın bitirme işlevi
    let crowdN = 50;
    let loadSeq = 0;

    /* ---------- zar ---------- */

    function prepare(data) {
        const outcomes = [];
        data.tiers.forEach((tier) => {
            tier.items.forEach((item) => item.options.forEach(([share, price, wear, name, stattrak]) => {
                const p = (tier.odds / tier.items.length) * share;
                if (p > 0) outcomes.push({ p, price, wear, open: name, stattrak: Boolean(stattrak), name: item.name, image: safeImg(item.image), tier: tier.tier });
            }));
        });
        const total = outcomes.reduce((a, o) => a + o.p, 0);
        const cumulative = new Float64Array(outcomes.length);
        let sum = 0;
        outcomes.forEach((o, i) => { sum += o.p / total; cumulative[i] = sum; });
        cumulative[outcomes.length - 1] = 1;
        return { ...data, outcomes, cumulative };
    }
    function draw() {
        const c = table.cumulative, r = Math.random();
        let lo = 0, hi = c.length - 1;
        while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (c[mid] > r) hi = mid; else lo = mid + 1;
        }
        return table.outcomes[lo];
    }
    const cut = () => ($("kaFee").checked ? STEAM_CUT : 1);
    const worth = (o) => o.price / cut();

    function fresh() {
        session = { n: 0, gross: 0, tiers: {}, best: [], line: [0], step: 1 };
    }
    function record(o) {
        session.n += 1;
        session.gross += o.price;
        session.tiers[o.tier] = (session.tiers[o.tier] || 0) + 1;
        if (session.best.length < 6 || o.price > session.best[session.best.length - 1].price) {
            session.best.push(o);
            session.best.sort((a, b) => b.price - a.price);
            session.best.length = Math.min(session.best.length, 6);
        }
        // Çizgi en çok ~400 nokta: uzadıkça her ikinci nokta atılır. Brüt değer saklanır, kesinti çizimde düşer.
        if (session.n % session.step === 0) {
            session.line.push(session.gross);
            if (session.line.length > 400) {
                session.line = session.line.filter((_, i) => i % 2 === 0);
                session.step *= 2;
            }
        }
    }

    /* ---------- makara ---------- */

    const TILES = 46, STOP = 40;

    function tile(o) {
        return `<span class="ka-tile" style="--rc:${COLOR[o.tier]}">${o.image ? `<img src="${esc(o.image)}" alt="">` : ""}<small>${esc(o.name.split("|").pop().trim())}</small></span>`;
    }
    function idleReel() {
        const strip = $("kaStrip");
        strip.style.transition = "none";
        strip.style.transform = "none";
        // Bekleyen makara kasanın içini gösterir: ucuzdan pahalıya her nadirlikten.
        const seen = new Map();
        table.outcomes.forEach((o) => { if (!seen.has(o.name)) seen.set(o.name, o); });
        strip.innerHTML = [...seen.values()].slice(0, 24).map(tile).join("");
    }
    // Toplu açılışta makara dönmez, en iyi çıkanı ortada gösterir.
    function showStill(result) {
        const strip = $("kaStrip");
        strip.style.setProperty("transition", "none", "important");
        strip.innerHTML = Array.from({ length: 21 }, (_, i) => tile(i === 10 ? result : draw())).join("");
        const target = strip.children[10];
        target.classList.add("won");
        strip.style.transform = `translateX(${$("kaReel").clientWidth / 2 - target.offsetLeft - target.offsetWidth / 2}px)`;
    }
    function spin(result) {
        const reel = $("kaReel"), strip = $("kaStrip");
        if (calm() || !reel.offsetWidth) return Promise.resolve();
        const tiles = Array.from({ length: TILES }, (_, i) => (i === STOP ? result : draw()));
        strip.style.transition = "none";
        strip.style.transform = "translateX(0)";
        strip.innerHTML = tiles.map(tile).join("");
        const target = strip.children[STOP];
        const inside = (Math.random() * 0.7 + 0.15) * target.offsetWidth;
        const x = target.offsetLeft + inside - reel.clientWidth / 2;
        strip.getBoundingClientRect();
        strip.style.setProperty("transition", "transform 4.2s cubic-bezier(.08,.62,.12,1)", "important");
        strip.style.transform = `translateX(${-x}px)`;
        return new Promise((resolve) => {
            const timer = setTimeout(done, 4300);
            function done() {
                clearTimeout(timer);
                strip.style.setProperty("transition", "none", "important");
                target.classList.add("won");
                spinning = null;
                resolve();
            }
            spinning = done;       // makaraya ya da düğmeye basınca beklemeden biter
        });
    }

    /* ---------- açma ---------- */

    async function open(n) {
        if (!table) return;
        if (spinning) { spinning(); return; }
        const one = n === 1;
        let last = null, top = null;
        const mine = table;
        if (one) {
            last = draw();
            $("kaLast").textContent = "";
            await spin(last);
            if (table !== mine) return;      // dönerken kasa değişti
            record(last);
            top = last;
        } else {
            for (let i = 0; i < n; i++) {
                last = draw();
                record(last);
                if (!top || last.price > top.price) top = last;
            }
            showStill(top);
        }
        const gain = worth(top) - table.cost;
        $("kaLast").innerHTML = one
            ? `<b>${label(top)}</b> ${money(worth(top))} <span class="${gain >= 0 ? "ma-up" : "ma-down"}">${gain >= 0 ? "+" : "−"}${money(Math.abs(gain))}</span>`
            : L(`${num(n)} kasa açıldı. En iyisi: <b>${label(top)}</b> ${money(worth(top))}`, `${num(n)} cases opened. Best one: <b>${label(top)}</b> ${money(worth(top))}`);
        renderSession();
    }
    function label(o) {
        return `${o.stattrak ? "StatTrak™ " : ""}${esc(o.name)}${o.wear ? ` ${esc(o.wear)}` : ""}`;
    }

    /* ---------- sonuç ---------- */

    function renderSession() {
        $("kaResult").hidden = !session.n;
        if (!session.n) return;
        const spent = session.n * table.cost, back = session.gross / cut(), net = back - spent;
        const cell = (name, value, cls) => `<div><dt>${name}</dt><dd class="${cls || ""}">${value}</dd></div>`;
        $("kaTotals").innerHTML = cell(L("Açılan kasa", "Cases opened"), num(session.n))
            + cell(L("Harcanan", "Spent"), money(spent)) + cell(L("Çıkanların değeri", "Value of drops"), money(back))
            + cell(net >= 0 ? L("Kâr", "Profit") : L("Zarar", "Loss"), money(Math.abs(net)), net >= 0 ? "ma-up" : "ma-down")
            + cell(L("Geri dönen", "Returned"), percent(back / spent * 100));

        $("kaBest").innerHTML = `<ol class="ka-best">${session.best.map((o) => `<li>
            ${o.image ? `<img src="${esc(o.image)}" alt="" loading="lazy">` : "<span></span>"}
            <button type="button" ${o.open ? `data-open="${esc(o.open)}"` : "disabled"} style="--rc:${COLOR[o.tier]}">${label(o)}</button>
            <b>${money(worth(o))}</b></li>`).join("")}</ol>`;

        $("kaLuck").innerHTML = `<table class="sp-table"><thead><tr><th>${L("Nadirlik", "Rarity")}</th><th>${L("Çıkan", "You got")}</th><th>${L("Beklenen", "Expected")}</th></tr></thead><tbody>${
            table.tiers.map((t) => {
                const expected = session.n * t.odds;
                return `<tr><th><span class="ka-dot" style="--rc:${COLOR[t.tier]}"></span>${LABEL[t.tier]}</th><td>${num(session.tiers[t.tier] || 0)}</td><td>${expected.toLocaleString(en() ? "en-US" : "tr-TR", { maximumFractionDigits: expected < 10 ? 1 : 0 })}</td></tr>`;
            }).join("")}</tbody></table>`;
        drawChart();
    }

    function drawChart() {
        if (typeof Chart === "undefined") { $("kaChart").parentElement.hidden = true; return; }
        const css = getComputedStyle(document.documentElement);
        const token = (n) => css.getPropertyValue(n).trim();
        const xs = session.line.map((_, i) => i * session.step);
        const net = session.line.map((g, i) => g / cut() - xs[i] * table.cost);
        if (xs[xs.length - 1] !== session.n) { xs.push(session.n); net.push(session.gross / cut() - session.n * table.cost); }
        const average = xs.map((n) => n * (table.expected_value / cut() - table.cost));
        const data = {
            labels: xs,
            datasets: [
                { label: L("Senin bakiyen", "Your balance"), data: net, borderColor: token("--t-yellow") || "#f5c518", borderWidth: 2, pointRadius: 0, tension: 0 },
                { label: L("Ortalama gidiş", "Average path"), data: average, borderColor: token("--t-muted"), borderWidth: 1, borderDash: [4, 4], pointRadius: 0 },
            ],
        };
        if (chart) { chart.data = data; chart.update("none"); return; }
        chart = new Chart($("kaChart"), {
            type: "line", data,
            options: {
                animation: false, responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: { labels: { color: token("--t-muted"), boxWidth: 14, boxHeight: 1 } },
                    tooltip: { callbacks: { title: (i) => L(`${i[0].label}. kasa`, `Case ${i[0].label}`), label: (i) => `${i.dataset.label}: ${i.raw < 0 ? "−" : ""}${money(Math.abs(i.raw))}` } },
                },
                scales: {
                    x: { grid: { display: false }, ticks: { color: token("--t-muted"), maxTicksLimit: 8 } },
                    y: { grid: { color: token("--t-border") }, ticks: { color: token("--t-muted"), callback: (v) => (v < 0 ? "−" : "") + money(Math.abs(v)) } },
                },
            },
        });
    }

    /* ---------- 1.000 kişi ---------- */

    function renderCrowd() {
        if (!table?.ready) return;
        const cost = crowdN * table.cost, results = new Float64Array(CROWD);
        let knife = 0;
        for (let i = 0; i < CROWD; i++) {
            let sum = 0, got = false;
            for (let j = 0; j < crowdN; j++) {
                const o = draw();
                sum += o.price;
                if (o.tier === "rare") got = true;
            }
            results[i] = sum / cut() - cost;
            if (got) knife += 1;
        }
        results.sort();
        const won = results.reduce((a, v) => a + (v >= 0 ? 1 : 0), 0);
        const middle = results[CROWD / 2];
        const side = (v) => (v >= 0 ? L(`${money(v)} kârda`, `${money(v)} up`) : L(`${money(-v)} zararda`, `${money(-v)} down`));
        $("kaCrowdText").innerHTML = L(
            `Her biri ${num(crowdN)} kasa için ${money(cost)} harcadı. <b>${num(won)} kişi kâr etti.</b> Ortadaki kişi ${side(middle)}. Bıçak ya da eldiven çıkaran: ${num(knife)} kişi.`,
            `Each spent ${money(cost)} on ${num(crowdN)} cases. <b>${num(won)} made a profit.</b> The person in the middle is ${side(middle)}. ${num(knife)} got a knife or gloves.`);

        // Her çubuk harcanan paranın geri dönen payı: %0-20, 20-40, ... , 200 ve üstü
        const edges = [0, 20, 40, 60, 80, 100, 150, 200, Infinity];
        const counts = new Array(edges.length - 1).fill(0);
        results.forEach((net) => { const back = (net + cost) / cost * 100; counts[edges.findIndex((e, i) => back < edges[i + 1])] += 1; });
        const max = Math.max(...counts);
        $("kaHist").innerHTML = counts.map((c, i) => `<div class="${edges[i] >= 100 ? "win" : ""}">
            <b>${num(c)}</b><i style="height:${(c / max * 100).toFixed(1)}%"></i><small>${edges[i + 1] === Infinity ? `${edges[i]}+` : `${edges[i]}<span>–${edges[i + 1]}</span>`}</small></div>`).join("");
        $("kaHist").setAttribute("role", "img");
        $("kaHist").setAttribute("aria-label", L("Harcanan paranın ne kadarı geri döndü, kişi sayısıyla", "How much of the money came back, by number of people"));
    }

    /* ---------- kasa seçimi ---------- */

    async function getJSON(path) {
        const res = await fetch(API_URL + path);
        if (!res.ok) throw new Error(res.status);
        return res.json();
    }
    function busy(on) { panel.querySelectorAll("#kaActions button, #kaCrowdN button").forEach((b) => { b.disabled = on; }); }
    function message(html) { $("kaCost").innerHTML = html; }

    async function choose(name) {
        const my = ++loadSeq;
        table = null;
        if (spinning) spinning();
        busy(true);
        $("kaLast").textContent = "";
        message(L("Yükleniyor…", "Loading…"));
        fresh();
        renderSession();
        try {
            const data = await getJSON(`/cases/drops?name=${encodeURIComponent(name)}`);
            if (my !== loadSeq) return;
            $("kaCrowd").hidden = !data.ready;
            if (!data.ready) {
                $("kaStrip").innerHTML = "";
                message(L("Bu kasadaki skinlerin çoğunun fiyatı yok, başka bir kasa seç.", "Most skins in this case have no price. Pick another case."));
                return;
            }
            table = prepare(data);
            try { localStorage.setItem(STORE, JSON.stringify({ name })); } catch (e) { /* kota */ }
            renderCost();
            idleReel();
            busy(false);
            renderCrowd();
        } catch (e) {
            if (my !== loadSeq) return;
            message(`${L("Kasa bilgisi alınamadı.", "Case data is not available.")} <button type="button" class="ma-btn-sm" data-ka-retry>${L("Tekrar dene", "Try again")}</button>`);
        }
    }
    function renderCost() {
        message(L(`Kasa ${money(table.case_price)} + anahtar ${money(table.key_price)} = <b>${money(table.cost)}</b>. Açılış başına ortalama <b>${money(table.expected_value / cut())}</b> geri gelir.`,
            `Case ${money(table.case_price)} + key ${money(table.key_price)} = <b>${money(table.cost)}</b>. On average <b>${money(table.expected_value / cut())}</b> comes back per case.`));
    }

    let started = false;
    let wanted = "";
    async function start() {
        if (started) return;
        started = true;
        busy(true);
        try {
            const data = await getJSON("/cases?kind=case&sort=importance&order=desc");
            const rows = (data.rows || []).filter((r) => r.price);
            if (!rows.length) throw new Error("empty");
            $("kaCase").innerHTML = rows.map((r) => `<option value="${esc(r.market_hash_name)}">${esc(r.market_hash_name)}</option>`).join("");
            let saved = "";
            try { saved = JSON.parse(localStorage.getItem(STORE) || "{}").name || ""; } catch (e) { /* bozuk kayıt */ }
            const name = [wanted, saved].find((n) => rows.some((r) => r.market_hash_name === n)) || rows[0].market_hash_name;
            $("kaCase").value = name;
            choose(name);
        } catch (e) {
            started = false;
            message(`${L("Kasa fiyatları şu an alınamadı.", "Case prices are not available right now.")} <button type="button" class="ma-btn-sm" data-ka-retry>${L("Tekrar dene", "Try again")}</button>`);
        }
    }

    /* ---------- olaylar ---------- */

    $("kaCase").addEventListener("change", (e) => choose(e.target.value));
    $("kaActions").addEventListener("click", (e) => { const b = e.target.closest("[data-n]"); if (b) open(Number(b.dataset.n)); });
    $("kaReel").addEventListener("click", () => { if (spinning) spinning(); });
    $("kaReset").addEventListener("click", () => {
        if (!table) return;
        if (spinning) spinning();
        fresh();
        $("kaLast").textContent = "";
        idleReel();
        renderSession();
    });
    $("kaCrowdN").addEventListener("click", (e) => {
        const b = e.target.closest("[data-k]");
        if (!b) return;
        crowdN = Number(b.dataset.k);
        $("kaCrowdN").querySelectorAll("[data-k]").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
        renderCrowd();
    });
    panel.addEventListener("click", (e) => {
        if (e.target.closest("[data-ka-retry]")) { if (started) choose($("kaCase").value); else start(); return; }
        const skin = e.target.closest("[data-open]");
        if (skin) window.MarketAll?.openSkin?.(skin.dataset.open);
    });
    function repaint() {
        if (!table) return;
        renderCost();
        renderSession();
        renderCrowd();
    }
    $("kaFee").addEventListener("change", repaint);
    document.addEventListener("cs2:currency", repaint);

    const tab = document.querySelector('.main-nav [data-tab="caseopen"]');
    tab?.addEventListener("click", start);
    // Kasa penceresindeki "Bu kasayı aç" düğmesi (cases.js)
    window.CaseSim = {
        open(name) {
            wanted = name;
            tab?.click();
            if (started && $("kaCase").value !== name && Array.from($("kaCase").options).some((o) => o.value === name)) {
                $("kaCase").value = name;
                choose(name);
            }
        },
    };
})();
