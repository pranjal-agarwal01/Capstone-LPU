"""Part 4 (mock): 2,000 RMS requests that look like a year of the old RMS, for building and testing
while real registers are not available.

Everything here is MOCK. No row is a real request, and no number computed from this file may be
reported as a measurement of LPU's RMS. It exists so the pipeline (dataset -> confusion map ->
training -> evaluation -> dashboard) can run end to end at realistic volume, and so each step is
ready the day real data arrives.

How a row is made:
1. Text: a phrase from data/mock/phrasebook/ (8 per topic, written from the topic names only, without
   reading the route cards the classifier is trained on), with its slots filled ({hostel}, {block},
   {course}, {date}...) and some noise (lowercase, typos, "please help").
2. Topic mix: maintenance about 45% of requests, the rest spread over the academic and admin
   masters with uneven weights, and uneven topics inside each master.
3. What the student picked: right most of the time for maintenance, wrong 30-50% of the time
   elsewhere. A wrong pick is a topic the route card says it is confused with, a sibling in the same
   master, or a general "other" option. These rates are ASSUMPTIONS (the team's 40% estimate), set in
   WRONG_PICK below, not findings.
4. What happened: a request filed with a desk other than the one that owns its topic is forwarded
   (80%) or closed with "contact someone else" (20%). Days to close: about 1.5 (maintenance) or 2.6
   days, plus about 3.4 days per forward (Part 5's figure from the Week 1 register, n=4).
5. Split by phrase, not by row: each topic's 8 phrases are dealt 5 train / 1 dev / 2 test, so no
   wording in the test split was seen in training.

    python analysis/mock_dataset.py            # writes data/mock/requests_mock.csv and the stats
"""
from __future__ import annotations

import csv
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from routing import Router, resolve  # noqa: E402

PHRASEBOOK = ROOT / "data" / "mock" / "phrasebook"
CARDS = ROOT / "data" / "route_cards" / "route_cards.json"
OUT = ROOT / "data" / "mock" / "requests_mock.csv"
STATS = ROOT / "analysis" / "output" / "mock_dataset_stats.json"
N = 2000
SEED = 2026
START, END = date(2025, 12, 1), date(2026, 11, 30)

# Share of requests per master category (relative weights). Maintenance is about 45%.
MASTER_WEIGHT = {
    "Maintenance / Electrical": 45, "Academics": 9, "Examination": 7, "Fee and Accounts": 6,
    "Residential Services": 5, "IT-Network/Internet/Wi-fi/UMS": 5, "Placements (Career Services)": 4,
    "Student Services": 3.5, "Student Welfare (DSW)": 3, "Admissions": 2.5, "Records and Certificates": 2,
    "Library": 1.5, "PEP (Centre for Professional Enhancement)": 1.5, "Security and Safety": 1,
    "Student Relationship (DSR)": 1, "External Agency Scholarships and Credit Card Schemes": 1,
    "Ph.D - Centre for Research Degree Programmes": 0.8, "Ph.D - Research Degree Evaluation Cell": 0.6,
    "Division of Research and Development": 0.4, "Uniform": 0.2, "Administrative Office(Students)": 0.2,
}
# ASSUMPTION: chance the student files under the wrong topic, by master (default for the rest).
WRONG_PICK = {
    "Maintenance / Electrical": 0.08, "Residential Services": 0.36, "IT-Network/Internet/Wi-fi/UMS": 0.36,
    "Library": 0.36, "Security and Safety": 0.36, "Admissions": 0.42, "Academics": 0.60,
    "Examination": 0.54, "PEP (Centre for Professional Enhancement)": 0.54, "Student Services": 0.54,
    "Student Relationship (DSR)": 0.54, "Administrative Office(Students)": 0.60,
}
DEFAULT_WRONG_PICK = 0.48  # a wrong topic often still reaches the right desk, so misroutes come out lower
FORWARD_DAYS = (3.4, 1.0)            # extra days per forward: mean, spread (Part 5, n=4)
BASE_CLOSE_MEDIAN = {"maintenance": 1.5, "other": 2.6}  # days, from the Week 1 register
MONTH_WEIGHT = {12: 0.7, 1: 1.1, 2: 1.0, 3: 0.9, 4: 1.2, 5: 1.3, 6: 0.5, 7: 0.8, 8: 1.4, 9: 1.2, 10: 1.0, 11: 1.3}
DEPT = {"Maintenance / Electrical": "mt", "Academics": "aca", "Examination": "exa", "Fee and Accounts": "fee",
        "Residential Services": "res", "IT-Network/Internet/Wi-fi/UMS": "it", "Placements (Career Services)": "pl",
        "Library": "lib", "Admissions": "adm", "Records and Certificates": "rec"}

COURSES = ["CSE310", "CSE320", "INT213", "MTH166", "ECE249", "PEA305", "MGN231", "CHE110", "PHY109", "SOC373",
           "CAP447", "MEC135", "BBA201", "LAW104", "ARC201", "PHA103", "FIN214", "PSY101"]
EXTRAS = [" please help", " kindly resolve asap", " plz look into it", " Thank you.", " Regards.",
          " It has been 3 days already.", " I already complained once."]


def load_phrasebook() -> dict[str, list[dict]]:
    book = {}
    for f in sorted(PHRASEBOOK.glob("part_*.json")):
        book.update(json.loads(f.read_text(encoding="utf-8")))
    return book


def typo(text: str, rng: random.Random) -> str:
    words = text.split()
    i = rng.randrange(len(words))
    w = words[i]
    if len(w) > 4:
        j = rng.randrange(1, len(w) - 2)
        words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]
    return " ".join(words)


class Slots:
    """Fills {hostel}, {block}, {library}, ... and says which place the request is about."""

    def __init__(self, router: Router, rng: random.Random):
        self.rng = rng
        blocks = router.places.blocks
        self.hostel_blocks = [b for b in blocks if re.match(r"^(BH|GH|BS|GS)-\d+$", b["block"])]
        self.academic_blocks = [b for b in blocks if re.match(r"^\d+[A-Z]?$", b["block"]) and b["desk"]]
        self.libraries = router.places.by_kind["library"]
        self.sectors = router.places.by_kind["sector"]
        self.hostels = [b["place"] for b in self.hostel_blocks]

    def student_hostel(self) -> str | None:
        return self.rng.choice(self.hostels) if self.rng.random() < 0.7 else None

    def fill(self, text: str, kind: str, hostel: str | None, when: date, router: Router) -> tuple[str, str | None]:
        """(text with slots filled, place) where place is a block code / hostel / library / sector."""
        rng, place = self.rng, None
        if "{hostel}" in text or (kind == "hostel" and not hostel):
            hb = next((b for b in self.hostel_blocks if b["place"] == hostel), None) or rng.choice(self.hostel_blocks)
            code = hb["block"]
            shown = rng.choice([code, code.replace("-", ""), code.lower(), hb["place"]])
            text = re.sub(r"(?i)(hostel\s*)?\{hostel\}", lambda m: (m.group(1) or "") + shown, text)
            place = code if kind == "block" else hb["place"]
        if "{block}" in text:
            b = rng.choice(self.academic_blocks)
            text = re.sub(r"(?i)(block\s*)?\{block\}",
                          lambda m: (m.group(1) or rng.choice(["Block ", "block ", "Blk "])) + b["block"], text)
            if kind == "block":
                place = b["block"]
        if "{library}" in text or (kind == "library"):
            lib = rng.choice(self.libraries)
            short = re.sub(r"\(.*", "", lib).strip()
            text = text.replace("{library}", rng.choice([short, lib]))
            place = place or lib
        if "{sector}" in text or kind == "sector":
            sec = rng.choice(self.sectors)
            text = text.replace("{sector}", sec.split("(")[0].strip())
            place = place or sec
        d = when + timedelta(days=rng.randint(1, 5))
        text = text.replace("{date}", rng.choice([d.strftime("%d %b"), d.strftime("%d/%m"), d.strftime("%d %B")]))
        text = text.replace("{course}", rng.choice(COURSES))
        text = text.replace("{room}", str(rng.choice([rng.randint(101, 699), rng.randint(1001, 1420)])))
        text = text.replace("{amount}", f"{rng.choice([500, 1200, 2500, 4800, 15000, 32500, 61000]):,}")
        text = re.sub(r"\{[a-z_]+\}", "", text)  # any slot the writers invented
        if kind == "block" and not place:
            hb = next((b for b in self.hostel_blocks if b["place"] == hostel), None)
            place = hb["block"] if hb else rng.choice(self.academic_blocks)["block"]
        if kind == "hostel" and not place:
            place = hostel
        return text, place


def confusions(router: Router) -> dict[str, list[str]]:
    """Topics a student mixes up with each topic: the route card's 'does not handle' links, both ways."""
    out = defaultdict(list)
    for c in json.loads(CARDS.read_text(encoding="utf-8")):
        for nh in c.get("not_handles", []):
            other = nh.get("go_to")
            if other in router.topics and other != c["topic_id"]:
                out[c["topic_id"]].append(other)
                out[other].append(c["topic_id"])
    return out


def wrong_pick(t, router: Router, confused: dict, by_master: dict, rng: random.Random) -> str:
    siblings = [x for x in by_master[t.master] if x != t.topic_id]
    others = [x for x in siblings if re.search(r"\bother", router.topics[x].sub_category, re.I)]
    r = rng.random()
    if confused[t.topic_id] and r < 0.55:
        return rng.choice(confused[t.topic_id])
    if others and r < 0.7:
        return rng.choice(others)
    if siblings and r < 0.92:
        return rng.choice(siblings)
    same_type = [x for x, o in router.topics.items() if o.category_type == t.category_type and x != t.topic_id]
    return rng.choice(same_type)


def lognormal_days(median: float, rng: random.Random) -> float:
    return median * math.exp(rng.gauss(0, 0.55))


def main() -> None:
    rng = random.Random(SEED)
    router = Router()
    book = load_phrasebook()
    missing = [t for t in router.topics if t not in book]
    if missing:
        print(f"{len(missing)} topics have no phrases yet and are left out, e.g. {missing[:3]}")
    topics = [t for t in router.topics.values() if t.topic_id in book]
    by_master = defaultdict(list)
    for t in topics:
        by_master[t.master].append(t.topic_id)
    # Uneven topics inside a master: a shuffled Zipf weight per topic.
    weights = {}
    for master, ids in by_master.items():
        ids = sorted(ids)
        rng.shuffle(ids)
        z = [1 / (i + 1) ** 0.8 for i in range(len(ids))]
        for tid, w in zip(ids, z):
            weights[tid] = MASTER_WEIGHT.get(master, 0.3) * w / sum(z)
    # Each topic's phrases dealt 5 train / 1 dev / 2 test.
    split_of = {}
    for tid in book:
        idx = list(range(len(book[tid])))
        random.Random(f"{SEED}:{tid}").shuffle(idx)
        for n, i in enumerate(idx):
            split_of[(tid, i)] = "train" if n < 5 else "dev" if n < 6 else "test"
    confused = confusions(router)
    slots = Slots(router, rng)
    days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
    day_w = [MONTH_WEIGHT[d.month] * (0.45 if d.weekday() == 6 else 1.0) for d in days]
    route_desk = {r["route_id"]: r["desk"] for t in router.topics.values() for r in t.routes.values()}

    chosen = rng.choices([t.topic_id for t in topics], weights=[weights[t.topic_id] for t in topics], k=N)
    logged = sorted(rng.choices(days, weights=day_w, k=N))
    rows = []
    for n, (tid, when) in enumerate(zip(chosen, logged), start=1):
        t = router.topics[tid]
        pi = rng.randrange(len(book[tid]))
        phrase = book[tid][pi]
        hostel = slots.student_hostel()
        # Subject and text filled together, so both name the same hostel, block and date.
        both, place = slots.fill(f"{phrase['subject']} \x1e {phrase['text']}", t.place_kind, hostel, when, router)
        subject, text = (s.strip() for s in both.split("\x1e", 1))
        if rng.random() < 0.08:
            text += rng.choice(EXTRAS)
        if rng.random() < 0.06:
            text = typo(text, rng)
        if rng.random() < 0.10:
            text, subject = text.lower(), subject.lower()
        maint = t.category_type.startswith("Maintenance")

        # The label: the route and desk that own this request.
        profile = {"hostel": hostel} if hostel else {}
        label = resolve(router, t, f"{subject}. {text}", profile, place)
        label_route, label_desk = label["route_id"], label["desk"] or route_desk.get(label["route_id"], "")
        # What the student picked on the old form.
        p_wrong = WRONG_PICK.get(t.master, DEFAULT_WRONG_PICK)
        picked_tid = wrong_pick(t, router, confused, by_master, rng) if rng.random() < p_wrong else tid
        pt = router.topics[picked_tid]
        pplace = place if pt.place_kind == t.place_kind else None
        if pt.place_kind and not pplace:
            pplace = slots.fill("", pt.place_kind, hostel, when, router)[1]
        picked = resolve(router, pt, f"{subject}. {text}", profile, pplace)
        picked_route, picked_desk = picked["route_id"], picked["desk"] or route_desk.get(picked["route_id"], "")
        misrouted = picked_desk != label_desk

        # What happened to it.
        first_resp = rng.choice([0, 0, 1, 1, 1, 2]) if maint else rng.choice([0, 1, 1, 2, 2, 3])
        close = lognormal_days(BASE_CLOSE_MEDIAN["maintenance" if maint else "other"], rng)
        forwards, referral, handed_off = 0, False, False
        if misrouted:
            if rng.random() < 0.8:
                forwards = 1 if rng.random() < 0.75 else 2
                close += sum(max(1.5, rng.gauss(*FORWARD_DAYS)) for _ in range(forwards))
            else:
                referral = True
        elif rng.random() < 0.04:
            handed_off = True
            close += 1.0
        close = max(close, first_resp)
        useful = close + (max(2.0, rng.gauss(4.0, 1.5)) if referral else 0)  # refile after "contact X"
        has_deadline = phrase["style"] == "urgent"
        deadline_days = rng.randint(1, 4) if has_deadline else None
        recent = (END - when).days < 10
        status = "Open" if recent and rng.random() < 0.35 else "Closed"
        final_desk = label_desk if forwards else picked_desk
        if referral:
            response = rng.choice(["Kindly contact the concerned coordinator for this matter.",
                                   "This does not come under our department. Please visit the concerned office.",
                                   "Please raise the request under the correct category."])
        elif forwards:
            response = rng.choice(["Your concern has been resolved by the concerned department.",
                                   "Issue resolved after forwarding to the concerned department.",
                                   "Done. Please check and confirm."])
        else:
            response = rng.choice(["Resolved.", "Your issue has been resolved.", "Work done, please check.",
                                   "The needful has been done.", "Your request has been processed."])
        rows.append({
            "rid": f"M{n:05d}", "contributor": "MOCK", "logged_month": when.strftime("%Y-%m"),
            "dept": DEPT.get(pt.master, "oth"), "category_type": t.category_type,
            "filed_sub_category": pt.sub_category, "picked_route_id": picked_route, "picked_master": pt.master,
            "picked_desk": picked_desk, "subject": subject.strip(), "description": " ".join(text.split()),
            "responses": 1 + forwards + int(handed_off) + int(rng.random() < 0.3),
            "forwarded": bool(forwards), "handed_off": handed_off, "left_first_desk": misrouted or handed_off,
            "first_desk": picked_desk, "final_desk": final_desk,
            "days_to_first_response": first_resp,
            "days_to_close": round(close) if status == "Closed" else "",
            "status": status, "final_response": response if status == "Closed" else "",
            "label_route_id": label_route, "label_desk": label_desk, "label_source": "mock",
            "misrouted": misrouted, "needs_review": False,
            # Mock-only columns
            "split": split_of[(tid, pi)], "style": phrase["style"], "phrase_id": f"{tid}#{pi}",
            "topic_id": tid, "picked_topic_id": picked_tid, "place": place or "", "student_hostel": hostel or "",
            "logged_on": when.isoformat(), "forwards": forwards, "referred_elsewhere": referral,
            "days_to_useful_answer": round(useful, 1) if status == "Closed" else "",
            "has_deadline": has_deadline, "deadline_days": deadline_days or "",
            "deadline_missed": bool(has_deadline and status == "Closed" and useful > deadline_days),
        })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    stats = summarise(rows)
    STATS.parent.mkdir(parents=True, exist_ok=True)
    STATS.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps({k: stats[k] for k in ("mock", "requests", "split", "misroute_rate", "days")}, indent=1))
    print(f"Wrote {OUT} and {STATS}")


def summarise(rows: list[dict]) -> dict:
    def rate(rs, key):
        return round(sum(bool(r[key]) for r in rs) / len(rs), 3) if rs else None

    def mean(xs):
        xs = [float(x) for x in xs if x != ""]
        return round(sum(xs) / len(xs), 2) if xs else None

    maint = [r for r in rows if r["category_type"].startswith("Maintenance")]
    other = [r for r in rows if not r["category_type"].startswith("Maintenance")]
    closed = [r for r in rows if r["status"] == "Closed"]
    by_master = defaultdict(list)
    for r in rows:
        by_master[r["topic_id"].split("/")[1]].append(r)
    deadlines = [r for r in closed if r["has_deadline"]]
    return {
        "mock": True,
        "note": "MOCK data generated by analysis/mock_dataset.py. Rates come from the generator's assumptions, "
                "not from LPU's RMS.",
        "requests": len(rows),
        "split": dict(Counter(r["split"] for r in rows)),
        "styles": dict(Counter(r["style"] for r in rows)),
        "maintenance_share": round(len(maint) / len(rows), 3),
        "misroute_rate": {"all": rate(rows, "misrouted"), "maintenance": rate(maint, "misrouted"),
                          "academic_and_admin": rate(other, "misrouted")},
        "left_first_desk": {"all": rate(rows, "left_first_desk"), "academic_and_admin": rate(other, "left_first_desk")},
        "days": {
            "to_close_not_forwarded": mean(r["days_to_close"] for r in closed if not r["forwards"]),
            "to_close_forwarded": mean(r["days_to_close"] for r in closed if r["forwards"]),
            "to_useful_answer_misrouted": mean(r["days_to_useful_answer"] for r in closed if r["misrouted"]),
            "to_useful_answer_right_desk": mean(r["days_to_useful_answer"] for r in closed if not r["misrouted"]),
        },
        "deadlines": {"with_deadline": len(deadlines),
                      "missed": sum(r["deadline_missed"] for r in deadlines),
                      "missed_when_misrouted": sum(r["deadline_missed"] for r in deadlines if r["misrouted"]),
                      "misrouted_with_deadline": sum(bool(r["misrouted"]) for r in deadlines)},
        "by_master_slug": {m: {"n": len(rs), "misrouted": rate(rs, "misrouted")}
                           for m, rs in sorted(by_master.items(), key=lambda kv: -len(kv[1]))},
    }


if __name__ == "__main__":
    main()
