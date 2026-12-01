"""Part 8: the v0 rules engine.

Routing is two decisions:

1. Topic: what the problem is (305 topics, data/taxonomy/rms_topics.json). Each topic has a route
   card (data/route_cards/route_cards.json) with keywords students type. A request scores every
   topic by the keywords it contains, weighted so rare, specific phrases count more than common
   ones, and the topic's own RMS names count too.
2. Place: which hostel, library, security sector or maintenance block, read from the text
   ("BH-4", "block 34", "central library") or from the student's profile. Topic + place gives the
   RMS route and its desk.

The engine never reads the request dataset, so data/dataset/ stays a held-out test set.
"""
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOPICS_FILE = ROOT / "data" / "taxonomy" / "rms_topics.json"
CARDS_FILE = ROOT / "data" / "route_cards" / "route_cards.json"
BLOCKS_FILE = ROOT / "data" / "taxonomy" / "rms_blocks.csv"

# What happens after routing (see the solution design, Part 7).
AUTO_ROUTE_AT = 0.75   # file it straight away, student can still change it
CONFIRM_AT = 0.45      # show the top 3 and ask; below this, say we are unsure
TOP_K = 3

NAME_WEIGHT = 1.5      # a topic's own RMS name is stronger evidence than a card keyword
EXAMPLE_WEIGHT = 0.3   # a word that only appears in a card's example requests
STUDENT_SCHOOL = "(student's school)"
# Words that say nothing about the topic on their own.
STOPWORDS = set("""a an the and or of to in on for is are was were be been i my me we our you your it this that
with at by from as not no yes please kindly sir mam madam dear regarding issue issues problem problems request
query any other others related etc hai hain ka ki ke ko se mera meri mere nahi nhi raha rahi kya""".split())


def normalise(text: str) -> str:
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return f" {re.sub(r' +', ' ', text).strip()} "


def _phrase_pattern(phrase: str) -> re.Pattern:
    # Whole words; singular and plural of the last word both match ("drive"/"drives", "fines"/"fine").
    phrase = phrase.strip()
    if len(phrase) > 4 and phrase.endswith("s") and not phrase.endswith("ss"):
        phrase = phrase[:-1]
    return re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?:s|es)?(?![a-z0-9])")


def _sub_name_phrases(name: str) -> list[str]:
    """'Library Fines/Issue & Returns/NO-Dues Clearance' -> its parts as phrases."""
    parts = re.split(r"[/(),]| - ", name)
    out = []
    for p in parts:
        p = normalise(p).strip()
        words = [w for w in p.split() if w not in STOPWORDS]
        if words:
            out.append(" ".join(words) if len(words) <= 4 else p)
    return out


@dataclass
class Topic:
    topic_id: str
    category_type: str
    master: str
    category: str
    sub_category: str
    place_kind: str
    routes: dict
    title: str = ""
    handles: str = ""
    phrases: dict = field(default_factory=dict)   # phrase -> base weight before rarity


@dataclass
class Suggestion:
    topic: Topic
    score: float
    confidence: float
    matched: list[str]


class Router:
    def __init__(self, topics_file: Path = TOPICS_FILE, cards_file: Path = CARDS_FILE):
        raw = json.loads(topics_file.read_text(encoding="utf-8"))
        cards = {c["topic_id"]: c for c in json.loads(cards_file.read_text(encoding="utf-8"))} if cards_file.exists() else {}
        self.topics: dict[str, Topic] = {}
        for t in raw:
            card = cards.get(t["topic_id"], {})
            topic = Topic(**t, title=card.get("title", t["sub_category"]), handles=card.get("handles", ""))
            # "(student's school)" options are named by their category ("OJT / Internship Request").
            own_name = t["category"] if t["sub_category"] == STUDENT_SCHOOL else t["sub_category"]
            for p in _sub_name_phrases(own_name):
                topic.phrases[p] = NAME_WEIGHT
            if t["category"] and not t["category"].startswith("(any") and t["category"] != own_name:
                for p in _sub_name_phrases(t["category"]):
                    topic.phrases.setdefault(p, 0.5)
            for k in card.get("keywords", []):
                k = normalise(k).strip()
                if k and k not in STOPWORDS:
                    topic.phrases.setdefault(k, 1.0)
            # Words from the card's example requests: weak evidence, but they cover phrasing the keywords miss.
            for ex in card.get("examples", []):
                for w in normalise(ex).split():
                    if len(w) > 2 and w not in STOPWORDS and not w.isdigit():
                        topic.phrases.setdefault(w, EXAMPLE_WEIGHT)
            self.topics[topic.topic_id] = topic

        # Rarity: a phrase used by one topic is decisive, one shared by twenty barely counts.
        df = defaultdict(int)
        for t in self.topics.values():
            for p in t.phrases:
                df[p] += 1
        n = len(self.topics)
        self.weights = {
            (t.topic_id, p): base * math.log(1 + n / df[p]) * (1 + 0.5 * (len(p.split()) - 1))
            for t in self.topics.values() for p, base in t.phrases.items()
        }
        self.patterns = {p: _phrase_pattern(p) for p in df}
        self.places = Places(self.topics)
        self.cards_loaded = len(cards)

    def suggest(self, text: str, k: int = TOP_K, exclude_desks: set[str] | None = None) -> list[Suggestion]:
        norm = normalise(text)
        hits = {p for p, pat in self.patterns.items() if pat.search(norm)}
        scored = []
        for t in self.topics.values():
            matched = [p for p in t.phrases if p in hits]
            if not matched:
                continue
            # Count a phrase only once even when a longer phrase containing it also matched.
            matched = [p for p in matched if not any(p != q and f" {p} " in f" {q} " for q in matched)]
            score = sum(self.weights[(t.topic_id, p)] for p in matched)
            scored.append((score, t, matched))
        scored.sort(key=lambda s: -s[0])
        if exclude_desks:
            scored = [s for s in scored if not (set(d for d in self._desks(s[1]) if d) <= exclude_desks)]

        out = []
        for i, (score, t, matched) in enumerate(scored[:k]):
            rival = max((s[0] for j, s in enumerate(scored[:k + 1]) if j != i), default=0.0)
            out.append(Suggestion(t, round(score, 2), round(confidence(score, rival), 2), matched))
        return out

    def _desks(self, t: Topic) -> list[str]:
        if t.place_kind == "block":
            return self.places.block_desks()
        return [r["desk"] for r in t.routes.values()]


class Places:
    """Reads which hostel / library / security sector / maintenance block a request is about."""

    def __init__(self, topics: dict[str, Topic]):
        import csv
        self.blocks = list(csv.DictReader(open(BLOCKS_FILE, encoding="utf-8")))
        self.by_kind: dict[str, list[str]] = defaultdict(list)
        for t in topics.values():
            if t.place_kind in ("hostel", "library", "sector"):
                for place in t.routes:
                    if place not in self.by_kind[t.place_kind]:
                        self.by_kind[t.place_kind].append(place)
        # Building number -> security sector, from names like "Sector-1 (Building 1 to 12 And 18 to 23)".
        self.sector_of_building = {}
        for s in self.by_kind["sector"]:
            for a, b in re.findall(r"(\d+)\s*to\s*(\d+)", s):
                for n in range(int(a), int(b) + 1):
                    self.sector_of_building[n] = s
        # Library -> its block number, from names like "Central Library(Block 37)".
        self.library_of_block = {}
        for lib in self.by_kind["library"]:
            m = re.search(r"block[- ]?(\d+[a-z]?)", lib, re.I)
            if m:
                self.library_of_block.setdefault(m.group(1).upper(), lib)

    def block_desks(self) -> list[str]:
        return sorted({b["desk"] for b in self.blocks if b["desk"]})

    def hostel_block(self, hostel: str) -> str | None:
        """'Boys Hostel-04' -> 'BH-4' (the maintenance block of the same building)."""
        for b in self.blocks:
            if normalise(b["place"]) == normalise(hostel):
                return b["block"]
        return None

    def find_block(self, text: str) -> str | None:
        norm = normalise(text)
        # "BH-4", "bh4", "boys hostel 04"; "GS-11", "girls studio 11"
        for pattern, kind in ((r" (b|g)h ?0?(\d+) ", "H"), (r" (boys|girls) hostel ?0?(\d+) ", "H"),
                              (r" (b|g)s ?(\d{2}) ", "S"), (r" (boys|girls) studios? ?(\d{2}) ", "S")):
            m = re.search(pattern, norm)
            if m:
                code = f"{m.group(1)[0].upper()}{kind}-{int(m.group(2))}"
                if any(b["block"] == code for b in self.blocks):
                    return code
        m = re.search(r" (?:block|blk|bl) ?(\d+[a-z]?) | (\d+[a-z]?) (?:block|blk) ", norm)
        if m:
            code = (m.group(1) or m.group(2)).upper()
            if any(b["block"].upper() == code for b in self.blocks):
                return next(b["block"] for b in self.blocks if b["block"].upper() == code)
        for b in self.blocks:  # a place named in full: "uni mall", "admission block"
            name = normalise(b["place"]).strip()
            if len(name) > 6 and f" {name} " in norm:
                return b["block"]
        return None

    def find(self, kind: str, text: str, profile: dict) -> tuple[str | None, str]:
        """(place, where it came from: 'text' / 'profile' / '')."""
        block = self.find_block(text)
        if kind == "block":
            if block:
                return block, "text"
            if profile.get("hostel"):
                return self.hostel_block(profile["hostel"]), "profile"
            return None, ""
        if kind == "hostel":
            if block:
                place = next((b["place"] for b in self.blocks if b["block"] == block), "")
                hostel = next((h for h in self.by_kind["hostel"] if normalise(h) == normalise(place)), None)
                if hostel:
                    return hostel, "text"
            if profile.get("hostel") in self.by_kind["hostel"]:
                return profile["hostel"], "profile"
            return None, ""
        if kind == "library":
            norm = normalise(text)
            if " central library " in norm:
                return next((l for l in self.by_kind["library"] if l.lower().startswith("central")), None), "text"
            if block and block.upper() in self.library_of_block:
                return self.library_of_block[block.upper()], "text"
            return None, ""
        if kind == "sector":
            if block:
                num = re.match(r"\d+", block)
                if num and int(num.group()) in self.sector_of_building:
                    return self.sector_of_building[int(num.group())], "text"
            return None, ""
        return None, ""

    def desk_for_block(self, block: str | None) -> str:
        return next((b["desk"] for b in self.blocks if b["block"] == block), "")


def resolve(router: Router, topic: Topic, text: str, profile: dict, place: str | None = None) -> dict:
    """Topic + place -> RMS route and desk. place overrides what the text and profile say."""
    if not topic.place_kind:
        r = topic.routes[""]
        return {"route_id": r["route_id"], "desk": r["desk"], "place": None, "place_source": "", "needs_place": None}
    found, source = (place, "chosen") if place else router.places.find(topic.place_kind, text, profile)
    if topic.place_kind == "block":
        r = topic.routes[""]
        desk = router.places.desk_for_block(found) if found else ""
        return {"route_id": r["route_id"], "desk": desk, "place": found, "place_source": source,
                "needs_place": None if found else "block"}
    if found and found in topic.routes:
        r = topic.routes[found]
        return {"route_id": r["route_id"], "desk": r["desk"], "place": found, "place_source": source, "needs_place": None}
    return {"route_id": None, "desk": "", "place": None, "place_source": "", "needs_place": topic.place_kind}


def confidence(score: float, rival: float) -> float:
    """How sure we are, from how far a topic leads its strongest rival and how much evidence it has.

    The constants were fitted on the dev half of the synthetic test set (even ids) so that requests
    at 75%+ are right about 95% of the time; the odd half and the real requests check that.
    """
    if score <= 0:
        return 0.0
    lead = max(0.0, 1 - rival / score) ** 0.5
    evidence = 1 - math.exp(-score / 3)
    return min(0.99, (0.4 + 0.6 * lead) * evidence)


def decision(confidence: float) -> str:
    if confidence >= AUTO_ROUTE_AT:
        return "auto"
    return "confirm" if confidence >= CONFIRM_AT else "unsure"


def explain(s: Suggestion) -> str:
    shown = ", ".join(f"“{m}”" for m in s.matched[:4])
    return f"Mentions {shown}, which point to {s.topic.title or s.topic.sub_category}."
