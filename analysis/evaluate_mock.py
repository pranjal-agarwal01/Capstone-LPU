"""Parts 4, 11-12 and 18 on the MOCK dataset (data/mock/requests_mock.csv).

1. Every engine on the mock test split (2 of each topic's 8 phrases; never used for training), next
   to the existing synthetic test half and the 31 real Week 1 requests.
2. "ML + mock": the ML classifier retrained on the route cards plus the mock TRAIN split, to see
   whether a year of labelled requests would help. Judged on the synthetic test half and the real
   requests too, which no mock phrase was written from; the mock test split flatters it (same writers).
3. Days saved, estimated: the old form's misroutes in the mock test split (the student's own pick)
   against the new form's (what the router fills in), times the extra days a misroute costs in the
   mock data. Two bounds for the new form: the student accepts the router's first choice always
   (lower bound), or, when the router is unsure (<75%), picks the right one if it is in the top 3.

MOCK: the old-form misroute rate and the days per misroute are the generator's assumptions, so the
days-saved figure shows the method, not a measured result. The router accuracies on the mock test
split are real measurements of the code, on mock text.

    python analysis/mock_dataset.py && python analysis/evaluate_mock.py
"""
from __future__ import annotations

import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import evaluation  # noqa: E402
import semantic as semantic_module  # noqa: E402
from engines import combine  # noqa: E402
from ml_router import CARDS_FILE, MLRouter  # noqa: E402
from routing import AUTO_ROUTE_AT, Router, resolve  # noqa: E402

MOCK = ROOT / "data" / "mock" / "requests_mock.csv"
OUT = ROOT / "analysis" / "output" / "mock_eval.json"


def mock_rows() -> list[dict]:
    with open(MOCK, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def text_of(r: dict) -> str:
    return f"{r['subject']}. {r['description']}" if r["subject"] else r["description"]


def accuracy(router, ml, cases, semantic) -> dict:
    """top-1 / top-3 for rules, ML, semantic and the blend; blend right-rate at 75%+ confidence."""
    t = defaultdict(lambda: [0, 0])
    auto = [0, 0]
    by_style = defaultdict(lambda: [0, 0])
    for c in cases:
        want = c["topic_id"]
        blend = combine(router, ml, c["text"], 3, semantic=semantic)
        ranked = {"rules": [s.topic.topic_id for s in router.suggest(c["text"], k=3)],
                  "ml": [tid for tid, _ in ml.predict(c["text"], 3)],
                  "blend": [x.topic_id for x, _, _ in blend]}
        if semantic:
            ranked["semantic"] = [tid for tid, _ in semantic.predict(c["text"], 3)]
        for e, ids in ranked.items():
            t[e][0] += bool(ids) and ids[0] == want
            t[e][1] += want in ids
        if blend and blend[0][1] >= AUTO_ROUTE_AT:
            auto[1] += 1
            auto[0] += blend[0][0].topic_id == want
        if "style" in c:
            by_style[c["style"]][1] += 1
            by_style[c["style"]][0] += bool(ranked["blend"]) and ranked["blend"][0] == want
    n = len(cases)
    return {"n": n, **{e: {"top1": round(a / n, 3), "top3": round(b / n, 3)} for e, (a, b) in t.items()},
            "blend_auto_routed": {"n": auto[1], "share": round(auto[1] / n, 3), "right": round(auto[0] / auto[1], 3) if auto[1] else None},
            **({"blend_top1_by_style": {s: round(a / b, 3) for s, (a, b) in sorted(by_style.items())}} if by_style else {})}


def days_saved(router, ml, rows, semantic) -> dict:
    misrouted = [r for r in rows if r["misrouted"] == "True" and r["days_to_useful_answer"]]
    right = [r for r in rows if r["misrouted"] == "False" and r["days_to_useful_answer"]]
    mean = lambda rs: sum(float(r["days_to_useful_answer"]) for r in rs) / len(rs)  # noqa: E731
    cost = round(mean(misrouted) - mean(right), 2) if misrouted and right else evaluation.days_per_forward()
    old = new_low = new_high = 0
    for r in rows:
        text = text_of(r)
        profile = {"hostel": r["student_hostel"]} if r["student_hostel"] else {}
        blend = combine(router, ml, text, 3, semantic=semantic)

        def desk_of(tid: str) -> str:
            t = router.topics[tid]
            place = r["place"] if t.place_kind and t.place_kind == router.topics[r["topic_id"]].place_kind else None
            return resolve(router, t, text, profile, place or None)["desk"]

        old += r["misrouted"] == "True"
        top = blend[0][0].topic_id if blend else None
        low_desk = desk_of(top) if top else ""
        new_low += low_desk != r["label_desk"]
        ids = [x.topic_id for x, _, _ in blend]
        unsure_but_listed = bool(blend) and blend[0][1] < AUTO_ROUTE_AT and r["topic_id"] in ids
        new_high += not unsure_but_listed and low_desk != r["label_desk"]
    n = len(rows)
    rate = lambda k: round(k / n, 3)  # noqa: E731
    return {
        "n": n, "extra_days_per_misroute": cost,
        "old_form_misroute_rate": rate(old),
        "new_form_misroute_rate": {"accepts_first_choice": rate(new_low), "picks_from_top3_when_unsure": rate(new_high)},
        "days_saved_per_100_requests": {
            "accepts_first_choice": round((old - new_low) / n * 100 * cost, 1),
            "picks_from_top3_when_unsure": round((old - new_high) / n * 100 * cost, 1),
        },
    }


def main() -> None:
    started = time.time()
    router = Router()
    ml = MLRouter(router.topics)
    sem = semantic_module.load(router.topics)
    rows = mock_rows()
    test_rows = [r for r in rows if r["split"] == "test"]
    train = [(text_of(r), r["topic_id"]) for r in rows if r["split"] == "train"]
    as_case = lambda r: {"text": text_of(r), "topic_id": r["topic_id"], "style": r["style"]}  # noqa: E731
    sets = {
        "mock_test": [as_case(r) for r in test_rows],
        "synthetic_test": evaluation.synthetic_test_cases(),
        "real": evaluation.real_cases(router),
    }
    report = {"mock": True, "semantic": sem is not None,
              "note": "Accuracies are measured; the old-form misroute rate and days per misroute come from the "
                      "mock generator's assumptions."}
    print("Training ML on route cards + mock train split ...")
    ml_mock = MLRouter(router.topics, model=MLRouter._train(router.topics, CARDS_FILE, train))
    report["ml_mock_features"] = len(ml_mock.model.steps[0][1].get_feature_names_out())
    report["ml_cards_features"] = len(ml.model.steps[0][1].get_feature_names_out())
    for name, cases in sets.items():
        report[name] = {"cards_only": accuracy(router, ml, cases, sem), "cards_plus_mock": accuracy(router, ml_mock, cases, sem)}
        print(name, "blend top-1: cards only", report[name]["cards_only"]["blend"]["top1"],
              "| + mock", report[name]["cards_plus_mock"]["blend"]["top1"])
    # The app switches to the mock-trained model only if it does no worse on the two sets no mock phrase
    # was written from; gains on the mock test split alone are not enough (same writers as the train split).
    fair = ("synthetic_test", "real")
    better = all(report[k]["cards_plus_mock"]["blend"]["top1"] >= report[k]["cards_only"]["blend"]["top1"] for k in fair)
    report["deployed"] = "cards_plus_mock" if better else "cards_only"
    report["deployed_reason"] = ("no worse on the separate test set and the real requests" if better else
                                 "worse on the separate test set or the real requests, so the app keeps the "
                                 "route-card model")
    report["days_saved"] = {"cards_only": days_saved(router, ml, test_rows, sem),
                            "cards_plus_mock": days_saved(router, ml_mock, test_rows, sem)}
    print(json.dumps(report["days_saved"], indent=1))
    report["seconds"] = round(time.time() - started)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
