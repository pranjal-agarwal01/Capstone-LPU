"""Part 14: urgency and deadlines.

Reads the request for a date it depends on ("placement drive tomorrow", "exam on Monday", "last
date 5 Nov") and for safety words ("electric shock", "no water"), and sets:

- priority: high (due within 2 days, or a safety risk), medium (due within a week, or the student
  says it is urgent), normal otherwise;
- due_on: the date the answer is needed by, when the text names one;
- respond_by: when the desk must at least respond, from the priority (the escalation timer).
"""
import re
from datetime import date, datetime, timedelta

from store import IST

RESPOND_WITHIN_HOURS = {"high": 4, "medium": 24, "normal": 72}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

SAFETY = re.compile(r"\b(electric shock|short circuit|sparking|fire|smoke|gas leak|no water|water not coming|"
                    r"flood|lift stuck|stuck in (the )?lift|injur|harass|threat|ragging|unsafe|medical emergency|fainted)", re.I)
URGENT_WORDS = re.compile(r"\b(urgent|urgently|asap|immediately|emergency|at the earliest|deadline|last date)\b", re.I)
# Events that make a date matter, so "tomorrow" next to them is a real deadline.
EVENTS = re.compile(r"\b(placement|drive|interview|exam|test|ete|mte|etp|viva|deadline|last date|submission|"
                    r"registration|fee|admit card|result|hall ticket|duty leave|kyc|flight|travel|visa)\b", re.I)


def _next_weekday(today: date, name: str) -> date:
    days = (WEEKDAYS.index(name) - today.weekday()) % 7
    return today + timedelta(days=days or 7)


def _dates(text: str, today: date) -> list[date]:
    t = text.lower()
    found = []
    if re.search(r"\b(today|tonight|right now)\b", t):
        found.append(today)
    if re.search(r"\bday after tomorrow\b", t):
        found.append(today + timedelta(days=2))
    elif re.search(r"\b(tomorrow|tmrw|tmr|kal)\b", t):
        found.append(today + timedelta(days=1))
    for n in re.findall(r"\bin (\d{1,2}) days?\b", t):
        found.append(today + timedelta(days=int(n)))
    for name in re.findall(r"\b(?:on|this|next|by|before) (" + "|".join(WEEKDAYS) + r")\b", t):
        found.append(_next_weekday(today, name))
    # "5 nov", "5th november", "nov 5", "5/11", "05-11-2026"
    for d, m in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)? (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", t):
        found.append(_dated(today, int(d), MONTHS[m]))
    for m, d in re.findall(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2})(?:st|nd|rd|th)?\b", t):
        found.append(_dated(today, int(d), MONTHS[m]))
    for d, m in re.findall(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-]\d{2,4})?\b", t):
        if 1 <= int(m) <= 12:
            found.append(_dated(today, int(d), int(m)))
    return [d for d in found if d is not None and d >= today]


def _dated(today: date, day: int, month: int) -> date | None:
    """Day and month without a year: the next time that date comes round."""
    try:
        d = date(today.year, month, day)
    except ValueError:
        return None
    return d if d >= today else date(today.year + 1, month, day)


def assess(text: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(IST)
    today = now.date()
    reasons = []
    dates = _dates(text, today) if (EVENTS.search(text) or URGENT_WORDS.search(text)) else []
    due = min(dates) if dates else None
    priority = "normal"
    if SAFETY.search(text):
        priority = "high"
        reasons.append(f"safety: \"{SAFETY.search(text).group(0)}\"")
    if due is not None:
        days = (due - today).days
        reasons.append("due today" if days == 0 else "due tomorrow" if days == 1 else f"due in {days} days")
        if days <= 2:
            priority = "high"
        elif days <= 7 and priority == "normal":
            priority = "medium"
    if URGENT_WORDS.search(text) and priority == "normal":
        priority = "medium"
        reasons.append(f"says \"{URGENT_WORDS.search(text).group(0)}\"")
    respond_by = now + timedelta(hours=RESPOND_WITHIN_HOURS[priority])
    if due is not None:  # never later than the day before the deadline closes
        respond_by = min(respond_by, datetime.combine(due, datetime.min.time(), tzinfo=now.tzinfo) + timedelta(hours=10))
        respond_by = max(respond_by, now + timedelta(hours=1))
    return {
        "priority": priority,
        "due_on": due.isoformat() if due else None,
        "respond_by": respond_by.isoformat(timespec="minutes"),
        "reasons": reasons,
    }
