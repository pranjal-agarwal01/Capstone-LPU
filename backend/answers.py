"""Part 17: instant answers from circulars, before a ticket is filed.

Circulars come from data/circulars/*.md (kept with the code) and from the admin page (stored in the
database). Each is split into short passages, one per "## heading" or a few sentences of plain text.
A student's text is matched to the passages with the semantic matcher's embedding model when it is
on, or with TF-IDF when it is not.

A passage is offered only when it matches well, and the bar is higher when the text does not read
like a question ("fan not working" is a problem to fix, not a question to answer). The student can
say it answered them (a ticket avoided) or file the request anyway.
"""
from __future__ import annotations

import base64
import io
import re
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

ROOT = Path(__file__).resolve().parent.parent
CIRCULARS_DIR = ROOT / "data" / "circulars"
PASSAGE_CHARS = 700
MAX_UPLOAD_BYTES = 5 * 2**20

# Minimum similarity to offer a passage: for text that reads like a question, and for any other text.
# Chosen with the checks in tests/test_part_17_and_files.py: questions about the sample circulars clear the
# first bar, everyday complaints ("fan not working in my room") stay under the second.
THRESHOLDS = {"semantic": (0.66, 0.80), "tfidf": (0.30, 0.45)}

QUESTION = re.compile(
    r"\?|^\s*(how|when|what|where|which|who|whom|can|could|is|are|do|does|will|should|kab|kaise|kya|kahan|kaun)\b"
    r"|\b(how (to|do|can|much|long)|when (is|will|can|do)|what is|where (is|can|do)|last date|deadline for|procedure"
    r"|process for|eligib|timings?|kab tak|kaise|kya hai|kitne|kitna)\b", re.I)


def is_question(text: str) -> bool:
    return bool(QUESTION.search(text))


def parse_markdown(text: str, name: str) -> dict:
    """'key: value' lines until the first blank line, then the body."""
    head, _, body = text.replace("\r\n", "\n").partition("\n\n")
    meta = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip().lower() in ("title", "source", "date", "sample"):
            meta[key.strip().lower()] = value.strip()
    if "title" not in meta:  # no header block: the whole file is the body
        body, meta = text, {"title": name}
    return {"title": meta.get("title", name), "source": meta.get("source", ""), "date": meta.get("date", ""),
            "sample": meta.get("sample", "false").lower() == "true", "text": body.strip()}


def load_files(folder: Path = CIRCULARS_DIR) -> list[dict]:
    docs = []
    for f in sorted(folder.glob("*.md")) if folder.exists() else []:
        if f.name.lower() == "readme.md":
            continue
        doc = parse_markdown(f.read_text(encoding="utf-8"), f.stem)
        docs.append({"id": f"file:{f.stem}", "origin": "file", **doc})
    return docs


def split_passages(text: str) -> list[tuple[str, str]]:
    """[(heading, passage)]: one per '## heading' section, long sections cut at sentence ends."""
    sections, heading, lines = [], "", []
    for line in text.splitlines():
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            if " ".join(lines).strip():
                sections.append((heading, " ".join(lines).strip()))
            heading, lines = m.group(1).strip(), []
        else:
            lines.append(line.strip())
    if " ".join(lines).strip():
        sections.append((heading, " ".join(lines).strip()))
    out = []
    for heading, body in sections:
        body = re.sub(r"\s+", " ", body)
        chunk = ""
        for sentence in re.split(r"(?<=[.!?])\s+", body):
            if chunk and len(chunk) + len(sentence) > PASSAGE_CHARS:
                out.append((heading, chunk.strip()))
                chunk = ""
            chunk += sentence + " "
        if chunk.strip():
            out.append((heading, chunk.strip()))
    return out


def text_from_upload(filename: str, content_base64: str) -> str:
    """Plain text from an uploaded .txt, .md or .pdf circular."""
    try:
        data = base64.b64decode(content_base64, validate=True)
    except ValueError as e:
        raise ValueError("The file did not arrive intact. Try again.") from e
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("The file is larger than 5 MB.")
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as e:
            raise ValueError(f"Could not read the PDF ({type(e).__name__}).") from e
        if not text.strip():
            raise ValueError("The PDF has no text in it (a scan?). Paste the text instead.")
        return text
    if name.endswith((".txt", ".md")):
        return data.decode("utf-8", errors="replace")
    raise ValueError("Upload a .pdf, .txt or .md file.")


class Answers:
    def __init__(self, semantic=None):
        self.semantic = semantic  # a SemanticMatcher (its embedder is used) or None for TF-IDF
        self.docs: list[dict] = []
        self.passages: list[dict] = []
        self.vectors = None
        self.tfidf = None

    @property
    def method(self) -> str:
        return "semantic" if self.semantic is not None else "tfidf"

    def load(self, extra_docs: list[dict] = ()) -> "Answers":
        """(Re)build the passage index from the files plus the admin's circulars."""
        self.docs = load_files() + list(extra_docs)
        self.passages = [{"doc": d, "heading": h, "text": t}
                         for d in self.docs for h, t in split_passages(d["text"])]
        texts = [f"{p['heading']}. {p['text']}" if p["heading"] else p["text"] for p in self.passages]
        if not texts:
            self.vectors = self.tfidf = None
        elif self.semantic is not None:
            self.vectors = self.semantic.embedder.embed(texts)
        else:
            self.tfidf = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
            self.vectors = self.tfidf.fit_transform(texts)
        return self

    def _similarities(self, text: str) -> np.ndarray:
        if self.semantic is not None:
            return self.vectors @ self.semantic.embedder.embed([text])[0]
        q = self.tfidf.transform([text])
        return (self.vectors @ q.T).toarray().ravel()

    def search(self, text: str, k: int = 3) -> list[dict]:
        """The best passages, at most one per circular, whatever their score."""
        if not self.passages or not text.strip():
            return []
        sims = self._similarities(text)
        out, seen = [], set()
        for i in np.argsort(sims)[::-1]:
            p = self.passages[i]
            if p["doc"]["id"] in seen:
                continue
            seen.add(p["doc"]["id"])
            d = p["doc"]
            out.append({"circular_id": d["id"], "title": d["title"], "source": d["source"], "date": d["date"],
                        "sample": d["sample"], "heading": p["heading"], "passage": p["text"],
                        "score": round(float(sims[i]), 3)})
            if len(out) == k:
                break
        return out

    def find(self, text: str, k: int = 2) -> dict:
        """Passages worth showing for this text, or none."""
        question = is_question(text)
        bar = THRESHOLDS[self.method][0 if question else 1]
        hits = [h for h in self.search(text, k) if h["score"] >= bar]
        return {"question": question, "answers": hits}
