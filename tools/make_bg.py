"""SkinPulse: sekmelere CS temalı desenli arka plan (bg-pattern.css üretir).
Tüm çizimler orijinal; Valve görseli yok. SVG'ler mask olarak kullanılır,
renk tema değişkeninden gelir (koyu/açık tema)."""
import sys
from urllib.parse import quote

def svg(w, h, body, sw=1.2):
    s = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
         f'<g fill="none" stroke="#000" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{body}</g></svg>')
    return 'url("data:image/svg+xml,' + quote(s.replace('"', "'"), safe=" =:/',.-") + '")'

# ---------- küçük tekrar eden desenler (tile) ----------
TILES = {
 # taktik harita ızgarası + küçük nişangah
 "grid": svg(96, 96,
    '<path d="M0 .5H96M.5 0V96" stroke-width="1"/>'
    '<path d="M48 42v4M48 50v4M42 48h4M50 48h4"/>'
    '<path d="M24 .5v4M72 .5v4M.5 24h4M.5 72h4" stroke-width="1"/>'),
 # radar noktaları + nişangah
 "radar": svg(64, 64,
    '<path d="M32 27v10M27 32h10"/>'
    '<circle cx="0" cy="0" r="1.5" fill="#000" stroke="none"/><circle cx="64" cy="0" r="1.5" fill="#000" stroke="none"/>'
    '<circle cx="0" cy="64" r="1.5" fill="#000" stroke="none"/><circle cx="64" cy="64" r="1.5" fill="#000" stroke="none"/>'),
 # uyarı şeridi (ince çapraz çizgiler)
 "hazard": svg(28, 28, '<path d="M-7 7L7-7M0 28L28 0M21 35L35 21" stroke-width="2.2"/>'),
 # mini mum grafikleri
 "candles": svg(120, 90,
    '<path d="M14 20v40M30 34v34M46 14v30M62 40v30M78 22v26M94 30v40M110 18v28" stroke-width="1"/>'
    '<rect x="11" y="28" width="6" height="22"/><rect x="27" y="42" width="6" height="16"/>'
    '<rect x="43" y="20" width="6" height="14"/><rect x="59" y="48" width="6" height="14"/>'
    '<rect x="75" y="28" width="6" height="12"/><rect x="91" y="38" width="6" height="22"/>'
    '<rect x="107" y="24" width="6" height="12"/>'),
 # topoğrafik dalgalar (harita kontur)
 "topo": svg(160, 60,
    '<path d="M0 15c20-10 40-10 60 0s40 10 60 0 30-8 40-4"/>'
    '<path d="M0 45c20-12 40-12 60 0s40 12 60 0 30-9 40-5" stroke-width="1"/>'),
 # altıgen ızgara
 "hex": svg(56, 100, '<path d="M28 66L0 50V16L28 0l28 16v34L28 66v34"/>', sw=1),
 # izometrik kutular (envanter)
 "iso": svg(80, 92,
    '<path d="M40 6l26 15v30L40 66 14 51V21zM14 21l26 15 26-15M40 36v30"/>', sw=1),
 # elmas kafes (kasalar)
 "diamond": svg(48, 48, '<path d="M24 4L44 24 24 44 4 24z"/><circle cx="24" cy="24" r="1.4" fill="#000" stroke="none"/>', sw=1),
 # yıldız serpintisi (e-sporcular)
 "stars": svg(110, 110,
    '<path d="M20 14l2.4 5 5.4.6-4 3.7 1.1 5.3-4.9-2.7-4.8 2.7 1-5.3-4-3.7 5.4-.6z"/>'
    '<path d="M76 66l1.6 3.3 3.6.4-2.7 2.5.8 3.5-3.3-1.8-3.2 1.8.7-3.5-2.6-2.5 3.6-.4z"/>'
    '<circle cx="80" cy="22" r="1.3" fill="#000" stroke="none"/><circle cx="30" cy="84" r="1.3" fill="#000" stroke="none"/>'),
 # harita koordinat noktaları (explorer)
 "map": svg(72, 72,
    '<path d="M0 .5H72M.5 0V72" stroke-dasharray="2 6" stroke-width="1"/>'
    '<path d="M36 33v6M33 36h6" />'),
}

# ---------- büyük tek filigran (watermark) ----------
WM = {
 # nişangah dürbünü (mil-dot)
 "scope": svg(400, 400,
    '<circle cx="200" cy="200" r="180" stroke-width="2"/><circle cx="200" cy="200" r="120"/>'
    '<circle cx="200" cy="200" r="6"/>'
    '<path d="M200 10v150M200 240v150M10 200h150M240 200h150" stroke-width="2"/>'
    '<path d="M190 60h20M190 100h20M190 300h20M190 340h20M60 190v20M100 190v20M300 190v20M340 190v20"/>'),
 # radar taraması
 "radar": svg(400, 400,
    '<circle cx="200" cy="200" r="190" stroke-width="2"/><circle cx="200" cy="200" r="140"/>'
    '<circle cx="200" cy="200" r="90"/><circle cx="200" cy="200" r="40"/>'
    '<path d="M200 10v380M10 200h380" stroke-dasharray="3 7"/>'
    '<path d="M200 200L334 66" stroke-width="2.4"/>'
    '<path d="M200 200L334 66A190 190 0 0 1 390 200z" fill="#000" fill-opacity=".35" stroke="none"/>'
    '<circle cx="290" cy="150" r="5" fill="#000" stroke="none"/><circle cx="130" cy="270" r="4" fill="#000" stroke="none"/>'),
 # yükselen fiyat çizgisi
 "chart": svg(420, 300,
    '<path d="M10 290H410M10 10V290" stroke-width="2"/>'
    '<path d="M10 230h400M10 170h400M10 110h400M10 50h400" stroke-dasharray="3 8"/>'
    '<path d="M20 250l50-30 40 16 50-60 40 20 60-80 40 24 60-90" stroke-width="3"/>'
    '<circle cx="360" cy="50" r="8" stroke-width="2.4"/>'),
 # saat kadranı (geçmiş)
 "clock": svg(360, 360,
    '<circle cx="180" cy="180" r="165" stroke-width="2"/><circle cx="180" cy="180" r="140"/>'
    '<path d="M180 20v20M180 320v20M20 180h20M320 180h20M67 67l14 14M279 279l14 14M293 67l-14 14M67 293l14-14" stroke-width="2"/>'
    '<path d="M180 180V80M180 180l70 40" stroke-width="3"/><circle cx="180" cy="180" r="6"/>'
    '<path d="M60 120A130 130 0 0 1 120 60" stroke-width="2"/><path d="M112 52l10 8-12 6"/>'),
 # terazi / iki ok (karşılaştırma)
 "compare": svg(400, 300,
    '<path d="M200 20v250M120 270h160M60 70h280" stroke-width="2.4"/>'
    '<path d="M60 70l-40 100h80zM340 70l-40 100h80z" stroke-width="2"/>'
    '<path d="M20 170a40 22 0 0 0 80 0M300 170a40 22 0 0 0 80 0" stroke-width="2"/>'
    '<circle cx="200" cy="20" r="8"/>'),
 # kasa (envanter / kasalar)
 "crate": svg(400, 320,
    '<rect x="30" y="80" width="340" height="210" rx="10" stroke-width="2.4"/>'
    '<path d="M30 140h340M30 230h340" stroke-width="2"/>'
    '<path d="M60 80V50a10 10 0 0 1 10-10h260a10 10 0 0 1 10 10v30" stroke-width="2"/>'
    '<rect x="175" y="120" width="50" height="40" rx="6" stroke-width="2"/><circle cx="200" cy="140" r="6"/>'
    '<path d="M50 100l20 20M330 100l20 20M50 270l20-20M330 270l20-20"/>'),
 # pusula / harita (explorer)
 "compass": svg(380, 380,
    '<circle cx="190" cy="190" r="170" stroke-width="2"/><circle cx="190" cy="190" r="150" stroke-dasharray="2 9"/>'
    '<path d="M190 60l26 130-26 130-26-130z" stroke-width="2"/><path d="M190 60l26 130h-52z" fill="#000" fill-opacity=".35" stroke="none"/>'
    '<path d="M60 190l130-22 130 22-130 22z"/>'
    '<path d="M190 4v24M190 352v24M4 190h24M352 190h24" stroke-width="2"/>'),
 # kupa (e-sporcular)
 "trophy": svg(360, 380,
    '<path d="M100 40h160v80a80 80 0 0 1-160 0z" stroke-width="2.4"/>'
    '<path d="M100 60H50v30a50 50 0 0 0 55 50M260 60h50v30a50 50 0 0 1-55 50" stroke-width="2"/>'
    '<path d="M180 200v60M130 340h100M140 340l10-80h60l10 80" stroke-width="2.4"/>'
    '<path d="M180 80l9 18 20 3-14 14 3 20-18-9-18 9 3-20-14-14 20-3z" stroke-width="2"/>'),
}

# sekme -> (tile, tile boyutu, filigran, filigran genişliği)
TABS = {
 "overview":  ("grid", "96px 96px", "scope", "min(46vw, 560px)"),
 "market":    ("candles", "120px 90px", "chart", "min(48vw, 600px)"),
 "inventory": ("iso", "80px 92px", "crate", "min(44vw, 540px)"),
 "compare":   ("hex", "56px 100px", "compare", "min(44vw, 540px)"),
 "history":   ("topo", "160px 60px", "clock", "min(40vw, 500px)"),
 "forecast":  ("radar", "64px 64px", "radar", "min(46vw, 580px)"),
 "alerts":    ("hazard", "28px 28px", "scope", "min(44vw, 540px)"),
 "explorer":  ("map", "72px 72px", "compass", "min(42vw, 520px)"),
 "cases":     ("diamond", "48px 48px", "crate", "min(44vw, 540px)"),
 "pros":      ("stars", "110px 110px", "trophy", "min(40vw, 480px)"),
}

out = []
out.append("""/* =========================================================
   SKINPULSE - SEKME ARKA PLAN DESENLERİ (bg-pattern.css)
   make_bg.py ile üretildi. Her sekmeye CS temalı, orijinal çizim
   bir desen + köşede büyük soluk filigran. Renk tema değişkeninden:
   koyu temada sarı, açık temada koyu gri. Paneller opak olduğu için
   desen sadece boş alanlarda görünür; yazı okunurluğu etkilenmez.
   Geri almak için: HTML'lerdeki bg-pattern.css / bg-pattern.js satırını silin.
========================================================= */

:root {
    --bgp-color: rgba(245, 197, 24, 0.10);
    --bgp-wm-color: rgba(245, 197, 24, 0.085);
}
html[data-theme="light"] {
    --bgp-color: rgba(20, 26, 34, 0.07);
    --bgp-wm-color: rgba(20, 26, 34, 0.07);
}

body::before,
body::after {
    content: "";
    position: fixed;
    pointer-events: none;
    z-index: -1;
}

/* Tekrar eden desen: kenarlara doğru belirgin, ortada (içerik) soluk */
body::before {
    inset: 0;
    background-color: var(--bgp-color);
    -webkit-mask-image: var(--bgp-tile), radial-gradient(ellipse 75% 70% at 50% 45%, rgba(0,0,0,.5), #000 100%);
            mask-image: var(--bgp-tile), radial-gradient(ellipse 75% 70% at 50% 45%, rgba(0,0,0,.5), #000 100%);
    -webkit-mask-size: var(--bgp-size), 100% 100%;
            mask-size: var(--bgp-size), 100% 100%;
    -webkit-mask-repeat: repeat, no-repeat;
            mask-repeat: repeat, no-repeat;
    -webkit-mask-composite: source-in;
            mask-composite: intersect;
    transition: opacity .3s ease;
}

/* Büyük filigran: sağ alt köşede, yarısı ekran dışında */
body::after {
    right: calc(var(--bgp-wm-w) * -0.18);
    bottom: calc(var(--bgp-wm-w) * -0.14);
    width: var(--bgp-wm-w);
    aspect-ratio: 1 / 1;
    background-color: var(--bgp-wm-color);
    -webkit-mask: var(--bgp-wm) center / contain no-repeat;
            mask: var(--bgp-wm) center / contain no-repeat;
    transform: rotate(-8deg);
}

/* Varsayılan (tanımsız sekme / diğer sayfalar) */
body {
""")
t, sz, w, ww = TABS["overview"]
out.append(f"    --bgp-tile: {TILES[t]};\n    --bgp-size: {sz};\n    --bgp-wm: {WM[w]};\n    --bgp-wm-w: {ww};\n}}\n\n")
for tab, (t, sz, w, ww) in TABS.items():
    if tab == "overview":
        continue
    out.append(f'body[data-bg-tab="{tab}"] {{\n    --bgp-tile: {TILES[t]};\n    --bgp-size: {sz};\n'
               f'    --bgp-wm: {WM[w]};\n    --bgp-wm-w: {ww};\n}}\n\n')

# sekmesi olmayan sayfalar: <body data-bg-page="...">
PAGES = {
 "intro": ("candles", "120px 90px", "chart", "min(46vw, 620px)"),
 "skins": ("diamond", "48px 48px", "crate", "min(40vw, 500px)"),
 "skin":  ("hex", "56px 100px", "scope", "min(42vw, 520px)"),
 "404":   ("hazard", "28px 28px", "compass", "min(50vw, 560px)"),
}
out.append("/* Sekmesi olmayan sayfalar: tanıtım, skin listesi, skin sayfası, 404 */\n")
for page, (t, sz, w, ww) in PAGES.items():
    out.append(f'body[data-bg-page="{page}"] {{\n    --bgp-tile: {TILES[t]};\n    --bgp-size: {sz};\n'
               f'    --bgp-wm: {WM[w]};\n    --bgp-wm-w: {ww};\n}}\n\n')

out.append("""/* Uyarı şeridi çok yoğun olmasın */
body[data-bg-tab="alerts"] { --bgp-color: rgba(245, 197, 24, 0.06); }
html[data-theme="light"] body[data-bg-tab="alerts"] { --bgp-color: rgba(20, 26, 34, 0.05); }
body[data-bg-page="404"] { --bgp-color: rgba(245, 197, 24, 0.05); }
html[data-theme="light"] body[data-bg-page="404"] { --bgp-color: rgba(20, 26, 34, 0.045); }
/* Tanıtım sayfasının eski düz ızgarası yerine bu desen kullanılır */
body[data-bg-page] .i-grid { display: none; }

/* Mobil: filigran küçük ve daha soluk, desen biraz daha seyrek */
@media (max-width: 720px) {
    body::after { --bgp-wm-w: 78vw; opacity: .7; }
    body::before {
        -webkit-mask-image: var(--bgp-tile), linear-gradient(#000, rgba(0,0,0,.45) 30%, rgba(0,0,0,.45) 70%, #000);
                mask-image: var(--bgp-tile), linear-gradient(#000, rgba(0,0,0,.45) 30%, rgba(0,0,0,.45) 70%, #000);
    }
}

@media print {
    body::before, body::after { display: none; }
}
""")
open(sys.argv[1], "w", encoding="utf-8").write("".join(out))
print("ok")
