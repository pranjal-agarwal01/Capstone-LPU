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
"""
# Added in Part 14; databases made before it get the columns on start-up.
URGENCY_COLUMNS = {"priority": "text not null default 'normal'", "due_on": "text", "respond_by": "text",
                   "urgency_reasons": "text not null default '[]'"}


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
            for name, kind in URGENCY_COLUMNS.items():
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
                " suggestions, student_pick, engine, priority, due_on, respond_by, urgency_reasons)"
                " values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, now(), fields["subject"], fields["description"], fields.get("hostel"), fields.get("place"),
                 fields["topic_id"], fields["route_id"], fields["desk"], json.dumps(fields["suggestions"]),
                 fields["student_pick"], fields["engine"], fields["priority"], fields["due_on"],
                 fields["respond_by"], json.dumps(fields["urgency_reasons"])))
            self.db.execute("insert into events (request_id, at, kind, by, to_desk, to_route) values (?,?,?,?,?,?)",
                            (rid, now(), "filed", "student", fields["desk"], fields["route_id"]))
        return self.get(rid)

    def get(self, rid: str) -> dict | None:
        r = self.db.execute("select * from requests where id = ?", (rid,)).fetchone()
        return self._row(r) if r else None

    def list(self, desk: str | None = None, status: str | None = None) -> list[dict]:
        q, args = "select * from requests where 1=1", []
        if desk:
            q, args = q + " and desk = ?", args + [desk]
        if status:
            q, args = q + " and status = ?", args + [status]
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

    def corrections(self, limit: int = 6) -> list[tuple[str, str]]:
        """Part 15: (request text, topic staff moved it to), newest first, for the AI to learn from."""
        rows = self.db.execute(
            "select r.subject, r.description, r.topic_id from requests r where r.topic_id != '' and exists"
            " (select 1 from events e where e.request_id = r.id and e.kind = 'moved' and e.by != 'student')"
            " order by (select max(e.id) from events e where e.request_id = r.id) desc limit ?", (limit,))
        return [(f"{r['subject']}. {r['description']}" if r["subject"] else r["description"], r["topic_id"]) for r in rows]

    def desks_tried(self, rid: str) -> set[str]:
        rows = self.db.execute("select from_desk, to_desk from events where request_id = ?", (rid,))
        return {d for r in rows for d in r if d}

    def reset(self) -> None:
        with self.db:
            self.db.execute("delete from events")
            self.db.execute("delete from requests")
