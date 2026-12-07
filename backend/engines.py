"""How the rules engine (Part 8), the ML classifier (Part 11) and the semantic matcher (Part 12)
are combined.

Tuned on the dev half of the synthetic test set (analysis/evaluate_engines.py):
- the topic order comes from the ML classifier, blended with the semantic matcher when it is on
  (80% ML, 20% semantic): the ML classifier orders topics best on its own, the semantic matcher
  fixes requests worded unlike any card and requests that mix two issues;
- the confidence is an even rules / (ML + semantic) blend, which is the most trustworthy one.
The live API and the evaluation both call combine(), so the numbers reported are the app's own.
"""
from ml_router import MLRouter
from routing import Router, Suggestion

CONFIDENCE_RULES_WEIGHT = 0.5


def combine(router: Router, ml: MLRouter, text: str, k: int = 3,
            exclude_desks: set[str] | None = None, semantic=None) -> list[tuple]:
    """[(topic, confidence, rules Suggestion or None)], best first. semantic: a SemanticMatcher or None."""
    rules: dict[str, Suggestion] = {s.topic.topic_id: s for s in router.suggest(text, k=k + 2, exclude_desks=exclude_desks)}

    def allowed(tid: str) -> bool:
        desks = {d for d in router._desks(router.topics[tid]) if d}
        return not (exclude_desks and desks <= exclude_desks)

    probs = {tid: p for tid, p in ml.predict(text, k + 4) if allowed(tid)}
    if semantic is not None:
        from semantic import BLEND_WEIGHT

        sem = {tid: p for tid, p in semantic.predict(text, k + 4) if tid in router.topics and allowed(tid)}
        probs = {tid: (1 - BLEND_WEIGHT) * probs.get(tid, 0) + BLEND_WEIGHT * sem.get(tid, 0)
                 for tid in dict.fromkeys([*probs, *sem])}
    ranked = sorted(probs, key=probs.get, reverse=True)
    order = ranked + [tid for tid in rules if tid not in probs]  # learned order, then rules-only finds
    out = []
    for tid in order[:k]:
        s = rules.get(tid)
        conf = CONFIDENCE_RULES_WEIGHT * (s.confidence if s else 0) + (1 - CONFIDENCE_RULES_WEIGHT) * probs.get(tid, 0)
        out.append((router.topics[tid], round(min(0.99, conf), 2), s))
    return out
