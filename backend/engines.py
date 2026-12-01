"""How the rules engine (Part 8) and the ML classifier (Part 11) are combined.

Tuned on the dev half of the synthetic test set (analysis/evaluate_engines.py): the ML classifier
orders topics best on its own, while an even rules/ML blend gives the most trustworthy confidence.
The live API and the evaluation both call combine(), so the numbers reported are the app's own.
"""
from ml_router import MLRouter
from routing import Router, Suggestion

CONFIDENCE_RULES_WEIGHT = 0.5


def combine(router: Router, ml: MLRouter, text: str, k: int = 3,
            exclude_desks: set[str] | None = None) -> list[tuple]:
    """[(topic, confidence, rules Suggestion or None)], best first."""
    rules: dict[str, Suggestion] = {s.topic.topic_id: s for s in router.suggest(text, k=k + 2, exclude_desks=exclude_desks)}
    probs = {}
    for tid, p in ml.predict(text, k + 4):
        desks = {d for d in router._desks(router.topics[tid]) if d}
        if not (exclude_desks and desks <= exclude_desks):
            probs[tid] = p
    order = list(probs) + [tid for tid in rules if tid not in probs]  # ML order, then rules-only finds
    out = []
    for tid in order[:k]:
        s = rules.get(tid)
        conf = CONFIDENCE_RULES_WEIGHT * (s.confidence if s else 0) + (1 - CONFIDENCE_RULES_WEIGHT) * probs.get(tid, 0)
        out.append((router.topics[tid], round(min(0.99, conf), 2), s))
    return out
