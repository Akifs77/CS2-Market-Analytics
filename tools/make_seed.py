"""Yayın için tohum veritabanı (seed/seed.db.gz) hazırlar.

Sunucudaki (Render vb.) disk kalıcı değildir: sunucu her yeniden
başladığında veritabanı bu dosyadan kurulur. Böylece takip edilen
skinler, Steam fiyat geçmişi ve günlük piyasa kayıtları hazır gelir.

Kişisel veriler (alarmlar, bildirimler, envanter) ve önbellekler
tohuma KOPYALANMAZ.

Kullanım (proje klasöründe):
    backend\\.venv\\Scripts\\python tools\\make_seed.py
"""

import gzip
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "market.db"
TARGET = ROOT / "seed" / "seed.db.gz"

# Boşaltılacak tablolar: kişisel veya geçici.
EMPTY_TABLES = ["price_alerts", "notification_history", "inventory", "steam_cache", "fx_cache",
                "bot_chats", "bot_alerts", "bot_meta"]


def main():
    if not SOURCE.exists():
        sys.exit(f"Veritabanı bulunamadı: {SOURCE}")

    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "seed.db"
        src = sqlite3.connect(SOURCE)
        dst = sqlite3.connect(copy)
        src.backup(dst)          # açık veritabanından güvenli kopya
        src.close()

        tables = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for name in EMPTY_TABLES:
            if name in tables:
                dst.execute(f"DELETE FROM {name}")
        dst.commit()
        dst.execute("VACUUM")
        counts = {
            name: dst.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in sorted(tables) if name != "sqlite_sequence"
        }
        dst.close()

        TARGET.parent.mkdir(parents=True, exist_ok=True)
        with open(copy, "rb") as f_in, gzip.open(TARGET, "wb", compresslevel=9) as f_out:
            shutil.copyfileobj(f_in, f_out)

    print(f"Hazır: {TARGET.relative_to(ROOT)} ({TARGET.stat().st_size / 1e6:.1f} MB)")
    for name, count in counts.items():
        print(f"  {name:22} {count}")


if __name__ == "__main__":
    main()
