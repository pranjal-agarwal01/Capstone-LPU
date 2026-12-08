"""Mock history for the demo app: 300 requests filed through the NEW form over the last six weeks,
so the staff queues, the student's "My requests", the Dashboard and the learning loop have
something to show on a fresh start.

MOCK. The texts are the newest 300 rows of the mock dataset's dev and test splits (never used for
training). What the router suggests is computed here by the app's own code (rules + ML + semantic
matcher, no AI), so it is what the app would really say. What the student then did and how staff
answered is simulated:
- router 75%+ sure: the student keeps its first choice;
- 45-75%: the student picks the right topic if it is in the top 3, else keeps the first choice;
- under 45%: the right topic if it is in the top 3; otherwise half pick by hand (the old form's
  pick from the mock dataset) and half send it to triage;
- a request at the wrong desk is moved by that desk ("Not my department") to the right one within
  hours, then resolved; the newest ones stay open.

Times are stored as hours before "now" and turned into dates when the app loads them, so the demo
always looks current. Run after analysis/mock_dataset.py:

    python analysis/mock_demo_seed.py      # writes data/mock/demo_seed.json
"""
from __future__ import annotations

import csv
import json
import os
import random
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ["MOCK_DEMO_DATA"] = "off"  # importing the app must not load the old seed
import app  # noqa: E402

MOCK = ROOT / "data" / "mock" / "requests_mock.csv"
OUT = ROOT / "data" / "mock" / "demo_seed.json"
N = 300
DAYS = 42
SEED = 77
DEMO_STUDENTS = {"Boys Hostel-04": "12300001", "Girls Hostel-02": "12300002", "": "12300003"}
PER_DEMO_STUDENT = 6
REPLIES = {
    "maintenance": ["Work done, please check.", "Electrician visited and fixed it.", "Resolved. Please confirm.",
                    "Replaced the faulty part.", "Plumber has fixed the issue."],
    "other": ["Your request has been processed.", "Updated in UMS, please check now.",
              "Done. Please check and reply if the problem continues.", "Approved.",
              "The concerned office has updated your record."],
}


def main() -> None:
    rng = random.Random(SEED)
    with open(MOCK, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["split"] in ("dev", "test")]
    rows.sort(key=lambda r: r["logged_on"], reverse=True)
    rows = rows[:N]
    end = date.fromisoformat(max(r["logged_on"] for r in rows))
    span = max(1, (end - date.fromisoformat(min(r["logged_on"] for r in rows))).days)
    used = {u: 0 for u in DEMO_STUDENTS.values()}
    out = []
    for r in rows:
        age_days = (end - date.fromisoformat(r["logged_on"])).days * DAYS / span
        age = round(age_days * 24 + rng.uniform(1, 20), 1)  # hours before now
        text = f"{r['subject']}. {r['description']}" if r["subject"] else r["description"]
        hostel = r["student_hostel"] or None
        sugg = app._suggest(text, hostel)
        ids = [s["topic_id"] for s in sugg]
        conf = sugg[0]["confidence"] if sugg else 0
        right = r["topic_id"]
        if sugg and (conf >= 0.75 or (right not in ids and conf >= 0.45)):
            filed = ids[0]
        elif right in ids:
            filed = right
        else:
            filed = r["picked_topic_id"] if rng.random() < 0.5 else None
        pick = "accepted_top" if ids and filed == ids[0] else "picked_suggestion" if filed in ids else "picked_manually"
        profile = {"hostel": hostel} if hostel else {}
        place = r["place"] or None
        if filed:
            t = app.router.topics[filed]
            same_kind = t.place_kind and t.place_kind == app.router.topics[right].place_kind
            target = app.resolve(app.router, t, text, profile, place if same_kind else None)
            route_id, desk, fplace = target["route_id"], target["desk"] or app.TRIAGE, target["place"]
        else:
            route_id, desk, fplace = "", app.TRIAGE, None
        events = [{"after_h": 0, "kind": "filed", "by": "student", "to_desk": desk, "to_route": route_id}]
        maint = r["category_type"].startswith("Maintenance")
        t_now = 0.0
        final = {"topic_id": filed or "", "route_id": route_id, "desk": desk, "place": fplace}
        if desk != r["label_desk"]:
            t_now += rng.uniform(1.5, 18)
            truth = app.router.topics[right]
            target = app.resolve(app.router, truth, text, profile, place)
            to = {"topic_id": right, "route_id": r["label_route_id"], "desk": r["label_desk"], "place": target["place"]}
            events.append({"after_h": round(t_now, 1), "kind": "moved", "by": desk, "from_desk": desk,
                           "to_desk": to["desk"], "from_route": route_id, "to_route": to["route_id"],
                           "note": "Not my department: moved to the suggested desk" if desk != app.TRIAGE
                           else "Placed by the triage desk"})
            final = to
        t_now += rng.uniform(3, 30) if maint else rng.uniform(8, 60)
        status = "resolved"
        if t_now >= age:  # not answered yet
            status = "open"
            events = [e for e in events if e["after_h"] < age]
            if events[-1]["kind"] == "filed":
                final = {"topic_id": filed or "", "route_id": route_id, "desk": desk, "place": fplace}
        else:
            events.append({"after_h": round(t_now, 1), "kind": "resolved", "by": final["desk"],
                           "note": rng.choice(REPLIES["maintenance" if maint else "other"])})
        student = None
        demo = DEMO_STUDENTS.get(r["student_hostel"])
        if demo and used[demo] < PER_DEMO_STUDENT:
            student = demo
            used[demo] += 1
        out.append({
            "age_hours": age, "subject": r["subject"], "description": r["description"], "hostel": hostel,
            "topic_id": final["topic_id"], "route_id": final["route_id"], "desk": final["desk"],
            "place": final["place"], "status": status, "suggestions": sugg, "student_pick": pick,
            "engine": app.ENGINE.split(" + AI")[0], "student": student, "events": events,
            "mock_id": r["rid"],
        })
    out.sort(key=lambda x: -x["age_hours"])
    OUT.write_text(json.dumps({"mock": True, "note": "Mock demo history, see analysis/mock_demo_seed.py",
                               "requests": out}, ensure_ascii=False), encoding="utf-8")
    moved = sum(any(e["kind"] == "moved" for e in x["events"]) for x in out)
    print(f"Wrote {len(out)} requests to {OUT} ({moved} moved, {sum(x['status'] == 'open' for x in out)} open, "
          f"demo students {used})")


if __name__ == "__main__":
    main()
