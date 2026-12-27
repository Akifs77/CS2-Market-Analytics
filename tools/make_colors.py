"""Skin görsellerinden renk paletleri çıkarır -> seed/renkler.json (server/renk.py okur).

Kullanım (kendi bilgisayarında, yeni skinler çıkınca):
    pip install pillow numpy
    python tools/make_colors.py                    # yalnızca yeni skinler
    python tools/make_colors.py --hepsi            # hepsini yeniden

Görseller Steam'in resim sunucusundan küçük boyda, saniyede en çok ~8 tane indirilir ve
tools/.renk-onbellek klasöründe tutulur. Sitede çalışmaz, sunucuya paket eklemez.

Silahın boyanmayan parçaları (namlu, şarjör, dürbün) her desende aynı görünür. Aynı silahın bütün
görselleri aynı pozda olduğu için bu pikseller bulunup palete katılmaz; yoksa her skin "siyah" çıkardı.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "seed" / "renkler.json"
CACHE = Path(__file__).resolve().parent / ".renk-onbellek"
CATALOG = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"
SIZE = (128, 96)
WORKERS = 4
MIN_SHARE = 0.03
MAX_COLOURS = 5


def fetch(url: str) -> np.ndarray | None:
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".png")
    if not path.exists():
        for wait in (0, 3, 10):
            time.sleep(wait or 0.5)
            try:
                res = requests.get(url.rstrip("/") + "/128fx96f", timeout=30)
                res.raise_for_status()
                path.write_bytes(res.content)
                break
            except requests.RequestException as error:
                last = error
        else:
            print("  indirilemedi:", type(last).__name__, file=sys.stderr)
            return None
    try:
        image = Image.open(io.BytesIO(path.read_bytes())).convert("RGBA")
    except OSError:
        path.unlink(missing_ok=True)
        return None
    canvas = Image.new("RGBA", SIZE)
    image.thumbnail(SIZE)
    canvas.paste(image, ((SIZE[0] - image.width) // 2, (SIZE[1] - image.height) // 2))
    return np.asarray(canvas)


def to_oklab(rgb: np.ndarray) -> np.ndarray:
    c = rgb.astype(np.float32) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = np.cbrt(c @ np.array([[0.4122214708, 0.2119034982, 0.0883024619],
                                [0.5363325363, 0.6806995451, 0.2817188376],
                                [0.0514459929, 0.1073969566, 0.6299787005]], dtype=np.float32))
    return lms @ np.array([[0.2104542553, 1.9779984951, 0.0259040371],
                           [0.7936177850, -2.4285922050, 0.7827717662],
                           [-0.0040720468, 0.4505937099, -0.8086757660]], dtype=np.float32)


def painted_mask(images: list[np.ndarray]) -> np.ndarray | None:
    """Desenden desene değişen pikseller. Az örnekte ayırt edilemez: None."""
    if len(images) < 8:
        return None
    stack = np.stack([to_oklab(i[..., :3]) for i in images])
    alpha = np.stack([i[..., 3] for i in images]) > 128
    centre = np.median(stack, axis=0)
    near = (np.linalg.norm(stack - centre, axis=-1) < 0.05) & alpha
    seen = np.maximum(alpha.sum(axis=0), 1)
    return near.sum(axis=0) / seen < 0.6


def palette(image: np.ndarray, mask: np.ndarray | None) -> list:
    solid = image[..., 3] > 200
    chosen = solid & mask if mask is not None else solid
    if chosen.sum() < 0.12 * solid.sum():
        chosen = solid
    rgb = image[chosen][:, :3]
    if len(rgb) < 30:
        return []
    lab = to_oklab(rgb)
    # Göz renkli bölgeyi griden önce görür (Redline'ın ince kırmızı şeridi gibi): ton farkı açıklık
    # farkından ağır sayılır, canlı pikselin payı da büyür.
    space = lab * np.array([0.8, 2.5, 2.5], dtype=np.float32)
    weight = 1 + 14 * np.linalg.norm(lab[:, 1:], axis=1)
    # Belirlenimci k-ortalama: başlangıç noktaları birbirinden en uzak pikseller.
    centres = [np.median(space, axis=0)]
    for _ in range(8):
        d = np.min([np.linalg.norm(space - c, axis=1) for c in centres], axis=0)
        centres.append(space[np.argsort(d)[int(len(d) * 0.985)]])
    centres = np.array(centres)
    for _ in range(12):
        label = np.argmin(np.linalg.norm(space[:, None] - centres[None], axis=2), axis=1)
        centres = np.array([space[label == k].mean(axis=0) if (label == k).any() else centres[k]
                            for k in range(len(centres))])
    groups = [(centres[k], label == k) for k in range(len(centres)) if (label == k).any()]
    # Birbirine yakın öbekler tek renktir.
    merged: list = []
    for centre, member in sorted(groups, key=lambda g: -weight[g[1]].sum()):
        twin = next((m for m in merged if np.linalg.norm(m[0] - centre) < 0.15), None)
        if twin:
            twin[1] = twin[1] | member
        else:
            merged.append([centre, member])
    out = []
    for _, member in sorted(merged, key=lambda g: -weight[g[1]].sum())[:MAX_COLOURS]:
        share = float(weight[member].sum() / weight.sum())
        if share >= MIN_SHARE:
            # Öbeğin tipik rengi: canlı piksellere ağırlık veren ortalama, gölgeler rengi kirletmesin.
            w = weight[member] ** 2
            r, g, b = (rgb[member] * w[:, None]).sum(axis=0) / w.sum()
            out.append([f"#{int(r):02x}{int(g):02x}{int(b):02x}", round(share, 2)])
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hepsi", action="store_true", help="var olan paletleri de yeniden çıkar")
    parser.add_argument("--sinir", type=int, default=0, help="deneme için en çok bu kadar skin")
    args = parser.parse_args()

    CACHE.mkdir(exist_ok=True)
    known = {} if args.hepsi or not OUT.exists() else json.loads(OUT.read_text(encoding="utf-8"))
    skins: dict[str, dict] = {}
    for s in requests.get(CATALOG, timeout=60).json():
        if s.get("image") and s.get("name"):
            skins.setdefault(s["name"], s)
    weapons = {(s.get("weapon") or {}).get("name") for n, s in skins.items() if n not in known}
    # Boyasız parçaları bulmak için yeni skinin silahının bütün görselleri gerekir.
    todo = [(n, s) for n, s in skins.items() if (s.get("weapon") or {}).get("name") in weapons]
    if args.sinir:
        todo = todo[:args.sinir]
    print(f"{len(skins)} skin, {len(todo)} görsel")

    with ThreadPoolExecutor(WORKERS) as pool:
        images = dict(zip([n for n, _ in todo], pool.map(lambda x: fetch(x[1]["image"]), todo)))
    by_weapon: dict = {}
    for name, s in todo:
        if images[name] is not None:
            by_weapon.setdefault((s.get("weapon") or {}).get("name"), []).append(name)
    result = dict(known)
    for names in by_weapon.values():
        mask = painted_mask([images[n] for n in names])
        for name in names:
            if name not in known:
                colours = palette(images[name], mask)
                if colours:
                    result[name] = colours
    lines = ",\n".join(f"{json.dumps(n, ensure_ascii=False)}: {json.dumps(result[n])}" for n in sorted(result))
    OUT.write_text("{\n" + lines + "\n}\n", encoding="utf-8")
    print(f"{len(result)} palet -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
