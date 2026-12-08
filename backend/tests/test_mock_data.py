"""The mock demo history (data/mock/demo_seed.json) and the mock evaluation on the Evaluation page."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
from conftest import sign_in  # noqa: E402

SEED = json.loads(app_module.MOCK_SEED.read_text(encoding="utf-8"))["requests"]


def test_only_the_admin_loads_mock_history(client, anon):
    staff = sign_in(anon, "TRIAGE")
    assert anon.post("/api/demo/load-mock", headers=staff).status_code == 403
    r = client.post("/api/demo/load-mock").json()
    assert r == {"ok": True, "loaded": len(SEED)}
    # Loading again replaces the history instead of adding to it.
    client.post("/api/demo/load-mock")
    assert client.get("/api/stats").json()["requests"] == len(SEED)


def test_mock_history_fills_queues_dashboard_and_my_requests(client, anon):
    client.post("/api/demo/load-mock")
    stats = client.get("/api/stats").json()
    assert stats["requests"] == len(SEED)
    assert stats["moved_by_staff"] == sum(any(e["kind"] == "moved" for e in r["events"]) for r in SEED)
    assert stats["avg_hours_to_resolve"] and stats["avg_hours_to_resolve"] > 0
    mine = anon.get("/api/my/requests", headers=sign_in(anon, "12300001")).json()
    assert len(mine) == sum(r["student"] == "12300001" for r in SEED) > 0
    # Times are relative to now: nothing is in the future, and the oldest is about six weeks back.
    rows = client.get("/api/requests").json()
    created = sorted(r["created_at"] for r in rows)
    assert created[-1] <= app_module.store_now()
    assert created[0] >= (app_module.datetime.now(app_module.IST) - app_module.timedelta(days=50)).isoformat()


def test_a_new_request_after_the_mock_history_gets_the_next_id(client):
    client.post("/api/demo/load-mock")
    r = client.post("/api/requests", json={"subject": "Fan", "description": "fan not working in my room",
                                            "hostel": "Boys Hostel-04"}).json()
    assert r["id"] == f"R-{len(SEED) + 1:05d}"


def test_evaluation_page_gets_the_mock_numbers_marked_as_mock(client):
    mock = client.get("/api/eval").json()["mock"]
    assert mock["dataset"]["requests"] == 2000
    assert mock["eval"]["mock"] is True
    assert mock["eval"]["deployed"] in ("cards_only", "cards_plus_mock")
    days = mock["eval"]["days_saved"][mock["eval"]["deployed"]]
    assert days["old_form_misroute_rate"] > days["new_form_misroute_rate"]["accepts_first_choice"]
