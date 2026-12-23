"""Ön yüz dosyalarını kurulum sırasında sıkıştırır (.hazir/).

Dockerfile çağırır; böylece sunucu yeni açıldığında ilk ziyaretçi sıkıştırmayı beklemez.
Kullanım: python tools/hazirla.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import site, static_cache  # noqa: E402


def main() -> int:
    pages = [site.version_assets(p.read_text(encoding="utf-8")) for p in sorted(ROOT.glob("*.html"))]
    return static_cache.prepare(ROOT, pages)


if __name__ == "__main__":
    print(f"Hazır sıkıştırılmış dosya: {main()}")
