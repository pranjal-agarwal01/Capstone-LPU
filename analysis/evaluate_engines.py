"""Part 11: rules engine vs ML classifier vs the combination the app uses, on the same test sets.

dev = even synthetic ids (used to choose the combination), test = odd synthetic ids (reported),
real = the labelled Week 1 requests. Neither the ML classifier nor the rules engine was built from
the test half or the real requests. Writes analysis/output/engine_eval.json.

    python analysis/evaluate_engines.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "analysis"))
import evaluate_router as ev  # noqa: E402
from engines import combine  # noqa: E402
from ml_router import MLRouter  # noqa: E402
from routing import AUTO_ROUTE_AT, CONFIRM_AT, Router  # noqa: E402

OUT = ROOT / "analysis" / "output" / "engine_eval.json"


def band(conf: float) -> str:
    return "auto" if conf >= AUTO_ROUTE_AT else "confirm" if conf >= CONFIRM_AT else "unsure"


def main() -> None:
    router = Router()
    ml = MLRouter(router.topics)
    real, _ = ev.real_cases(router)
    sets = {"dev": ev.synthetic_cases("dev"), "test": ev.synthetic_cases("test"), "real": real}
    report = {}
    for name, cases in sets.items():
        tallies = {e: {"top1": 0, "top3": 0} for e in ("rules", "ml", "combined")}
        bands = {b: [0, 0] for b in ("auto", "confirm", "unsure")}
        for c in cases:
            want = c["topic_id"]
            ranked = {
                "rules": [s.topic.topic_id for s in router.suggest(c["text"], k=3)],
                "ml": [tid for tid, _ in ml.predict(c["text"], 3)],
            }
            combined = combine(router, ml, c["text"], 3)
            ranked["combined"] = [t.topic_id for t, _, _ in combined]
            for e, ids in ranked.items():
                tallies[e]["top1"] += bool(ids) and ids[0] == want
                tallies[e]["top3"] += want in ids
            if combined:
                b = band(combined[0][1])
                bands[b][0] += combined[0][0].topic_id == want
                bands[b][1] += 1
        n = len(cases)
        report[name] = {
            "n": n,
            **{e: {k: round(v / n, 3) for k, v in t.items()} for e, t in tallies.items()},
            "combined_by_confidence": {b: f"{ok} of {tot} right" for b, (ok, tot) in bands.items()},
        }
        print(name, json.dumps(report[name]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
