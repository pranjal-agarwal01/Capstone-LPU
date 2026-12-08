"""Shared test set-up: a fresh database per test with the demo accounts in it.

`client` is signed in as the admin (who can file requests and act for any desk), so the older
tests read as before; `sign_in` gives the headers for any other account.
"""
import os
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# The API tests run on rules + ML, so they never download the embedding model and their numbers
# stay put; test_part_12.py tests the semantic matcher on its own.
os.environ["SEMANTIC_MATCHER"] = "off"
os.environ["MOCK_DEMO_DATA"] = "off"  # tests start from an empty database
os.environ["AUTO_LEARN"] = "off"  # no background retrains between tests unless a test turns it on
# Tests always run on SQLite files of their own, never on backend/.env's DATABASE_URL (the shared demo database):
# an empty value blocks app.py from filling it in from .env, and store.py treats empty as "not set".
os.environ["DATABASE_URL"] = ""
# Not the dev server's backend/rms_demo.db: a running server would hold its lock.
os.environ["RMS_SQLITE_FILE"] = str(Path(__import__("tempfile").gettempdir()) / f"rms_test_import_{os.getpid()}.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
from store import Store  # noqa: E402

DEMO_PASSWORD = "demo123"
# Set TEST_DATABASE_URL to a PostgreSQL server to run every test on a fresh PostgreSQL database instead of SQLite.
TEST_PG = os.environ.get("TEST_DATABASE_URL")


def fresh_store(tmp_path):
    """A new, empty store: a SQLite file, or a new database on TEST_DATABASE_URL. Returns (store, cleanup)."""
    if not TEST_PG:
        return Store(tmp_path / "test.db"), lambda s: s.db.conn.close()
    import psycopg

    name = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(TEST_PG, autocommit=True) as c:
        c.execute(f"create database {name}")

    def cleanup(s):
        s.db.conn.close()
        with psycopg.connect(TEST_PG, autocommit=True) as c:
            c.execute(f"drop database if exists {name}")

    return Store(TEST_PG.rsplit("/", 1)[0] + "/" + name), cleanup


def sign_in(client: TestClient, username: str, password: str = DEMO_PASSWORD) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password}, headers={})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def anon(tmp_path, monkeypatch):
    """A client that is not signed in, on a fresh database."""
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    store, cleanup = fresh_store(tmp_path)
    monkeypatch.setattr(app_module, "store", store)
    monkeypatch.setattr(app_module, "fallback", None)
    monkeypatch.setattr(app_module, "ai_cache", {})
    monkeypatch.setattr(app_module, "ml", app_module.ml)  # a retrain in one test must not leak into the next
    monkeypatch.setattr(app_module, "learn_baseline", 0)
    monkeypatch.setattr(app_module, "learning", {"status": "idle", "started_at": None, "finished_at": None,
                                                 "result": None, "error": None, "trigger": None})
    monkeypatch.setattr(app_module, "eval_state", {"status": "idle", "report": None, "model": None, "error": None,
                                                   "finished_at": None})
    app_module.seed_accounts()
    app_module.reload_answers()  # the circulars index, without circulars from earlier tests
    yield TestClient(app_module.app)
    cleanup(store)


@pytest.fixture()
def client(anon):
    anon.headers.update(sign_in(anon, "admin"))
    return anon
