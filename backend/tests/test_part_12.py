"""Tests for Part 12, the semantic matcher. Run from the backend folder: python -m pytest -q

Most tests use a tiny fake embedder (word counts), so they need no model download. The last one
uses the real model, and is skipped until `python backend/semantic.py` has fetched it.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
import evaluation  # noqa: E402
import semantic  # noqa: E402
from engines import combine  # noqa: E402

TIMETABLE = "aai/academics/academics-concerns/time-table"
FAN = "mec/maintenance-electrical/electricity/fan-problem"


class WordCounts:
    """Stand-in for the model: a hashed bag of words, normalised like the real vectors."""

    def embed(self, texts, batch=32):
        out = np.zeros((len(texts), 256), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in re.findall(r"[a-z]+", t.lower()):
                out[i, hash(w) % 256] += 1
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


@pytest.fixture(scope="module")
def fake():
    topics = app_module.router.topics
    texts, labels = semantic.card_texts(topics)
    emb = WordCounts()
    return semantic.SemanticMatcher(topics, emb, emb.embed(texts), labels)


def test_switch(monkeypatch):
    monkeypatch.setenv("SEMANTIC_MATCHER", "off")
    assert not semantic.enabled() and semantic.load(app_module.router.topics) is None
    monkeypatch.setenv("SEMANTIC_MATCHER", "on")
    assert semantic.enabled()


def test_predict_gives_probabilities_over_real_topics(fake):
    out = fake.predict("ceiling fan in my room is not working, it makes noise", 3)
    assert len(out) == 3 and all(tid in app_module.router.topics for tid, _ in out)
    probs = [p for _, p in out]
    assert probs == sorted(probs, reverse=True) and 0 < sum(probs) <= 1.0001


def test_blend_keeps_the_answer_format_and_respects_excluded_desks(fake):
    text = "timetable shows two classes at the same time"
    plain = combine(app_module.router, app_module.ml, text, 3)
    blended = combine(app_module.router, app_module.ml, text, 3, semantic=fake)
    assert len(blended) == 3 and all(0 <= conf <= 0.99 for _, conf, _ in blended)
    assert TIMETABLE in [t.topic_id for t, _, _ in plain + blended]
    desk = app_module.router._desks(app_module.router.topics[TIMETABLE])[0]
    excluded = combine(app_module.router, app_module.ml, text, 6, {desk}, semantic=fake)
    assert all(desk not in app_module.router._desks(t) for t, _, _ in excluded)


def test_evaluation_reports_the_semantic_engine(fake):
    cases = evaluation.synthetic_test_cases()[:3]
    real = [{**c, "student_pick": None} for c in cases]
    rep = evaluation.replay(app_module.router, app_module.ml, cases, real, semantic=fake)
    assert rep["semantic"] is True
    for engine in ("rules", "ml", "semantic", "combined"):
        assert 0 <= rep["synthetic_test"][engine]["top1"] <= rep["synthetic_test"][engine]["top3"] <= 1


def test_vectors_are_cached_and_rebuilt_when_stale(tmp_path, monkeypatch):
    topics = app_module.router.topics
    monkeypatch.setattr(semantic, "download", lambda model_dir=None: model_dir)
    monkeypatch.setattr(semantic, "Embedder", lambda model_dir, threads=1: WordCounts())
    vectors = tmp_path / "cards.npz"
    first = semantic.build(topics, tmp_path, vectors)
    assert vectors.exists() and first.vectors.shape[0] == len(semantic.card_texts(topics)[0])
    calls = []
    monkeypatch.setattr(semantic, "Embedder", lambda model_dir, threads=1: calls.append(threads) or WordCounts())
    semantic.build(topics, tmp_path, vectors)
    assert calls == [1]  # loaded from the cache: only the one-thread embedder for requests was made


@pytest.mark.skipif(not (semantic.MODEL_DIR / "model_optimized.onnx").exists() or not semantic.VECTORS_FILE.exists(),
                    reason="run python backend/semantic.py first to fetch the model")
def test_real_model_understands_new_wording():
    m = semantic.build(app_module.router.topics)
    v = m.embedder.embed(["the fan in my room is broken", "ceiling fan not working", "fee refund status"])
    assert v.shape == (3, 384) and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-4)
    assert v[0] @ v[1] > v[0] @ v[2]  # similar meaning, closer vectors
    top = [tid for tid, _ in m.predict("my room's ceiling fan stopped spinning last night", 3)]
    assert FAN in top


def test_ml_predict_does_not_copy_the_weights():
    # Regression: float32 weights with float64 features made scikit-learn copy all 305 x 42k weights
    # (100 MB) on every call, and a burst of typing ran the Render service out of memory (502).
    import tracemalloc

    ml = app_module.ml
    ml.predict("warm up")
    tracemalloc.start()
    try:
        best = ml.predict("i have submitted the fee on time but fine is applicable")[0][0]
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 5 * 2**20, f"one prediction used {peak / 2**20:.0f} MB"
    assert best.startswith("aai/fee-and-accounts/")


def test_meta_reports_server_status(client):
    server = client.get("/api/meta").json()["server"]
    assert set(server) == {"commit", "started_at", "uptime_s", "memory_mb", "peak_memory_mb"}
    assert server["uptime_s"] >= 0
