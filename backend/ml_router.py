"""Part 11: ML classifier v1, TF-IDF + logistic regression over the 305 topics.

Trained at start-up (about a second) on the route cards only: each topic's title, what it handles,
its RMS names, keywords and example requests. It never sees data/dataset/ (the real requests) or
the synthetic test set, so both stay fair tests. Word pairs and character pieces let it cope with
typos and Hinglish spellings the rules engine misses.
"""
import json
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, make_pipeline

ROOT = Path(__file__).resolve().parent.parent
CARDS_FILE = ROOT / "data" / "route_cards" / "route_cards.json"
# Training takes ~30 s, so Render's build step trains once (python backend/ml_router.py) and the
# server loads the saved model. Retrained automatically if the route cards are newer than it.
MODEL_FILE = Path(__file__).with_name("ml_model.joblib")


def training_texts(card: dict, topic) -> list[str]:
    texts = [card.get("title", ""), card.get("handles", ""), f"{topic.category} {topic.sub_category}"]
    texts += card.get("examples", [])
    texts += [" ".join(card.get("keywords", []))]
    return [t for t in texts if t.strip()]


class MLRouter:
    def __init__(self, topics: dict, cards_file: Path = CARDS_FILE, model_file: Path = MODEL_FILE):
        fresh = model_file.exists() and model_file.stat().st_mtime >= cards_file.stat().st_mtime
        self.model = joblib.load(model_file) if fresh else self._train(topics, cards_file)
        if not fresh:
            joblib.dump(self.model, model_file)
        self.classes = list(self.model.classes_)

    @staticmethod
    def _train(topics: dict, cards_file: Path):
        cards = {c["topic_id"]: c for c in json.loads(cards_file.read_text(encoding="utf-8"))}
        x, y = [], []
        for tid, topic in topics.items():
            for text in training_texts(cards.get(tid, {}), topic):
                x.append(text)
                y.append(tid)
        features = FeatureUnion([
            ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)),
            ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
        ])
        return make_pipeline(features, LogisticRegression(C=20, max_iter=2000)).fit(x, y)

    def predict(self, text: str, k: int = 3) -> list[tuple[str, float]]:
        probs = self.model.predict_proba([text])[0]
        best = probs.argsort()[::-1][:k]
        return [(self.classes[i], float(probs[i])) for i in best]


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).parent))
    from routing import Router

    MODEL_FILE.unlink(missing_ok=True)
    MLRouter(Router().topics)
    print(f"Saved {MODEL_FILE.name}")
