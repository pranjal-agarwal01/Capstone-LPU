"""Who works each desk, so students and staff see a person's name instead of a desk code (D50).

Names come from a CSV with columns desk,staff: STAFF_FILE if set, else data/raw/desks.csv. Neither is in git
(data/raw/ is git-ignored), so on Render upload it as a Secret File and set STAFF_FILE=/etc/secrets/desks.csv.
Without the file the app falls back to desk codes, as before.

The staff column holds "Name::12345" for most desks and "12345-Name One, 12345-Name Two" for block
maintenance desks with several people. The first person is shown, with "+N" for the others.
"""
from __future__ import annotations

import csv
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FILE = ROOT / "data" / "raw" / "desks.csv"


def parse_people(staff: str) -> list[str]:
    """'Mr. A B::123' -> ['Mr. A B']; '123-A B, 456-C D' -> ['A B', 'C D']."""
    names = []
    for part in staff.split(","):
        part = part.strip()
        if not part:
            continue
        if "::" in part:
            part = part.split("::", 1)[0]
        part = re.sub(r"^\d+\s*-\s*", "", part)   # "12345-Name"
        part = re.sub(r"\s*-\s*\d+$", "", part)   # "Name-12345"
        part = " ".join(part.split())
        if part and not part.isdigit():
            names.append(part)
    return names


def load(path: str | Path | None = None) -> dict[str, list[str]]:
    path = Path(path or os.environ.get("STAFF_FILE") or DEFAULT_FILE)
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return {row["desk"].strip(): parse_people(row.get("staff", "")) for row in csv.DictReader(f) if row.get("desk")}


class People:
    def __init__(self, path: str | Path | None = None):
        self.by_desk = load(path)

    def __bool__(self) -> bool:
        return bool(self.by_desk)

    def name(self, desk: str) -> str | None:
        """The first person at the desk, with "+N" when several share it."""
        people = self.by_desk.get(desk) or []
        if not people:
            return None
        return people[0] + (f" +{len(people) - 1}" if len(people) > 1 else "")

    def first(self, desk: str) -> str | None:
        people = self.by_desk.get(desk) or []
        return people[0] if people else None
