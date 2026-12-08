"""Tests for Parts 15 (learning loop), 18 (evaluation and form trial) and 19 (sign-in and roles).
Run from the backend folder: python -m pytest -q"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
import auth  # noqa: E402
import evaluation  # noqa: E402
from conftest import sign_in  # noqa: E402

TIMETABLE = "aai/academics/academics-concerns/time-table"
ELECTIVE = "aai/academics/academics-concerns/elective-polling"
MESS = "Mess"
STUDENT, OTHER_STUDENT = "12300001", "12300002"  # Boys Hostel-04, Girls Hostel-02


def file_as(client, headers, **body):
    r = client.post("/api/requests", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- Part 19: sign-in

def test_passwords_are_hashed_and_checked():
    h = auth.hash_password("secret1")
    assert "secret1" not in h and auth.check_password("secret1", h)
    assert not auth.check_password("secret2", h) and not auth.check_password("x", "not-a-hash")


def test_sign_in_me_and_sign_out(anon):
    assert anon.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    assert anon.post("/api/auth/login", json={"username": "nobody", "password": "demo123"}).status_code == 401
    h = sign_in(anon, STUDENT)
    me = anon.get("/api/auth/me", headers=h).json()
    assert me == {"username": STUDENT, "name": me["name"], "role": "student", "desk": None, "hostel": "Boys Hostel-04",
                  "desks": []}
    assert sign_in(anon, "triage")  # desk codes work in any case
    anon.post("/api/auth/logout", headers=h)
    assert anon.get("/api/auth/me", headers=h).status_code == 401


def test_demo_password_can_be_changed_and_is_then_hidden(anon, monkeypatch, tmp_path):
    assert anon.get("/api/meta").json()["demo"]["password"] == "demo123"
    monkeypatch.setenv("DEMO_PASSWORD", "a-better-one")
    monkeypatch.setattr(app_module, "store", app_module.Store(tmp_path / "other.db"))
    app_module.seed_accounts()
    assert anon.get("/api/meta").json()["demo"]["password"] is None
    assert anon.post("/api/auth/login", json={"username": "admin", "password": "demo123"}).status_code == 401
    assert sign_in(anon, "admin", "a-better-one")


def test_register_a_student(anon):
    body = {"username": "12345678", "name": "New Student", "password": "pass1234", "hostel": "Boys Hostel-01"}
    r = anon.post("/api/auth/register", json=body)
    assert r.status_code == 200 and r.json()["user"]["role"] == "student" and r.json()["token"]
    assert anon.post("/api/auth/register", json=body).status_code == 409
    assert anon.post("/api/auth/register", json={**body, "username": "12AB"}).status_code == 422
    assert anon.post("/api/auth/register", json={**body, "username": "87654321", "hostel": "Nowhere"}).status_code == 400
    # Demo rule: every account uses the shared password, whatever the student typed.
    assert sign_in(anon, "12345678")
    assert anon.post("/api/auth/login", json={"username": "12345678", "password": "pass1234"}).status_code == 401
    no_password = anon.post("/api/auth/register", json={"username": "87654321", "name": "Another Student"})
    assert no_password.status_code == 200 and sign_in(anon, "87654321")


def test_each_role_sees_only_what_it_should(anon):
    assert anon.post("/api/route", json={"description": "fan not working"}).status_code == 200  # typing needs no account
    assert anon.post("/api/requests", json={"description": "fan not working"}).status_code == 401
    student = sign_in(anon, STUDENT)
    staff = sign_in(anon, "TRIAGE")
    for path in ("/api/requests", "/api/stats", "/api/eval", "/api/learning"):
        assert anon.get(path, headers=student).status_code == 403, path
    assert anon.get("/api/my/requests", headers=staff).status_code == 403
    assert anon.post("/api/demo/reset", headers=staff).status_code == 403
    assert anon.post("/api/learning/retrain", headers=staff).status_code == 403


def test_student_files_and_tracks_their_own_request(anon):
    student, other = sign_in(anon, STUDENT), sign_in(anon, OTHER_STUDENT)
    # No hostel in the body: the profile's hostel places the mess complaint.
    r = file_as(anon, student, description="mess food is very bad and cold",
                topic_id=next(t.topic_id for t in app_module.router.topics.values() if t.sub_category == MESS))
    assert r["hostel"] == "Boys Hostel-04" and r["student"] == STUDENT and r["desk"] != "TRIAGE"
    # A day scholar can say so explicitly, which overrides the profile.
    r2 = file_as(anon, student, description="something odd happened", hostel=None)
    assert r2["hostel"] is None and r2["desk"] == "TRIAGE"

    mine = anon.get("/api/my/requests", headers=student).json()
    assert [x["id"] for x in mine] == [r2["id"], r["id"]] and mine[1]["desk_label"]
    assert anon.get("/api/my/requests", headers=other).json() == []
    assert anon.get(f"/api/requests/{r['id']}", headers=student).status_code == 200
    assert anon.get(f"/api/requests/{r['id']}", headers=other).status_code == 404


def test_staff_work_only_their_own_desk_and_reply_to_the_student(anon):
    student = sign_in(anon, STUDENT)
    r = file_as(anon, student, description="timetable shows two classes at the same time", topic_id=TIMETABLE)
    desk = r["desk"]
    staff = sign_in(anon, desk)
    other_desk = next(d for d in app_module.DESK_LABELS if d not in (desk, "TRIAGE"))
    elsewhere = sign_in(anon, other_desk)

    queue = anon.get("/api/requests?status=open", headers=staff).json()  # no desk given: their own
    assert [x["id"] for x in queue] == [r["id"]] and queue[0]["next_desk"]
    assert anon.get(f"/api/requests?desk={other_desk}", headers=staff).status_code == 403
    assert anon.get(f"/api/requests/{r['id']}", headers=elsewhere).status_code == 404
    assert anon.post(f"/api/requests/{r['id']}/resolve", json={}, headers=elsewhere).status_code == 409
    assert anon.post(f"/api/requests/{r['id']}/resolve", json={"desk": desk}, headers=elsewhere).status_code == 403

    done = anon.post(f"/api/requests/{r['id']}/resolve", json={"note": "Clash fixed in UMS"}, headers=staff).json()
    assert done["status"] == "resolved"
    mine = anon.get("/api/my/requests", headers=student).json()
    assert mine[0]["status"] == "resolved" and mine[0]["reply"] == "Clash fixed in UMS"


def test_admin_says_which_desk_they_act_for(client):
    r = client.post("/api/requests", json={"description": "timetable clash", "topic_id": TIMETABLE}).json()
    assert client.post(f"/api/requests/{r['id']}/resolve", json={}).status_code == 422
    assert client.post(f"/api/requests/{r['id']}/resolve", json={"desk": r["desk"]}).status_code == 200


# ---------------------------------------------------------------- Part 14 + 19: escalation

def test_unanswered_requests_are_escalated_twice_then_stay_overdue(client):
    r = client.post("/api/requests", json={"description": "timetable shows two classes at once", "topic_id": TIMETABLE}).json()
    assert r["priority"] == "normal"
    assert app_module.escalate_overdue() == 0  # nothing is overdue yet

    later = "2099-01-01T10:00:00+05:30"
    assert app_module.escalate_overdue(later) == 1
    got = app_module.store.get(r["id"])
    assert got["priority"] == "medium" and got["respond_by"] > later
    assert got["events"][-1]["kind"] == "escalated" and "medium" in got["events"][-1]["note"]

    assert app_module.escalate_overdue("2099-02-01T10:00:00+05:30") == 1
    assert app_module.store.get(r["id"])["priority"] == "high"
    assert app_module.escalate_overdue("2099-03-01T10:00:00+05:30") == 0  # capped at two

    # The dashboard lists it for the admin, and the desk's queue shows how often it was escalated.
    s = client.get("/api/stats").json()
    assert s["escalated"][0]["id"] == r["id"] and s["escalated"][0]["escalations"] == 2
    queue = client.get(f"/api/requests?desk={r['desk']}").json()
    assert queue[0]["escalated"] == 2
    # The desk's route history (Journey) is unchanged by escalations.
    assert [e["kind"] for e in queue[0]["events"]] == ["filed", "escalated", "escalated"]


# ---------------------------------------------------------------- Part 15: learning loop

def test_retrain_learns_a_staff_correction(client, monkeypatch):
    assert client.post("/api/learning/retrain?wait=true").status_code == 409  # nothing to learn yet
    text = "zqx section swap needed because of my long gap between lectures"
    r = client.post("/api/requests", json={"description": text, "topic_id": ELECTIVE}).json()
    moved = client.post(f"/api/requests/{r['id']}/move", json={
        "desk": r["desk"], "route_id": app_module.router.topics[TIMETABLE].routes[""]["route_id"]}).json()
    # Moved but not yet resolved: the new desk may be wrong too, so it is not learned from yet.
    status = client.get("/api/learning").json()
    assert (status["corrections_available"], status["corrections_unconfirmed"]) == (0, 1)
    assert client.post("/api/learning/retrain?wait=true").status_code == 409
    client.post(f"/api/requests/{r['id']}/resolve", json={"desk": moved["desk"]})
    status = client.get("/api/learning").json()
    assert (status["corrections_available"], status["corrections_unconfirmed"]) == (1, 0)

    small_test = [c for c in evaluation.synthetic_test_cases()][:6]
    monkeypatch.setattr(evaluation, "synthetic_test_cases", lambda: small_test)
    before = app_module.ml
    out = client.post("/api/learning/retrain?wait=true").json()
    assert out["status"] == "done", out["error"]
    res = out["result"]
    assert res["corrections"] == 1 and res["test_n"] == 6
    assert res["corrections_right_after"] >= res["corrections_right_before"]
    assert res["corrections_right_after"] == 1.0  # the corrected request now routes to where staff sent it
    assert (app_module.ml is not before) == res["kept"]
    assert client.get("/api/learning").json()["corrections_in_model"] == (1 if res["kept"] else 0)


# ---------------------------------------------------------------- Part 18: evaluation and trial

def test_replay_reports_every_engine(client, monkeypatch):
    cases = evaluation.synthetic_test_cases()[:4]
    real = evaluation.real_cases(app_module.router)[:4]
    monkeypatch.setattr(evaluation, "synthetic_test_cases", lambda: cases)
    monkeypatch.setattr(evaluation, "real_cases", lambda router: real)
    out = client.get("/api/eval?wait=true").json()
    assert out["status"] == "done", out["error"]
    rep = out["report"]
    for name in ("synthetic_test", "real"):
        assert rep[name]["n"] == 4
        for engine in ("rules", "ml", "combined"):
            assert 0 <= rep[name][engine]["top1"] <= rep[name][engine]["top3"] <= 1
        assert sum(b["n"] for b in rep[name]["by_confidence"].values()) == 4
    assert rep["real"]["students_own_pick"]["n"] <= 4 and rep["days_per_forward"] > 0
    assert client.get("/api/eval").json()["status"] == "done"  # cached until the model changes


def test_trial_is_counterbalanced_and_scored_on_the_server(anon):
    a = anon.get("/api/trial/scenarios?participant=P01").json()
    b = anon.get("/api/trial/scenarios?participant=P02").json()
    assert len(a) == evaluation.TRIAL_SIZE and [s["id"] for s in a] == [s["id"] for s in b]
    assert sorted(s["form"] for s in a) == ["new"] * 4 + ["old"] * 4
    assert a[0]["form"] != b[0]["form"]  # half the participants start on each form
    assert all("topic_id" not in s for s in a)  # the answer never reaches the browser
    assert anon.get("/api/trial/scenarios?participant=x").status_code == 422

    right = next(s for s in app_module.TRIAL if s["id"] == a[0]["id"])["topic_id"]
    assert anon.post("/api/trial/results", json={"participant": "P01", "scenario_id": a[0]["id"], "form": a[0]["form"],
                                                 "seconds": 41.5, "topic_id": right}).json() == {"saved": True}
    anon.post("/api/trial/results", json={"participant": "P01", "scenario_id": a[-1]["id"], "form": a[-1]["form"],
                                          "seconds": 80, "topic_id": None})
    assert anon.post("/api/trial/results", json={"participant": "P01", "scenario_id": "nope", "form": "old",
                                                 "seconds": 1}).status_code == 400
    s = evaluation.trial_summary(app_module.store.trial_results())
    assert s["participants"] == 1
    assert s["forms"][a[0]["form"]] == {"n": 1, "correct": 1.0, "median_seconds": 41.5}
    assert s["forms"][a[-1]["form"]]["correct"] == 0.0
    assert s["days_saved_per_100"] is not None


def test_reset_keeps_accounts(client):
    client.post("/api/requests", json={"description": "timetable clash", "topic_id": TIMETABLE})
    assert client.post("/api/demo/reset").json() == {"ok": True}
    assert client.get("/api/stats").json()["requests"] == 0
    assert client.get("/api/auth/me").status_code == 200
