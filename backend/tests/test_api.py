"""API tests for Parts 8–10. Run from the backend folder: python -m pytest -q"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
from store import Store  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "store", Store(tmp_path / "test.db"))
    monkeypatch.setattr(app_module, "fallback", None)
    return TestClient(app_module.app)


def test_routes_a_maintenance_request_to_the_block_desk(client):
    r = client.post("/api/route", json={"subject": "Tap leakage", "description": "tap leaking in washroom of BH-4"}).json()
    top = r["suggestions"][0]
    assert top["path"][1] == "Maintenance / Electrical"
    assert top["place"] == "BH-4" and top["desk"]


def test_hostel_topic_uses_the_profile_hostel(client):
    r = client.post("/api/route", json={"description": "mess food is very bad and cold", "hostel": "Boys Hostel-04"}).json()
    hostel = next(s for s in r["suggestions"] if s["path"][1] == "Residential Services")
    assert hostel["place"] == "Boys Hostel-04" and hostel["place_source"] == "profile"


def test_topic_without_place_must_be_given_one(client):
    r = client.post("/api/requests", json={"description": "geyser not working",
                                           "topic_id": "mec/maintenance-electrical/plumbing/geyser-problem"})
    assert r.status_code == 422
    r = client.post("/api/requests", json={"description": "geyser not working", "place": "BH-4",
                                           "topic_id": "mec/maintenance-electrical/plumbing/geyser-problem"})
    assert r.status_code == 200 and r.json()["desk"]


def test_no_topic_goes_to_triage(client):
    r = client.post("/api/requests", json={"description": "something odd happened"}).json()
    assert r["desk"] == "TRIAGE" and r["events"][0]["kind"] == "filed"


def test_not_my_department_moves_to_a_new_desk_and_logs_it(client):
    filed = client.post("/api/requests", json={
        "subject": "Fee not updated", "description": "paid semester fee but ums still shows pending",
        "topic_id": "aai/academics/academics-concerns/time-table",
    }).json()
    first = filed["desk"]
    queue = client.get(f"/api/requests?desk={first}&status=open").json()
    assert queue[0]["next_desk"]["desk"] != first

    moved = client.post(f"/api/requests/{filed['id']}/not-mine", json={"desk": first}).json()
    assert moved["desk"] != first
    assert moved["events"][-1]["kind"] == "moved" and moved["events"][-1]["from_desk"] == first

    # The old desk can no longer act on it, the new one can resolve it.
    assert client.post(f"/api/requests/{filed['id']}/resolve", json={"desk": first}).status_code == 409
    done = client.post(f"/api/requests/{filed['id']}/resolve", json={"desk": moved["desk"]}).json()
    assert done["status"] == "resolved"


def test_not_my_department_never_returns_to_a_desk_that_had_it(client):
    filed = client.post("/api/requests", json={"description": "wifi not working in my room",
                                               "topic_id": "aai/academics/academics-concerns/time-table"}).json()
    seen = {filed["desk"]}
    rid, desk = filed["id"], filed["desk"]
    for _ in range(4):
        moved = client.post(f"/api/requests/{rid}/not-mine", json={"desk": desk}).json()
        desk = moved["desk"]
        if desk == "TRIAGE":
            break
        assert desk not in seen
        seen.add(desk)


def test_manual_route_pick_and_stats(client):
    route = "aai/records-and-certificates/records-and-certificates/certificates-s-degree-academic-transcript"
    r = client.post("/api/requests", json={"description": "need my transcript", "route_id": route}).json()
    assert r["route_id"] == route and r["desk"] != "TRIAGE"
    assert client.post("/api/requests", json={"description": "x y z", "route_id": "no/such/route"}).status_code == 400
    stats = client.get("/api/stats").json()
    assert stats["requests"] == 1 and stats["open"] == 1
