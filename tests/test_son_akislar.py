"""Ziyaretçi akışlarının son kontrolünde bulunan hataların testleri.

Tarayıcı kodu Node ile çalıştırılır (kurulu değilse o testler atlanır).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from server import seo_home

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node kurulu değil")


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def run_node(code: str, **env):
    import os
    done = subprocess.run([NODE, "-e", code], capture_output=True, text=True, encoding="utf-8",
                          cwd=ROOT, env={**os.environ, **env}, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# Tarayıcının depolamasını ve adresini taklit eder.
BROWSER = """
const store = new Map();
globalThis.localStorage = { getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, String(v)),
    removeItem: k => store.delete(k), key: i => [...store.keys()][i], get length() { return store.size; } };
globalThis.location = { hostname: "ornek.com", protocol: "https:", origin: "https://ornek.com", port: "", pathname: "/", search: "", hash: "" };
globalThis.document = { dispatchEvent() {}, querySelector: () => null, documentElement: { lang: "tr" } };
globalThis.window = globalThis;
globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
const load = f => (0, eval)(require("fs").readFileSync(f, "utf8"));
load("config.js");
"""


@needs_node
def test_ag_ve_sunucu_hatalari_ziyaretciye_ham_gosterilmez():
    out = run_node(BROWSER + """
    console.log(JSON.stringify([
        errorText(new TypeError("Failed to fetch")),
        errorText(new Error("Skin bulunamadı.")),
        httpErrorText(500, "Internal Server Error"),
        httpErrorText(502, undefined),
        httpErrorText(502, "Görsel alınamadı."),
        httpErrorText(422, [{ msg: "x" }]),
    ]));""")
    assert out == [
        "Sunucuya ulaşılamadı. Bağlantını kontrol edip tekrar dene.",
        "Skin bulunamadı.",
        "Sunucu şu an cevap veremiyor. Biraz sonra tekrar dene.",
        "Sunucu şu an cevap veremiyor. Biraz sonra tekrar dene.",
        "Görsel alınamadı.",
        "API hatası: 422",
    ]
    for text in out[:3:2]:
        assert seo_home.translate(text) != text       # İngilizcesi sözlükte


@needs_node
def test_bildirim_tarih_filtresi_ziyaretcinin_gunune_gore():
    # 22 Aralık 22:30 UTC, Türkiye'de 23 Aralık 01:30'dur.
    out = run_node(BROWSER + """
    localStorage.setItem("cs2PubNotifications", JSON.stringify([{ id: 1, alert_id: 1, triggered_at: "2026-12-22T22:30:00+00:00" }]));
    load("public-store.js");
    (async () => {
        const total = async q => (await (await window.fetch("https://ornek.com/notification-history?" + q)).json()).total;
        console.log(JSON.stringify([
            await total("start_date=2026-12-23&end_date=2026-12-23"),
            await total("start_date=2026-12-22&end_date=2026-12-22"),
        ]));
    })();""", TZ="Europe/Istanbul")
    assert out == [1, 0]


def test_alarm_sekmesi_bildirim_gecmisini_de_yukler():
    js = read("script.js")
    tab = js.split('if (selectedTab === "alerts") {', 1)[1].split('if (selectedTab === "explorer")', 1)[0]
    assert "loadNotificationHistory" in tab
    history = js.split("function displayNotificationHistory", 1)[1].split("async function clearNotificationHistory", 1)[0]
    assert "Price falls below" in history
    assert "Condition:" not in history        # sözlükte "Aşınma durumu" diye çevriliyordu


def test_verinin_nerede_durdugu_dogru_anlatilir():
    privacy = read("gizlilik.html")
    assert "ayarlandıysa" not in privacy and "When configured" not in privacy
    assert privacy.count("<b>Neon</b> (Frankfurt") == 2
    assert 'id="delete"' in privacy and "/gizlilik.html#delete" in read("destek.html")
    for name in ("index.html", "yayin.js", "i18n-dict.js"):
        text = read(name)
        assert "yalnızca kendi tarayıcında saklanır" not in text, name
        assert "envanterin sadece bu tarayıcıda" not in text, name


def test_yeni_metinlerin_ingilizcesi_var():
    for text in (
        "Favorilerin, alarmların ve envanterin bu tarayıcıda ve hesabında saklanır; giriş yaptığın cihazlarda aynıdır.",
        "Favorilerin, alarmların ve envanterin bu tarayıcıda saklanır. Başka cihaza taşımak için hesap aç ya da “Verilerimi indir” ile yedek al.",
    ):
        assert text in read("yayin.js")
        assert seo_home.translate(text) != text


def test_ziyaretciye_yapamayacagi_is_onerilmez():
    # Takip listesine yalnızca yönetici skin ekleyebilir.
    page = read("market.html")
    assert "Keşfet'ten takip listesine ekle" not in page
    hint = "Listede sitenin takip ettiği skinler var; bütün envanterinin değeri için E-sporcular sekmesinde Steam profilini analiz et."
    assert hint in page and hint in read("i18n-dict.js")


@needs_node
@pytest.mark.parametrize("lang, expected", [
    ("tr", ["Çok fazla deneme yapıldı, birkaç dakika sonra tekrar dene.", "Çevrimdışısın."]),
    ("en", ["Too many attempts, try again in a few minutes.", "You are offline."]),
])
def test_iki_dilli_sunucu_mesaji_tek_dilde_gosterilir(lang, expected):
    # Sunucunun "Türkçe / English" mesajı ziyaretçiye yalnızca kendi dilinde çıkmalı.
    from server.routes.account import _too_many
    detail = json.loads(_too_many().body)["detail"]
    out = run_node("""
    globalThis.window = globalThis;
    const load = f => (0, eval)(require("fs").readFileSync(f, "utf8"));
    load("i18n-dict.js");
    const i = process.env.SP_LANG === "tr" ? 0 : 1;
    console.log(JSON.stringify([process.env.SP_DETAIL, "Çevrimdışısın. / You are offline."].map(text => {
        const tr = window.I18N_ALIASES[text];
        return (window.I18N_PAIRS.find(p => p[0] === tr) || [])[i];
    })));""", SP_LANG=lang, SP_DETAIL=detail)
    assert out == expected
