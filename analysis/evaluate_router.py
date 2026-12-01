"""Part 8: first accuracy numbers for the v0 rules engine, on data it was never built from.

Two test sets:

- real:      the labelled requests in data/dataset/requests.csv (Part 4). The engine and its route
             cards were written without reading them.
- synthetic: data/eval/synthetic_test.csv, 200 requests written by a separate author who never saw
             the route cards, with deliberately hard look-alike cases. It measures coverage of the
             whole category list, which the real set (mostly maintenance) cannot.

Topic accuracy is the headline: the place (hostel, block...) is a separate, much easier step,
reported on its own. Writes analysis/output/router_eval.json and data/eval/router_misses.csv.

    python analysis/evaluate_router.py
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from routing import AUTO_ROUTE_AT, CONFIRM_AT, Router, resolve  # noqa: E402

DATASET = ROOT / "data" / "dataset" / "requests.csv"
SYNTHETIC = ROOT / "data" / "eval" / "synthetic_test.csv"
OUT = ROOT / "analysis" / "output" / "router_eval.json"
MISSES = ROOT / "data" / "eval" / "router_misses.csv"


def score(router: Router, cases: list[dict]) -> tuple[dict, list[dict]]:
    """cases: {id, text, topic_id, place?, group}. Returns metrics and per-case results."""
    results = []
    for c in cases:
        sug = router.suggest(c["text"], k=3)
        ids = [s.topic_id for s in (x.topic for x in sug)]
        conf = sug[0].confidence if sug else 0.0
        top = sug[0].topic if sug else None
        place_ok = None
        if c.get("place") and top and top.topic_id == c["topic_id"] and top.place_kind:
            got = resolve(router, top, c["text"], {})
            want_place = c["place"]
            place_ok = got["place"] == want_place
        results.append({
            **c, "predicted": ids[0] if ids else "", "top3": ids, "confidence": conf,
            "top1": bool(ids) and ids[0] == c["topic_id"], "in_top3": c["topic_id"] in ids,
            "no_match": not ids, "place_ok": place_ok,
        })
    return summarise(results, router), results


def pct(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def summarise(results: list[dict], router: Router) -> dict:
    n = len(results)
    bands = {"auto (>= 75%)": lambda c: c >= AUTO_ROUTE_AT,
             "confirm (45-75%)": lambda c: CONFIRM_AT <= c < AUTO_ROUTE_AT,
             "unsure (< 45%)": lambda c: c < CONFIRM_AT}
    by_band = {}
    for name, test in bands.items():
        rs = [r for r in results if test(r["confidence"])]
        by_band[name] = {"n": len(rs), "share": pct(len(rs), n), "top1": pct(sum(r["top1"] for r in rs), len(rs))}
    groups = defaultdict(list)
    for r in results:
        groups[r["group"]].append(r)
    places = [r for r in results if r["place_ok"] is not None]
    master = lambda tid: router.topics[tid].master if tid in router.topics else "(none)"
    return {
        "n": n,
        "top1": pct(sum(r["top1"] for r in results), n),
        "top3": pct(sum(r["in_top3"] for r in results), n),
        "master_top1": pct(sum(master(r["predicted"]) == master(r["topic_id"]) for r in results), n),
        "no_keyword_matched": pct(sum(r["no_match"] for r in results), n),
        "by_confidence": by_band,
        "by_group": {g: {"n": len(rs), "top1": pct(sum(r["top1"] for r in rs), len(rs)),
                         "top3": pct(sum(r["in_top3"] for r in rs), len(rs))} for g, rs in sorted(groups.items())},
        "place_found": {"n": len(places), "correct": pct(sum(r["place_ok"] for r in places), len(places))},
    }


def real_cases(router: Router) -> tuple[list[dict], dict]:
    topic_of_route = {r["route_id"]: t.topic_id for t in router.topics.values() for r in t.routes.values()}
    cases, picked_ok, picked_n, manual = [], 0, 0, []
    for row in csv.DictReader(open(DATASET, encoding="utf-8")):
        label = topic_of_route.get(row["label_route_id"])
        if not label:
            continue  # excluded, or no label yet
        cases.append({"id": row["rid"], "text": f"{row['subject']}. {row['description']}", "topic_id": label,
                      "group": "maintenance" if row["category_type"].startswith("Maintenance") else "academic & admin",
                      "label_source": row["label_source"]})
        picked = topic_of_route.get(row["picked_route_id"])
        if picked:
            picked_n += 1
            picked_ok += picked == label
        if row["label_source"] == "manual":
            manual.append(picked == label)
    baseline = {
        "students_own_pick_top1": pct(picked_ok, picked_n), "n": picked_n,
        "caveat": "Rows the first desk solved are labelled with the student's own pick, so this baseline is "
                  "biased upward. On the manually labelled rows alone it is "
                  f"{sum(manual)}/{len(manual)}.",
    }
    return cases, baseline


def synthetic_cases(half: str) -> list[dict]:
    """Even test ids are the dev half (used to tune the engine), odd ids the test half (reported)."""
    if not SYNTHETIC.exists():
        return []
    rows = list(csv.DictReader(open(SYNTHETIC, encoding="utf-8")))
    keep = 0 if half == "dev" else 1
    return [{"id": r["test_id"], "text": f"{r['subject']}. {r['description']}", "topic_id": r["topic_id"],
             "place": r["place"] or None, "group": r["style"]}
            for r in rows if int(r["test_id"].lstrip("T")) % 2 == keep]


def confusions(results: list[dict], router: Router) -> dict:
    master = lambda tid: router.topics[tid].master if tid in router.topics else "(no match)"
    pairs = Counter((r["topic_id"], r["predicted"] or "(no match)") for r in results if not r["top1"])
    grid = Counter((master(r["topic_id"]), master(r["predicted"])) for r in results)
    return {
        "master_grid": [{"actual": a, "predicted": p, "n": n} for (a, p), n in sorted(grid.items())],
        "top_topic_pairs": [{"actual": a, "predicted": p, "n": n} for (a, p), n in pairs.most_common(15)],
    }


def main(args: list[str]) -> None:
    router = Router()
    if "--dev" in args:  # tuning loop: only the dev half, nothing written
        m, _ = score(router, synthetic_cases("dev"))
        print(f"dev n={m['n']} top1={m['top1']} top3={m['top3']} master={m['master_top1']}")
        for band, v in m["by_confidence"].items():
            print(f"  {band:<18} n={v['n']:>3}  top1={v['top1']}")
        return
    real, baseline = real_cases(router)
    real_metrics, _ = score(router, real)
    synth = synthetic_cases("test")
    synth_metrics, synth_results = score(router, synth) if synth else ({}, [])
    report = {
        "engine": "rules v0",
        "route_cards": router.cards_loaded,
        "real": {**real_metrics, "baseline": baseline},
        "synthetic": {**synth_metrics, "half": "odd test ids; even ids were used for tuning",
                      **(confusions(synth_results, router) if synth else {})},
    }
    OUT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    with open(MISSES, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "style", "text", "actual", "predicted", "confidence", "in_top3"])
        for r in synth_results:
            if not r["top1"]:
                w.writerow([r["id"], r["group"], r["text"], r["topic_id"], r["predicted"], r["confidence"], r["in_top3"]])

    print(f"real      n={real_metrics['n']:>3}  top1={real_metrics['top1']}  top3={real_metrics['top3']}  "
          f"students' own pick={baseline['students_own_pick_top1']}")
    if synth:
        print(f"synthetic n={synth_metrics['n']:>3}  top1={synth_metrics['top1']}  top3={synth_metrics['top3']}  "
              f"master={synth_metrics['master_top1']}  places={synth_metrics['place_found']}")
        for band, v in synth_metrics["by_confidence"].items():
            print(f"  {band:<18} n={v['n']:>3}  top1={v['top1']}")


if __name__ == "__main__":
    main(sys.argv[1:])
