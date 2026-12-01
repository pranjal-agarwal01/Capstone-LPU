"""Optional Claude fallback (early Part 13): only for requests the rules engine is unsure about.

Off unless ANTHROPIC_API_KEY is set. Emails, phone and registration numbers and room numbers are
masked before the text leaves the server. Claude picks from the same 305 topics, so it can never
invent a desk.
"""
import json
import os
import re

MODEL = os.getenv("RMS_MODEL", "claude-opus-5-5")

MASKS = [
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "[email]"),
    (re.compile(r"\b\d{6,}\b"), "[number]"),
    (re.compile(r"\broom\s*(no\.?|number)?\s*\d+\b", re.I), "room [number]"),
]


def mask(text: str) -> str:
    for pattern, repl in MASKS:
        text = pattern.sub(repl, text)
    return text


class ClaudeFallback:
    def __init__(self, topics: dict):
        import anthropic
        self.client = anthropic.Anthropic()
        self.label = f"Claude ({MODEL})"
        self.ids = list(topics)
        lines = [f"- {t.topic_id}: {t.master} > {t.category} > {t.sub_category}"
                 + (f" | {t.handles}" if t.handles else "") for t in topics.values()]
        self.system = (
            "You route student requests in LPU's RMS portal to the topic whose desk can resolve them, "
            "so they are not forwarded between departments. Judge by what the student wrote. "
            "confidence is 0 to 1. alternatives: up to 2 other plausible topic ids. "
            "reason: one sentence a staff member can read.\n\nTopics:\n" + "\n".join(lines)
        )
        self.schema = {
            "type": "object",
            "properties": {
                "topic_id": {"type": "string", "enum": self.ids},
                "confidence": {"type": "number"},
                "alternatives": {"type": "array", "items": {"type": "string", "enum": self.ids}},
                "reason": {"type": "string"},
            },
            "required": ["topic_id", "confidence", "alternatives", "reason"],
            "additionalProperties": False,
        }

    def classify(self, text: str, examples: list[tuple[str, str]] = ()) -> dict:
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": self.schema}},
            system=self.system,
            messages=[{"role": "user", "content": mask(text)}],
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("Claude declined to classify this request")
        return json.loads(next(b.text for b in response.content if b.type == "text"))


def load(topics: dict) -> ClaudeFallback | None:
    return ClaudeFallback(topics) if os.getenv("ANTHROPIC_API_KEY") else None
