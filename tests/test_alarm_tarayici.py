"""Tarayıcı kipi: public-store.js, pwa.js ve hesap.js alarm kuralları (node ile, sahte sunucuya karşı)."""

import re

from tests.test_son_akislar import BROWSER, ROOT, needs_node, run_node

pytestmark = needs_node

# Fiyatı değiştirilebilen sahte sunucu; "during" istek sürerken çalışır.
STORE = BROWSER + """
let price = 10, stale = false, down = false, during = null, requests = [], events = 0;
document.dispatchEvent = e => { if (e.type === "cs2:alerts-changed") events++; };
globalThis.fetch = async (url, init) => {
    if (down) throw new TypeError("Failed to fetch");
    const list = JSON.parse(init.body).alerts;
    requests.push(list);
    if (during) { const work = during; during = null; await work(); }
    const fired = [];
    const alerts = list.filter(a => a.market_hash_name !== "Yok").map(a => {
        const row = { ...a, item_name: "Skin", current_price: price, price_stale: stale };
        if (a.is_active && !stale && (a.condition === "below" ? price <= a.target_price : price >= a.target_price)) {
            fired.push(a.id);
            Object.assign(row, { is_active: 0, triggered_at: "2026-12-23T10:00:00+00:00", triggered_price: price });
        }
        return row;
    });
    return new Response(JSON.stringify({ alerts, fired }), { status: 200 });
};
load("public-store.js");
const call = async (method, path, body) => {
    const r = await window.fetch("https://ornek.com" + path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
    return { status: r.status, ...(r.status < 400 ? { data: await r.json() } : await r.json()) };
};
const make = (extra = {}) => call("POST", "/alerts", { item_id: 1, condition: "below", target_price: 8, ...extra });
const list = async () => (await call("GET", "/alerts")).data;
const raw = () => JSON.parse(localStorage.getItem("cs2PubAlerts"));
const notices = () => JSON.parse(localStorage.getItem("cs2PubNotifications") || "[]");
const out = {};
"""


def store(code):
    return run_node(STORE + "(async () => {" + code + "console.log(JSON.stringify(out)); })();")


def test_contract_fields_and_events():
    out = store("""
        out.made = await make({ note: "  hediye\\n için " });
        out.events = events;
        out.dup = await make();
        out.list = await list();
        out.sentNote = JSON.stringify(requests).includes("hediye");
        out.raw = raw()[0];
    """)
    made = out["made"]["data"]
    assert set(made) == {"id", "item_id", "market_hash_name", "item_name", "condition", "target_price", "note",
                         "is_active", "created_at", "triggered_at", "triggered_price", "current_price",
                         "price_stale", "start_price", "triggered_now"}
    assert (made["note"], made["start_price"], made["current_price"], made["triggered_now"]) == ("hediye için", 10, 10, False)
    assert out["events"] >= 1 and out["dup"]["status"] == 409 and "zaten kurulu" in out["dup"]["detail"]
    assert out["list"][0]["note"] == "hediye için" and out["sentNote"] is False
    assert "current_price" not in out["raw"]             # fiyat değişimi hesap eşitlemesini kirletmez


def test_bad_values():
    out = store("""
        const a = (await make()).data;
        out.codes = [];
        for (const b of [{ target_price: 1e999 }, { target_price: -1 }, { target_price: "abc" }, { target_price: true },
            { target_price: 1e9 }, { condition: "x" }, { is_active: 2 }, { note: "x".repeat(81) }, {}])
            out.codes.push((await call("PATCH", "/alerts/" + a.id, b)).status);
        for (const b of [{ target_price: Infinity }, { target_price: "1e999" }, { note: "x".repeat(81) }, { condition: "" }, { target_price: null }])
            out.codes.push((await make(b)).status);
        out.unknown = (await make({ item_id: null, market_hash_name: "Yok" })).status;
        out.html = (await call("PATCH", "/alerts/" + a.id, { note: "<b>x</b>" })).data.note;
        out.left = (await list()).length;
        out.bulk = (await call("DELETE", "/alerts")).status;
        out.missing = [(await call("PATCH", "/alerts/5", { is_active: 0 })).status, (await call("POST", "/alerts/5/rearm", {})).status];
    """)
    assert set(out["codes"]) == {400} and out["unknown"] == 404 and out["html"] == "<b>x</b>"
    assert out["left"] == 1 and out["bulk"] == 400 and out["missing"] == [404, 404]


def test_changes_made_while_the_request_is_in_flight_survive():
    out = store("""
        const a = (await make()).data, b = (await make({ item_id: 2 })).data, c = (await make({ item_id: 3 })).data;
        const d = (await make({ item_id: 4 })).data;
        price = 7;                                       // hepsi tetiklenir...
        during = async () => {                           // ...ama kullanıcı bu sırada değiştirir
            const all = raw();
            all.find(x => x.id === a.id).target_price = 5;
            all.find(x => x.id === b.id).is_active = 0;
            localStorage.setItem("cs2PubAlerts", JSON.stringify(all.filter(x => x.id !== c.id)));
        };
        const after = await call("GET", "/alerts");
        out.a = after.data.find(x => x.id === a.id); out.b = after.data.find(x => x.id === b.id);
        out.c = after.data.some(x => x.id === c.id); out.d = after.data.find(x => x.id === d.id);
        out.notices = notices().map(n => n.alert_id === d.id);
    """)
    assert (out["a"]["target_price"], out["a"]["is_active"], out["a"]["triggered_at"]) == (5, 1, None)
    assert (out["b"]["is_active"], out["b"]["triggered_at"]) == (0, None)
    assert out["c"] is False and out["d"]["triggered_price"] == 7 and out["notices"] == [True]


def test_pause_resume_and_triggered_rules():
    out = store("""
        const a = (await make()).data;
        out.paused = (await call("PATCH", "/alerts/" + a.id, { is_active: 0 })).data;
        price = 5;
        await list();
        out.quiet = notices().length;
        const twin = await make({ target_price: 8, condition: "below" });      // duraklatılanın eşi kurulabilir
        out.twin = twin.data.triggered_now;
        const r = (await call("PATCH", "/alerts/" + a.id, { is_active: 1 })).data;
        out.resumed = [r.triggered_now, r.is_active, Boolean(r.triggered_at)];
        out.locked = (await call("PATCH", "/alerts/" + a.id, { note: "x" })).status;
    """)
    assert out["paused"]["is_active"] == 0 and out["quiet"] == 0 and out["twin"] is True
    assert out["resumed"] == [True, 0, True] and out["locked"] == 409


def test_rearm_and_bulk_delete():
    out = store("""
        const a = (await make({ condition: "above", target_price: 9, note: "n" })).data;
        const rearm = b => call("POST", "/alerts/" + a.id + "/rearm", b);
        out.fired = a.triggered_now;
        out.met = await rearm({});
        down = true; out.down = (await rearm({ target_price: 12 })).status; down = false;
        out.kept = raw().map(x => x.id === a.id);
        const [one, two] = await Promise.all([rearm({ target_price: 12 }), rearm({ target_price: 12 })]);   // çift dokunma
        out.codes = [one.status, two.status].sort();
        const fresh = [one, two].find(x => x.status === 200).data;
        out.fresh = fresh; out.newId = fresh.id !== a.id;
        out.again = (await call("POST", "/alerts/" + fresh.id + "/rearm", {})).status;
        price = 13; await list();
        out.notices = notices().length; out.noticeIds = new Set(notices().map(n => n.id)).size;
        out.bulk = (await call("DELETE", "/alerts?state=triggered")).data;
        out.left = raw().length;
    """)
    assert out["fired"] is True and out["met"]["status"] == 409 and "zaten ulaşmış" in out["met"]["detail"]
    assert out["down"] == 503 and out["kept"] == [True] and out["codes"] == [200, 404] and out["newId"] is True
    fresh = out["fresh"]
    assert (fresh["target_price"], fresh["note"], fresh["start_price"], fresh["is_active"]) == (12, "n", 10, 1)
    assert out["again"] == 409 and out["notices"] == out["noticeIds"] == 2
    assert out["bulk"] == {"success": True, "deleted_count": 1} and out["left"] == 0


def test_old_records_offline_and_stale_price():
    out = store("""
        localStorage.setItem("cs2PubAlerts", JSON.stringify([null, 5, { id: 9 },
            { id: 1, item_id: 1, condition: "below", target_price: 8, is_active: 1, created_at: "2026-01-01", item_name: "Eski", current_price: 99 },
            { id: 2, market_hash_name: "X", condition: "above", target_price: 3, is_active: 0, triggered_at: "2026-01-02", triggered_price: 4 }]));
        down = true;
        out.offline = await list();
        out.paused = (await call("PATCH", "/alerts/1", { is_active: 0 })).data;
        await call("PATCH", "/alerts/1", { is_active: 1 });
        down = false; stale = true; price = 1;
        out.stale = (await list()).find(a => a.id === 1);
        stale = false;
        out.fresh = (await list()).find(a => a.id === 1);
    """)
    old = {a["id"]: a for a in out["offline"]}
    assert set(old) == {1, 2} and old[1]["current_price"] is None and old[1]["start_price"] is None
    assert old[2]["triggered_price"] == 4 and out["paused"]["is_active"] == 0
    assert out["stale"]["is_active"] == 1 and out["stale"]["price_stale"] is True
    assert out["fresh"]["triggered_price"] == 1


def test_parallel_lists_share_one_request():
    out = store("""
        await make(); await list(); requests = [];
        await Promise.all([list(), list(), list()]);
        out.n = requests.length;
    """)
    assert out["n"] == 1


# ---------- telefon bildirimi (pwa.js) ----------

PWA = BROWSER + """
let onMessage, bodies = [], hold = null, perm = "granted";
const listeners = {};
document.addEventListener = (t, f) => (listeners[t] ||= []).push(f);
document.dispatchEvent = e => { (listeners[e.type] || []).forEach(f => f(e)); return true; };
document.readyState = "complete"; document.getElementById = () => null;
document.documentElement.classList = { add() {}, remove() {} };
globalThis.addEventListener = () => {}; globalThis.matchMedia = () => ({ matches: false }); globalThis.isSecureContext = true;
class Notification { static permission = "granted"; static requestPermission() {} }
globalThis.Notification = Notification; globalThis.PushManager = class {};
const sub = { endpoint: "https://fcm.googleapis.com/x", toJSON: () => ({ endpoint: "https://fcm.googleapis.com/x", keys: {} }) };
const reg = { addEventListener() {}, pushManager: { getSubscription: async () => sub } };
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "x", onLine: true, serviceWorker: {
    register: async () => reg, ready: Promise.resolve(reg), addEventListener: (t, f) => { onMessage = f; } } } });
globalThis.CS2Store = { browserMode: true };
let fired = [];
globalThis.fetch = async (url, init) => {
    if (url.endsWith("/push/config")) return new Response(JSON.stringify({ enabled: true, public_key: "k" }));
    bodies.push(JSON.parse(init.body)); if (hold) await hold;
    return new Response(JSON.stringify({ fired }));
};
const alarm = (id, extra = {}) => ({ id, item_id: 1, condition: "below", target_price: 8, is_active: 1, ...extra });
const entry = id => ({ alert_id: String(id), item_id: 1, item_name: "S", condition: "below", target_price: 8, triggered_price: 7, triggered_at: "2026-12-23T10:00:00+00:00" });
const save = list => localStorage.setItem("cs2PubAlerts", JSON.stringify(list));
const raw = () => JSON.parse(localStorage.getItem("cs2PubAlerts"));
const notices = () => JSON.parse(localStorage.getItem("cs2PubNotifications") || "[]");
load("pwa.js");
const out = {};
"""


def pwa(code):
    return run_node(PWA + "(async () => {" + code + "console.log(JSON.stringify(out)); process.exit(0); })();")


def test_push_result_respects_later_edits():
    out = pwa("""
        save([alarm(1), alarm(2, { target_price: 5 }), alarm(3, { is_active: 0 })]);
        for (const id of [1, 2, 3, 1]) onMessage({ data: { type: "sp-push", data: { kind: "alert", alert: entry(id) } } });
        out.raw = raw(); out.ids = notices().map(n => n.alert_id); out.unique = new Set(notices().map(n => n.id)).size;
        out.via = notices()[0].via;
    """)
    one, two, three = out["raw"]
    assert one["triggered_price"] == 7 and one["is_active"] == 0
    assert two["is_active"] == 1 and "triggered_at" not in two
    assert three["is_active"] == 0 and "triggered_at" not in three
    assert len(out["ids"]) == 3 == out["unique"] and out["via"] == "push"      # ikinci kopya eklenmedi


def test_change_during_sync_is_sent_afterwards():
    out = pwa("""
        save([alarm(1), alarm(2, { is_active: 0 }), alarm(3, { is_active: 0, triggered_at: "x", triggered_price: 1 })]);
        let go; hold = new Promise(r => { go = r; });
        const first = SPApp.push.sync();
        while (!bodies.length) await new Promise(r => setTimeout(r, 5));
        save([alarm(1, { is_active: 0 })]);
        SPApp.push.sync();
        hold = null; go(); await first;
        await new Promise(r => setTimeout(r, 600));
        out.sent = bodies.map(b => b.alerts.map(a => [a.id, a.is_active, a.paused]));
    """)
    assert out["sent"] == [[[1, 1, False], [2, 0, True], [3, 0, False]], [[1, 0, True]]]


# ---------- hesap eşitlemesi (hesap.js) ----------


def merge(call_code):
    code = (ROOT / "hesap.js").read_text(encoding="utf-8")
    hash_fn = re.search(r"    function hash\(str\) \{.*?\n    \}\n", code, re.S).group(0)
    part = code[code.index("    function itemKey(item)"):code.index("    // local: {anahtar: değer}")]
    return run_node(hash_fn + part + """
        const S = JSON.stringify, P = JSON.parse;
        const al = (id, x = {}) => ({ id, item_id: 1, condition: "below", target_price: 8, is_active: 1, triggered_at: null, ...x });
        const three = (a, b, base, local = true) => P(mergeThree(S(a), S(b), baseOf(S(base)), local));
        console.log(S(""" + call_code + "));")


def test_account_merge_keeps_pause_edit_and_delete():
    paused = 'al(1, { is_active: 0, updated_at: "2026-12-23T10:00:00Z" })'
    fired = 'al(1, { is_active: 0, triggered_at: "2026-12-23T11:00:00Z", triggered_price: 7 })'
    for local in ("true", "false"):
        assert merge(f"three([{paused}], [{fired}], [al(1)], {local})")[0]["triggered_at"] is None
        assert merge(f"three([{fired}], [al(1, {{ item_name: 'yeni' }})], [al(1)], {local})")[0]["triggered_price"] == 7
        assert merge(f"three([], [al(1, {{ item_name: 'yeni' }})], [al(1)], {local})") == []       # silinen dönmez
    first = merge(f"P(mergeValues(S([al(1)]), S([{paused}, al(2)])))")                 # cihazın ilk senkronu
    assert [(a["id"], a["is_active"]) for a in first] == [(1, 0), (2, 1)]


def test_account_merge_joins_twin_notices():
    note = "({ id: %d, alert_id: 5, condition: 'below', target_price: 8 })"
    assert len(merge(f"three([{note % 1}], [{note % 2}], [])")) == 1
    assert len(merge("three([{ id: 1, name: 'a' }], [{ id: 2, name: 'b' }], [])")) == 2       # diğer listeler aynı


def test_service_worker():
    code = (ROOT / "sw.js").read_text(encoding="utf-8")
    assert int(re.search(r'VERSION = "sp-pwa-(\d+)"', code).group(1)) >= 6
    page = (ROOT / "market.html").read_text(encoding="utf-8")
    pattern = re.search(r"const re = /(.*)/g;", code).group(1).replace("\\/", "/")
    assets = list(dict.fromkeys(m[0] if isinstance(m, tuple) else m for m in re.findall(pattern, page)))
    limit = int(re.search(r"\.slice\(0, (\d+)\)", code).group(1))
    assert {"alarm.js", "alarm.css"} <= set(assets[:limit])       # çevrimdışı açılış için önbelleğe alınır
