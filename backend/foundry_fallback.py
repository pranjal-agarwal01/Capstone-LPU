"""Part 13: the Azure AI Foundry model as the router's AI, for requests the rules engine is unsure about.

Off unless these are set (in backend/.env locally, or in Render's environment settings):

    FOUNDRY_ENDPOINT     https://<resource>.openai.azure.com  (or .services.ai.azure.com)
                         For a non-OpenAI model (Phi, Llama, Mistral) use the inference endpoint
                         that ends in /models.
    FOUNDRY_API_KEY      the deployment's key
    FOUNDRY_DEPLOYMENT   the deployment name, e.g. gpt-4o-mini
    FOUNDRY_API_VERSION  optional, default 2024-10-21

Emails, phone and registration numbers and room numbers are masked before the text leaves the
server. The model picks from the same 305 topics as the rules engine, and any answer that names an
unknown topic is thrown away, so it can never invent a desk. Recent staff corrections are sent as
worked examples (Part 15), so the model learns from "Not my department" moves without retraining.
"""
import json
import os
import time

import httpx

from claude_fallback import mask

MAX_CALLS_PER_HOUR = int(os.getenv("FOUNDRY_MAX_CALLS_PER_HOUR", "300"))  # a public demo must not run up the bill
TIMEOUT_S = 20


class FoundryFallback:
    def __init__(self, topics: dict):
        endpoint = os.environ["FOUNDRY_ENDPOINT"].rstrip("/")
        self.deployment = os.environ["FOUNDRY_DEPLOYMENT"]
        self.label = f"Azure AI Foundry ({self.deployment})"
        if endpoint.endswith("/models"):
            version = os.getenv("FOUNDRY_API_VERSION", "2024-05-01-preview")
            self.url = f"{endpoint}/chat/completions?api-version={version}"
            self.headers = {"api-key": os.environ["FOUNDRY_API_KEY"], "extra-parameters": "drop"}
        else:
            version = os.getenv("FOUNDRY_API_VERSION", "2024-10-21")
            self.url = f"{endpoint}/openai/deployments/{self.deployment}/chat/completions?api-version={version}"
            self.headers = {"api-key": os.environ["FOUNDRY_API_KEY"]}
        self.topics = topics
        lines = [f"- {t.topic_id}: {t.master} > {t.category} > {t.sub_category}"
                 + (f" | {t.handles}" if t.handles else "") for t in topics.values()]
        self.system = (
            "You route student requests in LPU's RMS portal to the topic whose desk can resolve them, "
            "so they are not forwarded between departments. Judge by what the student wrote, not by keywords alone. "
            "Answer with JSON only: {\"topic_id\": one id from the list, \"confidence\": 0 to 1, "
            "\"alternatives\": up to 2 other ids from the list, \"reason\": one plain sentence a staff member can read}.\n\n"
            "Topics:\n" + "\n".join(lines)
        )
        self.calls: list[float] = []
        self.unsupported: set[str] = set()
        self.last_error: str | None = None  # shown in /api/meta so a bad deployment name is easy to spot

    def _allowed(self) -> bool:
        hour_ago = time.time() - 3600
        self.calls = [t for t in self.calls if t > hour_ago]
        return len(self.calls) < MAX_CALLS_PER_HOUR

    def classify(self, text: str, examples: list[tuple[str, str]] = ()) -> dict:
        messages = [{"role": "system", "content": self.system}]
        for ex_text, ex_topic in examples:  # staff corrections, newest first
            messages.append({"role": "user", "content": mask(ex_text)})
            messages.append({"role": "assistant", "content": json.dumps(
                {"topic_id": ex_topic, "confidence": 0.9, "alternatives": [], "reason": "Staff moved a request like this here."})})
        messages.append({"role": "user", "content": mask(text)})
        out = json.loads(self._chat(messages, 300, temperature=0))
        if out.get("topic_id") not in self.topics:
            raise ValueError("The model named a topic that does not exist")
        out["alternatives"] = [a for a in out.get("alternatives", []) if a in self.topics and a != out["topic_id"]][:2]
        out["confidence"] = float(out.get("confidence", 0.5))
        out["reason"] = str(out.get("reason", ""))[:300]
        return out

    def complete_json(self, system: str, user: str, max_tokens: int = 500) -> dict:
        """One JSON answer to a prompt: the drafting agent's subjects, descriptions and replies (drafting.py).
        The caller masks personal details first."""
        from drafting import parse_json

        return parse_json(self._chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                     max_tokens, temperature=0.3))

    def _chat(self, messages: list[dict], max_tokens: int, temperature: float) -> str:
        if not self._allowed():
            raise RuntimeError("Hourly AI call limit reached")
        self.calls.append(time.time())
        body = {"messages": messages, "temperature": temperature, "response_format": {"type": "json_object"}}
        if self.url.split("?")[0].endswith("/models/chat/completions"):
            body["model"] = self.deployment
            body["max_tokens"] = max_tokens
        else:
            # Newer OpenAI models take max_completion_tokens; reasoning models spend part of it thinking.
            body["max_completion_tokens"] = max(2000, max_tokens * 4)
        for name in self.unsupported:
            body.pop(name, None)
        r = httpx.post(self.url, headers=self.headers, json=body, timeout=TIMEOUT_S)
        # Some models refuse a setting (e.g. temperature): drop it once, remember, and retry.
        if r.status_code == 400 and (param := _rejected_param(r)) in body and param not in ("messages", "model"):
            self.unsupported.add(param)
            body.pop(param)
            r = httpx.post(self.url, headers=self.headers, json=body, timeout=TIMEOUT_S)
        if r.status_code >= 400:
            self.last_error = f"HTTP {r.status_code}: {_error_message(r)}"
        r.raise_for_status()
        self.last_error = None
        return r.json()["choices"][0]["message"]["content"]


def _error(r: httpx.Response) -> dict:
    try:
        return r.json().get("error") or {}
    except ValueError:
        return {}


def _rejected_param(r: httpx.Response) -> str | None:
    e = _error(r)
    return e.get("param") if e.get("code") in ("unsupported_parameter", "unsupported_value") else None


def _error_message(r: httpx.Response) -> str:
    e = _error(r)
    return f"{e.get('code', '')} {e.get('message', '')}".strip()[:200] or r.reason_phrase


def load(topics: dict) -> FoundryFallback | None:
    needed = ("FOUNDRY_ENDPOINT", "FOUNDRY_API_KEY", "FOUNDRY_DEPLOYMENT")
    return FoundryFallback(topics) if all(os.getenv(k) for k in needed) else None
