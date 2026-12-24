"""Fiyat geçmişi sunucu yeniden başlayınca kaybolmamalı (server/history_store.py).

Uzak depo olarak geçici bir SQLite dosyası (accounts.db yerine) kullanılır;
CS2_TEST_PG verilirse aynı testler gerçek bir Postgres'te de çalışır.
"""

import asyncio
import os
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from server import accounts, config, db, history_store as hs, market_all, skinport_fallback

TODAY = datetime.now(timezone.utc).date()
OLD = (TODAY - timedelta(days=10)).isoformat()
NOW = TODAY.isoformat()
REDLINE = "AK-47 | Redline"


def fresh_process(monkeypatch):
    monkeypatch.setattr(hs, "_seen", {})
    monkeypatch.setattr(hs, "_known_items", set())
    monkeypatch.setattr(hs, "_state", {"days_restored": False, "saved_at": None, "error": None})


@pytest.fixture(params=["sqlite"] + (["postgres"] if os.environ.get("CS2_TEST_PG") else []))
def server(request, tmp_path, monkeypatch):
    """restart(): diski siler, tohumdan kurar, yeni süreç gibi başlatır."""
    monkeypatch.setenv("CS2_HISTORY_SYNC", "1")
    monkeypatch.setattr(accounts, "ACCOUNTS_DB", tmp_path / "remote.db")
    monkeypatch.setattr(accounts, "DATABASE_URL",
                        os.environ["CS2_TEST_PG"] if request.param == "postgres" else "")
    if request.param == "postgres":
        with accounts._connect() as conn:
            conn.execute("DROP TABLE IF EXISTS sp_history")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "seed.db")
    db.init_db()
    db.ensure_history_table()
    db.init_feature_tables()
    market_all.init_market_tables()

    def restart(restore=True):
        shutil.copy(tmp_path / "seed.db", tmp_path / "live.db")
        monkeypatch.setattr(config, "DB_PATH", tmp_path / "live.db")
        fresh_process(monkeypatch)
        if restore:
            assert hs.restore_core() and hs.restore_days()

    restart(restore=False)
    return restart


def run(sql, *params):
    with db.get_connection() as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def snap(day, price, name="X"):
    run("INSERT OR REPLACE INTO market_snap_daily VALUES (?, ?, ?, 7)", name, day, price)


def price(day, value, source=None, name=REDLINE):
    run("INSERT INTO price_history (item_id, recorded_at, price, source) "
        "SELECT id, ?, ?, ? FROM items WHERE name = ?", day + "T10:00:00+00:00", value, source, name)


SNAPS = "SELECT date, price FROM market_snap_daily ORDER BY date, market_hash_name"
PRICES = "SELECT substr(recorded_at, 1, 10), price, source FROM price_history ORDER BY 1, 2"


def test_history_survives_restart(server):
    snap(OLD, 1.5), snap(NOW, 2.5), price(OLD, 24.0), price(NOW, 25.0, "skinport")
    assert hs.save() > 0
    server()
    assert run(SNAPS) == [(OLD, 1.5), (NOW, 2.5)]
    assert run(PRICES) == [(OLD, 24.0, None), (NOW, 25.0, "skinport")]


def test_second_save_writes_only_changes(server):
    snap(OLD, 1.5), snap(NOW, 2.5), price(NOW, 25.0)
    hs.save()
    assert hs.save() == 0
    snap(NOW, 2.6)
    assert hs.save() == 1
    server()
    assert run(SNAPS) == [(OLD, 1.5), (NOW, 2.6)]
    assert hs.save() == 0


def test_added_and_deleted_items_survive(server):
    hs.save()
    run("INSERT INTO items (name, price, change, market_hash_name) VALUES ('Yeni', 5, '0%', 'Yeni (Field-Tested)')")
    price(NOW, 5.0, name="Yeni")
    run("DELETE FROM items WHERE name = 'AWP | Asiimov'")
    hs.save()
    for _ in range(2):                 # silinen, sonraki açılışlarda da geri gelmesin
        server()
        names = {r[0] for r in run("SELECT name FROM items")}
        assert "Yeni" in names and "AWP | Asiimov" not in names and REDLINE in names
        assert run(PRICES) == [(NOW, 5.0, None)]
        hs.save()
    run("INSERT INTO items (name, price, change) VALUES ('AWP | Asiimov', 45, '0%')")
    hs.save()
    server()
    assert "AWP | Asiimov" in {r[0] for r in run("SELECT name FROM items")}


def test_failed_restore_never_overwrites_good_history(server, monkeypatch):
    snap(OLD, 1.5), snap(NOW, 2.5, "A"), price(NOW, 25.0)
    hs.save()
    server(restore=False)
    real = accounts._connect
    monkeypatch.setattr(accounts, "_connect", lambda: (_ for _ in ()).throw(OSError("gizli-adres")))
    assert hs.restore_core() is False and hs.restore_days() is False and hs.save() == 0
    assert hs.status()["error"] == "OSError"          # adres sızmaz
    monkeypatch.setattr(accounts, "_connect", real)
    snap(NOW, 3.5, "B"), price(NOW, 26.0, "skinport")
    hs.save()
    server()
    assert run(SNAPS) == [(OLD, 1.5), (NOW, 2.5), (NOW, 3.5)]
    assert run(PRICES) == [(NOW, 25.0, None)]         # gerçek fiyat tahmine yenilmez


def test_old_server_closing_after_new_one_started(server, monkeypatch):
    snap(NOW, 1.0, "A")
    hs.save()
    server()                                          # yeni sunucu geri yükledi
    mine = dict(hs._seen)
    snap(NOW, 2.0, "B")
    hs._seen.update(mine)
    hs.save()                                         # eski sunucu kapanırken yazdı
    run("DELETE FROM market_snap_daily WHERE market_hash_name = 'B'")
    snap(NOW, 3.0, "C")
    monkeypatch.setattr(hs, "_seen", mine)            # yeni sunucu bunu bilmiyor
    hs.save()
    server()
    assert run(SNAPS) == [(NOW, 1.0), (NOW, 2.0), (NOW, 3.0)]


def test_shutdown_saves(server):
    snap(NOW, 9.0)
    asyncio.run(hs.save_on_shutdown())
    server()
    assert run(SNAPS) == [(NOW, 9.0)]


def test_personal_data_is_not_stored(server):
    run("INSERT INTO price_alerts (item_id, condition, target_price, created_at) VALUES (1, 'below', 5, 'x')")
    hs.save()
    with accounts._connect() as conn:
        assert {r[0] for r in conn.execute("SELECT kind FROM sp_history").fetchall()} == {"items"}


def test_off_without_database(monkeypatch):
    monkeypatch.delenv("CS2_HISTORY_SYNC", raising=False)
    monkeypatch.setattr(accounts, "DATABASE_URL", "")
    assert not hs.enabled() and hs.save() == 0 and hs.restore_core() is False
    monkeypatch.setattr(accounts, "DATABASE_URL", "postgres://x")
    assert hs.enabled()


def test_steam_ratio_survives_restart(server):
    """Oran her açılışta bugünkü fiyatla yeniden hesaplanıp gerçek değişimi silmesin."""
    skinport_fallback.init_tables()
    put = ("INSERT OR REPLACE INTO skinport_ratio (item_id, ratio, steam_last_date, computed_at) "
           "SELECT id, ?, ?, 'x' FROM items WHERE name = ?")
    ratio = "SELECT ratio FROM skinport_ratio"
    run(put, 1.4, OLD, REDLINE)
    assert hs.save() > 0
    server(restore=False)
    skinport_fallback.init_tables()
    run(put, 1.1, OLD, REDLINE)              # tohumdan yeniden hesaplanan
    assert hs.restore_core()
    assert run(ratio) == [(1.4,)]
    run(put, 1.2, NOW, REDLINE)              # Steam yeni cevap verdi: eskisi ezmez
    hs._seen.clear()
    assert hs.save() > 0 and run(ratio) == [(1.2,)]
