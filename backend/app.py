"""Parts 8–10: the RMS routing API.

Run from the backend folder:  uvicorn app:app --port 8000      API docs: http://localhost:8000/docs
"""
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Local secrets (FOUNDRY_*) live in backend/.env; on Render they are set in the service's settings.
ENV_FILE = Path(__file__).with_name(".env")
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())

import claude_fallback  # noqa: E402
import foundry_fallback  # noqa: E402
import urgency  # noqa: E402
from engines import combine  # noqa: E402
from ml_router import MLRouter  # noqa: E402
from routing import AUTO_ROUTE_AT, CONFIRM_AT, ROOT, Router, decision, explain, resolve  # noqa: E402
from store import Store, now as store_now  # noqa: E402

TRIAGE = "TRIAGE"

router = Router()
store = Store()
ml = MLRouter(router.topics)
# The AI: the Azure AI Foundry model when FOUNDRY_* is set, else Claude when ANTHROPIC_API_KEY is, else none.
fallback = foundry_fallback.load(router.topics) or claude_fallback.load(router.topics)
ENGINE = "rules v0 + ML v1" + (f" + AI: {fallback.label}" if fallback else "")
AI_BELOW = AUTO_ROUTE_AT  # ask the AI when the blend is less sure than this
ai_cache: dict[str, dict] = {}

taxonomy_tree = json.loads((ROOT / "data" / "taxonomy" / "rms_taxonomy.json").read_text(encoding="utf-8"))
topic_of_route = {r["route_id"]: (t.topic_id, place or None) for t in router.topics.values() for place, r in t.routes.items()}


def _desk_labels() -> dict[str, str]:
    """Desk codes hide staff names, so label each desk by what it handles."""
    handles = defaultdict(list)
    for t in router.topics.values():
        for r in t.routes.values():
            if r["desk"]:
                handles[r["desk"]].append(t)
    labels = {}
    for desk, topics in handles.items():
        master = Counter(t.master for t in topics).most_common(1)[0][0]
        subs = list(dict.fromkeys(t.sub_category for t in topics))
        extra = f" +{len(subs) - 2} more" if len(subs) > 2 else ""
        labels[desk] = f"{master}: {', '.join(subs[:2])}{extra}"
    for b in router.places.blocks:
        if b["desk"]:
            labels.setdefault(b["desk"], f"Maintenance: {b['place']}")
    labels[TRIAGE] = "Triage desk: requests the router could not place"
    return labels


DESK_LABELS = _desk_labels()

app = FastAPI(
    title="RMS Routing API",
    version="0.8.0",
    description="Routes LPU RMS requests to the desk that can resolve them. Rules engine v0 on the real "
                "category list (539 routes, 305 topics). Part 8 of the capstone roadmap.",
)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])


class RouteQuery(BaseModel):
    subject: str = Field("", max_length=150)
    description: str = Field(..., min_length=3, max_length=500)
    hostel: str | None = Field(None, description="The student's hostel from their profile, e.g. 'Boys Hostel-04'")
    use_ai: bool = Field(False, description="Ask the AI when the router is less than 75% sure (the form sets this once typing pauses)")


class NewRequest(RouteQuery):
    topic_id: str | None = Field(None, description="Topic the student settled on; leave empty to send to triage")
    route_id: str | None = Field(None, description="Or an exact RMS route picked from the dropdowns")
    place: str | None = Field(None, description="Hostel / library / sector / block when the topic needs one")


class DeskAction(BaseModel):
    desk: str


class Move(DeskAction):
    route_id: str
    place: str | None = None


class Resolve(DeskAction):
    note: str = Field("", max_length=300)


def _text(subject: str, description: str) -> str:
    return f"{subject}. {description}" if subject else description


def _card(t, confidence: float, reason: str, matched: list, engine: str, text: str, profile: dict) -> dict:
    return {
        "topic_id": t.topic_id, "title": t.title,
        "path": [t.category_type, t.master, t.category, t.sub_category],
        "confidence": round(min(0.99, max(0.0, confidence)), 2),
        "reason": reason, "matched": matched, **resolve(router, t, text, profile), "engine": engine,
    }


def _ask_ai(text: str) -> dict | None:
    if text not in ai_cache:
        try:
            ai_cache[text] = fallback.classify(text, store.corrections())
        except Exception:
            return None  # the rules + ML answer still stands
        if len(ai_cache) > 500:
            ai_cache.pop(next(iter(ai_cache)))
    return ai_cache[text]


def _suggest(text: str, hostel: str | None, exclude_desks: set[str] | None = None, k: int = 3,
             use_ai: bool = False) -> list[dict]:
    """Rules engine (Part 8) + ML classifier (Part 11), see engines.py; the AI (Part 13) when unsure."""
    profile = {"hostel": hostel} if hostel else {}
    out = []
    for t, conf, s in combine(router, ml, text, k, exclude_desks):
        reason = explain(s) if s else f"Reads like other requests about {t.title or t.sub_category}."
        out.append(_card(t, conf, reason, s.matched if s else [], "rules+ml" if s else "ml", text, profile))
    if use_ai and fallback and not exclude_desks and (not out or out[0]["confidence"] < AI_BELOW):
        c = _ask_ai(text)
        if c:
            t = router.topics[c["topic_id"]]
            first = _card(t, c["confidence"], c["reason"], [], "ai", text, profile)
            out = [first] + [s for s in out if s["topic_id"] != t.topic_id][:k - 1]
    return out


@app.get("/api/meta", tags=["reference"])
def meta():
    """Engine, thresholds and the places a request can be about."""
    by_kind = router.places.by_kind
    return {
        "engine": ENGINE,
        "ai": fallback.label if fallback else None,
        "ai_last_error": getattr(fallback, "last_error", None),
        "thresholds": {"auto_route": AUTO_ROUTE_AT, "confirm": CONFIRM_AT, "ai_below": AI_BELOW},
        "topics": len(router.topics),
        "route_cards": router.cards_loaded,
        "places": {
            "hostel": by_kind["hostel"],
            "library": by_kind["library"],
            "sector": by_kind["sector"],
            "block": [{"block": b["block"], "place": b["place"]} for b in router.places.blocks],
        },
    }


@app.get("/api/taxonomy", tags=["reference"])
def taxonomy():
    """The full RMS category tree, for picking a route by hand."""
    return taxonomy_tree


@app.get("/api/desks", tags=["reference"])
def desks():
    open_counts = Counter(r["desk"] for r in store.list(status="open"))
    return [{"desk": d, "label": label, "open": open_counts.get(d, 0)}
            for d, label in sorted(DESK_LABELS.items(), key=lambda x: (-open_counts.get(x[0], 0), x[0]))]


@app.post("/api/route", tags=["routing"])
def route(q: RouteQuery):
    """Suggest where a request should go, without filing it."""
    text = _text(q.subject, q.description)
    suggestions = _suggest(text, q.hostel, use_ai=q.use_ai)
    top = suggestions[0]["confidence"] if suggestions else 0.0
    return {"decision": decision(top), "confidence": top, "suggestions": suggestions, "engine": ENGINE,
            "urgency": urgency.assess(text)}


@app.post("/api/requests", tags=["requests"])
def create_request(req: NewRequest):
    """File a request with the route the student settled on (or none, which sends it to triage)."""
    text = _text(req.subject, req.description)
    suggestions = _suggest(text, req.hostel, use_ai=True)
    profile = {"hostel": req.hostel} if req.hostel else {}

    if req.route_id:
        if req.route_id not in topic_of_route:
            raise HTTPException(400, "Unknown route_id")
        topic_id, place = topic_of_route[req.route_id]
        place = place or req.place
    else:
        topic_id, place = req.topic_id, req.place
    if topic_id:
        if topic_id not in router.topics:
            raise HTTPException(400, "Unknown topic_id")
        target = resolve(router, router.topics[topic_id], text, profile, place)
        if target["needs_place"]:
            raise HTTPException(422, f"This topic needs a {target['needs_place']}: pick one and resubmit")
        route_id, desk, place = target["route_id"], target["desk"] or TRIAGE, target["place"]
    else:
        route_id, desk = "", TRIAGE

    u = urgency.assess(text)
    ids = [s["topic_id"] for s in suggestions]
    pick = ("accepted_top" if ids and topic_id == ids[0]
            else "picked_suggestion" if topic_id in ids else "picked_manually")
    return store.create({
        "subject": req.subject, "description": req.description, "hostel": req.hostel, "place": place,
        "topic_id": topic_id or "", "route_id": route_id, "desk": desk,
        "suggestions": suggestions, "student_pick": pick, "engine": ENGINE,
        "priority": u["priority"], "due_on": u["due_on"], "respond_by": u["respond_by"], "urgency_reasons": u["reasons"],
    })


def _next_desk(req: dict) -> dict | None:
    """Best route for this request at a desk that has not had it yet."""
    tried = store.desks_tried(req["id"]) | {req["desk"]}
    text = _text(req["subject"], req["description"])
    for s in _suggest(text, req["hostel"], exclude_desks=tried, k=6):
        if s["route_id"] and s["desk"] and s["desk"] not in tried:
            return s
    return None


@app.get("/api/requests", tags=["requests"])
def list_requests(desk: str | None = None, status: str | None = None):
    """A desk's queue. Open requests carry `next_desk`: where 'Not my department' would send them."""
    rows = store.list(desk, status)
    now = store_now()
    rank = {"high": 0, "medium": 1, "normal": 2}
    rows.sort(key=lambda r: (r["status"] != "open", rank.get(r["priority"], 2), r["respond_by"] or "", r["created_at"]))
    for r in rows:
        # Part 14's escalation timer: still open past its respond-by time.
        r["overdue"] = r["status"] == "open" and bool(r["respond_by"]) and r["respond_by"] < now
        r["desk_label"] = DESK_LABELS.get(r["desk"], r["desk"])
        t = router.topics.get(r["topic_id"])
        r["path"] = t and [t.category_type, t.master, r["place"] if t.place_kind in ("hostel", "library", "sector")
                           else t.category, t.sub_category]
        if desk and r["status"] == "open":
            nxt = _next_desk(r)
            r["next_desk"] = nxt and {**nxt, "desk_label": DESK_LABELS.get(nxt["desk"], nxt["desk"])}
    return rows


@app.get("/api/requests/{rid}", tags=["requests"])
def get_request(rid: str):
    r = store.get(rid)
    if not r:
        raise HTTPException(404, "No such request")
    return r


def _open_at(rid: str, desk: str) -> dict:
    r = get_request(rid)
    if r["status"] != "open":
        raise HTTPException(409, "Request is already resolved")
    if r["desk"] != desk:
        raise HTTPException(409, f"Request is at {r['desk']}, not {desk}")
    return r


@app.post("/api/requests/{rid}/not-mine", tags=["staff"])
def not_mine(rid: str, body: DeskAction):
    """One click: move the request to the best desk that has not had it yet, or to triage."""
    r = _open_at(rid, body.desk)
    nxt = _next_desk(r)
    if nxt:
        to = {"topic_id": nxt["topic_id"], "route_id": nxt["route_id"], "desk": nxt["desk"], "place": nxt["place"]}
        note = f"Not my department. Router's next choice ({round(nxt['confidence'] * 100)}%): {nxt['title']}"
    else:
        to = {"topic_id": r["topic_id"], "route_id": r["route_id"], "desk": TRIAGE, "place": r["place"]}
        note = "Not my department. No other desk fits, sent to triage"
    return store.move(rid, body.desk, to, note)


@app.post("/api/requests/{rid}/move", tags=["staff"])
def move(rid: str, body: Move):
    """Move to a route the staff member chose by hand."""
    _open_at(rid, body.desk)
    if body.route_id not in topic_of_route:
        raise HTTPException(400, "Unknown route_id")
    topic_id, place = topic_of_route[body.route_id]
    r = get_request(rid)
    target = resolve(router, router.topics[topic_id], _text(r["subject"], r["description"]),
                     {"hostel": r["hostel"]} if r["hostel"] else {}, place or body.place)
    to = {"topic_id": topic_id, "route_id": body.route_id, "desk": target["desk"] or TRIAGE, "place": target["place"]}
    return store.move(rid, body.desk, to, "Moved by hand")


@app.post("/api/requests/{rid}/resolve", tags=["staff"])
def resolve_request(rid: str, body: Resolve):
    _open_at(rid, body.desk)
    return store.resolve(rid, body.desk, body.note)


@app.get("/api/stats", tags=["reference"])
def stats():
    """Part 16 dashboard: routing, forwarding and speed, overall and per desk."""
    rows = store.list()
    now = store_now()
    moved = [r for r in rows if any(e["kind"] == "moved" for e in r["events"])]
    picks = Counter(r["student_pick"] for r in rows)
    auto = sum(1 for r in rows if r["suggestions"] and r["suggestions"][0]["confidence"] >= AUTO_ROUTE_AT)
    per_desk = defaultdict(lambda: {"received": 0, "passed_on": 0, "resolved": 0, "open": 0})
    hours = []
    for r in rows:
        for e in r["events"]:
            if e["to_desk"]:
                per_desk[e["to_desk"]]["received"] += 1
            if e["kind"] == "moved" and e["from_desk"]:
                per_desk[e["from_desk"]]["passed_on"] += 1
            if e["kind"] == "resolved":
                per_desk[e["by"]]["resolved"] += 1
                hours.append((_parse(e["at"]) - _parse(r["created_at"])).total_seconds() / 3600)
        if r["status"] == "open":
            per_desk[r["desk"]]["open"] += 1
    return {
        "requests": len(rows),
        "open": sum(r["status"] == "open" for r in rows),
        "router_auto_routed": auto,
        "student_accepted_top": picks.get("accepted_top", 0),
        "student_picked_other_suggestion": picks.get("picked_suggestion", 0),
        "student_picked_manually": picks.get("picked_manually", 0),
        "moved_by_staff": len(moved),
        "at_triage": sum(r["desk"] == TRIAGE and r["status"] == "open" for r in rows),
        "by_priority": dict(Counter(r["priority"] for r in rows)),
        "overdue": sum(r["status"] == "open" and bool(r["respond_by"]) and r["respond_by"] < now for r in rows),
        "by_engine": dict(Counter(r["suggestions"][0]["engine"] for r in rows if r["suggestions"])),
        "avg_hours_to_resolve": round(sum(hours) / len(hours), 1) if hours else None,
        "corrections_learned": len(store.corrections(limit=1000)),
        "desks": sorted(({"desk": d, "label": DESK_LABELS.get(d, d), **v} for d, v in per_desk.items()),
                        key=lambda x: (-x["received"], x["desk"])),
    }


def _parse(iso: str):
    from datetime import datetime
    return datetime.fromisoformat(iso).replace(tzinfo=None)  # older demo rows have no offset


@app.post("/api/demo/reset", tags=["demo"])
def reset():
    """Empty the demo database."""
    store.reset()
    return {"ok": True}


# The built React site (npm run build) is served from the same address, so one Render service runs it all.
SITE = ROOT / "frontend" / "dist"
if SITE.exists():
    app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
