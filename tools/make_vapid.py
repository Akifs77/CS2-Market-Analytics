"""Telefon bildirimleri için sabit VAPID anahtar çifti üretir.

Kullanım:
    python tools/make_vapid.py

Çıkan iki satırı Render > Environment'a (veya yerel .env'e) ekle:
    CS2_VAPID_PUBLIC_KEY=...
    CS2_VAPID_PRIVATE_KEY=...

Ayarlamazsan da çalışır: sunucu anahtarı kendisi üretir. Sabit anahtar,
sunucu her yeniden kurulduğunda (Render'da her yayında) tarayıcıların
yeniden abone olmak zorunda kalmasını önler.
ÖZEL anahtarı (PRIVATE) kimseyle paylaşma, GitHub'a koyma.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.push import generate_keypair  # noqa: E402

public, private = generate_keypair()
print(f"CS2_VAPID_PUBLIC_KEY={public}")
print(f"CS2_VAPID_PRIVATE_KEY={private}")
