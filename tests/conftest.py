"""Testler gerçek market.db'ye dokunmaz ve internete çıkmaz.

Her test oturumu geçici bir veritabanı kullanır; requests çağrıları
hata verecek şekilde değiştirilir, böylece Steam'e istek gitmez.

Veritabanı her test dosyasının başında ilk haline döner: bir dosyanın eklediği
skin ve fiyatlar başka bir dosyanın sonucunu değiştirmez.
"""

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_tmp_dir = tempfile.mkdtemp(prefix="cs2-test-")
os.environ["CS2_DB_PATH"] = str(Path(_tmp_dir) / "test.db")
os.environ.pop("STEAM_LOGIN_SECURE", None)
# Hesap testleri geçici SQLite kullanır (gerçek Postgres'e dokunmaz).
os.environ.pop("DATABASE_URL", None)
os.environ["CS2_ACCOUNTS_DB"] = str(Path(_tmp_dir) / "accounts.db")
# Boş veritabanıyla başla: yayın için hazırlanan tohum kopya testlere yüklenmesin.
os.environ["CS2_SEED_DB"] = str(Path(_tmp_dir) / "seed-yok.db.gz")


# Proje klasöründeki gerçek .env okunmasın: Steam çerezi varken testler Steam'i deneyip bekliyordu.
import steam_history  # noqa: E402
from server import assistant as _assistant  # noqa: E402

steam_history.ENV_PATH = _assistant.ENV_PATH = Path(_tmp_dir) / "env-yok"


def _offline(*args, **kwargs):
    raise requests.ConnectionError("Testlerde internet kapalı")


requests.get = _offline
requests.post = _offline
requests.Session.get = _offline


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    import main

    # "with" kullanılmadığı için arka plan görevleri başlamaz.
    return TestClient(main.app)


@pytest.fixture(scope="session")
def _empty_database():
    """Tabloları kurulmuş, test verisi eklenmemiş veritabanının kopyası."""
    import main  # noqa: F401 - tabloları kurar
    from server import config

    copy = sqlite3.connect(":memory:", check_same_thread=False)
    source = sqlite3.connect(config.DB_PATH)
    source.backup(copy)
    source.close()
    yield copy
    copy.close()


@pytest.fixture(scope="module", autouse=True)
def _isolated_database(_empty_database):
    from server import config, speed

    target = sqlite3.connect(config.DB_PATH)
    _empty_database.backup(target)
    target.close()
    speed.clear()
