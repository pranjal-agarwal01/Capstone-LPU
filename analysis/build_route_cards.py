"""Part 6: check and merge the route cards.

A route card says, for one topic, what it handles, what it does not (and where that goes instead),
4 example requests and the keywords students type. Cards were drafted per group of departments
(data/route_cards/batch_*.json) from the category names alone, without reading any real request,
so the request dataset stays a fair test set. This script checks them and writes:

- data/route_cards/route_cards.json        every card, in category-list order
- data/route_cards/route_cards.csv         the same, one row per card, for review in a spreadsheet
- data/route_cards/staff_check_sample.csv  25 cards for a staff member to check (Part 6, optional)
- analysis/output/route_cards_stats.json   counts quoted in the roadmap

    python analysis/build_route_cards.py
"""
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARDS_DIR = ROOT / "data" / "route_cards"
TOPICS_FILE = ROOT / "data" / "taxonomy" / "rms_topics.json"
STATS_FILE = ROOT / "analysis" / "output" / "route_cards_stats.json"
KEYS = ["topic_id", "title", "handles", "not_handles", "examples", "keywords"]


def main() -> None:
    topics = json.loads(TOPICS_FILE.read_text(encoding="utf-8"))
    order = {t["topic_id"]: i for i, t in enumerate(topics)}
    by_id = {t["topic_id"]: t for t in topics}

    cards, problems = {}, []
    for path in sorted(CARDS_DIR.glob("batch_*.json")):
        for c in json.loads(path.read_text(encoding="utf-8")):
            tid = c.get("topic_id")
            if tid not in order:
                problems.append(f"{path.name}: unknown topic {tid}")
                continue
            if tid in cards:
                problems.append(f"{path.name}: {tid} written twice")
            missing = [k for k in KEYS if not c.get(k)]
            if missing:
                problems.append(f"{tid}: missing {', '.join(missing)}")
            for n in c.get("not_handles", []):
                if n.get("go_to") not in order:
                    problems.append(f"{tid}: not_handles points to unknown topic {n.get('go_to')}")
            cards[tid] = {k: c.get(k) for k in KEYS}

    absent = [t for t in order if t not in cards]
    problems += [f"no card for {t}" for t in absent]
    for p in problems:
        print("  !", p)

    ordered = sorted(cards.values(), key=lambda c: order[c["topic_id"]])
    (CARDS_DIR / "route_cards.json").write_text(json.dumps(ordered, indent=1, ensure_ascii=False), encoding="utf-8")

    def flat(c: dict) -> dict:
        t = by_id[c["topic_id"]]
        return {
            "topic_id": c["topic_id"], "master": t["master"], "category": t["category"],
            "sub_category": t["sub_category"], "title": c["title"], "handles": c["handles"],
            "not_handles": " | ".join(f"{n['case']} -> {n['go_to']}" for n in c["not_handles"]),
            "examples": " | ".join(c["examples"]), "keywords": ", ".join(c["keywords"]),
        }

    with open(CARDS_DIR / "route_cards.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(flat(ordered[0])))
        w.writeheader()
        w.writerows(flat(c) for c in ordered)

    # One or two cards from every master, so a staff member sees the whole spread.
    rng = random.Random(6)
    per_master: dict[str, list] = {}
    for c in ordered:
        per_master.setdefault(by_id[c["topic_id"]]["master"], []).append(c)
    sample = [rng.choice(cs) for cs in per_master.values()]
    rest = [c for c in ordered if c not in sample]
    sample += rng.sample(rest, max(0, 25 - len(sample)))
    with open(CARDS_DIR / "staff_check_sample.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(flat(ordered[0])) + ["staff_ok", "staff_correction"])
        w.writeheader()
        w.writerows({**flat(c), "staff_ok": "", "staff_correction": ""} for c in sample)

    stats = {
        "topics": len(order),
        "cards": len(ordered),
        "missing": len(absent),
        "problems": len(problems),
        "likely_meaning_only": sum(c["handles"].startswith("Likely:") for c in ordered),
        "examples": sum(len(c["examples"]) for c in ordered),
        "keywords": sum(len(c["keywords"]) for c in ordered),
        "not_handles_links": sum(len(c["not_handles"]) for c in ordered),
        "cards_by_master": dict(Counter(by_id[c["topic_id"]]["master"] for c in ordered)),
        "staff_check_sample": len(sample),
    }
    STATS_FILE.write_text(json.dumps(stats, indent=1), encoding="utf-8")
    print(f"{len(ordered)}/{len(order)} cards, {len(problems)} problems -> {CARDS_DIR / 'route_cards.json'}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
