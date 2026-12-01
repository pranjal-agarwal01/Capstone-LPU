"""Part 3: turn the RMS category captures into one clean category list.

Reads what capture/rms_taxonomy.js downloads (data/raw/rms_taxonomy_*.json, one file per
Category Type) and writes:

- data/taxonomy/rms_taxonomy.csv      one row per Sub Category, with a route_id and a desk code
- data/taxonomy/rms_taxonomy.json     the same list as a tree
- data/taxonomy/rms_blocks.csv        the maintenance form's Blocks, which decide who gets those requests
- analysis/output/taxonomy_stats.json the counts the category map quotes
- data/raw/desks.csv                  the staff behind each desk code (git-ignored)

Dealing persons and block staff are names, so everything outside data/raw/ shows desk codes (D01, D02, ...).

    python analysis/build_taxonomy.py
    python analysis/build_taxonomy.py path/to/capture.json [...]
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
TAXONOMY_DIR = ROOT / "data" / "taxonomy"
STATS_FILE = ROOT / "analysis" / "output" / "taxonomy_stats.json"
DESKS_FILE = RAW_DIR / "desks.csv"

COLUMNS = ["route_id", "category_type", "master", "category", "sub_category", "desk",
           "master_value", "category_value", "sub_value"]
# Options that collect whatever fits nowhere else ("Any other issue", "Wi-Fi Signals/Any Other");
# requests filed there have to be re-read by hand. "...and other queries" does not count.
CATCH_ALL = re.compile(r"^any other\b|\bany other$|^(others?|general|misc|miscellaneous)$", re.I)
# A Block option reads "<code>-<place>-<staff id>-<name>[, <staff id>-<name>]".
BLOCK_STAFF = re.compile(r"^(?P<place>.*?)-(?P<staff>\d{3,}-.*)$")
# RMS lists the signed-in student's own school as the only option under some categories
# (Placements, Course Registration Issues). That name would say whose account made the capture,
# and every student sees their own school there, so the files show this instead.
STUDENT_SCHOOL = "(student's school)"


def own_school(captures: list[dict]) -> str | None:
    """The 'School of ...' name that is the sole option of two or more categories."""
    sole = Counter(
        c["subs"][0]["name"]
        for capture in captures for m in capture["masters"] for c in m["categories"]
        if len(c["subs"]) == 1 and c["subs"][0]["name"].startswith("School of")
    )
    name, n = sole.most_common(1)[0] if sole else (None, 0)
    return name if n >= 2 else None


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def type_code(category_type: str) -> str:
    """'Academic and Administrative Issues' -> 'aai', so route ids from the two forms never collide."""
    return "".join(w[0] for w in re.findall(r"[A-Za-z]{4,}", category_type)).lower() or "x"


def flatten(capture: dict, desks: dict[str, str], listed_twice: list[str], school: str | None) -> list[dict]:
    rows = []
    shown = lambda name: STUDENT_SCHOOL if school and name == school else name
    for m in capture["masters"]:
        # A master or category with nothing under it still gets a row, so it is not lost.
        for c in m["categories"] or [{"value": "", "name": "", "subs": []}]:
            seen = set()
            for s in c["subs"] or [{"value": "", "name": ""}]:
                # RMS lists a few options twice in the same dropdown; keep one and report the rest.
                if s["value"] and s["value"] in seen:
                    listed_twice.append(f"{m['name']} > {c['name']} > {s['name']}")
                    continue
                seen.add(s["value"])
                # RMS assigns the dealing person per Sub Category, or per Category when it has none.
                person = s.get("dealing_person") or c.get("dealing_person")
                desk = desks.setdefault(person, f"D{len(desks) + 1:02d}") if person else ""
                parts = [type_code(capture["category_type"]), m["name"], shown(c["name"]), shown(s["name"])]
                rows.append({
                    "route_id": "/".join(slug(p) for p in parts if p),
                    "category_type": capture["category_type"],
                    "master": m["name"],
                    "category": shown(c["name"]),
                    "sub_category": shown(s["name"]),
                    "desk": desk,
                    "master_value": m["value"],
                    "category_value": c["value"],
                    "sub_value": s["value"],
                })
    return rows


def blocks(capture: dict, desks: dict[str, str]) -> list[dict]:
    rows = []
    for b in capture.get("blocks", []):
        text = b["name"].removeprefix(f"{b['value']}-")
        m = BLOCK_STAFF.match(text)
        place, staff = (m["place"], m["staff"]) if m else (text, "")
        rows.append({
            "block": b["value"],
            "place": place.strip(),
            "desk": desks.setdefault(staff, f"D{len(desks) + 1:02d}") if staff else "",
        })
    return rows


def tree(rows: list[dict]) -> list[dict]:
    types: dict = {}
    for r in rows:
        masters = types.setdefault(r["category_type"], {})
        categories = masters.setdefault(r["master"], {})
        if r["category"]:
            category = categories.setdefault(r["category"], {"sub_categories": []})
            if r["sub_category"]:
                category["sub_categories"].append({"name": r["sub_category"], "desk": r["desk"], "route_id": r["route_id"]})
    return [
        {"category_type": t, "masters": [
            {"name": m, "categories": [{"name": c, **v} for c, v in cats.items()]} for m, cats in masters.items()
        ]}
        for t, masters in types.items()
    ]


def summarise(rows: list[dict]) -> dict:
    leaves = [r for r in rows if r["sub_category"]]
    per_type = {}
    for t in dict.fromkeys(r["category_type"] for r in rows):
        in_type = [r for r in rows if r["category_type"] == t]
        per_master = []
        for m in dict.fromkeys(r["master"] for r in in_type):
            in_master = [r for r in in_type if r["master"] == m]
            per_master.append({
                "master": m,
                "categories": len({r["category"] for r in in_master if r["category"]}),
                "sub_categories": sum(1 for r in in_master if r["sub_category"]),
            })
        per_type[t] = {
            "masters": len(per_master),
            "categories": sum(p["categories"] for p in per_master),
            "sub_categories": sum(p["sub_categories"] for p in per_master),
            "per_master": per_master,
        }

    places = defaultdict(list)
    desks_by_category = defaultdict(set)
    for r in leaves:
        places[r["sub_category"].lower()].append(f"{r['master']} > {r['category']}")
        if r["desk"]:
            desks_by_category[(r["master"], r["category"])].add(r["desk"])
    desk_load = Counter(r["desk"] for r in leaves if r["desk"])
    category_sizes = Counter((r["master"], r["category"]) for r in leaves)
    return {
        "category_types": per_type,
        "sub_categories": len(leaves),
        "desks": len(desk_load),
        "sub_categories_per_desk": dict(desk_load.most_common()),
        # Where the Sub Category choice, not just the Category, decides who gets the request.
        "categories_split_across_desks": [
            {"master": m, "category": c, "desks": len(d)}
            for (m, c), d in sorted(desks_by_category.items(), key=lambda kv: -len(kv[1])) if len(d) > 1
        ],
        "catch_all_options": [
            r["route_id"] for r in rows if any(CATCH_ALL.search(n.strip()) for n in (r["category"], r["sub_category"]) if n)
        ],
        "repeated_sub_category_names": {
            name: where for name, where in sorted(places.items(), key=lambda kv: -len(kv[1])) if len(where) > 1
        },
        "largest_categories": [
            {"master": m, "category": c, "sub_categories": n} for (m, c), n in category_sizes.most_common(10)
        ],
    }


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(args: list[str]) -> None:
    files = [Path(a) for a in args] or sorted(RAW_DIR.glob("rms_taxonomy_*.json"))
    if not files:
        sys.exit(f"No captures given and no rms_taxonomy_*.json found in {RAW_DIR}")
    desks: dict[str, str] = {}
    captures = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    listed_twice: list[str] = []
    school = own_school(captures)
    rows = [row for c in captures for row in flatten(c, desks, listed_twice, school)]
    block_rows = [row for c in captures for row in blocks(c, desks)]
    duplicates = [rid for rid, n in Counter(r["route_id"] for r in rows).items() if n > 1]
    if duplicates:
        sys.exit(f"Route ids repeat, so two options share a name under one parent: {duplicates}")

    write_csv(TAXONOMY_DIR / "rms_taxonomy.csv", COLUMNS, rows)
    (TAXONOMY_DIR / "rms_taxonomy.json").write_text(json.dumps(tree(rows), indent=2), encoding="utf-8")
    write_csv(TAXONOMY_DIR / "rms_blocks.csv", ["block", "place", "desk"], block_rows)
    write_csv(DESKS_FILE, ["desk", "staff"], [{"desk": d, "staff": p} for p, d in desks.items()])
    stats = summarise(rows)
    stats["blocks"] = len(block_rows)
    stats["block_desks"] = len({b["desk"] for b in block_rows if b["desk"]})
    stats["options_listed_twice"] = listed_twice
    stats["options_tied_to_students_school"] = sum(STUDENT_SCHOOL in (r["category"], r["sub_category"]) for r in rows)
    STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATS_FILE.write_text(json.dumps(stats, indent=2), encoding="utf-8")

    for t, s in stats["category_types"].items():
        print(f"{t}: {s['masters']} masters, {s['categories']} categories, {s['sub_categories']} sub-categories")
    print(f"{stats['desks']} desks; {len(stats['catch_all_options'])} catch-all options; "
          f"{len(stats['repeated_sub_category_names'])} sub-category names used in more than one place")
    print(f"Wrote {len(rows)} rows to {(TAXONOMY_DIR / 'rms_taxonomy.csv').relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
