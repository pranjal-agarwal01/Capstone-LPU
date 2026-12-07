"""Parts 11 and 12: every engine on the same test sets.

rules, ML, semantic (alone), "rules + ML" (Part 11's blend) and "rules + ML + semantic" (what the
app runs when the semantic matcher is on). dev = even synthetic ids (used to choose the blends),
test = odd synthetic ids (reported), real = the labelled Week 1 requests. No engine was built from
the test half or the real requests. Also splits the test half by writing style (Hinglish, short,
two issues in one...). Writes analysis/output/engine_eval.json.

    python analysis/evaluate_engines.py
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "analysis"))
import evaluate_router as ev  # noqa: E402
import semantic as semantic_module  # noqa: E402
from engines import combine  # noqa: E402
from ml_router import MLRouter  # noqa: E402
from routing import AUTO_ROUTE_AT, CONFIRM_AT, Router  # noqa: E402

OUT = ROOT / "analysis" / "output" / "engine_eval.json"


def band(conf: float) -> str:
    return "auto" if conf >= AUTO_ROUTE_AT else "confirm" if conf >= CONFIRM_AT else "unsure"


def main() -> None:
    router = Router()
    ml = MLRouter(router.topics)
    sem = semantic_module.load(router.topics)
    if sem is None:
        print("The semantic matcher is not available, so it is left out (see backend/semantic.py).")
    real, _ = ev.real_cases(router)
    sets = {"dev": ev.synthetic_cases("dev"), "test": ev.synthetic_cases("test"), "real": real}
    engines = ["rules", "ml", "rules+ml"] + (["semantic", "rules+ml+semantic"] if sem else [])
    blends = {"rules+ml": None, "rules+ml+semantic": sem}
    report = {"engines": engines}
    for name, cases in sets.items():
        tallies = {e: {"top1": 0, "top3": 0} for e in engines}
        bands = {e: {b: [0, 0] for b in ("auto", "confirm", "unsure")} for e in blends if e in engines}
        styles = defaultdict(lambda: {e: 0 for e in engines} | {"n": 0})
        for c in cases:
            want = c["topic_id"]
            ranked = {
                "rules": [s.topic.topic_id for s in router.suggest(c["text"], k=3)],
                "ml": [tid for tid, _ in ml.predict(c["text"], 3)],
            }
            if sem:
                ranked["semantic"] = [tid for tid, _ in sem.predict(c["text"], 3)]
            for e in bands:
                blended = combine(router, ml, c["text"], 3, semantic=blends[e])
                ranked[e] = [t.topic_id for t, _, _ in blended]
                if blended:
                    b = band(blended[0][1])
                    bands[e][b][0] += blended[0][0].topic_id == want
                    bands[e][b][1] += 1
            group = c.get("group", "all")
            styles[group]["n"] += 1
            for e, ids in ranked.items():
                tallies[e]["top1"] += bool(ids) and ids[0] == want
                tallies[e]["top3"] += want in ids
                styles[group][e] += bool(ids) and ids[0] == want
        n = len(cases)
        report[name] = {
            "n": n,
            **{e: {k: round(v / n, 3) for k, v in t.items()} for e, t in tallies.items()},
            "by_confidence": {e: {b: f"{ok} of {tot} right" for b, (ok, tot) in bb.items()} for e, bb in bands.items()},
            "top1_by_style": {g: {e: f"{v[e]} of {v['n']}" for e in engines} for g, v in sorted(styles.items())},
        }
        print(name, json.dumps({e: report[name][e] for e in engines}))
        print("   ", json.dumps(report[name]["by_confidence"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
