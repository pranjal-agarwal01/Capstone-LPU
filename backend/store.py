"""Storage for the demo: requests and every step they take (filed, moved, resolved), accounts, messages.

SQLite in backend/rms_demo.db by default; PostgreSQL when DATABASE_URL is set, so a hosted demo keeps its
data across restarts (see db.py).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db import Database

DB_FILE = Path(__file__).parent / "rms_demo.db"

SCHEMA = """
create table if not exists requests (
    id           text primary key,
    created_at   text not null,
    subject      text not null,
    description  text not null,
    hostel       text,
    place        text,
    topic_id     text not null,
    route_id     text not null,
    desk         text not null,
    status       text not null default 'open',
    suggestions  text not null,
    student_pick text not null,
    engine       text not null
);
create table if not exists events (
    id          integer primary key autoincrement,
    request_id  text not null references requests(id),
    at          text not null,
    kind        text not null,
    "by"        text not null,
    from_desk   text,
    to_desk     text,
    from_route  text,
    to_route    text,
    note        text
);
create index if not exists events_request on events(request_id);
create index if not exists requests_desk on requests(desk, status);
create table if not exists users (
    username    text primary key,
    name        text not null,
    role        text not null,
    desk        text,
    hostel      text,
    password    text not null,
    created_at  text not null
);
create table if not exists sessions (
    token       text primary key,
    username    text not null references users(username),
    expires_at  text not null
);
create table if not exists trial_results (
    id           integer primary key autoincrement,
    at           text not null,
    participant  text not null,
    scenario_id  text not null,
    form         text not null,
    seconds      real not null,
    topic_id     text not null,
    correct      integer not null
);
create table if not exists circulars (
    id          integer primary key autoincrement,
    title       text not null,
    source      text not null,
    date        text not null,
    text        text not null,
    added_at    text not null,
    added_by    text not null
);
create table if not exists answer_feedback (
    id           integer primary key autoincrement,
    at           text not null,
    circular_id  text not null,
    helpful      integer not null
);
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
create table if not exists notifications (
    id          integer primary key autoincrement,
    username    text not null,
    at          text not null,
    request_id  text,
    kind        text not null,
    text        text not null,
    seen        integer not null default 0
);
create index if not exists notifications_user on notifications(username, seen)
"""
# Columns added after the first version; older databases get them on start-up.
#   Part 14: priority, due date, respond-by time, why. Part 19: the student who filed it.
#   Agent upgrade: the student's own words (query), the reply the agent drafted for staff.
LATER_COLUMNS = {
    "priority": "text not null default 'normal'", "due_on": "text", "respond_by": "text",
    "urgency_reasons": "text not null default '[]'", "student": "text",
    "query": "text", "reply_draft": "text", "reply_draft_by": "text",
}
REQUEST_FIELDS = ("id, created_at, subject, description, hostel, place, topic_id, route_id, desk, status, suggestions,"
                  " student_pick, engine, priority, due_on, respond_by, urgency_reasons, student, query")
EVENT_FIELDS = 'request_id, at, kind, "by", from_desk, to_desk, from_route, to_route, note'
ATTACHMENT_INFO = "id, request_id, filename, content_type, size, added_at, added_by"

# University time. Render's servers run on UTC, so times are stored with their offset.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def default_target():
    """DATABASE_URL (PostgreSQL) when set, else the SQLite file RMS_SQLITE_FILE or rms_demo.db next to this module."""
    return os.environ.get("DATABASE_URL") or os.environ.get("RMS_SQLITE_FILE") or DB_FILE


def tried(r: dict) -> set[str]:
    """Desks a request has been at, from its events."""
    return {d for e in r["events"] for d in (e.get("from_desk"), e.get("to_desk")) if d} | {r["desk"]}


class Store:
    def __init__(self, path=None):
        self.db = Database(path if path is not None else default_target())
        self.db.script(SCHEMA)
        have = self.db.columns("requests")
        with self.db.transaction():
            for name, kind in LATER_COLUMNS.items():
                if name not in have:
                    self.db.execute(f"alter table requests add column {name} {kind}")

    @property
    def kind(self) -> str:
        return self.db.kind

    # ---------------------------------------------------------------- requests

    def _rows(self, rows: list) -> list[dict]:
        """Requests with their events and attachment details, in three queries however many there are
        (one query per request would take seconds against a database across the network)."""
        out = [dict(r) for r in rows]
        if not out:
            return out
        events, files = {}, {}
        ids = [d["id"] for d in out]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for e in self.db.execute(f"select * from events where request_id in ({marks}) order by id", chunk):
                events.setdefault(e["request_id"], []).append(dict(e))
            for a in self.db.execute(f"select {ATTACHMENT_INFO} from attachments where request_id in ({marks})"
                                     " order by id", chunk):
                files.setdefault(a["request_id"], []).append(dict(a))
        for d in out:
            d["suggestions"] = json.loads(d["suggestions"])
            d["urgency_reasons"] = json.loads(d["urgency_reasons"])
            d["events"] = events.get(d["id"], [])
            d["attachments"] = files.get(d["id"], [])
        return out

    def _next_id(self) -> str:
        n = self.db.execute("select count(*) from requests").fetchone()[0] + 1
        return f"R-{n:05d}"

    def create(self, fields: dict) -> dict:
        with self.db.transaction():
            rid = self._next_id()
            self.db.execute(
                f"insert into requests ({REQUEST_FIELDS}) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, now(), fields["subject"], fields["description"], fields.get("hostel"), fields.get("place"),
                 fields["topic_id"], fields["route_id"], fields["desk"], "open", json.dumps(fields["suggestions"]),
                 fields["student_pick"], fields["engine"], fields["priority"], fields["due_on"],
                 fields["respond_by"], json.dumps(fields["urgency_reasons"]), fields.get("student"),
                 fields.get("query")))
            self.db.execute(f"insert into events ({EVENT_FIELDS}) values (?,?,?,?,?,?,?,?,?)",
                            (rid, now(), "filed", "student", None, fields["desk"], None, fields["route_id"], None))
        return self.get(rid)

    def get(self, rid: str) -> dict | None:
        r = self.db.execute("select * from requests where id = ?", (rid,)).fetchone()
        return self._rows([r])[0] if r else None

    def list(self, desk: str | None = None, status: str | None = None, student: str | None = None) -> list[dict]:
        q, args = "select * from requests where 1=1", []
        if desk:
            q, args = q + " and desk = ?", args + [desk]
        if status:
            q, args = q + " and status = ?", args + [status]
        if student:
            q, args = q + " and student = ?", args + [student]
        return self._rows(self.db.execute(q + " order by created_at desc, id desc", args).fetchall())

    def move(self, rid: str, by: str, to: dict, note: str) -> dict:
        req = self.get(rid)
        with self.db.transaction():
            # A draft written for the old desk does not fit the new one.
            self.db.execute("update requests set topic_id = ?, route_id = ?, desk = ?, place = ?, reply_draft = null,"
                            " reply_draft_by = null where id = ?",
                            (to["topic_id"], to["route_id"], to["desk"], to.get("place") or req["place"], rid))
            self.db.execute(f"insert into events ({EVENT_FIELDS}) values (?,?,?,?,?,?,?,?,?)",
                            (rid, now(), "moved", by, req["desk"], to["desk"], req["route_id"], to["route_id"], note))
        return self.get(rid)

    def resolve(self, rid: str, by: str, note: str) -> dict:
        with self.db.transaction():
            self.db.execute("update requests set status = 'resolved' where id = ?", (rid,))
            self.db.execute(f"insert into events ({EVENT_FIELDS}) values (?,?,?,?,?,?,?,?,?)",
                            (rid, now(), "resolved", by, None, None, None, None, note))
        return self.get(rid)

    def escalate(self, rid: str, priority: str, respond_by: str, note: str) -> None:
        """Part 14's escalation timer fired: raise the priority, restart the clock, log it."""
        with self.db.transaction():
            self.db.execute("update requests set priority = ?, respond_by = ? where id = ?", (priority, respond_by, rid))
            self.db.execute(f"insert into events ({EVENT_FIELDS}) values (?,?,?,?,?,?,?,?,?)",
                            (rid, now(), "escalated", "system", None, None, None, None, note))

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
            " and exists (select 1 from events e where e.request_id = r.id and e.kind = 'moved' and e.\"by\" != 'student')"
            " order by (select max(e.id) from events e where e.request_id = r.id) desc limit ?", (limit,))
        return [(f"{r['subject']}. {r['description']}" if r["subject"] else r["description"], r["topic_id"]) for r in rows]

    def desks_tried(self, rid: str) -> set[str]:
        rows = self.db.execute("select from_desk, to_desk from events where request_id = ?", (rid,))
        return {d for r in rows for d in (r[0], r[1]) if d}

    # ---------------------------------------------------------------- reply drafts (agent upgrade)

    def set_reply_draft(self, rid: str, text: str, by: str) -> None:
        self.db.execute("update requests set reply_draft = ?, reply_draft_by = ? where id = ?", (text, by, rid))

    def reply_draft(self, rid: str) -> tuple[str | None, str | None]:
        r = self.db.execute("select reply_draft, reply_draft_by from requests where id = ?", (rid,)).fetchone()
        return (r[0], r[1]) if r else (None, None)

    def replies_for(self, topic_id: str, limit: int = 3) -> list[tuple[str, str]]:
        """(request text, the reply staff sent) for resolved requests on this topic, newest first: the
        examples the agent drafts from, so staff edits teach it how each desk answers."""
        rows = self.db.execute(
            "select r.subject, r.description, e.note from requests r join events e on e.request_id = r.id"
            " where r.topic_id = ? and e.kind = 'resolved' and e.note is not null and e.note != ''"
            " order by e.id desc limit ?", (topic_id, limit))
        return [(f"{r[0]}. {r[1]}" if r[0] else r[1], r[2]) for r in rows]

    # ---------------------------------------------------------------- accounts and sessions (Part 19)

    def add_user(self, user: dict) -> None:
        self.db.execute(
            "insert into users (username, name, role, desk, hostel, password, created_at) values (?,?,?,?,?,?,?)",
            (user["username"], user["name"], user["role"], user.get("desk"), user.get("hostel"),
             user["password"], now()))

    def add_users(self, users: list[dict]) -> None:
        """Insert the accounts that are not there yet (demo seeding); existing ones are left alone."""
        self.db.executemany(
            "insert or ignore into users (username, name, role, desk, hostel, password, created_at)"
            " values (?,?,?,?,?,?,?)",
            [(u["username"], u["name"], u["role"], u.get("desk"), u.get("hostel"), u["password"], now())
             for u in users])

    def user(self, username: str) -> dict | None:
        r = self.db.execute("select * from users where username = ?", (username,)).fetchone()
        return dict(r) if r else None

    def users_named(self, name: str) -> list[dict]:
        rows = self.db.execute("select * from users where lower(name) = lower(?)", (name.strip(),))
        return [dict(r) for r in rows]

    def users(self, role: str | None = None) -> list[dict]:
        q, args = "select username, name, role, desk, hostel, created_at from users", []
        if role:
            q, args = q + " where role = ?", [role]
        return [dict(r) for r in self.db.execute(q + " order by role, username", args)]

    def update_user_name(self, username: str, name: str) -> None:
        self.db.execute("update users set name = ? where username = ?", (name, username))

    def delete_user(self, username: str) -> bool:
        with self.db.transaction():
            self.db.execute("delete from sessions where username = ?", (username,))
            return self.db.execute("delete from users where username = ?", (username,)).rowcount > 0

    def set_passwords(self, password_hash: str) -> None:
        """Demo: every account uses the one shared password."""
        self.db.execute("update users set password = ?", (password_hash,))

    def add_session(self, token: str, username: str, expires_at: str) -> None:
        with self.db.transaction():
            self.db.execute("delete from sessions where expires_at < ?", (now(),))
            self.db.execute("insert into sessions (token, username, expires_at) values (?,?,?)",
                            (token, username, expires_at))

    def session_user(self, token: str) -> dict | None:
        r = self.db.execute(
            "select u.* from sessions s join users u on u.username = s.username"
            " where s.token = ? and s.expires_at > ?", (token, now())).fetchone()
        return dict(r) if r else None

    def drop_session(self, token: str) -> None:
        self.db.execute("delete from sessions where token = ?", (token,))

    # ---------------------------------------------------------------- messages to students (agent upgrade)

    def notify(self, username: str | None, request_id: str, kind: str, text: str) -> None:
        if username:
            self.db.execute("insert into notifications (username, at, request_id, kind, text) values (?,?,?,?,?)",
                            (username, now(), request_id, kind, text))

    def notifications(self, username: str, limit: int = 50) -> list[dict]:
        rows = self.db.execute("select id, at, request_id, kind, text, seen from notifications where username = ?"
                               " order by id desc limit ?", (username, limit))
        return [{**dict(r), "seen": bool(r["seen"])} for r in rows]

    def unseen(self, username: str) -> int:
        return self.db.execute("select count(*) from notifications where username = ? and seen = 0",
                               (username,)).fetchone()[0]

    def mark_seen(self, username: str) -> None:
        self.db.execute("update notifications set seen = 1 where username = ? and seen = 0", (username,))

    # ---------------------------------------------------------------- Part 18: trial results

    def add_trial_result(self, row: dict) -> None:
        self.db.execute(
            "insert into trial_results (at, participant, scenario_id, form, seconds, topic_id, correct)"
            " values (?,?,?,?,?,?,?)",
            (now(), row["participant"], row["scenario_id"], row["form"], row["seconds"], row["topic_id"],
             int(row["correct"])))

    def trial_results(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from trial_results order by id")]

    # ---------------------------------------------------------------- Part 17: circulars and answer feedback

    def add_circular(self, c: dict) -> int:
        return self.db.insert(
            "insert into circulars (title, source, date, text, added_at, added_by) values (?,?,?,?,?,?)",
            (c["title"], c["source"], c["date"], c["text"], now(), c["added_by"]))

    def circulars(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from circulars order by id")]

    def delete_circular(self, cid: int) -> bool:
        return self.db.execute("delete from circulars where id = ?", (cid,)).rowcount > 0

    def add_answer_feedback(self, circular_id: str, helpful: bool) -> None:
        self.db.execute("insert into answer_feedback (at, circular_id, helpful) values (?,?,?)",
                        (now(), circular_id, int(helpful)))

    def answer_feedback(self) -> dict:
        r = self.db.execute("select coalesce(sum(helpful), 0), count(*) from answer_feedback").fetchone()
        return {"helpful": int(r[0]), "not_helpful": int(r[1] - r[0])}

    # ---------------------------------------------------------------- attachments

    def add_attachment(self, rid: str, filename: str, content_type: str, data: bytes, by: str) -> dict:
        aid = self.db.insert(
            "insert into attachments (request_id, filename, content_type, size, data, added_at, added_by)"
            " values (?,?,?,?,?,?,?)", (rid, filename, content_type, len(data), data, now(), by))
        return self.attachment_info(aid)

    def attachment_info(self, aid: int) -> dict | None:
        r = self.db.execute(f"select {ATTACHMENT_INFO} from attachments where id = ?", (aid,)).fetchone()
        return dict(r) if r else None

    def attachment_data(self, aid: int) -> bytes | None:
        r = self.db.execute("select data from attachments where id = ?", (aid,)).fetchone()
        return bytes(r[0]) if r else None

    def attachments(self, rid: str) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            f"select {ATTACHMENT_INFO} from attachments where request_id = ? order by id", (rid,))]

    # ---------------------------------------------------------------- demo data

    def count(self) -> int:
        return self.db.execute("select count(*) from requests").fetchone()[0]

    def import_requests(self, rows: list[dict]) -> int:
        """Mock demo history: requests with their own times and events (oldest first)."""
        with self.db.transaction():
            n = self.count()
            requests, events = [], []
            for i, f in enumerate(rows, start=n + 1):
                rid = f"R-{i:05d}"
                requests.append(
                    (rid, f["created_at"], f["subject"], f["description"], f.get("hostel"), f.get("place"),
                     f["topic_id"], f["route_id"], f["desk"], f["status"], json.dumps(f["suggestions"]),
                     f["student_pick"], f["engine"], f["priority"], f["due_on"], f["respond_by"],
                     json.dumps(f["urgency_reasons"]), f.get("student"), None))
                events += [(rid, e["at"], e["kind"], e["by"], e.get("from_desk"), e.get("to_desk"), e.get("from_route"),
                            e.get("to_route"), e.get("note")) for e in f["events"]]
            # Batched: a database in another region answers each statement in a quarter of a second.
            self.db.executemany(f"insert into requests ({REQUEST_FIELDS}) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                requests)
            self.db.executemany(f"insert into events ({EVENT_FIELDS}) values (?,?,?,?,?,?,?,?,?)", events)
        return len(rows)

    def reset(self) -> None:
        """Empty the demo requests, attachments, messages, trial results and answer feedback. Accounts and
        circulars stay, so nobody is signed out and the admin's circulars are kept."""
        with self.db.transaction():
            for table in ("attachments", "events", "notifications", "requests", "trial_results", "answer_feedback"):
                self.db.execute(f"delete from {table}")
