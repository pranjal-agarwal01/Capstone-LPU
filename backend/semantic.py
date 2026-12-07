"""Part 12: semantic matcher v2, sentence embeddings over the route cards.

A request and every route card text (title, what it handles, RMS names, example requests) are
turned into 384-number vectors by a small sentence-embedding model (BAAI/bge-small-en-v1.5,
quantised ONNX, 67 MB). A topic's score is how close the request is to its two closest card texts.
This catches requests worded unlike any keyword ("cannot breathe in my room, the AC smells of
burning") and requests mixing two issues, where TF-IDF and keywords fall short.

Chosen on the dev half of the synthetic test set (scratch experiments, Part 12):
- bge-small-en-v1.5 beat all-MiniLM-L6-v2 and the static potion models, and the "multilingual"
  paraphrase-MiniLM was worst on Hinglish (6 of 14): it learned Hindi in Devanagari, not "paani
  nahi aa raha". The ML classifier's character pieces already handle Hinglish.
- Blended into the ML classifier at 20% (BLEND_WEIGHT), with a softmax temperature of 0.05.

The model runs on onnxruntime directly with its memory arena off, which keeps it at about 100 MB
(through fastembed it took 230 MB), so the whole app fits Render's free 512 MB.

Off when SEMANTIC_MATCHER=off, or when the model cannot be downloaded: the app then runs on
rules + ML as before. Build once with:  python backend/semantic.py
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CARDS_FILE = ROOT / "data" / "route_cards" / "route_cards.json"
MODEL_REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"
MODEL_DIR = Path(__file__).with_name("models") / "bge-small-en-v1.5"
VECTORS_FILE = Path(__file__).with_name("semantic_cards.npz")
MODEL_FILES = ("model_optimized.onnx", "tokenizer.json", "config.json", "special_tokens_map.json", "tokenizer_config.json")

BLEND_WEIGHT = 0.2     # share of the semantic matcher in the ML + semantic blend (dev half: 89% -> 92%)
TEMPERATURE = 0.05     # softmax temperature that turns similarities into probabilities
CANDIDATES = 6         # topics the softmax is taken over
MAX_TOKENS = 256


def enabled() -> bool:
    return os.environ.get("SEMANTIC_MATCHER", "on").strip().lower() not in ("off", "0", "false", "no")


def download(model_dir: Path = MODEL_DIR) -> Path:
    """Fetch the model files once (about 70 MB) into backend/models/, which git ignores."""
    if all((model_dir / f).exists() for f in MODEL_FILES[:2]):
        return model_dir
    from huggingface_hub import hf_hub_download

    model_dir.mkdir(parents=True, exist_ok=True)
    for name in MODEL_FILES:
        try:
            hf_hub_download(MODEL_REPO, name, local_dir=model_dir)
        except Exception:
            if name in MODEL_FILES[:2]:
                raise  # the model and its tokenizer are required; the rest are optional
    return model_dir


class Embedder:
    """bge-small: CLS-token vector, normalised to length 1."""

    def __init__(self, model_dir: Path = MODEL_DIR, threads: int = 1):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        so = ort.SessionOptions()
        so.enable_cpu_mem_arena = False   # the arena alone held ~130 MB
        so.enable_mem_pattern = False
        so.intra_op_num_threads = threads
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self.session = ort.InferenceSession(str(model_dir / "model_optimized.onnx"), so,
                                            providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(MAX_TOKENS)
        # One request at a time through the model. Each run is a few milliseconds, but runs in
        # parallel each hold their own working memory: 48 at once took the server from 290 MB
        # to over 900 MB, past Render's 512 MB, and it was restarted.
        self.lock = threading.Lock()

    def embed(self, texts: list[str], batch: int = 32) -> np.ndarray:
        out = []
        for i in range(0, len(texts), batch):
            enc = self.tokenizer.encode_batch(texts[i:i + batch])
            width = max(len(e.ids) for e in enc)
            ids = np.array([e.ids + [0] * (width - len(e.ids)) for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask + [0] * (width - len(e.ids)) for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            with self.lock:
                vec = self.session.run(None, feed)[0][:, 0]
            out.append(vec / np.linalg.norm(vec, axis=1, keepdims=True))
        return np.vstack(out).astype(np.float32) if out else np.zeros((0, 384), dtype=np.float32)


def card_texts(topics: dict, cards_file: Path = CARDS_FILE) -> tuple[list[str], list[str]]:
    from ml_router import card_training_set  # the same texts the ML classifier learns from
    return card_training_set(topics, cards_file)


class SemanticMatcher:
    label = "semantic v2 (bge-small)"

    def __init__(self, topics: dict, embedder, vectors: np.ndarray, labels: list[str]):
        self.embedder = embedder
        self.vectors = vectors
        self.topic_ids = sorted(set(labels))
        lab = np.array(labels)
        self.rows = {tid: np.where(lab == tid)[0] for tid in self.topic_ids}

    def scores(self, text: str) -> dict[str, float]:
        """Topic -> similarity: the mean of its two closest card texts (one when it has one)."""
        sims = self.vectors @ self.embedder.embed([text])[0]
        out = {}
        for tid, rows in self.rows.items():
            s = np.sort(sims[rows])
            out[tid] = float(s[-2:].mean())
        return out

    def predict(self, text: str, k: int = CANDIDATES) -> list[tuple[str, float]]:
        """[(topic, probability)], best first: a softmax over the closest topics."""
        s = self.scores(text)
        top = sorted(s, key=s.get, reverse=True)[:max(k, CANDIDATES)]
        v = np.array([s[t] for t in top]) / TEMPERATURE
        p = np.exp(v - v.max())
        p /= p.sum()
        return list(zip(top, (float(x) for x in p)))[:k]


def build(topics: dict, model_dir: Path = MODEL_DIR, vectors_file: Path = VECTORS_FILE,
          cards_file: Path = CARDS_FILE) -> SemanticMatcher:
    """Load the model and the card vectors, embedding the cards when they are missing or stale."""
    download(model_dir)
    texts, labels = card_texts(topics, cards_file)
    fresh = vectors_file.exists() and vectors_file.stat().st_mtime >= cards_file.stat().st_mtime
    if fresh:
        saved = np.load(vectors_file, allow_pickle=False)
        if list(saved["labels"]) == labels:
            return SemanticMatcher(topics, Embedder(model_dir), saved["vectors"], labels)
    # Embedding 2,440 card texts takes a minute or two; use every core for it, then one for requests.
    vectors = Embedder(model_dir, threads=os.cpu_count() or 1).embed(texts)
    np.savez_compressed(vectors_file, vectors=vectors, labels=np.array(labels))
    return SemanticMatcher(topics, Embedder(model_dir), vectors, labels)


def load(topics: dict) -> SemanticMatcher | None:
    """The matcher, or None when it is switched off or the model is not available."""
    if not enabled():
        return None
    try:
        return build(topics)
    except Exception as e:  # no network for the download, no onnxruntime: run without it
        print(f"Semantic matcher off: {type(e).__name__}: {e}")
        return None


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).parent))
    from routing import Router

    if not enabled():
        print("SEMANTIC_MATCHER is off: nothing to build.")
        sys.exit(0)
    VECTORS_FILE.unlink(missing_ok=True)
    try:
        m = build(Router().topics)
    except Exception as e:  # a failed download must not fail a deploy: the app runs without it
        print(f"WARNING: semantic matcher not built ({type(e).__name__}: {e}). The app will run on rules + ML.")
        sys.exit(0)
    print(f"Saved {VECTORS_FILE.name}: {m.vectors.shape[0]} card texts, model in {MODEL_DIR.relative_to(ROOT)}")
    print(json.dumps(m.predict("cannot attend online class, internet in room keeps dropping", 3)))
