"""The agent's writing: a subject and description from the student's own words, and a reply for staff to send.

Student side: the student types the problem once, in any style ("fan nhi chal raha room 214"). The agent
writes a short subject and a clear description they can still edit before filing.

Staff side: for each open request the agent drafts the reply the student will get. Staff send it as it is,
edit it, or forward the request. The replies staff actually send are kept with their topic, and the next
draft for that topic is written from them, so the drafts learn each desk's way of answering.

The AI (Azure AI Foundry, see foundry_fallback.py) writes when it is configured. Emails, long numbers
(phone, registration) and room numbers are swapped for placeholders before the text leaves the server and
put back afterwards, so nothing personal is sent and nothing is lost. Without the AI the agent still works:
the subject and description are tidied from the student's words, and a reply is taken from the desk's own
last reply on the topic, or from a plain template.
"""
from __future__ import annotations

import json
import re

PRIVATE = [
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
    re.compile(r"\b\d{6,}\b"),
    re.compile(r"\broom\s*(?:no\.?|number)?\s*[-#:]?\s*\d+[a-z]?\b", re.I),
]

COMPOSE_SYSTEM = (
    "You help students of Lovely Professional University file requests in the RMS portal. From the student's "
    "message write: subject, at most 8 words; description, 1 to 3 clear, polite sentences in the first person, in "
    "English even when the student wrote Hinglish. Keep every fact the student gave (places, dates, amounts, course "
    "codes, placeholders like [P1]) and add none. Answer with JSON only: {\"subject\": ..., \"description\": ...}."
)
REPLY_SYSTEM = (
    "You are the staff member at an LPU department answering a student's RMS request. Write the reply the student "
    "will receive: begin with \"Dear Student,\", 2 to 4 plain, polite sentences, specific to what they asked. Say "
    "what has been done or what happens next. Never invent dates, amounts, names, phone numbers or policies; if "
    "something needs a visit or a check, say the team will attend to it or look into it. If a circular passage is "
    "given and answers the question, use it. Keep placeholders like [P1] as they are. "
    "Answer with JSON only: {\"reply\": ...}."
)


def protect(text: str) -> tuple[str, dict[str, str]]:
    """Swap personal details for [P1], [P2]... and return the map to put them back."""
    found: dict[str, str] = {}

    def swap(m: re.Match) -> str:
        key = f"[P{len(found) + 1}]"
        found[key] = m.group(0)
        return key

    for pattern in PRIVATE:
        text = pattern.sub(swap, text)
    return text, found


def restore(text: str, found: dict[str, str]) -> str:
    for key, value in found.items():
        text = text.replace(key, value)
    return text


def _sentence(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".?!" else text + "."


def tidy_compose(query: str, title: str | None = None) -> dict:
    """No AI: a subject from the router's topic (or the first words) and the student's words as the description."""
    words = query.split()
    subject = title or " ".join(words[:8])
    subject = subject[:1].upper() + subject[1:]
    return {"subject": subject[:150], "description": _sentence(query)[:500], "by": "tidy"}


def compose(ai, query: str, title: str | None = None) -> dict:
    """{subject, description, by}: by is 'ai' or 'tidy'."""
    if ai is not None and hasattr(ai, "complete_json") and len(query.split()) >= 2:
        safe, found = protect(query)
        try:
            out = ai.complete_json(COMPOSE_SYSTEM, safe, max_tokens=400)
            subject = restore(str(out.get("subject", "")).strip(), found)
            description = restore(str(out.get("description", "")).strip(), found)
            if subject and description:
                return {"subject": subject[:150], "description": description[:500], "by": "ai"}
        except Exception:
            pass  # the tidy version below still lets the student file
    return tidy_compose(query, title)


def template_reply(topic, place: str | None) -> str:
    if topic is None:
        return ("Dear Student, we have received your request and are looking into it. "
                "We will update you here as soon as possible.")
    sub = topic.sub_category
    if topic.category_type.startswith("Maintenance"):
        where = f" at {place}" if place else ""
        return (f"Dear Student, your complaint about {sub.lower()}{where} has been noted and our maintenance team "
                "will attend to it shortly. Please reply here if the problem continues after the visit.")
    return (f"Dear Student, we have received your request regarding {sub}. The {topic.master} office is looking into "
            "it and will update you here. Please reply if you have any details to add.")


def draft_reply(ai, request: dict, topic, desk_label: str, examples: list[tuple[str, str]],
                circular: dict | None = None) -> dict:
    """{reply, by}: by is 'ai', 'past_reply' (the desk's own last reply on this topic) or 'template'."""
    text = f"{request['subject']}. {request['description']}" if request["subject"] else request["description"]
    if ai is not None and hasattr(ai, "complete_json"):
        safe, found = protect(text)
        parts = [f"Department: {desk_label}"]
        if topic is not None:
            parts.append(f"Topic: {topic.master} > {topic.category} > {topic.sub_category}")
        if request.get("place"):
            parts.append(f"Place: {request['place']}")
        if circular:
            parts.append(f"Circular passage ({circular['title']}): {circular['passage']}")
        if examples:
            parts.append("How this desk answered similar requests before:\n" + "\n".join(
                f"- Request: {protect(q)[0]}\n  Reply: {protect(a)[0]}" for q, a in examples))
        parts.append(f"Request to answer: {safe}")
        try:
            out = ai.complete_json(REPLY_SYSTEM, "\n\n".join(parts), max_tokens=500)
            reply = restore(str(out.get("reply", "")).strip(), found)
            if len(reply) > 20:
                return {"reply": reply[:1000], "by": "ai"}
        except Exception:
            pass
    if examples:
        return {"reply": examples[0][1][:1000], "by": "past_reply"}
    return {"reply": template_reply(topic, request.get("place")), "by": "template"}


def parse_json(content: str) -> dict:
    """The model's JSON, even when it wraps it in a code fence."""
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    return json.loads(content)
