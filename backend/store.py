"""SQLite storage for the demo: requests and every step they take (filed, moved, resolved)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_FILE = Path(__file__).parent / "rms_demo.db"

SCHEMA = """
create table if not exists requests (
    id           text primary key,
    created_at   text not null,
    subject      text not null,
    description  text not null,
    hostel       text,               -- from the student's profile, used to place hostel/maintenance topics
    place        text,               -- hostel / library / sector / block the request is about
    topic_id     text not null,
    route_id     text not null,
    desk         text not null,      -- desk that holds it now ('TRIAGE' = human triage desk)
    status       text not null default 'open',
    suggestions  text not null,      -- what the router suggested when it was filed (JSON)
    student_pick text not null,      -- accepted_top / picked_suggestion / picked_manually
    engine       text not null
);
create table if not exists events (
    id          integer primary key autoincrement,
    request_id  text not null references requests(id),
    at          text not null,
    kind        text not null,       -- filed / moved / resolved
    by          text not null,       -- 'student' or a desk code
    from_desk   text,
    to_desk     text,
    from_route  text,
    to_route    text,
    note        text
);
create index if not exists events_request on events(request_id);
create index if not exists requests_desk on requests(desk, status);
-- Part 19: who can sign in, and their open sessions.
create table if not exists users (
    username    text primary key,    -- registration number for students, desk code for staff, 'admin'
    name        text not null,
    role        text not null,       -- student / staff / admin
    desk        text,                -- staff only: the desk whose queue they work
    hostel      text,                -- students only: profile hostel, used to place hostel topics
    password    text not null,       -- pbkdf2 hash, see auth.py
    created_at  text not null
);
create table if not exists sessions (
    token       text primary key,
    username    text not null references users(username),
    expires_at  text not null
);
-- Part 18: the old form vs new form trial with students.
create table if not exists trial_results (
    id           integer primary key autoincrement,
    at           text not null,
    participant  text not null,
    scenario_id  text not null,
    form         text not null,      -- old (category dropdowns) / new (describe first)
    seconds      real not null,
    topic_id     text not null,      -- what the participant filed it under ('' = triage)
    correct      integer not null
);
-- Part 17: circulars the admin added in the app (data/circulars/*.md are read from disk).
create table if not exists circulars (
    id          integer primary key autoincrement,
    title       text not null,
    source      text not null,
    date        text not null,
    text        text not null,
    added_at    text not null,
    added_by    text not null
);
-- Part 17: did an instant answer help? No text is kept, only which circular and the verdict.
create table if not exists answer_feedback (
    id           integer primary key autoincrement,
    at           text not null,
    circular_id  text not null,
    helpful      integer not null
);
-- Files a student attaches to a request (screenshots, receipts).
create table if not exists attachments (
    id            integer primary key autoincrement,
    request_id    text not null references requests(id),
    filename      text not null,
    content_type  text not null,
    size          integer not null,
    data          blob not null,
    added_at      text not null,
    added_by      text not null
);
create index if not exists attachments_request on attachments(request_id);
"""
# Added in Part 14; databases made before it get the columns on start-up.
URGENCY_COLUMNS = {"priority": "text not null default 'normal'", "due_on": "text", "respond_by": "text",
                   "urgency_reasons": "text not null default '[]'"}
# Added in Part 19: the signed-in student who filed the request.
LATER_COLUMNS = {**URGENCY_COLUMNS, "student": "text"}


# University time. Render's servers run on UTC, so times are stored with their offset.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path = DB_FILE):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        have = {r["name"] for r in self.db.execute("pragma table_info(requests)")}
        with self.db:
            for name, kind in LATER_COLUMNS.items():
                if name not in have:
                    self.db.execute(f"alter table requests add column {name} {kind}")

    def _row(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["suggestions"] = json.loads(d["suggestions"])
        d["urgency_reasons"] = json.loads(d["urgency_reasons"])
        d["events"] = [dict(e) for e in self.db.execute(
            "select * from events where request_id = ? order by id", (d["id"],))]
        return d

    def create(self, fields: dict) -> dict:
        with self.db:
            n = self.db.execute("select count(*) from requests").fetchone()[0] + 1
            rid = f"R-{n:05d}"
            self.db.execute(
                "insert into requests (id, created_at, subject, description, hostel, place, topic_id, route_id, desk,"
                " suggestions, student_pick, engine, priority, due_on, respond_by, urgency_reasons, student)"
                " values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, now(), fields["subject"], fields["description"], fields.get("hostel"), fields.get("place"),
                 fields["topic_id"], fields["route_id"], fields["desk"], json.dumps(fields["suggestions"]),
                 fields["student_pick"], fields["engine"], fields["priority"], fields["due_on"],
                 fields["respond_by"], json.dumps(fields["urgency_reasons"]), fields.get("student")))
            self.db.execute("insert into events (request_id, at, kind, by, to_desk, to_route) values (?,?,?,?,?,?)",
                            (rid, now(), "filed", "student", fields["desk"], fields["route_id"]))
        return self.get(rid)

    def get(self, rid: str) -> dict | None:
        r = self.db.execute("select * from requests where id = ?", (rid,)).fetchone()
        return self._row(r) if r else None

    def list(self, desk: str | None = None, status: str | None = None, student: str | None = None) -> list[dict]:
        q, args = "select * from requests where 1=1", []
        if desk:
            q, args = q + " and desk = ?", args + [desk]
        if status:
            q, args = q + " and status = ?", args + [status]
        if student:
            q, args = q + " and student = ?", args + [student]
        return [self._row(r) for r in self.db.execute(q + " order by created_at desc, id desc", args)]

    def move(self, rid: str, by: str, to: dict, note: str) -> dict:
        req = self.get(rid)
        with self.db:
            self.db.execute("update requests set topic_id = ?, route_id = ?, desk = ?, place = ? where id = ?",
                            (to["topic_id"], to["route_id"], to["desk"], to.get("place") or req["place"], rid))
            self.db.execute(
                "insert into events (request_id, at, kind, by, from_desk, to_desk, from_route, to_route, note)"
                " values (?,?,?,?,?,?,?,?,?)",
                (rid, now(), "moved", by, req["desk"], to["desk"], req["route_id"], to["route_id"], note))
        return self.get(rid)

    def resolve(self, rid: str, by: str, note: str) -> dict:
        with self.db:
            self.db.execute("update requests set status = 'resolved' where id = ?", (rid,))
            self.db.execute("insert into events (request_id, at, kind, by, note) values (?,?,?,?,?)",
                            (rid, now(), "resolved", by, note))
        return self.get(rid)

    def escalate(self, rid: str, priority: str, respond_by: str, note: str) -> None:
        """Part 14's escalation timer fired: raise the priority, restart the clock, log it."""
        with self.db:
            self.db.execute("update requests set priority = ?, respond_by = ? where id = ?", (priority, respond_by, rid))
            self.db.execute("insert into events (request_id, at, kind, by, note) values (?,?,?,?,?)",
                            (rid, now(), "escalated", "system", note))

    def overdue(self, at: str) -> list[dict]:
        """Open requests past their respond-by time, with how often each was escalated already."""
        rows = self.db.execute(
            "select r.id, r.priority, r.respond_by, (select count(*) from events e where e.request_id = r.id"
            " and e.kind = 'escalated') as escalations from requests r"
            " where r.status = 'open' and r.respond_by is not null and r.respond_by < ?", (at,))
        return [dict(r) for r in rows]

    def corrections(self, limit: int = 6, confirmed: bool = False) -> list[tuple[str, str]]:
        """Part 15: (request text, topic staff moved it to), newest first, for the AI to learn from.

        confirmed=True keeps only requests the desk they were moved to then resolved. A move alone
        only shows the first desk was wrong; "Not my department" sends it to the router's next guess,
        which can be wrong too. Retraining the classifier uses the confirmed ones only.
        """
        resolved = " and r.status = 'resolved'" if confirmed else ""
        rows = self.db.execute(
            "select r.subject, r.description, r.topic_id from requests r where r.topic_id != ''" + resolved +
            " and exists (select 1 from events e where e.request_id = r.id and e.kind = 'moved' and e.by != 'student')"
            " order by (select max(e.id) from events e where e.request_id = r.id) desc limit ?", (limit,))
        return [(f"{r['subject']}. {r['description']}" if r["subject"] else r["description"], r["topic_id"]) for r in rows]

    def desks_tried(self, rid: str) -> set[str]:
        rows = self.db.execute("select from_desk, to_desk from events where request_id = ?", (rid,))
        return {d for r in rows for d in r if d}

    # Part 19: accounts and sessions.
    def add_user(self, user: dict) -> None:
        with self.db:
            self.db.execute(
                "insert into users (username, name, role, desk, hostel, password, created_at) values (?,?,?,?,?,?,?)",
                (user["username"], user["name"], user["role"], user.get("desk"), user.get("hostel"),
                 user["password"], now()))

    def add_users(self, users: list[dict]) -> None:
        """Insert the accounts that are not there yet (demo seeding); existing ones are left alone."""
        with self.db:
            self.db.executemany(
                "insert or ignore into users (username, name, role, desk, hostel, password, created_at)"
                " values (?,?,?,?,?,?,?)",
                [(u["username"], u["name"], u["role"], u.get("desk"), u.get("hostel"), u["password"], now())
                 for u in users])

    def user(self, username: str) -> dict | None:
        r = self.db.execute("select * from users where username = ?", (username,)).fetchone()
        return dict(r) if r else None

    def add_session(self, token: str, username: str, expires_at: str) -> None:
        with self.db:
            self.db.execute("delete from sessions where expires_at < ?", (now(),))
            self.db.execute("insert into sessions (token, username, expires_at) values (?,?,?)",
                            (token, username, expires_at))

    def session_user(self, token: str) -> dict | None:
        r = self.db.execute(
            "select u.* from sessions s join users u on u.username = s.username"
            " where s.token = ? and s.expires_at > ?", (token, now())).fetchone()
        return dict(r) if r else None

    def drop_session(self, token: str) -> None:
        with self.db:
            self.db.execute("delete from sessions where token = ?", (token,))

    # Part 18: trial results.
    def add_trial_result(self, row: dict) -> None:
        with self.db:
            self.db.execute(
                "insert into trial_results (at, participant, scenario_id, form, seconds, topic_id, correct)"
                " values (?,?,?,?,?,?,?)",
                (now(), row["participant"], row["scenario_id"], row["form"], row["seconds"], row["topic_id"],
                 int(row["correct"])))

    def trial_results(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from trial_results order by id")]

    # Part 17: circulars and answer feedback.
    def add_circular(self, c: dict) -> int:
        with self.db:
            cur = self.db.execute(
                "insert into circulars (title, source, date, text, added_at, added_by) values (?,?,?,?,?,?)",
                (c["title"], c["source"], c["date"], c["text"], now(), c["added_by"]))
        return cur.lastrowid

    def circulars(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from circulars order by id")]

    def delete_circular(self, cid: int) -> bool:
        with self.db:
            return self.db.execute("delete from circulars where id = ?", (cid,)).rowcount > 0

    def add_answer_feedback(self, circular_id: str, helpful: bool) -> None:
        with self.db:
            self.db.execute("insert into answer_feedback (at, circular_id, helpful) values (?,?,?)",
                            (now(), circular_id, int(helpful)))

    def answer_feedback(self) -> dict:
        r = self.db.execute("select coalesce(sum(helpful), 0), count(*) from answer_feedback").fetchone()
        return {"helpful": r[0], "not_helpful": r[1] - r[0]}

    # Attachments.
    def add_attachment(self, rid: str, filename: str, content_type: str, data: bytes, by: str) -> dict:
        with self.db:
            cur = self.db.execute(
                "insert into attachments (request_id, filename, content_type, size, data, added_at, added_by)"
                " values (?,?,?,?,?,?,?)", (rid, filename, content_type, len(data), data, now(), by))
        return self.attachment_info(cur.lastrowid)

    def attachment_info(self, aid: int) -> dict | None:
        r = self.db.execute("select id, request_id, filename, content_type, size, added_at, added_by"
                            " from attachments where id = ?", (aid,)).fetchone()
        return dict(r) if r else None

    def attachment_data(self, aid: int) -> bytes | None:
        r = self.db.execute("select data from attachments where id = ?", (aid,)).fetchone()
        return bytes(r[0]) if r else None

    def attachments(self, rid: str) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "select id, request_id, filename, content_type, size, added_at, added_by from attachments"
            " where request_id = ? order by id", (rid,))]

    def count(self) -> int:
        return self.db.execute("select count(*) from requests").fetchone()[0]

    def import_requests(self, rows: list[dict]) -> int:
        """Mock demo history: requests with their own times and events (oldest first)."""
        with self.db:
            n = self.count()
            for i, f in enumerate(rows, start=n + 1):
                rid = f"R-{i:05d}"
                self.db.execute(
                    "insert into requests (id, created_at, subject, description, hostel, place, topic_id, route_id,"
                    " desk, status, suggestions, student_pick, engine, priority, due_on, respond_by, urgency_reasons,"
                    " student) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rid, f["created_at"], f["subject"], f["description"], f.get("hostel"), f.get("place"),
                     f["topic_id"], f["route_id"], f["desk"], f["status"], json.dumps(f["suggestions"]),
                     f["student_pick"], f["engine"], f["priority"], f["due_on"], f["respond_by"],
                     json.dumps(f["urgency_reasons"]), f.get("student")))
                for e in f["events"]:
                    self.db.execute(
                        "insert into events (request_id, at, kind, by, from_desk, to_desk, from_route, to_route, note)"
                        " values (?,?,?,?,?,?,?,?,?)",
                        (rid, e["at"], e["kind"], e["by"], e.get("from_desk"), e.get("to_desk"), e.get("from_route"),
                         e.get("to_route"), e.get("note")))
        return len(rows)

    def reset(self) -> None:
        """Empty the demo requests, attachments, trial results and answer feedback. Accounts and
        circulars stay, so nobody is signed out and the admin's circulars are kept."""
        with self.db:
            self.db.execute("delete from attachments")
            self.db.execute("delete from events")
            self.db.execute("delete from requests")
            self.db.execute("delete from trial_results")
            self.db.execute("delete from answer_feedback")
