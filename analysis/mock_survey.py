"""Part 2 (mock): 220 answers to the Part 2 survey (survey/create_form.gs), for running the survey
pipeline end to end before the real form has answers.

MOCK, not a survey of anyone. Each respondent's "most recent request" is a row of the mock dataset
(data/mock/requests_mock.csv), so the answers agree with that file's assumed rates; the opinion
questions (Q9-Q11) use assumed shares set below. Run analysis/mock_dataset.py first, then:

    python analysis/mock_survey.py
    python analysis/survey_stats.py data/mock/survey_mock.csv --out analysis/output/mock_survey_stats.json
"""
from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUESTS = ROOT / "data" / "mock" / "requests_mock.csv"
OUT = ROOT / "data" / "mock" / "survey_mock.csv"
N = 220
SEED = 2602

Q = {
    1: "Q1. Which year are you in?",
    2: "Q2. How many RMS requests have you raised in the last 12 months?",
    3: "Q3. Which Master Category did you file it under?",
    4: "Q4. When you submitted it, how sure were you about the Category and Sub Category?",
    5: "Q5. What happened to it?",
    6: "Q6. How long did it take to get an answer that actually helped?",
    7: "Q7. Did the request have a deadline (placement drive, exam, fee last date, form submission)?",
    8: "Q8. In a line or two, what was it about? If it was forwarded, which department finally handled it?",
    9: "Q9. How easy is it to find the right Master Category, Category and Sub Category?",
    10: "Q10. Have you ever not raised an RMS because you couldn't work out which category to pick?",
    11: "Q11. Would you rather describe the problem in your own words and let RMS pick the category (you could still change it)?",
    12: "Q12. Anything else about where your RMS requests end up?",
}
REPAIR = "Maintenance / Electrical complaint"
COMMENTS = ["", "", "", "Too many sub categories, all look the same.", "Forwarding takes days and nobody tells us.",
            "Should be able to just type the problem.", "Hostel complaints are fine, academic ones get stuck.",
            "I had to visit the office in person in the end.", "Response says contact coordinator, coordinator says raise RMS."]


def bucket(days: float) -> str:
    for limit, name in ((0.5, "Same day"), (2, "1-2 days"), (4, "3-4 days"), (7, "5-7 days"), (14, "8-14 days")):
        if days <= limit:
            return name
    return "More than 14 days"


def main() -> None:
    rng = random.Random(SEED)
    with open(REQUESTS, encoding="utf-8") as f:
        requests = list(csv.DictReader(f))
    # The survey asks about the most recent request; non-repair ones are what Part 2 is about, but
    # students who only filed repairs answer too.
    pool_other = [r for r in requests if not r["category_type"].startswith("Maintenance")]
    pool_repair = [r for r in requests if r["category_type"].startswith("Maintenance")]
    out = []
    for _ in range(N):
        a = {k: "" for k in Q}
        a[1] = rng.choices(["1st year", "2nd year", "3rd year", "4th year or later", "Postgraduate or PhD"],
                           [28, 27, 22, 15, 8])[0]
        a[2] = rng.choices(["None", "1-2", "3-5", "6-10", "More than 10"], [12, 40, 30, 12, 6])[0]
        if a[2] != "None":
            r = rng.choice(pool_repair if rng.random() < 0.3 else pool_other)
            repair = r["category_type"].startswith("Maintenance")
            wrong_pick = r["picked_topic_id"] != r["topic_id"]
            a[3] = REPAIR if repair else r["picked_master"]
            sure = rng.random() < (0.35 if wrong_pick else 0.75)
            a[4] = (rng.choice(["Sure it was right", "Fairly sure"]) if sure else
                    rng.choice(["I guessed", 'Nothing fitted, so I picked a general option like "Any other issue"']))
            if rng.random() < 0.05:
                a[5] = "I don't know"
            elif r["status"] == "Open":
                a[5] = "It is still not answered"
            elif r["referred_elsewhere"] == "True":
                a[5] = "Closed, and I was told to contact or visit someone else"
            elif r["forwards"] == "2":
                a[5] = "Forwarded two or more times"
            elif r["forwards"] == "1":
                a[5] = "Forwarded to another department or person once"
            else:
                a[5] = "Answered by the first department, no forwarding"
            if r["status"] == "Open" or (r["referred_elsewhere"] == "True" and rng.random() < 0.4):
                a[6] = "I never got a useful answer"
            else:
                a[6] = bucket(float(r["days_to_useful_answer"] or 0) + rng.choice([0, 0, 0.5, 1]))
            if r["has_deadline"] == "True":
                a[7] = ("Yes, and it was never answered" if r["status"] == "Open" else
                        "Yes, but the answer came after the deadline" if r["deadline_missed"] == "True" else
                        "Yes, and the answer came before the deadline")
            else:
                a[7] = "No deadline"
            a[8] = f"{r['subject']}" + (" - went to another department in the end" if r["forwards"] not in ("", "0") else "")
        a[9] = str(rng.choices([1, 2, 3, 4, 5], [8, 22, 35, 25, 10])[0])
        a[10] = rng.choices(["Never", "Once", "More than once"], [55, 28, 17])[0]
        a[11] = rng.choices(["Yes", "No", "Not sure"], [68, 12, 20])[0]
        a[12] = rng.choice(COMMENTS)
        out.append({Q[k]: v for k, v in a.items()})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(Q.values()))
        w.writeheader()
        w.writerows(out)
    print(f"Wrote {N} mock answers to {OUT}")


if __name__ == "__main__":
    main()
