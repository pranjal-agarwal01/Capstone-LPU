"""Tests for Parts 11 and 13–16. Run from the backend folder: python -m pytest -q"""
import json
import sys
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
import foundry_fallback  # noqa: E402
import urgency  # noqa: E402
from store import Store  # noqa: E402

TIMETABLE = "aai/academics/academics-concerns/time-table"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "store", Store(tmp_path / "test.db"))
    monkeypatch.setattr(app_module, "fallback", None)
    monkeypatch.setattr(app_module, "ai_cache", {})
    return TestClient(app_module.app)


# Part 11: the ML classifier copes with wording the rules engine has no keyword for.
def test_ml_classifier_ranks_a_paraphrase():
    top = [tid for tid, _ in app_module.ml.predict("my class schedule clashes, two lectures at the same hour", 3)]
    assert TIMETABLE in top


# Part 14: deadlines and safety words.
@pytest.mark.parametrize("text, priority, due", [
    ("Placement drive tomorrow, my duty leave is not marked", "high", "2026-12-03"),
    ("Exam on Monday and my admit card is not generated", "medium", "2026-12-07"),
    ("Electric shock from the switch board", "high", None),
    ("fan not working", "normal", None),
    ("My room number is 5/11 in the block", "normal", None),  # a room number is not a date
])
def test_urgency(text, priority, due):
    u = urgency.assess(text, datetime(2026, 12, 2, 11, 0))
    assert (u["priority"], u["due_on"]) == (priority, due)


def test_filed_request_carries_priority_and_comes_first_in_the_queue(client):
    calm = client.post("/api/requests", json={"description": "my timetable shows two classes at once", "topic_id": TIMETABLE}).json()
    urgent = client.post("/api/requests", json={"description": "timetable clash and my exam is tomorrow", "topic_id": TIMETABLE}).json()
    assert urgent["priority"] == "high" and calm["priority"] == "normal"
    queue = client.get(f"/api/requests?desk={urgent['desk']}&status=open").json()
    assert [r["id"] for r in queue][:2] == [urgent["id"], calm["id"]]


# Part 13: the Foundry model, faked so no key is needed.
class FakeFoundry:
    label = "Azure AI Foundry (test)"

    def __init__(self):
        self.calls = []

    def classify(self, text, examples=()):
        self.calls.append((text, list(examples)))
        return {"topic_id": TIMETABLE, "confidence": 0.8, "alternatives": [], "reason": "Asks to change class timings."}


def test_ai_only_when_asked_and_unsure(client, monkeypatch):
    fake = FakeFoundry()
    monkeypatch.setattr(app_module, "fallback", fake)
    body = {"description": "zzz unusual wording qqq about class slots"}  # nothing the router recognises
    assert client.post("/api/route", json=body).json()["suggestions"][0]["engine"] != "ai"
    assert fake.calls == []  # typing never calls the AI
    r = client.post("/api/route", json={**body, "use_ai": True}).json()
    assert r["suggestions"][0]["engine"] == "ai" and r["suggestions"][0]["topic_id"] == TIMETABLE
    client.post("/api/route", json={**body, "use_ai": True})
    assert len(fake.calls) == 1  # the same text is answered from the cache
    sure = {"description": "tap leaking in washroom of BH-4", "use_ai": True}
    client.post("/api/route", json=sure)
    assert len(fake.calls) == 1  # a confident answer never calls the AI


def test_staff_corrections_are_sent_to_the_ai(client, monkeypatch):
    fake = FakeFoundry()
    r = client.post("/api/requests", json={"description": "section change because of a long gap", "topic_id":
                                          "aai/academics/academics-concerns/elective-polling"}).json()
    client.post(f"/api/requests/{r['id']}/move", json={"desk": r["desk"], "route_id": app_module.router.topics[TIMETABLE].routes[""]["route_id"]})
    monkeypatch.setattr(app_module, "fallback", fake)
    client.post("/api/route", json={"description": "zzz unusual wording qqq about class slots", "use_ai": True})
    assert fake.calls and fake.calls[0][1] == [("section change because of a long gap", TIMETABLE)]


def test_foundry_request_masks_text_and_rejects_unknown_topics(monkeypatch):
    for k, v in {"FOUNDRY_ENDPOINT": "https://example.openai.azure.com", "FOUNDRY_API_KEY": "test",
                 "FOUNDRY_DEPLOYMENT": "gpt-4o-mini"}.items():
        monkeypatch.setenv(k, v)
    sent = {}

    def fake_post(url, headers, json, timeout):
        sent.update(url=url, body=json)
        answer = {"topic_id": answers.pop(0), "confidence": 0.7, "alternatives": ["nope"], "reason": "x"}
        return httpx.Response(200, json={"choices": [{"message": {"content": __import__("json").dumps(answer)}}]},
                              request=httpx.Request("POST", url))

    answers = [TIMETABLE, "made/up/topic"]
    monkeypatch.setattr(foundry_fallback.httpx, "post", fake_post)
    f = foundry_fallback.load(app_module.router.topics)
    out = f.classify("call me on 9876543210 about my timetable")
    assert out["topic_id"] == TIMETABLE and out["alternatives"] == []
    assert "/openai/deployments/gpt-4o-mini/chat/completions" in sent["url"]
    assert "9876543210" not in json.dumps(sent["body"])
    with pytest.raises(ValueError):
        f.classify("anything")


# Part 16: dashboard numbers.
def test_dashboard_stats(client):
    r = client.post("/api/requests", json={"description": "timetable clash, exam tomorrow", "topic_id": TIMETABLE}).json()
    client.post(f"/api/requests/{r['id']}/resolve", json={"desk": r["desk"], "note": "fixed"})
    s = client.get("/api/stats").json()
    assert s["requests"] == 1 and s["by_priority"] == {"high": 1}
    desk = next(d for d in s["desks"] if d["desk"] == r["desk"])
    assert desk["received"] == 1 and desk["resolved"] == 1 and s["avg_hours_to_resolve"] is not None


# Part 19: one server for the API and the site.
def test_site_is_served_next_to_the_api(client):
    if not (app_module.ROOT / "frontend" / "dist" / "index.html").exists():
        pytest.skip("run npm run build first")
    assert "<div id=\"root\">" in client.get("/").text
    assert client.get("/api/meta").json()["topics"] == 305


def test_foundry_drops_a_setting_the_model_refuses(monkeypatch):
    for k, v in {"FOUNDRY_ENDPOINT": "https://example.openai.azure.com", "FOUNDRY_API_KEY": "test",
                 "FOUNDRY_DEPLOYMENT": "gpt-6-luna"}.items():
        monkeypatch.setenv(k, v)
    bodies = []

    def fake_post(url, headers, json, timeout):
        bodies.append(dict(json))
        req = httpx.Request("POST", url)
        if "temperature" in json:
            return httpx.Response(400, request=req, json={"error": {"code": "unsupported_value", "param": "temperature",
                                                                    "message": "Only the default (1) value is supported."}})
        answer = {"topic_id": TIMETABLE, "confidence": 0.9, "alternatives": [], "reason": "x"}
        return httpx.Response(200, request=req, json={"choices": [{"message": {"content": __import__("json").dumps(answer)}}]})

    monkeypatch.setattr(foundry_fallback.httpx, "post", fake_post)
    f = foundry_fallback.load(app_module.router.topics)
    assert f.classify("timetable clash")["topic_id"] == TIMETABLE
    assert "max_tokens" not in bodies[0] and bodies[0]["max_completion_tokens"] == 2000
    f.classify("another timetable clash")
    assert len(bodies) == 3 and "temperature" not in bodies[2]  # remembered, so no second failed call
