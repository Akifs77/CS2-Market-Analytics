"""Testler gerçek market.db'ye dokunmaz ve internete çıkmaz.

Her test oturumu geçici bir veritabanı kullanır; requests çağrıları
hata verecek şekilde değiştirilir, böylece Steam'e istek gitmez.
"""

import os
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
