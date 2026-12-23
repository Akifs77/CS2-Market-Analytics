"""Alarm ekranı: sayfa, betik ve sözlük birbirini tutuyor mu; hesaplar doğru mu?"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def section():
    html = read("market.html")
    return html.split('id="tab-alerts"', 1)[1].split("<!-- ENVANTER -->", 1)[0]


def test_alarm_js_in_bekledigi_ogeler_sayfada():
    html = section()
    for name in ("alertForm", "alertItemSearch", "alertItem", "alertCurrent", "alertCondition", "alertTargetPrice",
                 "alertTargetEq", "alertChips", "alertNote", "createAlertButton", "alertNow", "alertMessage",
                 "alarmStatus", "notificationMessage", "enableNotificationsButton", "alarmListTitle", "alarmTools",
                 "alarmSort", "alarmClearFired", "refreshAlertsButton", "alertsContainer"):
        assert html.count(f'id="{name}"') == 1, name


def test_dosyalar_dogru_sirada_yuklenir():
    html = read("market.html")
    assert html.index("skin-picker.js") < html.index("alarm.js")
    assert html.index("defter.css") < html.index("alarm.css")


def test_kurma_dugmesi_iki_kez_gondermez():
    js = read("script.js")
    assert '$("createAlertButton")' not in js and '$("enableNotificationsButton")' not in js
    for name in ("async function createAlert", "async function loadAlerts", "function deleteAlert"):
        assert name in js            # extras.js, kolaylik.js ve pwa.js bu adları kullanır


def test_dugme_ve_durum_yazilari_sozlukte():
    known = set(re.findall(r'^\s*\["((?:[^"\\\\]|\\\\.)*)", ', read("i18n-dict.js"), re.M))
    for text in ("Kuruldu", "Tetiklenme", "Duraklat", "Devam ettir", "Tekrar kur", "Düzenle", "Sil", "Kaydet",
                 "Vazgeç", "Geri al", "Yine de kur", "Bağlan", "Hedefe ulaştı", "Bu durumda alarm yok."):
        assert text in known, text


@pytest.mark.skipif(not NODE, reason="Node kurulu değil")
def test_hedef_ve_durum_hesabi():
    code = """
globalThis.window = globalThis;
window.addEventListener = () => {};
globalThis.document = { getElementById: () => null, addEventListener() {}, dispatchEvent() {}, readyState: "complete" };
globalThis.location = { search: "", pathname: "/", hash: "" };
eval(require("fs").readFileSync("alarm.js", "utf8"));
const { targetFor, calc } = SPAlarm;
console.log(JSON.stringify({
    down: targetFor(28.92, -10), up: targetFor(28.92, 10), cheap: targetFor(0.03, -5),
    gap: calc.gapPct("below", 100, 90), met: calc.gapPct("below", 80, 90), unknown: calc.gapPct("above", null, 90),
    equal: calc.isMet("above", 90, 90),
    states: [{ is_active: 1 }, { is_active: 0 }, { is_active: 0, triggered_at: "x" }].map(calc.stateOf),
}));"""
    run = subprocess.run([NODE, "-e", code], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["down"] == 26.02 and out["up"] == 31.82
    assert out["cheap"] == 0.02                      # hemen tetiklenmesin
    assert abs(out["gap"] - 10) < 1e-9 and out["met"] == 0 and out["unknown"] is None and out["equal"] is True
    assert out["states"] == ["active", "paused", "triggered"]
