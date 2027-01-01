"""Ocak 2027 hız turu: betik paketi, arkada tazeleme, skin başına önbellek, paylaşılan istekler."""

import json
import re
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

import main
from server import config, db, deploy, speed, static_cache
from server.routes import forecast

ROOT = config.BASE_DIR


@pytest.fixture()
def client():
    return TestClient(main.app)


# ---------- betik paketi ----------

def test_market_page_loads_few_scripts(client):
    page = client.get("/market.html").text
    assert len(re.findall(r"<script src=", page)) <= 14          # eskiden 34
    url = re.search(r'src="(/sp-bundle\.js\?v=[0-9a-f]{10}&amp;f=[^"]+)"', page).group(1).replace("&amp;", "&")
    answer = client.get(url)
    assert answer.status_code == 200 and "immutable" in answer.headers["cache-control"]
    assert answer.headers["content-type"].startswith("text/javascript")
    # Kaynaktaki sıra korunur
    source = re.findall(r'<script src="([\w.-]+\.js)"></script>', (ROOT / "market.html").read_text(encoding="utf-8"))
    bundled = url.split("&f=")[1].split("~")
    start = source.index(bundled[0])
    assert source[start:start + len(bundled)] == bundled and "market-all.js" in bundled


def test_bundle_refuses_other_files(client):
    for query in ("f=../main.py", "f=script.js~ai.js", "f=style.css~theme.css", "f=ai.js~style.css", "f=sp-bundle.js", ""):
        assert client.get(f"/sp-bundle.js?{query}").status_code == 404, query
    assert client.get("/sp-bundle.css?f=ai.js~cases.js").status_code == 404


def test_open_files_break_the_group(tmp_path, monkeypatch):
    for name, text in {"a.js": "(function () {\n})();", "b.js": "/* x */\n(function () {\n})();\n",
                       "c.js": "const X = 1;\n", "d.js": "(function () {\n})();\nconst Y = 1;\n(function () {\n})();"}.items():
        (tmp_path / name).write_text(text)
    tags = "\n".join(f'<script src="{n}.js"></script>' for n in "abcdab")
    page = static_cache.bundle_js(tags, tmp_path)
    assert page.count("f=a.js~b.js") == 2 and 'src="c.js"' in page and 'src="d.js"' in page
    assert page.index("sp-bundle") < page.index("c.js") < page.index("d.js")
    monkeypatch.setenv("CS2_NO_JS_BUNDLE", "1")
    assert static_cache.bundle_js(tags, tmp_path) == tags


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_one_broken_script_does_not_stop_the_rest(tmp_path):
    (tmp_path / "a.js").write_text('(function () {\n    throw new Error("bozuk");\n})();')
    (tmp_path / "b.js").write_text('(function () {\n    console.log("calisti");\n})(); // son')
    bundle = static_cache._join([tmp_path / "a.js", tmp_path / "b.js"])
    done = subprocess.run(["node", "-e", bundle.decode()], capture_output=True, text=True, timeout=30)
    assert "calisti" in done.stdout and "bozuk" in done.stderr


# ---------- arkada tazeleme ----------

def _counter(stale):
    calls = []

    @speed.cached(stale=stale)
    def answer():
        calls.append(1)
        return len(calls)

    return answer


def _wait(check):
    for _ in range(100):
        if check():
            return True
        time.sleep(0.02)
    return False


def test_visitor_gets_last_answer_while_it_refreshes(monkeypatch):
    answer, stamp = _counter(600), ["a"]
    monkeypatch.setattr(speed, "data_stamp", lambda: stamp[0])
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    assert answer() == 1
    stamp[0] = "b"
    assert answer() == 1                              # beklemez
    assert _wait(lambda: answer() == 2)               # arkada yenilendi
    stamp[0] = "c"
    assert answer.warm() == 3 and answer() == 3


def test_own_computer_and_old_answers_are_always_recomputed(monkeypatch):
    stamp = ["a"]
    monkeypatch.setattr(speed, "data_stamp", lambda: stamp[0])
    local = _counter(600)
    assert local() == 1
    stamp[0] = "b"
    assert local() == 2
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    speed.clear()
    short = _counter(0.01)
    assert short() == 1
    stamp[0] = "c"
    time.sleep(0.05)
    assert short() == 2


# ---------- skin başına önbellek ----------

def test_signals_only_recompute_the_changed_skin(client, monkeypatch):
    before = client.get("/signals").json()
    computed = []
    real = forecast.analysis.signal
    monkeypatch.setattr(forecast.analysis, "signal", lambda series, days: computed.append(1) or real(series, days))
    first = int(next(iter(before)))
    with db.get_connection() as conn:
        conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, '2026-01-01T00:00:00+00:00', 1)",
                     (first,))
        conn.commit()
    assert set(client.get("/signals").json()) == set(before)
    assert len(computed) == 1


def test_history_is_ready_compressed_and_follows_new_prices(client):
    item_id = client.get("/items").json()[0]["id"]
    packed = client.get(f"/items/{item_id}/history", headers={"accept-encoding": "gzip"})
    plain = client.get(f"/items/{item_id}/history", headers={"accept-encoding": "identity"})
    assert packed.headers["content-encoding"] == "gzip" and "content-encoding" not in plain.headers
    assert packed.json() == plain.json()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, '2026-02-02T00:00:00+00:00', 7.5)",
                     (item_id,))
        conn.commit()
    assert len(client.get(f"/items/{item_id}/history").json()) >= len(plain.json())
    assert client.get(f"/items/{item_id}/history").json() != plain.json()
    assert client.get("/items/999999/history").status_code == 404


# ---------- tarayıcı tarafı ----------

@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_same_request_is_shared_in_the_page():
    code = """
    const sent = [];
    const window = { location: { protocol: "https:", port: "", origin: "https://x", hostname: "x" },
        fetch: (u, o) => { sent.push((o && o.method || "GET") + " " + u); return Promise.resolve(new Response("[1]", { status: u.endsWith("/9") ? 500 : 200 })); } };
    const document = { querySelector: () => null };
    const setTimeout = fn => { };
    (async () => {
        const small = new Function("window", "document", "setTimeout", CONFIG + "\\n;return smallSkinImage;")(window, document, setTimeout);
        const f = (...a) => window.fetch(...a);
        const both = await Promise.all([f("https://x/items"), f("https://x/items", { headers: { "Content-Type": "application/json" } })]);
        const bodies = [await both[0].json(), await both[1].json()];
        await f("https://x/items", { method: "POST" });
        await f("https://x/items");
        await f("https://x/items/9"); await f("https://x/items/9");
        await f("https://x/items", { cache: "no-store" });
        const s = "https://community.akamai.steamstatic.com/economy/image/abc";
        console.log(JSON.stringify({ sent, bodies, img: [s, s + "/256fx192f", s + "/360fx360f", "images/a.webp", ""].map(small) }));
    })();
    """
    config_js = json.dumps((ROOT / "config.js").read_text(encoding="utf-8"))
    done = subprocess.run(["node", "-e", f"const CONFIG = {config_js};\n{code}"], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["bodies"] == [[1], [1]]
    assert result["sent"] == ["GET https://x/items", "POST https://x/items", "GET https://x/items",
                              "GET https://x/items/9", "GET https://x/items/9", "GET https://x/items"]
    base = "https://community.akamai.steamstatic.com/economy/image/abc"
    assert result["img"] == [base + "/128fx96f", base + "/128fx96f", base + "/360fx360f", "images/a.webp", ""]
