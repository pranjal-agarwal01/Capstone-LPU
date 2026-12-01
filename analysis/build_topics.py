"""Parts 6 and 8: split the RMS category list into topics and places.

Most of RMS's 539 routes repeat the same issue for every building: "Mess" exists once per hostel,
"Theft" once per security sector, "Library Fines" once per library. The router decides two things
separately: the topic (what the problem is) and the place (which hostel, library, sector or block),
then joins them back into a route. This script writes that split:

- data/taxonomy/rms_topics.csv   one row per topic: topic_id, its names, and the kind of place it needs
- data/taxonomy/rms_topics.json  each topic with its routes, keyed by place when it has more than one

    python analysis/build_topics.py
"""
import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAXONOMY_DIR = ROOT / "data" / "taxonomy"

# Masters whose Category is a place rather than a kind of problem.
PLACE_MASTERS = {
    "Residential Services": "hostel",
    "Library": "library",
    "Security and Safety": "sector",
}
# Residential categories that are offices, not hostels.
NOT_A_PLACE = {"Residential Services (Hostel Allotment/Transfer)"}
# Maintenance requests go to whoever looks after the chosen Block (rms_blocks.csv).
BLOCK_TYPE = "Maintenance / Electrical Complaints"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def place_kind(row: dict) -> str:
    if row["category_type"] == BLOCK_TYPE:
        return "block"
    kind = PLACE_MASTERS.get(row["master"])
    return kind if kind and row["category"] not in NOT_A_PLACE else ""


def main() -> None:
    rows = list(csv.DictReader(open(TAXONOMY_DIR / "rms_taxonomy.csv", encoding="utf-8")))
    topics: dict[str, dict] = {}
    for r in rows:
        if not r["sub_category"]:
            continue  # a category with nothing under it cannot be picked
        kind = place_kind(r)
        by_place = kind in ("hostel", "library", "sector")
        category = f"(any {kind})" if by_place else r["category"]
        topic_id = r["route_id"] if not by_place else "/".join(
            [r["route_id"].split("/")[0], slug(r["master"]), f"any-{kind}", slug(r["sub_category"])])
        t = topics.setdefault(topic_id, {
            "topic_id": topic_id,
            "category_type": r["category_type"],
            "master": r["master"],
            "category": category,
            "sub_category": r["sub_category"],
            "place_kind": kind,
            "routes": {},
        })
        t["routes"][r["category"] if by_place else ""] = {"route_id": r["route_id"], "desk": r["desk"]}

    out = list(topics.values())
    with open(TAXONOMY_DIR / "rms_topics.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["topic_id", "category_type", "master", "category", "sub_category",
                                          "place_kind", "routes"])
        w.writeheader()
        for t in out:
            w.writerow({**t, "routes": len(t["routes"])})
    (TAXONOMY_DIR / "rms_topics.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")

    kinds = Counter(t["place_kind"] or "none" for t in out)
    print(f"{len(rows)} routes -> {len(out)} topics; place kinds: {dict(kinds)}")


if __name__ == "__main__":
    main()
