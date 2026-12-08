"""Part 2 survey: misroute rate, days lost and missed deadlines, from the Google Form export.

Download the responses as CSV (the form's Responses tab, or the linked sheet's
File > Download > CSV) into data/raw/, then:

    python analysis/survey_stats.py                         # newest .csv in data/raw/
    python analysis/survey_stats.py path/to/responses.csv
    python analysis/survey_stats.py data/mock/survey_mock.csv --out analysis/output/mock_survey_stats.json

Columns are found by their "Qn." prefix, so a question can be reworded as long as the prefix
stays. Writes analysis/output/survey_stats.json. Free-text answers are printed with long numbers
and email addresses masked, and are never written to the JSON.
"""
import json
import math
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
OUT_FILE = ROOT / "analysis" / "output" / "survey_stats.json"
QUESTIONS = 12

# Answer options, exactly as survey/create_form.gs writes them.
NO_REQUESTS = "None"
REPAIR = "Maintenance / Electrical complaint"
SURE = ["Sure it was right", "Fairly sure"]
UNSURE = ["I guessed", 'Nothing fitted, so I picked a general option like "Any other issue"']
FIRST_DESK = "Answered by the first department, no forwarding"
LEFT_FIRST_DESK = [
    "Forwarded to another department or person once",
    "Forwarded two or more times",
    "Closed, and I was told to contact or visit someone else",
]
NOT_ANSWERED = "It is still not answered"
DONT_KNOW = "I don't know"
# Days to a useful answer, with the midpoint behind the approximate mean.
# "More than 14 days" counts as 21; "never" stays out of the mean and is reported on its own.
DAY_BUCKETS = {"Same day": 0, "1-2 days": 1.5, "3-4 days": 3.5, "5-7 days": 6, "8-14 days": 11, "More than 14 days": 21}
NEVER = "I never got a useful answer"
DAY_ORDER = [*DAY_BUCKETS, NEVER]
OVER_A_WEEK = ["8-14 days", "More than 14 days", NEVER]
NO_DEADLINE = "No deadline"
DEADLINE_MET = "Yes, and the answer came before the deadline"
DEADLINE_MISSED = ["Yes, but the answer came after the deadline", "Yes, and it was never answered"]
SKIPPED_FILING = ["Once", "More than once"]

EXPECTED = {
    "q2": [NO_REQUESTS, "1-2", "3-5", "6-10", "More than 10"],
    "q4": SURE + UNSURE,
    "q5": [FIRST_DESK, *LEFT_FIRST_DESK, NOT_ANSWERED, DONT_KNOW],
    "q6": DAY_ORDER,
    "q7": [NO_DEADLINE, DEADLINE_MET, *DEADLINE_MISSED],
    "q10": ["Never", *SKIPPED_FILING],
    "q11": ["Yes", "No", "Not sure"],
}


def load(path: Path) -> pd.DataFrame:
    # Only blank cells are missing: pandas would otherwise read the answer "None" as empty.
    raw = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    names = {}
    for col in raw.columns:
        m = re.match(r"\s*Q(\d+)\.", col)
        if m:
            names[col] = f"q{m.group(1)}"
    missing = [f"q{i}" for i in range(1, QUESTIONS + 1) if f"q{i}" not in names.values()]
    if missing:
        sys.exit(f"{path.name} has no column for {', '.join(missing)}. Keep the 'Qn.' prefixes in the form.")
    df = raw.rename(columns=names)[[f"q{i}" for i in range(1, QUESTIONS + 1)]]
    return df.apply(lambda s: s.str.strip())


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    """95% interval for a share; stays sensible for small samples, unlike p +/- 1.96 SE."""
    if n == 0:
        return []
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(centre - half, 3), round(centre + half, 3)]


def share(mask: pd.Series) -> dict:
    k, n = int(mask.sum()), int(mask.size)
    return {"k": k, "n": n, "share": round(k / n, 3) if n else None, "ci95": wilson(k, n)}


def days(answers: pd.Series) -> dict:
    a = answers.dropna()
    timed = a[a.isin(list(DAY_BUCKETS))]
    ranks = a.map({b: i for i, b in enumerate(DAY_ORDER)}).dropna().sort_values()
    return {
        "n": int(a.size),
        "counts": {b: int((a == b).sum()) for b in DAY_ORDER},
        "median": DAY_ORDER[int(ranks.iloc[(len(ranks) - 1) // 2])] if len(ranks) else None,
        "approx_mean_days": round(float(timed.map(DAY_BUCKETS).mean()), 1) if len(timed) else None,
        "over_a_week": share(a.isin(OVER_A_WEEK)),
    }


def unknown_answers(df: pd.DataFrame) -> dict:
    found = {}
    for q, allowed in EXPECTED.items():
        extra = sorted(set(df[q].dropna()) - set(allowed))
        if extra:
            found[q] = extra
    return found


def summarise(df: pd.DataFrame) -> dict:
    with_request = df[df["q2"] != NO_REQUESTS]
    recent = with_request[with_request["q3"] != REPAIR]  # most recent request that was not a repair
    known = recent[recent["q5"] != DONT_KNOW]
    left = known["q5"].isin(LEFT_FIRST_DESK)
    unsure = known["q4"].isin(UNSURE)
    with_deadline = recent[recent["q7"].notna() & (recent["q7"] != NO_DEADLINE)]
    ease = pd.to_numeric(df["q9"], errors="coerce").dropna()
    return {
        "responses": int(len(df)),
        "with_a_request": int(len(with_request)),
        "recent_non_repair": int(len(recent)),
        "left_first_desk": share(left),
        "forwarded_twice_or_more": share(known["q5"] == "Forwarded two or more times"),
        "still_not_answered": share(known["q5"] == NOT_ANSWERED),
        "days_to_useful_answer": days(recent["q6"]),
        "days_by_path": {
            "first_desk": days(known.loc[known["q5"] == FIRST_DESK, "q6"]),
            "left_first_desk": days(known.loc[left, "q6"]),
        },
        "deadline_missed": share(with_deadline["q7"].isin(DEADLINE_MISSED)),
        "unsure_of_category": share(recent["q4"].isin(UNSURE)),
        "left_first_desk_if_unsure": share(left[unsure]),
        "left_first_desk_if_sure": share(left[~unsure]),
        "finding_category_hard": share(ease >= 4) | {"mean_1_to_5": round(float(ease.mean()), 2) if len(ease) else None},
        "skipped_filing": share(df["q10"].isin(SKIPPED_FILING)),
        "prefer_describe_first": share(df["q11"] == "Yes"),
        "unknown_answers": unknown_answers(df),
    }


def mask(text: str) -> str:
    text = re.sub(r"\S+@\S+", "[email]", text)
    return re.sub(r"\d{6,}", "[number]", text)


def pct(s: dict) -> str:
    if not s["n"]:
        return "no answers"
    lo, hi = s["ci95"]
    return f"{s['share']:.0%} ({s['k']} of {s['n']}; 95% interval {lo:.0%}-{hi:.0%})"


def report(df: pd.DataFrame, s: dict) -> None:
    d = s["days_to_useful_answer"]
    by_path = s["days_by_path"]
    print(f"{s['responses']} responses, {s['with_a_request']} raised a request, {s['recent_non_repair']} described a non-repair request")
    print(f"Left the first desk: {pct(s['left_first_desk'])}")
    print(f"Forwarded two or more times: {pct(s['forwarded_twice_or_more'])}")
    print(f"Still not answered: {pct(s['still_not_answered'])}")
    print(f"Days to a useful answer: median {d['median']}, approx. mean {d['approx_mean_days']} days, over a week {pct(d['over_a_week'])}")
    for path in ("first_desk", "left_first_desk"):
        p = by_path[path]
        print(f"  {path}: median {p['median']}, approx. mean {p['approx_mean_days']} days, over a week {pct(p['over_a_week'])}")
    print(f"Deadline missed (requests with a deadline): {pct(s['deadline_missed'])}")
    print(f"Unsure of the category: {pct(s['unsure_of_category'])}")
    print(f"  left the first desk if unsure: {pct(s['left_first_desk_if_unsure'])}")
    print(f"  left the first desk if sure: {pct(s['left_first_desk_if_sure'])}")
    print(f"Finding the category is hard (4-5 of 5): {pct(s['finding_category_hard'])}, mean {s['finding_category_hard']['mean_1_to_5']}")
    print(f"Skipped filing because of the category: {pct(s['skipped_filing'])}")
    print(f"Would rather describe the problem first: {pct(s['prefer_describe_first'])}")
    if s["unknown_answers"]:
        print(f"\nAnswers the script does not recognise (update its option lists): {s['unknown_answers']}")
    for q, label in (("q8", "What the request was about"), ("q12", "Anything else")):
        texts = [mask(t) for t in df[q].dropna() if t]
        if texts:
            print(f"\n{label} ({len(texts)}):")
            for t in texts:
                print(f"  - {t}")
    print(f"\nWrote {OUT_FILE.relative_to(ROOT)}")


def main(args: list[str]) -> None:
    global OUT_FILE
    if "--out" in args:  # e.g. the mock survey, kept apart from the real answers' output
        i = args.index("--out")
        OUT_FILE = Path(args[i + 1]).resolve()
        args = args[:i] + args[i + 2:]
    if args:
        path = Path(args[0])
    else:
        exports = sorted(RAW_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime)
        if not exports:
            sys.exit(f"No survey export given and no .csv found in {RAW_DIR}")
        path = exports[-1]
    df = load(path)
    stats = summarise(df)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    report(df, stats)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
