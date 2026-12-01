"""Part 4: build the labelled request dataset from the registers people hand over.

Reads every request register in data/raw/ (the Week 1 workbook, or the contributor template in
data/contribute/), matches each request to today's RMS category list, and writes:

- data/dataset/requests.csv          one row per request: anonymised text, where it was filed,
                                     how it travelled, and the route it belongs to (the label)
- data/dataset/review.csv            requests whose label needs a person, with suggestions
- data/dataset/DATA_CARD.md          what the dataset holds, how it was labelled and anonymised
- analysis/output/dataset_stats.json the counts the data card quotes

Labels: a request the first desk solved is labelled with the route it was filed under. A request
that left the first desk, or was filed under an option RMS no longer offers, goes to review.csv.
A person copies those rows into data/dataset/labels_manual.csv with the right route_id filled in
(or "exclude" when no route fits), and the next build uses it. "misrouted" then marks requests
filed with a different desk from the one their label points to.

Request ids become salted hashes, contributors become codes (S01, S02, ...), staff become desk
codes, and emails, long numbers, room numbers and "Mr./Ms. <name>" are masked. The keys that undo
this (salt, contributor list, staff names) stay in the git-ignored data/raw/.

    python analysis/build_dataset.py
"""
import csv
import hashlib
import json
import re
import secrets
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
DATASET_DIR = ROOT / "data" / "dataset"
TAXONOMY_FILE = ROOT / "data" / "taxonomy" / "rms_taxonomy.csv"
STATS_FILE = ROOT / "analysis" / "output" / "dataset_stats.json"
MANUAL_LABELS_FILE = DATASET_DIR / "labels_manual.csv"
DESKS_FILE = RAW_DIR / "desks.csv"
SALT_FILE = RAW_DIR / "dataset_salt.txt"
CONTRIBUTORS_FILE = RAW_DIR / "contributors.csv"

MAINTENANCE_DEPT = "mt"
MAINTENANCE_TYPE = "Maintenance / Electrical Complaints"
HOSTEL_DEPT = re.compile(r"^(b|g)h(\d+)$")  # bh4 -> Boys Hostel-04
HANDED_OFF_OUTCOMES = {"Forwarded", "Redirected"}
# Final remarks that pass the student on instead of answering, for registers without an Outcome column.
HANDED_OFF_TEXT = re.compile(r"\b(kindly meet|please meet|contact the|visit the|will inform|forwarded to)\b", re.I)
MAX_SUGGESTIONS = 8
EXCLUDE = "exclude"  # a reviewer's label for a request no route fits; kept out of training
MASKS = [
    (re.compile(r"\S+@\S+"), "[email]"),
    (re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+[A-Z][a-z]+(?:\s+[A-Za-z][a-z]+){0,2}"), "[name]"),
    (re.compile(r"\d{6,}"), "[number]"),
    (re.compile(r"\b[A-Z]-?\d{3}\b"), "[room]"),
]
COLUMNS = [
    "rid", "contributor", "logged_month", "dept", "category_type", "filed_sub_category",
    "picked_route_id", "picked_master", "picked_desk", "subject", "description",
    "responses", "forwarded", "handed_off", "left_first_desk", "first_desk", "final_desk",
    "days_to_first_response", "days_to_close", "status", "final_response",
    "label_route_id", "label_desk", "label_source", "misrouted", "needs_review",
]
REVIEW_COLUMNS = [
    "rid", "filed_sub_category", "subject", "description", "final_response",
    "left_first_desk", "picked_route_id", "suggestions", "label_route_id", "note",
]


def norm(text) -> str:
    text = "" if pd.isna(text) else str(text)
    text = re.sub(r"\s*/\s*", "/", text.lower())
    return re.sub(r"\s+", " ", text).strip(" .")


def mask(text) -> str:
    text = "" if pd.isna(text) else str(text)
    for pattern, token in MASKS:
        text = pattern.sub(token, text)
    return text.strip()


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def salt() -> str:
    if not SALT_FILE.exists():
        SALT_FILE.write_text(secrets.token_hex(16), encoding="utf-8")
    return SALT_FILE.read_text(encoding="utf-8").strip()


def contributor_codes(files: list[Path]) -> dict[str, str]:
    """The same register keeps the same code (S01, S02, ...) across builds."""
    codes = {r["file"]: r["code"] for r in read_csv(CONTRIBUTORS_FILE)}
    for f in files:
        codes.setdefault(f.name, f"S{len(codes) + 1:02d}")
    write_csv(CONTRIBUTORS_FILE, ["file", "code"], [{"file": f, "code": c} for f, c in codes.items()])
    return codes


def staff_lookup(taxonomy: list[dict]) -> tuple[dict, dict]:
    """Staff id -> the desk codes they sit on, and -> the routes those desks handle."""
    routes_by_desk: dict[str, set] = {}
    for r in taxonomy:
        if r["desk"] and r["sub_category"]:
            routes_by_desk.setdefault(r["desk"], set()).add(r["route_id"])
    desks, routes = {}, {}
    for d in read_csv(DESKS_FILE):
        for staff_id in re.findall(r"\d{4,6}", d["staff"]):
            desks.setdefault(staff_id, set()).add(d["desk"])
            routes.setdefault(staff_id, set()).update(routes_by_desk.get(d["desk"], set()))
    return desks, routes


def read_register(path: Path) -> list[dict]:
    sheets = pd.read_excel(path, sheet_name=None)
    if "RMS Data" not in sheets:
        return []
    timeline = sheets.get("Response Timeline")
    steps = {}
    if timeline is not None:
        for rid, group in timeline.sort_values("Step").groupby("Request ID"):
            steps[rid] = [
                {"staff": str(r["Responder ID"]).strip().removeprefix("By"), "on": r["Response Date"], "action": r["Action Type"]}
                for _, r in group.iterrows()
            ]
    requests = []
    for _, r in sheets["RMS Data"].iterrows():
        if pd.isna(r["Request ID"]) or not str(r["Request ID"]).strip():  # a half-filled template row
            continue
        rid = str(r["Request ID"]).strip()
        responders = steps.get(rid) or [
            {"staff": s.strip().removeprefix("By"), "on": None, "action": None}
            for s in str(r.get("Responder IDs", "") or "").split(",") if s.strip() and s.strip() != "nan"
        ]
        requests.append({
            "request_id": rid,
            "dept": rid.split("/")[0].lower(),
            "logged_on": pd.to_datetime(r["Date Logged"]),
            "master": r.get("Master Category"),
            "category": r.get("Category"),
            "sub": r.get("Sub Category"),
            "subject": r.get("Subject"),
            "description": r.get("Query / Description"),
            "status": r.get("Status"),
            "outcome": r.get("Outcome"),
            "first_response_on": pd.to_datetime(r.get("First Response On")),
            "closed_on": pd.to_datetime(r.get("Closed On")),
            "final_response": r.get("Final Response"),
            "responders": responders,
        })
    return requests


def match_route(req: dict, taxonomy: list[dict]) -> dict | None:
    if req["dept"] == MAINTENANCE_DEPT:
        # The maintenance form puts the Specific Category in Subject and its Category in Sub Category.
        pool = [r for r in taxonomy if r["category_type"] == MAINTENANCE_TYPE and norm(r["category"]) == norm(req["sub"])]
        name = req["subject"]
    else:
        pool = [r for r in taxonomy if r["category_type"] != MAINTENANCE_TYPE]
        for field in ("master", "category"):
            if norm(req.get(field)):
                pool = [r for r in pool if norm(r[field]) == norm(req[field])] or pool
        hostel = HOSTEL_DEPT.match(req["dept"])
        if hostel:
            category = f"{'Boys' if hostel[1] == 'b' else 'Girls'} Hostel-{int(hostel[2]):02d}"
            pool = [r for r in pool if r["category"] == category] or pool
        name = req["sub"]
    exact = [r for r in pool if norm(r["sub_category"]) == norm(name)]
    if len(exact) == 1:
        return exact[0]
    # Options get renamed or merged ("Academic Calendars" now sits inside a longer name).
    inside = [r for r in pool if norm(name) and norm(name) in norm(r["sub_category"])]
    return inside[0] if len(inside) == 1 else None


def suggestions(picked: dict | None, final: str, first: str, staff_routes: dict, routes: dict) -> list[str]:
    """Candidate routes for a reviewer: the pick, then what the final and first responders handle."""
    out = [picked["route_id"]] if picked else []
    for staff in (final, first):
        handled = sorted(staff_routes.get(staff, set()))
        if picked:  # same master first
            handled.sort(key=lambda rid: routes[rid]["master"] != picked["master"])
        out += handled
    return list(dict.fromkeys(out))[:MAX_SUGGESTIONS]


def days(later, earlier) -> str:
    return "" if pd.isna(later) or pd.isna(earlier) else str((later - earlier).days)


def build_row(req: dict, contributor: str, key: str, taxonomy: list[dict], staff: tuple[dict, dict]) -> dict:
    staff_desks, staff_routes = staff
    routes = {r["route_id"]: r for r in taxonomy}
    picked = match_route(req, taxonomy)
    responders = req["responders"]
    first = responders[0]["staff"] if responders else ""
    final = responders[-1]["staff"] if responders else ""
    forwarded = any(s["action"] == "Forwarded" for s in responders) or (
        all(s["action"] is None for s in responders) and len({s["staff"] for s in responders}) > 1
    )
    outcome = "" if pd.isna(req["outcome"]) else str(req["outcome"])
    handed_off = outcome in HANDED_OFF_OUTCOMES if outcome else bool(HANDED_OFF_TEXT.search(str(req["final_response"] or "")))
    left = forwarded or handed_off
    first_response_on = req["first_response_on"]
    if pd.isna(first_response_on) and responders and responders[0]["on"] is not None:
        first_response_on = pd.to_datetime(responders[0]["on"])
    label = picked["route_id"] if picked and not left else ""
    desk_name = lambda s: "/".join(sorted(staff_desks.get(s, set()))) or ("unknown" if s else "")
    return {
        "rid": hashlib.sha256(f"{key}:{req['request_id']}".encode()).hexdigest()[:12],
        "contributor": contributor,
        "logged_month": req["logged_on"].strftime("%Y-%m"),
        "dept": req["dept"],
        "category_type": MAINTENANCE_TYPE if req["dept"] == MAINTENANCE_DEPT else "Academic and Administrative Issues",
        "filed_sub_category": "" if pd.isna(req["sub"]) else str(req["sub"]),
        "picked_route_id": picked["route_id"] if picked else "",
        "picked_master": picked["master"] if picked else "",
        "picked_desk": picked["desk"] if picked else "",
        "subject": mask(req["subject"]),
        "description": mask(req["description"]),
        "responses": len(responders),
        "forwarded": forwarded,
        "handed_off": handed_off,
        "left_first_desk": left,
        "first_desk": desk_name(first),
        "final_desk": desk_name(final),
        "days_to_first_response": days(first_response_on, req["logged_on"]),
        "days_to_close": days(req["closed_on"], req["logged_on"]),
        "status": "" if pd.isna(req["status"]) else str(req["status"]),
        "final_response": mask(req["final_response"]),
        "label_route_id": label,
        "label_desk": picked["desk"] if label else "",
        "label_source": "first-desk" if label else "",
        "misrouted": "",
        "needs_review": not label,
        "_suggestions": suggestions(picked, final, first, staff_routes, routes),
    }


def apply_manual_labels(rows: list[dict], routes: dict) -> list[str]:
    problems = []
    for m in read_csv(MANUAL_LABELS_FILE):
        row = next((r for r in rows if r["rid"] == m["rid"]), None)
        if row is not None and m["label_route_id"].strip().lower() == EXCLUDE:
            row.update(label_route_id="", label_desk="", label_source="excluded", needs_review=False)
            continue
        route = routes.get(m["label_route_id"].strip())
        if row is None or route is None:
            problems.append(f"labels_manual.csv: {m['rid']} -> {m['label_route_id']} (unknown request or route)")
            continue
        row.update(label_route_id=route["route_id"], label_desk=route["desk"], label_source="manual", needs_review=False)
    return problems


def mark_misrouted(rows: list[dict]) -> None:
    """Filed with a different desk from the label's; routes stand in where a form has no desks."""
    for r in rows:
        if not (r["label_route_id"] and r["picked_route_id"]):
            r["misrouted"] = ""
        elif r["picked_desk"] and r["label_desk"]:
            r["misrouted"] = r["picked_desk"] != r["label_desk"]
        else:
            r["misrouted"] = r["picked_route_id"] != r["label_route_id"]


def summarise(rows: list[dict]) -> dict:
    flags = [r["misrouted"] for r in rows]
    df = pd.DataFrame(rows)
    other = df[df["dept"] != MAINTENANCE_DEPT]
    return {
        "requests": len(df),
        "contributors": int(df["contributor"].nunique()),
        "period": [df["logged_month"].min(), df["logged_month"].max()],
        "by_category_type": df["category_type"].value_counts().to_dict(),
        "by_picked_master": df["picked_master"].replace("", "(not matched)").value_counts().to_dict(),
        "matched_to_current_list": round(float((df["picked_route_id"] != "").mean()), 3),
        "left_first_desk": {"all": round(float(df["left_first_desk"].mean()), 3),
                            "non_maintenance": round(float(other["left_first_desk"].mean()), 3) if len(other) else None},
        "labels": df["label_source"].replace("", "needs review").value_counts().to_dict(),
        "misrouted": {"yes": flags.count(True), "no": flags.count(False), "not_yet_known": flags.count("")},
        "first_responder_on_a_known_desk": round(float((~df["first_desk"].isin(["unknown", ""])).mean()), 3),
    }


TARGET_REQUESTS = 300
DATA_CARD = """# Data card: RMS request dataset

Built {built} by `analysis/build_dataset.py` from the registers in `data/raw/`. Every number below is regenerated on each build.

## What it holds

- **{requests} requests** from {contributors} contributor(s), logged {period_from} to {period_to}. Target: {target}+ ({progress:.0%} there).
- By form: {by_type}.
- By master category (as filed): {by_master}.
- {matched:.0%} were matched to a route in today's category list (`data/taxonomy/rms_taxonomy.csv`).

## Labels

`label_route_id` is the RMS route a request belongs to: one row of the category list, with its desk in `label_desk`.

- **first-desk** ({first_desk}): the desk it was filed with answered it, so its own route is the label.
- **manual** ({manual}): a reviewer chose the route in `labels_manual.csv`.
- **excluded** ({excluded}): a reviewer found no route that fits; kept out of training.
- **needs review** ({pending}): forwarded, referred elsewhere, or filed under an option RMS no longer offers. These rows are listed in `review.csv` with suggested routes.

`left_first_desk` marks a request forwarded inside RMS or closed with a referral elsewhere: {left_all:.0%} of all requests, {left_other} of those outside maintenance.

`misrouted` marks a labelled request filed with a different desk from the one its label points to: {mis_yes} of {mis_known} requests where both are known. Leaving the first desk is not the same thing: a desk can pass a request on as part of its own work.

## Columns

| Column | Meaning |
| --- | --- |
| rid | Salted hash of the RMS request id |
| contributor | Code of the register it came from (S01, S02, ...) |
| logged_month, dept | Month logged; department prefix of the request id (aca, exa, mt, bh4, ...) |
| filed_sub_category | Sub-category as written in the register |
| picked_route_id, picked_master, picked_desk | That pick matched to today's category list |
| subject, description, final_response | Text with emails, long numbers, room numbers and "Mr./Ms. name" masked |
| responses, forwarded, handed_off, left_first_desk | How the request travelled |
| first_desk, final_desk | Desk codes of the first and last responder; "unknown" when that person is not a dealing person today |
| days_to_first_response, days_to_close | Days from logging |
| label_route_id, label_desk, label_source, needs_review | The label and where it came from |
| misrouted | Filed with a different desk from the label's; blank until both are known |

## Privacy

Request ids, contributors and staff are replaced by codes, and the text is masked as above. The keys that reverse this (the salt, the contributor list and staff names) stay in the git-ignored `data/raw/`, along with the original registers. Contributors share only their own requests, following `data/contribute/README.md`.

## Known limits

- Requests answered by the first desk are labelled with the route they were filed under; a student may have accepted an answer from the wrong desk.
- Desks come from today's dealing persons. Older requests often went to people who are not dealing persons now: the first responder is on a known desk for {known_desk:.0%} of requests.
- Category names change over time, so a few old requests match no route today and wait for review.
- With few contributors, the set mirrors their habits; maintenance requests, which rarely misroute, can dominate.
"""


def data_card(stats: dict) -> str:
    listing = lambda counts: ", ".join(f"{k} {v}" for k, v in counts.items())
    labels, left, mis = stats["labels"], stats["left_first_desk"], stats["misrouted"]
    return DATA_CARD.format(
        built=pd.Timestamp.now().strftime("%d %b %Y"),
        requests=stats["requests"],
        contributors=stats["contributors"],
        period_from=stats["period"][0],
        period_to=stats["period"][1],
        target=TARGET_REQUESTS,
        progress=min(1, stats["requests"] / TARGET_REQUESTS),
        by_type=listing(stats["by_category_type"]),
        by_master=listing(stats["by_picked_master"]),
        matched=stats["matched_to_current_list"],
        first_desk=labels.get("first-desk", 0),
        manual=labels.get("manual", 0),
        excluded=labels.get("excluded", 0),
        pending=labels.get("needs review", 0),
        mis_yes=mis["yes"],
        mis_known=mis["yes"] + mis["no"],
        left_all=left["all"],
        left_other="n/a" if left["non_maintenance"] is None else f"{left['non_maintenance']:.0%}",
        known_desk=stats["first_responder_on_a_known_desk"],
    )


def main() -> None:
    files = sorted(p for p in RAW_DIR.glob("*.xlsx") if not p.name.startswith("~$"))
    registers = [(f, read_register(f)) for f in files]
    registers = [(f, reqs) for f, reqs in registers if reqs]
    if not registers:
        sys.exit(f"No request registers (workbooks with an 'RMS Data' sheet) found in {RAW_DIR}")
    taxonomy = read_csv(TAXONOMY_FILE)
    routes = {r["route_id"]: r for r in taxonomy}
    staff = staff_lookup(taxonomy)
    codes, key = contributor_codes([f for f, _ in registers]), salt()

    rows, seen, repeats = [], set(), 0
    for f, reqs in registers:
        for req in reqs:
            if req["request_id"] in seen:  # the same request handed in twice
                repeats += 1
                continue
            seen.add(req["request_id"])
            rows.append(build_row(req, codes[f.name], key, taxonomy, staff))
    problems = apply_manual_labels(rows, routes)
    mark_misrouted(rows)

    review = [
        {**{c: r[c] for c in REVIEW_COLUMNS if c in r}, "suggestions": " | ".join(r["_suggestions"]), "label_route_id": "", "note": ""}
        for r in rows if r["needs_review"]
    ]
    write_csv(DATASET_DIR / "requests.csv", COLUMNS, [{c: r[c] for c in COLUMNS} for r in rows])
    write_csv(DATASET_DIR / "review.csv", REVIEW_COLUMNS, review)
    stats = summarise(rows) | {"repeats_dropped": repeats}
    STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATS_FILE.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    (DATASET_DIR / "DATA_CARD.md").write_text(data_card(stats), encoding="utf-8")

    print(f"{stats['requests']} requests from {stats['contributors']} registers, {stats['period'][0]} to {stats['period'][1]}")
    print(f"Matched to today's category list: {stats['matched_to_current_list']:.0%}")
    print(f"Labels: {stats['labels']}")
    print(f"Left the first desk: {stats['left_first_desk']}")
    for p in problems:
        print(f"Skipped: {p}")
    print(f"Wrote data/dataset/requests.csv and data/dataset/review.csv ({len(review)} to review)")


if __name__ == "__main__":
    main()
