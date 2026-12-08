"""The RMS routing API: Parts 8–10, 13–16, 18 and 19.

Run from the backend folder:  uvicorn app:app --port 8000      API docs: http://localhost:8000/docs
"""
import base64
import csv
import io
import json
import os
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Local secrets (FOUNDRY_*, DEMO_PASSWORD) live in backend/.env; on Render they are set in the service's settings.
ENV_FILE = Path(__file__).with_name(".env")
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())

# Render's free tier has 512 MB and a tenth of a CPU. Numeric libraries otherwise start one worker
# thread per host core, each with its own buffers, which buys nothing on a tenth of a CPU.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

import memory  # noqa: E402
import people as people_module  # noqa: E402

memory.limit_malloc_arenas()

import answers as answers_module  # noqa: E402
import auth  # noqa: E402
import claude_fallback  # noqa: E402
import drafting  # noqa: E402
import evaluation  # noqa: E402
import foundry_fallback  # noqa: E402
import semantic as semantic_module  # noqa: E402
import urgency  # noqa: E402
from engines import combine  # noqa: E402
from ml_router import MLRouter  # noqa: E402
from routing import AUTO_ROUTE_AT, CONFIRM_AT, ROOT, Router, decision, explain, resolve  # noqa: E402
from store import IST, Store, now as store_now, tried  # noqa: E402

TRIAGE = "TRIAGE"
ESCALATE_TIMES = 2          # an unanswered request is escalated at most twice, then stays flagged overdue
LEARN_KEEP_MARGIN = 0.02    # a retrained model is kept unless it loses more than this on the test half
# The learning agent: once this many new confirmed corrections (moved by staff, then resolved by the new desk)
# have piled up, the ML classifier retrains by itself in the background. Off by default for now (AUTO_LEARN=on turns
# it on): retraining needs about 190 MB more for a minute on Render's 512 MB free instance, so the hosted demo keeps
# the model trained on the route cards. Staff corrections still reach the AI as worked examples on every request,
# and the admin can still retrain by hand from the Dashboard.
AUTO_LEARN = os.environ.get("AUTO_LEARN", "off").lower() == "on"
AUTO_LEARN_EVERY = max(1, int(os.environ.get("AUTO_LEARN_EVERY", "5")))
learn_baseline = 0  # confirmed corrections already in the database at start-up, when they are not relearned then

router = Router()
store = Store()
people = people_module.People()  # who works each desk, so pages show names instead of desk codes
ml = MLRouter(router.topics)
semantic = semantic_module.load(router.topics)  # Part 12; None when SEMANTIC_MATCHER=off or no model
# The AI: the Azure AI Foundry model when FOUNDRY_* is set, else Claude when ANTHROPIC_API_KEY is, else none.
fallback = foundry_fallback.load(router.topics) or claude_fallback.load(router.topics)
ENGINE = ("rules v0 + ML v1" + (" + semantic v2" if semantic else "")
          + (f" + AI: {fallback.label}" if fallback else ""))
AI_BELOW = AUTO_ROUTE_AT  # ask the AI when the blend is less sure than this
ai_cache: dict[str, dict] = {}
# Routing and answer matching run one request at a time. They are CPU-bound, so with a tenth of a CPU
# running them in parallel is no faster, and each parallel run holds its own working memory.
compute = threading.Lock()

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


def desk_name(desk: str | None) -> str | None:
    """The person at the desk ("Ms. A B", "+2" when several share it), or None when unknown."""
    if not desk:
        return None
    return "Triage desk" if desk == TRIAGE else people.name(desk)


def desk_card(desk: str | None) -> dict:
    return {"desk": desk, "desk_name": desk_name(desk), "desk_label": DESK_LABELS.get(desk, desk)}


def seed_accounts() -> None:
    """Part 19: the demo accounts (students, one staff account per desk, the admin)."""
    auth.seed_demo_accounts(store, DESK_LABELS, people)


seed_accounts()

# Mock demo history (analysis/mock_demo_seed.py): 300 requests from the last six weeks, loaded into an
# empty database so a fresh start (Render restarts with an empty one) has queues and a dashboard to show.
# MOCK_DEMO_DATA=off starts empty instead.
MOCK_SEED = ROOT / "data" / "mock" / "demo_seed.json"


def load_mock_history(force: bool = False) -> int:
    if not MOCK_SEED.exists() or (store.count() and not force):
        return 0
    at = datetime.now(IST)
    rows = []
    for r in json.loads(MOCK_SEED.read_text(encoding="utf-8"))["requests"]:
        created = at - timedelta(hours=r["age_hours"])
        u = urgency.assess(f"{r['subject']}. {r['description']}", now=created)
        rows.append({**r, "created_at": created.isoformat(timespec="seconds"), "priority": u["priority"],
                     "due_on": u["due_on"], "respond_by": u["respond_by"], "urgency_reasons": u["reasons"],
                     "events": [{**e, "at": (created + timedelta(hours=e["after_h"])).isoformat(timespec="seconds")}
                                for e in r["events"]]})
    return store.import_requests(rows)


if os.environ.get("MOCK_DEMO_DATA", "on").lower() != "off":
    load_mock_history()

# Part 17: the circulars instant answers come from (files in data/circulars/ plus the admin's).
answer_index = answers_module.Answers(semantic)


def reload_answers() -> None:
    answer_index.load([{"id": f"db:{c['id']}", "origin": "admin", "title": c["title"], "source": c["source"],
                        "date": c["date"], "sample": False, "text": c["text"]} for c in store.circulars()])


reload_answers()
memory.trim()  # loading the models leaves freed memory behind; hand it back before serving

app = FastAPI(
    title="RMS Routing API",
    version="0.19.0",
    description="Routes LPU RMS requests to the desk that can resolve them, on the real category list "
                "(539 routes, 305 topics). Sign in with POST /api/auth/login and send the token as "
                "'Authorization: Bearer <token>'.",
)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])


# ---------------------------------------------------------------- Part 19: who is asking

def current_user(authorization: str | None = Header(None)) -> dict | None:
    if authorization and authorization.lower().startswith("bearer "):
        return store.session_user(authorization[7:].strip())
    return None


def need(*roles: str):
    """Dependency: a signed-in user, with one of these roles when any are given."""
    def check(user: dict | None = Depends(current_user)) -> dict:
        if not user:
            raise HTTPException(401, "Sign in first")
        if roles and user["role"] not in roles:
            raise HTTPException(403, "Your account can't do this")
        return user
    return check


def staff_desks(user: dict) -> list[str]:
    """Every desk this person works: one person often staffs several (27 people, 56 desks), and signs in once."""
    if user["role"] != "staff":
        return []
    same = [u["desk"] for u in store.users_named(user["name"]) if u["role"] == "staff" and u["desk"]]
    return sorted(set(same) | {user["desk"]}, key=lambda d: (d != user["desk"], d))


def _acting_desk(user: dict, desk: str | None) -> str:
    """Staff act for one of their own desks (their first one unless they say); the admin says which desk."""
    if user["role"] == "staff":
        if desk and desk != user["desk"]:
            if desk not in staff_desks(user):
                raise HTTPException(403, f"You work at {', '.join(staff_desks(user))}, not {desk}")
            return desk
        return user["desk"]
    if not desk:
        raise HTTPException(422, "Say which desk you are acting for")
    return desk


# ---------------------------------------------------------------- request bodies

class RouteQuery(BaseModel):
    subject: str = Field("", max_length=150)
    description: str = Field(..., min_length=3, max_length=500)
    hostel: str | None = Field(None, description="The student's hostel from their profile, e.g. 'Boys Hostel-04'")
    use_ai: bool = Field(False, description="Ask the AI when the router is less than 75% sure (the form sets this once typing pauses)")


class NewRequest(RouteQuery):
    query: str | None = Field(None, max_length=1000, description="The student's own words, before the agent tidied them")
    topic_id: str | None = Field(None, description="Topic the student settled on; leave empty to send to triage")
    route_id: str | None = Field(None, description="Or an exact RMS route picked from the dropdowns")
    place: str | None = Field(None, description="Hostel / library / sector / block when the topic needs one")


class DeskAction(BaseModel):
    desk: str | None = Field(None, description="Only the admin sends this; staff always act for their own desk")


class Move(DeskAction):
    route_id: str
    place: str | None = None


class Resolve(DeskAction):
    note: str = Field("", max_length=1000, description="Reply the student sees")
    draft_used: bool | None = Field(None, description="True when staff sent the agent's draft unchanged")


class Login(BaseModel):
    username: str = Field(..., min_length=1, max_length=40)
    password: str = Field(..., min_length=1, max_length=128)


class Register(BaseModel):
    username: str = Field(..., pattern=r"^\d{8}$", description="Registration number, 8 digits")
    name: str = Field(..., min_length=2, max_length=80)
    password: str | None = Field(None, max_length=128, description="Ignored: every demo account uses the shared password")
    hostel: str | None = None


class Compose(BaseModel):
    query: str = Field(..., min_length=3, max_length=1000, description="The problem in the student's own words")
    title: str | None = Field(None, max_length=150, description="The router's best topic, used when the AI is off")


class NewUser(BaseModel):
    role: Literal["student", "staff"]
    username: str = Field(..., min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_-]+$",
                          description="Registration number (8 digits) for students; staff ID for staff")
    name: str = Field(..., min_length=2, max_length=80)
    desk: str | None = Field(None, description="Staff only: the desk whose queue they work")
    hostel: str | None = None


class AnswerQuery(BaseModel):
    subject: str = Field("", max_length=150)
    description: str = Field(..., min_length=3, max_length=500)


class AnswerFeedback(BaseModel):
    circular_id: str = Field(..., max_length=40)
    helpful: bool


class NewCircular(BaseModel):
    title: str = Field(..., min_length=3, max_length=150)
    source: str = Field("", max_length=200, description="Who issued it, and its reference number")
    date: str = Field("", max_length=20)
    text: str | None = Field(None, max_length=60_000, description="The circular's text; or upload a file instead")
    filename: str | None = Field(None, max_length=200)
    content_base64: str | None = Field(None, max_length=7_000_000)


class NewAttachment(BaseModel):
    filename: str = Field(..., min_length=1, max_length=200)
    content_base64: str = Field(..., max_length=2_800_000)


class TrialResult(BaseModel):
    participant: str = Field(..., pattern=r"^[A-Za-z0-9-]{2,20}$")
    scenario_id: str
    form: Literal["old", "new"]
    seconds: float = Field(..., ge=0, le=3600)
    topic_id: str | None = None
    route_id: str | None = None


# ---------------------------------------------------------------- routing

def _text(subject: str, description: str) -> str:
    return f"{subject}. {description}" if subject else description


def _card(t, confidence: float, reason: str, matched: list, engine: str, text: str, profile: dict) -> dict:
    return {
        "topic_id": t.topic_id, "title": t.title,
        "path": [t.category_type, t.master, t.category, t.sub_category],
        "confidence": round(min(0.99, max(0.0, confidence)), 2),
        "reason": reason, "matched": matched, **(target := resolve(router, t, text, profile)), "engine": engine,
        "desk_name": desk_name(target["desk"]), "desk_label": DESK_LABELS.get(target["desk"], target["desk"]),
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
    with compute:
        ranked = combine(router, ml, text, k, exclude_desks, semantic=semantic)
    for t, conf, s in ranked:
        reason = explain(s) if s else f"Reads like other requests about {t.title or t.sub_category}."
        out.append(_card(t, conf, reason, s.matched if s else [], "rules+ml" if s else "ml", text, profile))
    if use_ai and fallback and not exclude_desks and (not out or out[0]["confidence"] < AI_BELOW):
        c = _ask_ai(text)
        if c:
            t = router.topics[c["topic_id"]]
            first = _card(t, c["confidence"], c["reason"], [], "ai", text, profile)
            out = [first] + [s for s in out if s["topic_id"] != t.topic_id][:k - 1]
    return out


# ---------------------------------------------------------------- reference

@app.get("/api/meta", tags=["reference"])
def meta():
    """Engine, thresholds, the places a request can be about, and how to sign in to the demo."""
    by_kind = router.places.by_kind
    return {
        "engine": ENGINE,
        "semantic": semantic.label if semantic else None,
        "ai": fallback.label if fallback else None,
        "ai_last_error": getattr(fallback, "last_error", None),
        "thresholds": {"auto_route": AUTO_ROUTE_AT, "confirm": CONFIRM_AT, "ai_below": AI_BELOW},
        "topics": len(router.topics),
        "route_cards": router.cards_loaded,
        "server": memory.status(),
        "database": store.kind,              # sqlite (lost on a Render restart) or postgres (kept)
        "staff_names": bool(people),
        "agent": {"compose": fallback is not None and hasattr(fallback, "complete_json"),
                  "auto_learn": AUTO_LEARN, "auto_learn_every": AUTO_LEARN_EVERY},
        "places": {
            "hostel": by_kind["hostel"],
            "library": by_kind["library"],
            "sector": by_kind["sector"],
            "block": [{"block": b["block"], "place": b["place"]} for b in router.places.blocks],
        },
        "demo": {
            "students": [{"username": s["username"], "name": s["name"]} for s in auth.DEMO_STUDENTS],
            "staff_example": TRIAGE,
            "staff_named_example": desk_name("D08") and {"username": "D08", "name": people.first("D08")},
            "admin": "admin",
            # Shown on the sign-in page only while it is the default; a hosted demo sets its own.
            "password": auth.DEFAULT_DEMO_PASSWORD if auth.demo_password() == auth.DEFAULT_DEMO_PASSWORD else None,
        },
    }


@app.get("/api/taxonomy", tags=["reference"])
def taxonomy():
    """The full RMS category tree, for picking a route by hand."""
    return taxonomy_tree


@app.get("/api/desks", tags=["reference"])
def desks():
    open_counts = Counter(r["desk"] for r in store.list(status="open"))
    return [{"desk": d, "label": label, "name": desk_name(d), "open": open_counts.get(d, 0)}
            for d, label in sorted(DESK_LABELS.items(), key=lambda x: (-open_counts.get(x[0], 0), x[0]))]


# ---------------------------------------------------------------- Part 19: sign-in

@app.post("/api/auth/login", tags=["sign-in"])
def login(body: Login):
    """Students use their registration number; staff their desk code (TRIAGE, D08), staff ID or full name; the
    admin 'admin'. Every demo account uses the shared password."""
    session = auth.login(store, body.username, body.password)
    if not session:
        raise HTTPException(401, "Wrong username or password")
    session["user"]["desks"] = staff_desks(store.user(session["user"]["username"]))
    return session


@app.post("/api/auth/register", tags=["sign-in"])
def register(body: Register):
    """A student creates an account with their registration number. Like every demo account it uses the shared
    password, so the student signs in with their registration number and that password."""
    if body.hostel and body.hostel not in router.places.by_kind["hostel"]:
        raise HTTPException(400, "Unknown hostel")
    if store.user(body.username):
        raise HTTPException(409, "An account with this registration number already exists. Sign in instead.")
    store.add_user({"username": body.username, "name": body.name.strip(), "role": "student",
                    "hostel": body.hostel, "password": auth.shared_password_hash()})
    return auth.login(store, body.username, auth.demo_password())


@app.get("/api/auth/me", tags=["sign-in"])
def me(user: dict = Depends(need())):
    return {**auth.public_user(user), "desks": staff_desks(user)}


@app.post("/api/auth/logout", tags=["sign-in"])
def logout(authorization: str | None = Header(None)):
    if authorization and authorization.lower().startswith("bearer "):
        store.drop_session(authorization[7:].strip())
    return {"ok": True}


# ---------------------------------------------------------------- requests

@app.post("/api/route", tags=["routing"])
def route(q: RouteQuery):
    """Suggest where a request should go, without filing it. Open to everyone, nothing is stored."""
    text = _text(q.subject, q.description)
    suggestions = _suggest(text, q.hostel, use_ai=q.use_ai)
    top = suggestions[0]["confidence"] if suggestions else 0.0
    return {"decision": decision(top), "confidence": top, "suggestions": suggestions, "engine": ENGINE,
            "urgency": urgency.assess(text)}


@app.post("/api/requests", tags=["requests"])
def create_request(req: NewRequest, user: dict = Depends(need("student", "admin"))):
    """File a request with the route the student settled on (or none, which sends it to triage)."""
    hostel = req.hostel if "hostel" in req.model_fields_set else user.get("hostel")
    text = _text(req.subject, req.description)
    suggestions = _suggest(text, hostel, use_ai=True)
    profile = {"hostel": hostel} if hostel else {}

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
    created = store.create({
        "subject": req.subject, "description": req.description, "hostel": hostel, "place": place, "query": req.query,
        "topic_id": topic_id or "", "route_id": route_id, "desk": desk,
        "suggestions": suggestions, "student_pick": pick, "engine": ENGINE,
        "priority": u["priority"], "due_on": u["due_on"], "respond_by": u["respond_by"], "urgency_reasons": u["reasons"],
        "student": user["username"] if user["role"] == "student" else None,
    })
    store.notify(created["student"], created["id"], "filed",
                 f"{created['id']} was sent to {_who(desk)}. You'll get a message here when it moves or is answered.")
    return _decorate(created, store_now())


def _who(desk: str) -> str:
    """'Ms. A B (Fee and Accounts: ...)' or the desk's label when the name is unknown."""
    name, label = desk_name(desk), DESK_LABELS.get(desk, desk)
    if desk == TRIAGE:
        return "the triage desk, where a person will read it and send it to the right department"
    return f"{name}, {label}" if name else f"desk {desk}, {label}"


def escalate_overdue(at: str | None = None) -> int:
    """Part 14's escalation timer, run whenever queues or stats are read (no background job needed).

    An open request past its respond-by time gets its priority raised one step, a new respond-by
    time for that priority, and an 'escalated' entry the admin sees. At most ESCALATE_TIMES times.
    """
    at = at or store_now()
    raised = 0
    for r in store.overdue(at):
        if r["escalations"] >= ESCALATE_TIMES:
            continue
        new = {"normal": "medium", "medium": "high"}.get(r["priority"], "high")
        respond_by = (datetime.fromisoformat(at) + timedelta(hours=urgency.RESPOND_WITHIN_HOURS[new]))
        was_due = r["respond_by"][:16].replace("T", " ")
        store.escalate(r["id"], new, respond_by.isoformat(timespec="minutes"),
                       f"No answer by {was_due}: priority raised to {new} and flagged to the admin")
        raised += 1
    return raised


def _next_desk(req: dict) -> dict | None:
    """Best route for this request at a desk that has not had it yet."""
    been = tried(req)
    text = _text(req["subject"], req["description"])
    for s in _suggest(text, req["hostel"], exclude_desks=been, k=6):
        if s["route_id"] and s["desk"] and s["desk"] not in been:
            return s
    return None


def _decorate(r: dict, now: str) -> dict:
    """What the queues and the student's own list show next to the stored request."""
    r["overdue"] = r["status"] == "open" and bool(r["respond_by"]) and r["respond_by"] < now
    r["escalated"] = sum(e["kind"] == "escalated" for e in r["events"])
    r["desk_label"] = DESK_LABELS.get(r["desk"], r["desk"])
    r["desk_name"] = desk_name(r["desk"])
    r["desk_names"] = {d: desk_name(d) for d in tried(r)}  # for the journey between desks
    t = router.topics.get(r["topic_id"])
    r["path"] = t and [t.category_type, t.master, r["place"] if t.place_kind in ("hostel", "library", "sector")
                       else t.category, t.sub_category]
    done = [e for e in r["events"] if e["kind"] == "resolved"]
    r["reply"] = done[-1]["note"] if done else None
    r["reply_by"] = done[-1]["by"] if done else None
    return r


RANK = {"high": 0, "medium": 1, "normal": 2}


@app.get("/api/requests", tags=["requests"])
def list_requests(desk: str | None = None, status: str | None = None, user: dict = Depends(need("staff", "admin"))):
    """A desk's queue (staff: always their own desk). Open requests carry `next_desk`: where
    'Not my department' would send them."""
    if user["role"] == "staff":
        desk = _acting_desk(user, desk)
    escalate_overdue()
    rows = store.list(desk, status)
    now = store_now()
    rows.sort(key=lambda r: (r["status"] != "open", RANK.get(r["priority"], 2), r["respond_by"] or "", r["created_at"]))
    for r in rows:
        _decorate(r, now)
        if desk and r["status"] == "open":
            nxt = _next_desk(r)
            r["next_desk"] = nxt and {**nxt, **desk_card(nxt["desk"])}
    return rows


@app.get("/api/my/requests", tags=["requests"])
def my_requests(user: dict = Depends(need("student"))):
    """The signed-in student's requests, newest first: where each one is now and what happened to it."""
    escalate_overdue()
    now = store_now()
    return [_decorate(r, now) for r in store.list(student=user["username"])]


def _can_see(user: dict, r: dict) -> bool:
    return (user["role"] == "admin"
            or (user["role"] == "student" and r["student"] == user["username"])
            or (user["role"] == "staff" and bool(set(staff_desks(user)) & tried(r))))


@app.get("/api/requests/{rid}", tags=["requests"])
def get_request(rid: str, user: dict = Depends(need())):
    """One request: its own student, a desk that has had it, or the admin."""
    r = store.get(rid)
    if not r or not _can_see(user, r):
        raise HTTPException(404, "No such request")  # do not reveal other people's requests exist
    return _decorate(r, store_now())


# ---------------------------------------------------------------- attachments

ATTACHMENT_TYPES = {  # extension -> (content type, how the file must start)
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".pdf": ("application/pdf", b"%PDF-"),
}
MAX_ATTACHMENT_BYTES = 2 * 2**20
MAX_ATTACHMENTS = 5


@app.post("/api/requests/{rid}/attachments", tags=["requests"])
def add_attachment(rid: str, body: NewAttachment, user: dict = Depends(need())):
    """Attach a screenshot, photo or PDF (up to 2 MB, 5 per request): the request's own student while
    it is open, the desk that holds it, or the admin."""
    r = store.get(rid)
    if not r or not _can_see(user, r):
        raise HTTPException(404, "No such request")
    if user["role"] == "staff" and r["desk"] not in staff_desks(user):
        raise HTTPException(403, "Only the desk that holds the request can add files to it")
    if r["status"] != "open":
        raise HTTPException(409, "Request is already resolved")
    name = Path(body.filename).name.strip()[:120] or "file"
    ext = Path(name).suffix.lower()
    if ext not in ATTACHMENT_TYPES:
        raise HTTPException(400, "Attach a PNG, JPG or PDF file")
    try:
        data = base64.b64decode(body.content_base64, validate=True)
    except ValueError:
        raise HTTPException(400, "The file did not arrive intact. Try again.")
    content_type, magic = ATTACHMENT_TYPES[ext]
    if not data.startswith(magic):
        raise HTTPException(400, f"That file is not really a {ext[1:].upper()} file")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(413, "Files can be up to 2 MB")
    if len(store.attachments(rid)) >= MAX_ATTACHMENTS:
        raise HTTPException(409, f"A request can have at most {MAX_ATTACHMENTS} files")
    return store.add_attachment(rid, name, content_type, data, user["username"])


@app.get("/api/attachments/{aid}", tags=["requests"])
def get_attachment(aid: int, user: dict = Depends(need())):
    """Download an attachment; whoever can see the request can see its files."""
    info = store.attachment_info(aid)
    r = info and store.get(info["request_id"])
    if not r or not _can_see(user, r):
        raise HTTPException(404, "No such file")
    safe = "".join(ch if ch.isalnum() or ch in "._- " else "_" for ch in info["filename"])
    return Response(store.attachment_data(aid), media_type=info["content_type"], headers={
        "Content-Disposition": f'attachment; filename="{safe}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })


def _open_at(rid: str, desk: str) -> dict:
    r = store.get(rid)
    if not r:
        raise HTTPException(404, "No such request")
    if r["status"] != "open":
        raise HTTPException(409, "Request is already resolved")
    if r["desk"] != desk:
        raise HTTPException(409, f"Request is at {r['desk']}, not {desk}")
    return r


@app.post("/api/requests/{rid}/not-mine", tags=["staff"])
def not_mine(rid: str, body: DeskAction, user: dict = Depends(need("staff", "admin"))):
    """One click: move the request to the best desk that has not had it yet, or to triage."""
    desk = _acting_desk(user, body.desk)
    r = _open_at(rid, desk)
    nxt = _next_desk(r)
    if nxt:
        to = {"topic_id": nxt["topic_id"], "route_id": nxt["route_id"], "desk": nxt["desk"], "place": nxt["place"]}
        note = f"Not my department. Router's next choice ({round(nxt['confidence'] * 100)}%): {nxt['title']}"
    else:
        to = {"topic_id": r["topic_id"], "route_id": r["route_id"], "desk": TRIAGE, "place": r["place"]}
        note = "Not my department. No other desk fits, sent to triage"
    return _forwarded(store.move(rid, desk, to, note), desk)


def _forwarded(r: dict, from_desk: str) -> dict:
    """Tell the student their request moved, so they don't file it again."""
    store.notify(r["student"], r["id"], "moved",
                 f"{r['id']} was forwarded by {desk_name(from_desk) or from_desk} to {_who(r['desk'])}. "
                 "You don't need to file it again.")
    return _decorate(r, store_now())


@app.post("/api/requests/{rid}/move", tags=["staff"])
def move(rid: str, body: Move, user: dict = Depends(need("staff", "admin"))):
    """Move to a route the staff member chose by hand."""
    desk = _acting_desk(user, body.desk)
    r = _open_at(rid, desk)
    if body.route_id not in topic_of_route:
        raise HTTPException(400, "Unknown route_id")
    topic_id, place = topic_of_route[body.route_id]
    target = resolve(router, router.topics[topic_id], _text(r["subject"], r["description"]),
                     {"hostel": r["hostel"]} if r["hostel"] else {}, place or body.place)
    to = {"topic_id": topic_id, "route_id": body.route_id, "desk": target["desk"] or TRIAGE, "place": target["place"]}
    return _forwarded(store.move(rid, desk, to, "Forwarded by hand to the right department"), desk)


@app.post("/api/requests/{rid}/resolve", tags=["staff"])
def resolve_request(rid: str, body: Resolve, user: dict = Depends(need("staff", "admin"))):
    """Send the reply (the agent's draft, or staff's own words) and mark the request resolved."""
    desk = _acting_desk(user, body.desk)
    _open_at(rid, desk)
    note = body.note.strip()
    r = store.resolve(rid, desk, note)
    store.notify(r["student"], rid, "resolved",
                 f"{rid} is resolved by {desk_name(desk) or desk}." + (f" Reply: {note}" if note else ""))
    if any(e["kind"] == "moved" and e["by"] != "student" for e in r["events"]):
        maybe_learn("a forwarded request was resolved")  # a confirmed correction: the agent learns from it
    return _decorate(r, store_now())


# ---------------------------------------------------------------- the agent: drafting for students and staff

@app.post("/api/compose", tags=["agent"])
def compose(body: Compose):
    """The student typed the problem once; the agent writes the subject and description they can still edit.
    Open to everyone, nothing is stored."""
    return drafting.compose(fallback, body.query.strip(), body.title)


@app.post("/api/requests/{rid}/draft", tags=["agent"])
def draft(rid: str, body: DeskAction, fresh: bool = False, user: dict = Depends(need("staff", "admin"))):
    """The reply the agent suggests for this request, written from the request, its topic, any circular that
    answers it and how this desk answered the same topic before. Saved, so it is written once per desk."""
    desk = _acting_desk(user, body.desk)
    r = _open_at(rid, desk)
    saved, by = store.reply_draft(rid)
    if saved and not fresh:
        return {"reply": saved, "by": by}
    topic = router.topics.get(r["topic_id"])
    text = _text(r["subject"], r["description"])
    with compute:
        found = answer_index.find(text)
    circular = found["answers"][0] if found.get("question") and found["answers"] else None
    out = drafting.draft_reply(fallback, r, topic, DESK_LABELS.get(desk, desk),
                               store.replies_for(r["topic_id"]) if r["topic_id"] else [],
                               circular and {"title": circular["title"], "passage": circular["passage"]})
    store.set_reply_draft(rid, out["reply"], out["by"])
    return out


# ---------------------------------------------------------------- messages to students

@app.get("/api/notifications", tags=["messages"])
def notifications(user: dict = Depends(need("student"))):
    """The student's messages: where each request went, when it was forwarded, and the reply."""
    return {"unseen": store.unseen(user["username"]), "items": store.notifications(user["username"])}


@app.post("/api/notifications/seen", tags=["messages"])
def notifications_seen(user: dict = Depends(need("student"))):
    store.mark_seen(user["username"])
    return {"ok": True}


# ---------------------------------------------------------------- admin: users

@app.get("/api/users", tags=["admin"])
def list_users(role: str | None = None, user: dict = Depends(need("admin"))):
    rows = store.users(role)
    for u in rows:
        if u["desk"]:
            u.update(desk_label=DESK_LABELS.get(u["desk"], u["desk"]))
    return rows


@app.post("/api/users", tags=["admin"])
def add_user(body: NewUser, user: dict = Depends(need("admin"))):
    """Add a student (registration number) or a staff member (staff ID and desk). Both get the shared password."""
    username = body.username.strip()
    if body.role == "student" and not (username.isdigit() and len(username) == 8):
        raise HTTPException(422, "A student's username is their 8-digit registration number")
    if body.role == "staff" and body.desk not in DESK_LABELS:
        raise HTTPException(422, "Pick the desk this staff member works")
    if body.hostel and body.hostel not in router.places.by_kind["hostel"]:
        raise HTTPException(400, "Unknown hostel")
    if store.user(username) or store.user(username.upper()):
        raise HTTPException(409, "That username is taken")
    store.add_user({"username": username, "name": body.name.strip(), "role": body.role,
                    "desk": body.desk if body.role == "staff" else None,
                    "hostel": body.hostel if body.role == "student" else None,
                    "password": auth.shared_password_hash()})
    return auth.public_user(store.user(username))


@app.delete("/api/users/{username}", tags=["admin"])
def delete_user(username: str, user: dict = Depends(need("admin"))):
    if username == user["username"] or username == "admin":
        raise HTTPException(400, "The admin account can't be removed")
    if not store.delete_user(username):
        raise HTTPException(404, "No such user")
    return {"ok": True}


# ---------------------------------------------------------------- Part 17: instant answers

def _circular_view(d: dict, with_text: bool = False) -> dict:
    out = {k: d[k] for k in ("id", "title", "source", "date", "sample", "origin")}
    out["passages"] = sum(p["doc"]["id"] == d["id"] for p in answer_index.passages)
    if with_text:
        out["text"] = d["text"]
    return out


@app.post("/api/answers", tags=["instant answers"])
def find_answers(q: AnswerQuery):
    """Passages from the circulars that may answer this before a ticket is filed. Open to everyone,
    nothing is stored."""
    with compute:
        found = answer_index.find(_text(q.subject, q.description))
    return {**found, "method": answer_index.method}


@app.post("/api/answers/feedback", tags=["instant answers"])
def answer_feedback(body: AnswerFeedback):
    """'That answered it' (a ticket avoided) or 'File the request anyway'. Only the verdict is kept."""
    if body.circular_id not in {d["id"] for d in answer_index.docs}:
        raise HTTPException(400, "Unknown circular")
    store.add_answer_feedback(body.circular_id, body.helpful)
    return {"saved": True}


@app.get("/api/circulars", tags=["instant answers"])
def list_circulars(user: dict = Depends(need("staff", "admin"))):
    return [_circular_view(d, with_text=True) for d in answer_index.docs]


@app.post("/api/circulars", tags=["instant answers"])
def add_circular(body: NewCircular, user: dict = Depends(need("admin"))):
    """Add a circular as text, or as an uploaded .pdf / .txt / .md file (sent as base64)."""
    if body.content_base64:
        try:
            text = answers_module.text_from_upload(body.filename or "", body.content_base64)
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        text = body.text or ""
    if len(text.strip()) < 40:
        raise HTTPException(400, "Give the circular's text (at least a sentence or two), or upload its file")
    cid = store.add_circular({"title": body.title.strip(), "source": body.source.strip(), "date": body.date.strip(),
                              "text": text.strip(), "added_by": user["username"]})
    reload_answers()
    return _circular_view(next(d for d in answer_index.docs if d["id"] == f"db:{cid}"))


@app.delete("/api/circulars/{circular_id}", tags=["instant answers"])
def delete_circular(circular_id: str, user: dict = Depends(need("admin"))):
    """Remove a circular added in the app. Ones from data/circulars/ are removed by deleting the file."""
    if circular_id.startswith("file:"):
        raise HTTPException(400, "This circular is a file in data/circulars/: delete the file instead")
    try:
        found = store.delete_circular(int(circular_id.removeprefix("db:")))
    except ValueError:
        found = False
    if not found:
        raise HTTPException(404, "No such circular")
    reload_answers()
    return {"ok": True}


# ---------------------------------------------------------------- export

EXPORT_COLUMNS = ["id", "filed_at", "status", "priority", "escalations", "category_type", "master", "category",
                  "sub_category", "place", "first_desk", "desk_now", "times_moved", "hours_to_resolve",
                  "student_pick", "router_top_confidence", "first_suggestion_engine", "attachments"]


@app.get("/api/export/requests.csv", tags=["reference"])
def export_requests(user: dict = Depends(need("staff", "admin"))):
    """Every request (staff: those that have been at their desk) as CSV, for the report. No names,
    registration numbers or request text: only how each request was routed and handled."""
    rows = store.list()
    if user["role"] == "staff":
        mine = set(staff_desks(user))
        rows = [r for r in rows if mine & tried(r)]
    buf = io.StringIO()
    w = csv.DictWriter(buf, EXPORT_COLUMNS)
    w.writeheader()
    for r in sorted(rows, key=lambda r: r["id"]):
        t = router.topics.get(r["topic_id"])
        resolved = [e for e in r["events"] if e["kind"] == "resolved"]
        hours = ((_parse(resolved[-1]["at"]) - _parse(r["created_at"])).total_seconds() / 3600) if resolved else None
        w.writerow({
            "id": r["id"], "filed_at": r["created_at"], "status": r["status"], "priority": r["priority"],
            "escalations": sum(e["kind"] == "escalated" for e in r["events"]),
            "category_type": t.category_type if t else "", "master": t.master if t else "",
            "category": t.category if t else "", "sub_category": t.sub_category if t else "",
            "place": r["place"] or "", "first_desk": r["events"][0]["to_desk"] if r["events"] else "",
            "desk_now": r["desk"], "times_moved": sum(e["kind"] == "moved" for e in r["events"]),
            "hours_to_resolve": round(hours, 1) if hours is not None else "",
            "student_pick": r["student_pick"],
            "router_top_confidence": r["suggestions"][0]["confidence"] if r["suggestions"] else "",
            "first_suggestion_engine": r["suggestions"][0]["engine"] if r["suggestions"] else "",
            "attachments": len(r["attachments"]),
        })
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="rms-requests.csv"'})


# ---------------------------------------------------------------- Part 16: dashboard

@app.get("/api/stats", tags=["reference"])
def stats(user: dict = Depends(need("staff", "admin"))):
    """Part 16 dashboard: routing, forwarding and speed, overall and per desk."""
    escalate_overdue()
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
    escalated_open = [r for r in rows if r["status"] == "open" and any(e["kind"] == "escalated" for e in r["events"])]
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
        "escalated": [{"id": r["id"], "subject": r["subject"], "desk": r["desk"], "priority": r["priority"],
                       "escalations": sum(e["kind"] == "escalated" for e in r["events"])} for r in escalated_open],
        "by_engine": dict(Counter(r["suggestions"][0]["engine"] for r in rows if r["suggestions"])),
        "avg_hours_to_resolve": round(sum(hours) / len(hours), 1) if hours else None,
        "corrections_learned": len(store.corrections(limit=1000)),
        "instant_answers": store.answer_feedback(),
        "desks": sorted(({"desk": d, "label": DESK_LABELS.get(d, d), **v} for d, v in per_desk.items()),
                        key=lambda x: (-x["received"], x["desk"])),
    }


def _parse(iso: str):
    return datetime.fromisoformat(iso).replace(tzinfo=None)  # older demo rows have no offset


# ---------------------------------------------------------------- Part 15: learning from staff corrections

learning = {"status": "idle", "started_at": None, "finished_at": None, "result": None, "error": None, "trigger": None}
learning_lock = threading.Lock()


def _top1(model: MLRouter, cases: list[tuple[str, str]]) -> float | None:
    if not cases:
        return None
    right = 0
    for text, want in cases:
        best = combine(router, model, text, 1, semantic=semantic)
        right += bool(best) and best[0][0].topic_id == want
    return round(right / len(cases), 3)


def _learn(corrections: list[tuple[str, str]], test_cases: list[tuple[str, str]]) -> None:
    global ml
    try:
        before = ml
        after = before.retrained(router.topics, corrections)
        result = {
            "corrections": after.corrections_learned,
            "corrections_right_before": _top1(before, corrections),
            "corrections_right_after": _top1(after, corrections),
            "test_n": len(test_cases),
            "test_top1_before": _top1(before, test_cases),
            "test_top1_after": _top1(after, test_cases),
        }
        tb, ta = result["test_top1_before"], result["test_top1_after"]
        result["kept"] = tb is None or ta is None or ta >= tb - LEARN_KEEP_MARGIN
        if result["kept"]:
            ml = after
            eval_state.update(report=None, model=None)  # the replay must be run again on the new model
        learning.update(status="done", finished_at=store_now(), result=result, error=None)
        memory.trim()  # the training copies are freed; give the memory back on Render's 512 MB
    except Exception as e:  # report it on the page instead of losing it in a thread
        learning.update(status="error", finished_at=store_now(), error=f"{type(e).__name__}: {e}")


def _start_learning(corrections: list[tuple[str, str]], trigger: str, wait: bool = False) -> bool:
    with learning_lock:
        if learning["status"] == "running":
            return False
        learning.update(status="running", started_at=store_now(), finished_at=None, error=None, trigger=trigger)
    tests = [(c["text"], c["topic_id"]) for c in evaluation.synthetic_test_cases()]
    if wait:
        _learn(corrections, tests)
    else:
        threading.Thread(target=_learn, args=(corrections, tests), daemon=True).start()
    return True


def maybe_learn(trigger: str, every: int | None = None) -> bool:
    """The learning agent: retrain by itself once enough new confirmed corrections have piled up."""
    if not AUTO_LEARN:
        return False
    corrections = store.corrections(limit=10_000, confirmed=True)
    # Count only corrections the model has not seen: those it was trained on, or (after a restart without
    # relearning) those already in the database when the server started.
    known = max(ml.corrections_learned, learn_baseline)
    if not corrections or len(corrections) - known < (every or AUTO_LEARN_EVERY):
        return False
    return _start_learning(corrections, trigger)


@app.get("/api/learning", tags=["learning"])
def learning_status(user: dict = Depends(need("staff", "admin"))):
    """The last retrain, and how many staff corrections there are. Only confirmed ones (moved, then
    resolved by the desk they were moved to) are used for retraining."""
    return {**learning, "corrections_available": len(store.corrections(limit=1000, confirmed=True)),
            "corrections_unconfirmed": len(store.corrections(limit=1000)) - len(store.corrections(limit=1000, confirmed=True)),
            "corrections_in_model": ml.corrections_learned}


@app.post("/api/learning/retrain", tags=["learning"])
def retrain(wait: bool = False, user: dict = Depends(need("admin"))):
    """Retrain the ML classifier on the route cards plus every confirmed staff correction (moved, then
    resolved by the new desk), then compare accuracy before and after. The new model is kept unless
    it does worse on the held-out test half. Runs in the background (under a minute); poll GET /api/learning."""
    corrections = store.corrections(limit=1000, confirmed=True)
    if not corrections:
        raise HTTPException(409, "No confirmed corrections yet: a request has to be moved by staff and then "
                                 "resolved by the desk it was moved to.")
    if not _start_learning(corrections, "the admin asked", wait=wait):
        raise HTTPException(409, "Already retraining")
    return learning_status(user)


# ---------------------------------------------------------------- Part 18: evaluation

eval_state = {"status": "idle", "report": None, "model": None, "error": None, "finished_at": None}
eval_lock = threading.Lock()
TRIAL = evaluation.trial_scenarios(router)


def _run_eval(model: MLRouter) -> None:
    try:
        report = evaluation.replay(router, model, semantic=semantic)
        eval_state.update(status="done", report=report, model=id(model), error=None, finished_at=store_now())
    except Exception as e:
        eval_state.update(status="error", error=f"{type(e).__name__}: {e}")


@app.get("/api/eval", tags=["evaluation"])
def evaluate(wait: bool = False, user: dict = Depends(need("staff", "admin"))):
    """Replay the held-out test sets through the engines the app runs now. The first call starts the
    replay (about 15 seconds) and answers status 'running'; call again for the report."""
    with eval_lock:
        current = eval_state["report"] is not None and eval_state["model"] == id(ml)
        start = not current and eval_state["status"] != "running"
        if start:
            eval_state.update(status="running", error=None)
    if start:
        if wait:
            _run_eval(ml)
        else:
            threading.Thread(target=_run_eval, args=(ml,), daemon=True).start()
    return {**eval_state, "model": None, "trial": evaluation.trial_summary(store.trial_results()),
            "mock": evaluation.mock_report()}


@app.get("/api/trial/scenarios", tags=["evaluation"])
def trial_scenarios(participant: str):
    """The situations for one trial participant, each with the form they use for it."""
    if not participant.replace("-", "").isalnum() or not 2 <= len(participant) <= 20:
        raise HTTPException(422, "Use 2 to 20 letters, digits or dashes as the participant code")
    forms = evaluation.trial_forms(participant, len(TRIAL))
    return [{"id": s["id"], "situation": s["situation"], "form": f} for s, f in zip(TRIAL, forms)]


@app.post("/api/trial/results", tags=["evaluation"])
def trial_result(body: TrialResult):
    """Record how one situation went. The right answer is checked here, never sent to the browser."""
    scenario = next((s for s in TRIAL if s["id"] == body.scenario_id), None)
    if not scenario:
        raise HTTPException(400, "Unknown scenario")
    if body.route_id:
        if body.route_id not in topic_of_route:
            raise HTTPException(400, "Unknown route_id")
        topic_id = topic_of_route[body.route_id][0]
    else:
        topic_id = body.topic_id or ""
        if topic_id and topic_id not in router.topics:
            raise HTTPException(400, "Unknown topic_id")
    store.add_trial_result({"participant": body.participant, "scenario_id": body.scenario_id, "form": body.form,
                            "seconds": round(body.seconds, 1), "topic_id": topic_id,
                            "correct": topic_id == scenario["topic_id"]})
    return {"saved": True}


@app.post("/api/demo/reset", tags=["demo"])
def reset(user: dict = Depends(need("admin"))):
    """Empty the demo requests and trial results (accounts stay)."""
    store.reset()
    return {"ok": True}


@app.post("/api/demo/load-mock", tags=["demo"])
def load_mock(user: dict = Depends(need("admin"))):
    """Replace the demo requests with the mock history (300 requests from the last six weeks, MOCK data)."""
    store.reset()
    return {"ok": True, "loaded": load_mock_history(force=True)}


# A restarted server starts from the route-card model. The corrections are still in the database, and the AI
# reads them from there on every request, so nothing is lost. Retraining the ML classifier on them at once costs
# about 190 MB for a minute, which pushed Render's free 512 MB instance to 534 MB, so it is opt-in:
# LEARN_ON_START=on (and only while memory is below LEARN_ON_START_BELOW_MB). Otherwise the classifier retrains
# when AUTO_LEARN_EVERY new corrections have come in since the start.
LEARN_ON_START = os.environ.get("LEARN_ON_START", "off").lower() == "on"
LEARN_ON_START_BELOW_MB = float(os.environ.get("LEARN_ON_START_BELOW_MB", "330"))
if AUTO_LEARN and LEARN_ON_START and (memory.status()["memory_mb"] or 0) < LEARN_ON_START_BELOW_MB:
    maybe_learn("the server restarted with corrections already in the database", every=1)
else:
    learn_baseline = len(store.corrections(limit=10_000, confirmed=True))

# The built React site (npm run build) is served from the same address, so one Render service runs it all.
SITE = ROOT / "frontend" / "dist"
if SITE.exists():
    app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
