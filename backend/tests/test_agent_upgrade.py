"""The agent upgrade: staff names, one shared password, the drafting agent for students and staff, messages to
students, the admin's user page, learning by itself, and the SQLite / PostgreSQL database layer."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
import db  # noqa: E402
import drafting  # noqa: E402
import people as people_module  # noqa: E402
from conftest import sign_in  # noqa: E402

STUDENT = "12300001"
FAN = {"subject": "Fan", "description": "The ceiling fan in my room 214 is not working since yesterday",
       "hostel": "Boys Hostel-04"}


class FakeAI:
    """Stands in for the Azure AI model: records what it was sent, answers what the test says."""
    label = "fake"

    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def complete_json(self, system, user, max_tokens=500):
        self.prompts.append(user)
        return self.answer(user)

    def classify(self, text, examples=()):
        raise RuntimeError("not used here")


@pytest.fixture()
def staff_names(tmp_path, monkeypatch):
    f = tmp_path / "desks.csv"
    f.write_text('desk,staff\nD08,Ms. Test Person::99999\nD165,"11111-First Fixer, 22222-Second Fixer"\n', encoding="utf-8")
    monkeypatch.setattr(app_module, "people", people_module.People(f))
    app_module.seed_accounts()


def file_fan(client):
    """File the fan complaint the way the form does: with the router's first suggestion."""
    headers = sign_in(client, STUDENT)
    top = client.post("/api/route", json=FAN).json()["suggestions"][0]
    r = client.post("/api/requests", json={**FAN, "topic_id": top["topic_id"]}, headers=headers).json()
    return r, headers


# ---------------------------------------------------------------- names and sign-in

def test_names_are_parsed_from_both_formats():
    assert people_module.parse_people("Mr. A B::123") == ["Mr. A B"]
    assert people_module.parse_people("123-A B, 456-C D") == ["A B", "C D"]


def test_desks_show_the_person_and_staff_sign_in_by_name(anon, staff_names):
    admin = sign_in(anon, "admin")
    d08 = next(d for d in anon.get("/api/desks", headers=admin).json() if d["desk"] == "D08")
    assert d08["name"] == "Ms. Test Person"
    block = next(d for d in anon.get("/api/desks", headers=admin).json() if d["desk"] == "D165")
    assert block["name"] == "First Fixer +1"
    me = anon.get("/api/auth/me", headers=sign_in(anon, "ms. test person")).json()
    assert me["desk"] == "D08" and me["name"] == "Ms. Test Person"


def test_one_person_on_two_desks_signs_in_once_and_works_both(anon, tmp_path, monkeypatch):
    f = tmp_path / "desks.csv"
    f.write_text("desk,staff\nD08,Mr. Two Desks::1\nD165,1-Mr. Two Desks\n", encoding="utf-8")
    monkeypatch.setattr(app_module, "people", people_module.People(f))
    app_module.seed_accounts()
    r, _ = file_fan(anon)  # goes to D165, the Boys Hostel-04 maintenance desk
    staff = sign_in(anon, "Mr. Two Desks")
    me = anon.get("/api/auth/me", headers=staff).json()
    assert me["desk"] == "D08" and me["desks"] == ["D08", "D165"]
    queue = anon.get("/api/requests?desk=D165&status=open", headers=staff).json()
    assert any(q["id"] == r["id"] for q in queue)
    assert anon.post(f"/api/requests/{r['id']}/draft", json={"desk": "D165"}, headers=staff).status_code == 200
    assert anon.get("/api/requests?desk=D30&status=open", headers=staff).status_code == 403


def test_filed_request_names_the_person_at_the_desk(anon, staff_names):
    r, headers = file_fan(anon)
    assert r["desk"] == "D165" and r["desk_name"] == "First Fixer +1"
    assert r["desk_names"]["D165"] == "First Fixer +1"


def test_every_account_shares_the_demo_password(client):
    assert sign_in(client, "D08") and sign_in(client, STUDENT)
    client.post("/api/users", json={"role": "staff", "username": "S1001", "name": "New Staff", "desk": "D08"})
    assert sign_in(client, "S1001")


# ---------------------------------------------------------------- the drafting agent

def test_compose_without_ai_tidies_the_students_words(anon):
    out = anon.post("/api/compose", json={"query": "wifi not working in my room", "title": "Wi-Fi problem"}).json()
    assert out == {"subject": "Wi-Fi problem", "description": "Wifi not working in my room.", "by": "tidy"}


def test_compose_with_ai_masks_personal_details_and_puts_them_back(anon, monkeypatch):
    ai = FakeAI(lambda user: {"subject": "Fan not working", "description": f"The fan in {user.split(' in ')[1]}"})
    monkeypatch.setattr(app_module, "fallback", ai)
    out = anon.post("/api/compose", json={"query": "fan nhi chal raha in room 214, call 9876543210"}).json()
    assert out["by"] == "ai" and "room 214" in out["description"] and "9876543210" in out["description"]
    assert "214" not in ai.prompts[0] and "9876543210" not in ai.prompts[0] and "[P1]" in ai.prompts[0]


def test_staff_draft_learns_from_the_reply_the_desk_sent(anon):
    r, _ = file_fan(anon)
    staff = sign_in(anon, r["desk"])
    first = anon.post(f"/api/requests/{r['id']}/draft", json={}, headers=staff).json()
    assert first["by"] == "template" and first["reply"].startswith("Dear Student")
    sent = "Dear Student, the electrician replaced the fan regulator today."
    assert anon.post(f"/api/requests/{r['id']}/resolve", json={"note": sent}, headers=staff).status_code == 200
    r2, _ = file_fan(anon)
    second = anon.post(f"/api/requests/{r2['id']}/draft", json={}, headers=staff).json()
    assert second == {"reply": sent, "by": "past_reply"}
    # Saved: asking again returns the same draft without writing a new one.
    assert anon.post(f"/api/requests/{r2['id']}/draft", json={}, headers=staff).json() == second


def test_staff_draft_with_ai_uses_the_desks_past_replies(anon, monkeypatch):
    r, _ = file_fan(anon)
    staff = sign_in(anon, r["desk"])
    anon.post(f"/api/requests/{r['id']}/resolve", json={"note": "Dear Student, fixed it."}, headers=staff)
    r2, _ = file_fan(anon)
    ai = FakeAI(lambda user: {"reply": "Dear Student, an electrician will visit [P1] today."})
    monkeypatch.setattr(app_module, "fallback", ai)
    out = anon.post(f"/api/requests/{r2['id']}/draft", json={}, headers=staff).json()
    assert out["by"] == "ai" and "room 214" in out["reply"]
    assert "Dear Student, fixed it." in ai.prompts[0] and "room 214" not in ai.prompts[0]


def test_only_the_desk_holding_it_gets_a_draft(anon):
    r, _ = file_fan(anon)
    assert anon.post(f"/api/requests/{r['id']}/draft", json={}, headers=sign_in(anon, "D08")).status_code == 409


# ---------------------------------------------------------------- messages to the student

def test_student_gets_a_message_when_filed_forwarded_and_resolved(anon):
    r, student = file_fan(anon)
    staff = sign_in(anon, r["desk"])
    moved = anon.post(f"/api/requests/{r['id']}/not-mine", json={}, headers=staff).json()
    anon.post(f"/api/requests/{r['id']}/resolve", json={"note": "Done."}, headers=sign_in(anon, moved["desk"]))
    inbox = anon.get("/api/notifications", headers=student).json()
    assert [n["kind"] for n in inbox["items"]] == ["resolved", "moved", "filed"] and inbox["unseen"] == 3
    assert "don't need to file it again" in inbox["items"][1]["text"] and "Done." in inbox["items"][0]["text"]
    anon.post("/api/notifications/seen", headers=student)
    assert anon.get("/api/notifications", headers=student).json()["unseen"] == 0
    assert anon.get("/api/notifications", headers=staff).status_code == 403


# ---------------------------------------------------------------- the admin's users page

def test_admin_adds_lists_and_removes_users(client, anon):
    assert client.post("/api/users", json={"role": "student", "username": "12399999", "name": "Added Student",
                                           "hostel": "Girls Hostel-02"}).status_code == 200
    assert client.post("/api/users", json={"role": "student", "username": "12AB", "name": "Bad"}).status_code == 422
    assert client.post("/api/users", json={"role": "staff", "username": "S2", "name": "X", "desk": "D999"}).status_code == 422
    assert client.post("/api/users", json={"role": "student", "username": "12399999", "name": "Again"}).status_code == 409
    students = client.get("/api/users?role=student").json()
    assert any(u["username"] == "12399999" and u["hostel"] == "Girls Hostel-02" for u in students)
    assert "password" not in students[0]
    assert anon.get("/api/users", headers=sign_in(anon, "D08")).status_code == 403
    assert client.delete("/api/users/admin").status_code == 400
    assert client.delete("/api/users/12399999").json() == {"ok": True}
    assert anon.post("/api/auth/login", json={"username": "12399999", "password": "demo123"}).status_code == 401


# ---------------------------------------------------------------- learning by itself

def test_a_resolved_forward_starts_learning_once_enough_pile_up(anon, monkeypatch):
    started = []
    monkeypatch.setattr(app_module, "AUTO_LEARN", True)
    monkeypatch.setattr(app_module, "AUTO_LEARN_EVERY", 1)
    monkeypatch.setattr(app_module, "_start_learning", lambda corrections, trigger, wait=False: started.append(trigger))
    r, _ = file_fan(anon)
    moved = anon.post(f"/api/requests/{r['id']}/not-mine", json={}, headers=sign_in(anon, r["desk"])).json()
    assert not started  # a move alone is not a confirmed correction
    anon.post(f"/api/requests/{r['id']}/resolve", json={"note": "Done."}, headers=sign_in(anon, moved["desk"]))
    assert started == ["a forwarded request was resolved"]


def test_corrections_already_there_at_start_wait_for_new_ones(anon, monkeypatch):
    """After a restart without relearning, only corrections that came in since count toward a retrain."""
    started = []
    monkeypatch.setattr(app_module, "AUTO_LEARN", True)
    monkeypatch.setattr(app_module, "AUTO_LEARN_EVERY", 2)
    monkeypatch.setattr(app_module, "_start_learning", lambda corrections, trigger, wait=False: started.append(trigger))
    monkeypatch.setattr(app_module.store, "corrections", lambda limit=6, confirmed=False: [("t", "x")] * 9)
    monkeypatch.setattr(app_module, "learn_baseline", 9)  # 9 were in the database when the server started
    assert app_module.maybe_learn("test") is False
    monkeypatch.setattr(app_module.store, "corrections", lambda limit=6, confirmed=False: [("t", "x")] * 11)
    assert app_module.maybe_learn("test") is not False and started == ["test"]


def test_no_learning_when_it_is_switched_off(anon, monkeypatch):
    monkeypatch.setattr(app_module, "AUTO_LEARN", False)
    assert app_module.maybe_learn("test", every=1) is False


# ---------------------------------------------------------------- the database layer

def test_postgres_dialect_translation():
    assert db._pg_sql("select * from t where a = ? and b like '%x'") == "select * from t where a = %s and b like '%%x'"
    assert db._pg_sql("insert or ignore into users (a) values (?)") == "insert into users (a) values (%s) on conflict do nothing"
    ddl = db._pg_ddl("id integer primary key autoincrement, data blob not null, seconds real")
    assert "identity" in ddl and "bytea" in ddl and "double precision" in ddl
    row = db.Row(["a", "b"], (1, 2))
    assert row["b"] == 2 and row[0] == 1 and dict(row) == {"a": 1, "b": 2}


def test_meta_reports_which_database_is_in_use(anon):
    assert anon.get("/api/meta").json()["database"] in ("sqlite", "postgres")


def test_protect_and_restore_round_trip():
    safe, found = drafting.protect("mail me at a.b@lpu.in, room no 12, reg 12312345")
    assert "lpu.in" not in safe and "12312345" not in safe and "room no 12" not in safe
    assert drafting.restore(safe, found) == "mail me at a.b@lpu.in, room no 12, reg 12312345"


def test_everything_written_survives_a_restart(tmp_path):
    """A restart opens a new connection: every kind of write must already be saved (on SQLite this once
    failed for writes made outside a transaction)."""
    from conftest import fresh_store
    from store import Store

    store, cleanup = fresh_store(tmp_path)
    store.add_user({"username": "12311111", "name": "Saved Student", "role": "student", "password": "x"})
    store.add_session("tok", "12311111", "2999-01-01T00:00:00+05:30")
    rid = store.create({"subject": "S", "description": "D", "topic_id": "", "route_id": "", "desk": "TRIAGE",
                        "suggestions": [], "student_pick": "picked_manually", "engine": "test", "priority": "normal",
                        "due_on": None, "respond_by": None, "urgency_reasons": [], "student": "12311111",
                        "query": "my words"})["id"]
    store.notify("12311111", rid, "filed", "sent")
    store.set_reply_draft(rid, "Dear Student, done.", "template")
    store.add_answer_feedback("file:x", True)
    again = Store(store.db.target)  # the restart
    try:
        assert again.user("12311111")["name"] == "Saved Student"
        assert again.session_user("tok")["username"] == "12311111"
        assert again.get(rid)["query"] == "my words"
        assert [n["text"] for n in again.notifications("12311111")] == ["sent"]
        assert again.reply_draft(rid) == ("Dear Student, done.", "template")
        assert again.answer_feedback() == {"helpful": 1, "not_helpful": 0}
    finally:
        again.db.conn.close()
        cleanup(store)


def test_a_failed_transaction_saves_nothing(tmp_path):
    from conftest import fresh_store

    store, cleanup = fresh_store(tmp_path)
    try:
        with pytest.raises(RuntimeError):
            with store.db.transaction():
                store.notify("12311111", "R-1", "filed", "half done")
                raise RuntimeError("boom")
        assert store.notifications("12311111") == []
    finally:
        cleanup(store)
