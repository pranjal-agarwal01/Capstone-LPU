"""Part 2 evidence: how often RMS requests leave the first desk, and what that costs in days.

Reads one or more request registers in the Week 1 format (sheets "RMS Data" and
"Response Timeline") and writes the figures the problem statement quotes to
analysis/output/register_stats.json. The JSON holds no names, registration numbers or staff IDs.

    python analysis/register_stats.py                       # every .xlsx in data/raw/
    python analysis/register_stats.py path/to/register.xlsx
"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
OUT_FILE = ROOT / "analysis" / "output" / "register_stats.json"

MAINTENANCE_DEPT = "mt"
# Outcomes where the request was closed with a hand-off ("will inform the supervisor",
# "meet the coordinator") instead of an answer.
HANDED_OFF_OUTCOMES = {"Forwarded", "Redirected"}
INFORMATION_OUTCOME = "Information shared"
SHORT_TEXT_WORDS = 3

PATHS = {
    "first_desk": "Solved by the first desk",
    "forwarded": "Forwarded inside RMS",
    "handed_off": "Closed and sent elsewhere",
}


def load_register(path: Path) -> pd.DataFrame:
    requests = pd.read_excel(path, sheet_name="RMS Data")
    timeline = pd.read_excel(path, sheet_name="Response Timeline")
    first_forward = (
        timeline[timeline["Action Type"] == "Forwarded"]
        .groupby("Request ID")["Response Date"].min()
        .rename("first_forward_on")
    )
    return requests.join(first_forward, on="Request ID")


def classify(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["dept"] = df["Request ID"].str.split("/").str[0].str.lower()
    df["maintenance"] = df["dept"] == MAINTENANCE_DEPT
    df["days_to_close"] = (df["Closed On"] - df["Date Logged"]).dt.days
    df["outcome"] = df["Outcome"] if "Outcome" in df else ""
    df["path"] = "first_desk"
    df.loc[df["outcome"].isin(HANDED_OFF_OUTCOMES), "path"] = "handed_off"
    df.loc[df["first_forward_on"].notna(), "path"] = "forwarded"
    df["days_before_forward"] = (df["first_forward_on"] - df["Date Logged"]).dt.days
    df["days_after_forward"] = (df["Closed On"] - df["first_forward_on"]).dt.days
    df["words"] = df["Query / Description"].fillna("").str.split().str.len()
    return df


def days(series: pd.Series) -> dict:
    s = series.dropna()
    if s.empty:
        return {"n": 0}
    return {"n": int(s.size), "mean": round(float(s.mean()), 2), "median": float(s.median()), "max": int(s.max())}


def summarise(df: pd.DataFrame) -> dict:
    counts = df["path"].value_counts()
    left = df["path"] != "first_desk"
    forwarded = df[df["path"] == "forwarded"]
    return {
        "requests": int(len(df)),
        "paths": {p: int(counts.get(p, 0)) for p in PATHS},
        "left_first_desk_share": round(float(left.mean()), 3),
        "days_to_close": {
            "first_desk": days(df.loc[~left, "days_to_close"]),
            "left_first_desk": days(df.loc[left, "days_to_close"]),
            "forwarded": days(forwarded["days_to_close"]),
        },
        "forwarded_timing": {
            "days_before_first_forward": days(forwarded["days_before_forward"]),
            "days_from_first_forward_to_close": days(forwarded["days_after_forward"]),
        },
        "information_requests": days(df.loc[df["outcome"] == INFORMATION_OUTCOME, "days_to_close"]),
        "short_descriptions": int((df["words"] <= SHORT_TEXT_WORDS).sum()),
    }


def chart_rows(df: pd.DataFrame) -> list[dict]:
    return [
        {
            "month": r["Date Logged"].strftime("%Y-%m"),
            "group": r["Category Group"],
            "sub_category": r["Sub Category"],
            "maintenance": bool(r["maintenance"]),
            "path": r["path"],
            "days_to_close": int(r["days_to_close"]),
        }
        for _, r in df.sort_values("Date Logged").iterrows()
    ]


def report(df: pd.DataFrame, stats: dict) -> None:
    print(f"{stats['all']['requests']} requests, {stats['period'][0]} to {stats['period'][1]}")
    for scope in ("all", "non_maintenance"):
        s = stats[scope]
        d = s["days_to_close"]
        print(f"\n[{scope}] {s['requests']} requests")
        for p, label in PATHS.items():
            print(f"  {label}: {s['paths'][p]}")
        print(f"  Left the first desk: {s['left_first_desk_share']:.0%}")
        print(f"  Days to close, first desk: {d['first_desk']}")
        print(f"  Days to close, left first desk: {d['left_first_desk']}")
        print(f"  Days to close, forwarded: {d['forwarded']}")
        print(f"  Forwarded timing: {s['forwarded_timing']}")
        print(f"  Information requests: {s['information_requests']}")
        print(f"  Descriptions of {SHORT_TEXT_WORDS} words or fewer: {s['short_descriptions']}")
    print("\nRequests that left the first desk:")
    cols = ["Request ID", "Sub Category", "path", "days_to_close", "days_before_forward", "days_after_forward"]
    print(df.loc[df["path"] != "first_desk", cols].to_string(index=False))
    print(f"\nWrote {OUT_FILE.relative_to(ROOT)}")


def main(args: list[str]) -> None:
    files = [Path(a) for a in args] or sorted(RAW_DIR.glob("*.xlsx"))
    if not files:
        sys.exit(f"No registers given and none found in {RAW_DIR}")
    df = classify(pd.concat([load_register(f) for f in files], ignore_index=True))
    stats = {
        "registers": len(files),
        "period": [df["Date Logged"].min().date().isoformat(), df["Date Logged"].max().date().isoformat()],
        "all": summarise(df),
        "non_maintenance": summarise(df[~df["maintenance"]]),
        "requests": chart_rows(df),
    }
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    report(df, stats)


if __name__ == "__main__":
    main(sys.argv[1:])
