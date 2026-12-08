"""Part 11: ML classifier v1, TF-IDF + logistic regression over the 305 topics.

Trained at start-up (about a second) on the route cards only: each topic's title, what it handles,
its RMS names, keywords and example requests. It never sees data/dataset/ (the real requests) or
the synthetic test set, so both stay fair tests. Word pairs and character pieces let it cope with
typos and Hinglish spellings the rules engine misses.
"""
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.base import clone
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline, make_pipeline

ROOT = Path(__file__).resolve().parent.parent
CARDS_FILE = ROOT / "data" / "route_cards" / "route_cards.json"
# Training takes ~30 s, so Render's build step trains once (python backend/ml_router.py) and the
# server loads the saved model. Retrained automatically if the route cards are newer than it.
MODEL_FILE = Path(__file__).with_name("ml_model.joblib")
CORRECTION_WEIGHT = 3.0  # Part 15: a staff correction counts three times a route card example


def training_texts(card: dict, topic) -> list[str]:
    texts = [card.get("title", ""), card.get("handles", ""), f"{topic.category} {topic.sub_category}"]
    texts += card.get("examples", [])
    texts += [" ".join(card.get("keywords", []))]
    return [t for t in texts if t.strip()]


def card_training_set(topics: dict, cards_file: Path = CARDS_FILE) -> tuple[list[str], list[str]]:
    cards = {c["topic_id"]: c for c in json.loads(cards_file.read_text(encoding="utf-8"))}
    x, y = [], []
    for tid, topic in topics.items():
        for text in training_texts(cards.get(tid, {}), topic):
            x.append(text)
            y.append(tid)
    return x, y


class MLRouter:
    def __init__(self, topics: dict, cards_file: Path = CARDS_FILE, model_file: Path = MODEL_FILE, model=None):
        if model is None:
            fresh = model_file.exists() and model_file.stat().st_mtime >= cards_file.stat().st_mtime
            model = joblib.load(model_file) if fresh else self._train(topics, cards_file)
            save = not fresh or model.steps[-1][1].coef_.dtype != np.float32
        else:
            save = False
        self.model = model
        clf = self.model.steps[-1][1]
        # 305 topics x 42k features: float32 halves the weights (100 MB -> 50 MB) with the same answers,
        # which leaves room for the semantic matcher on Render's 512 MB.
        # Column order, so that coef_.T (what predict multiplies by) is row order and is not copied per call.
        clf.coef_ = np.asfortranarray(clf.coef_, dtype=np.float32)
        clf.intercept_ = clf.intercept_.astype(np.float32)
        if save:  # saved already converted, so start-up never holds the float64 weights as well
            joblib.dump(model, model_file)
        self.classes = list(self.model.classes_)
        self.corrections_learned = 0

    def retrained(self, topics: dict, corrections: list[tuple[str, str]], weight: float = CORRECTION_WEIGHT,
                  cards_file: Path = CARDS_FILE) -> "MLRouter":
        """Part 15: a new classifier trained on the route cards plus staff corrections.

        The text features stay as they are (so the vocabulary does not drift) and the classifier
        starts from its current weights, which takes seconds instead of a full retrain. Each
        correction counts `weight` times a route card example, because staff chose it for a real
        request. The current model is left untouched, so the app can compare before and after.
        """
        features, current = self.model.steps[0][1], self.model.steps[-1][1]
        x, y = card_training_set(topics, cards_file)
        known = [(text, tid) for text, tid in corrections if tid in set(self.classes)]
        x += [text for text, _ in known]
        y += [tid for _, tid in known]
        weights = [1.0] * (len(y) - len(known)) + [weight] * len(known)
        clf = clone(current).set_params(warm_start=True)
        clf.coef_ = current.coef_.astype(np.float64)
        clf.intercept_ = current.intercept_.astype(np.float64)
        clf.fit(features.transform(x), y, sample_weight=weights)
        new = MLRouter(topics, model=Pipeline([("features", features), ("classifier", clf)]))
        new.corrections_learned = len(known)
        return new

    @staticmethod
    def _train(topics: dict, cards_file: Path, extra: list[tuple[str, str]] | None = None):
        """extra: more (text, topic_id) pairs, e.g. labelled requests from a register."""
        x, y = card_training_set(topics, cards_file)
        for text, tid in extra or []:
            if tid in topics:
                x.append(text)
                y.append(tid)
        features = FeatureUnion([
            ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)),
            ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
        ])
        return make_pipeline(features, LogisticRegression(C=20, max_iter=2000)).fit(x, y)

    def predict(self, text: str, k: int = 3) -> list[tuple[str, float]]:
        # The features must be float32 like the weights: given float64 features, scikit-learn makes a
        # float64 copy of the weights (100 MB) on every call, and a burst of requests ran Render out of memory.
        features, clf = self.model.steps[0][1], self.model.steps[-1][1]
        probs = clf.predict_proba(features.transform([text]).astype(np.float32))[0]
        best = probs.argsort()[::-1][:k]
        return [(self.classes[i], float(probs[i])) for i in best]


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).parent))
    from routing import Router

    MODEL_FILE.unlink(missing_ok=True)
    MLRouter(Router().topics)
    print(f"Saved {MODEL_FILE.name}")
