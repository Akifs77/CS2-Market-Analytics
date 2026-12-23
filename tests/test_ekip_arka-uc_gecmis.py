"""Yeniden açılışta skin numaraları ve son piyasa tablosu korunur (server/history_store.py)."""

from server import history_store as hs
from test_history_store import NOW, fresh_process, price, run, server  # noqa: F401 - ortak kurulum

IDS = "SELECT name, id FROM items ORDER BY id"


def add(name):
    run("INSERT INTO items (name, price, change, market_hash_name) VALUES (?, 5, '0%', ?)", name, name + " (FT)")


def test_ids_stay_the_same_after_a_delete(server):  # noqa: F811
    for name in "ABC":
        add(name)
    price(NOW, 7.0, name="C")
    run("DELETE FROM items WHERE name = 'B'")
    before = run(IDS)
    hs.save()
    for _ in range(2):
        server()
        assert run(IDS) == before
        assert run("SELECT i.name, h.price FROM price_history h JOIN items i ON i.id = h.item_id") == [("C", 7.0)]
        hs.save()


def test_deleted_id_is_never_given_to_another_skin(server):  # noqa: F811
    add("A"), add("B")
    gone = dict(run(IDS))["B"]
    run("DELETE FROM items WHERE name = 'B'")
    hs.save()
    server()
    add("Yeni")
    assert dict(run(IDS))["Yeni"] > gone


def test_shifted_ids_are_put_back_with_their_rows(server, monkeypatch):  # noqa: F811
    add("A"), add("B")
    a, b = dict(run(IDS))["A"], dict(run(IDS))["B"]
    hs.save()
    server(restore=False)
    add("Tohumda yeni"), add("B"), add("A")         # numaralar kaymış, biri depoda yok
    run("INSERT INTO steam_cache (item_id, fetched_at) SELECT id, name FROM items WHERE name IN ('A', 'B', 'Tohumda yeni')")
    fresh_process(monkeypatch)
    assert hs.restore_core()
    ids = dict(run(IDS))
    assert (ids["A"], ids["B"]) == (a, b) and ids["Tohumda yeni"] not in (a, b)
    assert run("SELECT COUNT(*) FROM items i JOIN steam_cache s ON s.item_id = i.id AND s.fetched_at = i.name") == [(3,)]


def test_package_without_ids_still_restores(server, monkeypatch):  # noqa: F811
    """Önceki sürümün yazdığı paket (ids / next yok)."""
    add("A")
    real = hs._read

    def old(conn, key, deleted=()):
        value = real(conn, key, deleted)
        return {k: v for k, v in value.items() if k not in ("ids", "next")} if key[0] == "items" else value

    monkeypatch.setattr(hs, "_read", old)
    hs.save()
    monkeypatch.setattr(hs, "_read", real)
    server()
    assert "A" in dict(run(IDS))


def market(value, at):
    run("DELETE FROM market_items")
    run("INSERT INTO market_items (market_hash_name, base_name, variant, h24_med, updated_at) "
        "VALUES ('X', 'X', 'normal', ?, ?)", value, at)
    run("INSERT OR REPLACE INTO market_meta VALUES ('market_fetched_at', ?)", at)


def test_last_market_table_replaces_the_seed_but_not_fresh_data(server):  # noqa: F811
    market(5.0, "2026-12-22T10:00:00+00:00")
    hs.save()
    server(restore=False)
    market(1.0, "2026-12-11T10:00:00+00:00")           # tohum
    assert hs.restore_market() is True
    assert run("SELECT h24_med FROM market_items") == [(5.0,)]
    server(restore=False)
    market(9.0, "2026-12-23T10:00:00+00:00")           # bu arada Skinport cevap verdi
    assert hs.restore_market() is False
    assert run("SELECT h24_med FROM market_items") == [(9.0,)]
