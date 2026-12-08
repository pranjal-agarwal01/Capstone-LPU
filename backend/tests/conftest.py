"""Shared test set-up: a fresh database per test with the demo accounts in it.

`client` is signed in as the admin (who can file requests and act for any desk), so the older
tests read as before; `sign_in` gives the headers for any other account.
"""
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# The API tests run on rules + ML, so they never download the embedding model and their numbers
# stay put; test_part_12.py tests the semantic matcher on its own.
os.environ["SEMANTIC_MATCHER"] = "off"
os.environ["MOCK_DEMO_DATA"] = "off"  # tests start from an empty database
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
from store import Store  # noqa: E402

DEMO_PASSWORD = "demo123"


def sign_in(client: TestClient, username: str, password: str = DEMO_PASSWORD) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password}, headers={})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def anon(tmp_path, monkeypatch):
    """A client that is not signed in, on a fresh database."""
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    monkeypatch.setattr(app_module, "store", Store(tmp_path / "test.db"))
    monkeypatch.setattr(app_module, "fallback", None)
    monkeypatch.setattr(app_module, "ai_cache", {})
    monkeypatch.setattr(app_module, "ml", app_module.ml)  # a retrain in one test must not leak into the next
    monkeypatch.setattr(app_module, "learning", {"status": "idle", "started_at": None, "finished_at": None,
                                                 "result": None, "error": None})
    monkeypatch.setattr(app_module, "eval_state", {"status": "idle", "report": None, "model": None, "error": None,
                                                   "finished_at": None})
    app_module.seed_accounts()
    app_module.reload_answers()  # the circulars index, without circulars from earlier tests
    return TestClient(app_module.app)


@pytest.fixture()
def client(anon):
    anon.headers.update(sign_in(anon, "admin"))
    return anon
