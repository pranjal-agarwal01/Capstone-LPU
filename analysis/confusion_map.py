"""Part 5: which categories get mixed up, and what a forward costs.

Four sources, from most to least direct:

1. The register (Part 1/4): requests that left their first desk, where they were filed and where
   they ended up, and the extra days a forward adds (analysis/output/register_stats.json).
2. The category list (Part 3): option names RMS repeats under different masters and desks, the
   main reason a student cannot tell which one is right ("Behaviour of Staff" under 15 masters).
3. The route cards (Part 6): every "does not handle -> go to" link, the look-alikes a careful
   reader expects students to confuse.
4. The v0 router on the synthetic test set (Part 8): which masters the engine itself mixes up.

Writes analysis/output/confusion_map.json, which the Part 5 page draws.

    python analysis/confusion_map.py
"""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "analysis" / "output" / "confusion_map.json"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def forward_cost(register: dict) -> dict:
    out = {}
    for scope in ("all", "non_maintenance"):
        d = register[scope]["days_to_close"]
        out[scope] = {
            "first_desk": d["first_desk"],
            "left_first_desk": d["left_first_desk"],
            "forwarded": d["forwarded"],
            "extra_days_per_forward": round(d["forwarded"]["mean"] - d["first_desk"]["mean"], 2),
            "share_left_first_desk": register[scope]["left_first_desk_share"],
        }
    return out


def register_moves(topics_by_route: dict) -> list[dict]:
    rows = []
    for r in csv.DictReader(open(ROOT / "data" / "dataset" / "requests.csv", encoding="utf-8")):
        if r["left_first_desk"] != "True":
            continue
        label = topics_by_route.get(r["label_route_id"])
        rows.append({
            "filed_as": r["filed_sub_category"],
            "filed_master": r["picked_master"] or "(old option)",
            "resolved_master": label["master"] if label else "(no route fits)",
            "resolved_as": label["sub_category"] if label else "",
            "forwarded": r["forwarded"] == "True",
            "days_to_close": int(r["days_to_close"]) if r["days_to_close"] else None,
            "misrouted": r["misrouted"] == "True",
        })
    return rows


def name_collisions(taxonomy: list[dict]) -> list[dict]:
    by_name = defaultdict(list)
    for r in taxonomy:
        if r["sub_category"] and r["sub_category"] != "(student's school)":
            by_name[r["sub_category"].strip().lower()].append(r)
    out = []
    for rows in by_name.values():
        masters = sorted({r["master"] for r in rows})
        desks = {r["desk"] for r in rows if r["desk"]}
        if len(masters) >= 2:
            out.append({"name": rows[0]["sub_category"], "routes": len(rows), "masters": masters, "desks": len(desks)})
    return sorted(out, key=lambda x: (-len(x["masters"]), -x["routes"]))


def grid(pairs: list[tuple[str, str]], weight: list[int] | None = None) -> list[dict]:
    c = Counter()
    for i, (a, b) in enumerate(pairs):
        c[(a, b)] += weight[i] if weight else 1
    return [{"from": a, "to": b, "n": n} for (a, b), n in sorted(c.items(), key=lambda x: -x[1])]


def main() -> None:
    register = load_json(ROOT / "analysis" / "output" / "register_stats.json")
    topics = load_json(ROOT / "data" / "taxonomy" / "rms_topics.json")
    cards = load_json(ROOT / "data" / "route_cards" / "route_cards.json") or []
    evaluation = load_json(ROOT / "analysis" / "output" / "router_eval.json") or {}
    taxonomy = list(csv.DictReader(open(ROOT / "data" / "taxonomy" / "rms_taxonomy.csv", encoding="utf-8")))

    topic = {t["topic_id"]: t for t in topics}
    topics_by_route = {r["route_id"]: t for t in topics for r in t["routes"].values()}

    # Cards: a "does not handle" link across two masters is a look-alike between departments.
    links = [(topic[c["topic_id"]]["master"], topic[n["go_to"]]["master"])
             for c in cards for n in c["not_handles"] if n["go_to"] in topic]
    lookalike_pairs = [
        {"topic": topic[c["topic_id"]]["sub_category"], "master": topic[c["topic_id"]]["master"],
         "case": n["case"], "goes_to": topic[n["go_to"]]["sub_category"], "goes_to_master": topic[n["go_to"]]["master"]}
        for c in cards for n in c["not_handles"]
        if n["go_to"] in topic and topic[n["go_to"]]["master"] != topic[c["topic_id"]]["master"]
    ]

    synth = evaluation.get("synthetic", {})
    router_grid = [{"from": g["actual"], "to": g["predicted"], "n": g["n"]} for g in synth.get("master_grid", [])]

    report = {
        "forward_cost": forward_cost(register),
        "register_moves": register_moves(topics_by_route),
        "name_collisions": name_collisions(taxonomy),
        "card_links": {
            "total": len(links),
            "across_masters": sum(a != b for a, b in links),
            "grid": grid([(a, b) for a, b in links if a != b]),
            "examples": lookalike_pairs,
        },
        "router_on_synthetic": {
            "n": synth.get("n"),
            "master_top1": synth.get("master_top1"),
            "grid": router_grid,
            "top_topic_pairs": [
                {**p, "actual_name": topic.get(p["actual"], {}).get("sub_category", p["actual"]),
                 "predicted_name": topic.get(p["predicted"], {}).get("sub_category", p["predicted"]),
                 "actual_master": topic.get(p["actual"], {}).get("master", ""),
                 "predicted_master": topic.get(p["predicted"], {}).get("master", "")}
                for p in synth.get("top_topic_pairs", [])
            ],
        },
    }
    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    fc = report["forward_cost"]["all"]
    print(f"forward adds {fc['extra_days_per_forward']} days on average "
          f"(first desk {fc['first_desk']['mean']} vs forwarded {fc['forwarded']['mean']}, n={fc['forwarded']['n']})")
    print(f"{len(report['name_collisions'])} option names repeated across masters; "
          f"{report['card_links']['across_masters']} cross-master look-alike links in the cards")


if __name__ == "__main__":
    main()
