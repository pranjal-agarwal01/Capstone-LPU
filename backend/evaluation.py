"""Part 18: evaluation inside the app.

1. Replay: the held-out test sets go through the engines the app runs right now (rules, ML, and the
   blend the student form uses), so the numbers on the Evaluation page are the live app's.
   - synthetic test half: odd ids of data/eval/synthetic_test.csv (even ids were used for tuning)
   - real requests: data/dataset/requests.csv rows with a label, compared with the student's own pick
2. Form trial: students file the same situations with the old form (category dropdowns) and the new
   one (describe first). Accuracy and time per form, and the days a better first pick would save.

analysis/evaluate_engines.py writes the same replay to a file for the report; this module keeps
its own small readers so the backend never imports the analysis folder.
"""
from __future__ import annotations

import csv
import json
import statistics
from collections import Counter

from engines import combine
from ml_router import MLRouter
from routing import AUTO_ROUTE_AT, CONFIRM_AT, ROOT, Router

SYNTHETIC = ROOT / "data" / "eval" / "synthetic_test.csv"
DATASET = ROOT / "data" / "dataset" / "requests.csv"
CONFUSION = ROOT / "analysis" / "output" / "confusion_map.json"
TRIAL_SIZE = 8                 # situations per participant: half on each form
DEFAULT_DAYS_PER_FORWARD = 3.4  # Part 5, used when confusion_map.json is missing
MOCK_EVAL = ROOT / "analysis" / "output" / "mock_eval.json"
MOCK_STATS = ROOT / "analysis" / "output" / "mock_dataset_stats.json"


def mock_report() -> dict | None:
    """The mock dataset's numbers (analysis/evaluate_mock.py), worked out offline: replaying 520 requests on
    Render's tenth of a CPU would take minutes. MOCK data, shown on the page as such."""
    try:
        ev = json.loads(MOCK_EVAL.read_text(encoding="utf-8"))
        st = json.loads(MOCK_STATS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    keep = ("requests", "split", "maintenance_share", "misroute_rate", "days", "deadlines")
    return {"dataset": {k: st[k] for k in keep if k in st}, "eval": ev}


def synthetic_test_cases() -> list[dict]:
    if not SYNTHETIC.exists():
        return []
    with open(SYNTHETIC, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [{"id": r["test_id"], "text": f"{r['subject']}. {r['description']}", "topic_id": r["topic_id"],
             "subject": r["subject"], "description": r["description"]}
            for r in rows if int(r["test_id"].lstrip("T")) % 2 == 1]


def real_cases(router: Router) -> list[dict]:
    """Labelled real requests, with the topic the student picked (None when it is not on the list)."""
    if not DATASET.exists():
        return []
    topic_of_route = {r["route_id"]: t.topic_id for t in router.topics.values() for r in t.routes.values()}
    out = []
    with open(DATASET, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            label = topic_of_route.get(row["label_route_id"])
            if label:
                out.append({"id": row["rid"], "text": f"{row['subject']}. {row['description']}", "topic_id": label,
                            "student_pick": topic_of_route.get(row["picked_route_id"])})
    return out


def days_per_forward() -> float:
    try:
        cost = json.loads(CONFUSION.read_text(encoding="utf-8"))["forward_cost"]["all"]["extra_days_per_forward"]
        return round(float(cost), 1)
    except (OSError, KeyError, ValueError, TypeError):
        return DEFAULT_DAYS_PER_FORWARD


def band(conf: float) -> str:
    return "auto" if conf >= AUTO_ROUTE_AT else "confirm" if conf >= CONFIRM_AT else "unsure"


def score(router: Router, ml: MLRouter, cases: list[dict], semantic=None) -> dict:
    """Top-1 / top-3 for each engine, and how often the blend the app uses is right at each
    confidence level. "combined" is that blend: rules + ML, plus the semantic matcher when it is on."""
    n = len(cases)
    engines = ["rules", "ml"] + (["semantic"] if semantic else []) + ["combined"]
    tallies = {e: {"top1": 0, "top3": 0} for e in engines}
    bands = {b: {"right": 0, "n": 0} for b in ("auto", "confirm", "unsure")}
    for c in cases:
        want = c["topic_id"]
        blend = combine(router, ml, c["text"], 3, semantic=semantic)
        ranked = {
            "rules": [s.topic.topic_id for s in router.suggest(c["text"], k=3)],
            "ml": [tid for tid, _ in ml.predict(c["text"], 3)],
            "combined": [t.topic_id for t, _, _ in blend],
        }
        if semantic:
            ranked["semantic"] = [tid for tid, _ in semantic.predict(c["text"], 3)]
        for e, ids in ranked.items():
            tallies[e]["top1"] += bool(ids) and ids[0] == want
            tallies[e]["top3"] += want in ids
        b = band(blend[0][1]) if blend else "unsure"
        bands[b]["n"] += 1
        bands[b]["right"] += bool(blend) and blend[0][0].topic_id == want
    return {
        "n": n,
        **{e: {k: round(v / n, 3) if n else None for k, v in t.items()} for e, t in tallies.items()},
        "by_confidence": bands,
    }


def replay(router: Router, ml: MLRouter, synthetic: list[dict] | None = None, real: list[dict] | None = None,
           semantic=None) -> dict:
    synthetic = synthetic_test_cases() if synthetic is None else synthetic
    real = real_cases(router) if real is None else real
    report = {"synthetic_test": score(router, ml, synthetic, semantic), "real": score(router, ml, real, semantic),
              "semantic": semantic is not None}
    picked = [c for c in real if c["student_pick"]]
    students_right = sum(c["student_pick"] == c["topic_id"] for c in picked)
    report["real"]["students_own_pick"] = {
        "top1": round(students_right / len(picked), 3) if picked else None, "n": len(picked),
        "note": "Rows the first desk solved are labelled with the student's own pick, so this is biased upward "
                "and is not a fair baseline. The form trial compares students and the router fairly.",
    }
    # No days-saved figure here: against that biased baseline it would mislead. The trial gives one.
    report["days_per_forward"] = days_per_forward()
    return report


def trial_scenarios(router: Router) -> list[dict]:
    """TRIAL_SIZE situations from the synthetic test half, one per master category where possible,
    favouring the hard kinds (academic and admin) over maintenance. Same list for every participant."""
    cases = synthetic_test_cases()
    seen: Counter = Counter()
    picked = []
    # Two passes: first one per master category (not maintenance), then fill up in file order.
    for c in cases:
        t = router.topics.get(c["topic_id"])
        if t and not t.category_type.startswith("Maintenance") and not seen[t.master] and len(c["description"]) > 30:
            seen[t.master] += 1
            picked.append(c)
        if len(picked) == TRIAL_SIZE - 1:
            break
    for c in cases:  # and one maintenance request, the most common kind
        t = router.topics.get(c["topic_id"])
        if t and t.category_type.startswith("Maintenance") and len(c["description"]) > 30:
            picked.append(c)
            break
    return [{"id": c["id"], "situation": c["description"], "topic_id": c["topic_id"]} for c in picked[:TRIAL_SIZE]]


def trial_forms(participant: str, n: int) -> list[str]:
    """Counterbalanced: half the participants start on the old form, half on the new one."""
    first, second = ("old", "new") if sum(map(ord, participant)) % 2 == 0 else ("new", "old")
    half = n // 2
    return [first] * half + [second] * (n - half)


def trial_summary(rows: list[dict]) -> dict:
    forms = {}
    for form in ("old", "new"):
        r = [x for x in rows if x["form"] == form]
        forms[form] = {
            "n": len(r),
            "correct": round(sum(x["correct"] for x in r) / len(r), 3) if r else None,
            "median_seconds": round(statistics.median(x["seconds"] for x in r), 1) if r else None,
        }
    old, new = forms["old"]["correct"], forms["new"]["correct"]
    per_forward = days_per_forward()
    return {
        "participants": len({x["participant"] for x in rows}),
        "forms": forms,
        "days_per_forward": per_forward,
        "days_saved_per_100": round((new - old) * 100 * per_forward, 1) if old is not None and new is not None else None,
    }
