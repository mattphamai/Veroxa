"""Cross-encoder reranking (configurable via RERANK_ENABLED and RERANK_MODEL in .env).

Adapted from legacy Roxa `app/retrieval/rerank.py` with a deterministic offline
`FakeCrossEncoderReranker` for fast unit tests / CI so importing or testing the
backend never downloads model weights unexpectedly.
"""
from __future__ import annotations

from typing import Protocol

from app.services.embeddings import _STOPWORDS, _normalize, tokenize


class Reranker(Protocol):
    model_name: str

    def score(self, query: str, texts: list[str]) -> list[float]:
        ...


class CrossEncoderReranker:
    """Hugging Face sentence-transformers CrossEncoder (lazy-loaded on first call)."""

    def __init__(
        self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    ) -> None:
        self.model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name)
        return self._model

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        model = self._load()
        pairs = [(query, t) for t in texts]
        scores = model.predict(pairs)
        return [float(s) for s in scores]


class FakeCrossEncoderReranker:
    """Deterministic lexical-overlap cross-scorer for offline tests and CI."""

    def __init__(self, model_name: str = "fake-cross-encoder") -> None:
        self.model_name = model_name

    def score(self, query: str, texts: list[str]) -> list[float]:
        q_tokens = {_normalize(t) for t in tokenize(query) if t not in _STOPWORDS}
        if not q_tokens:
            return [0.0 for _ in texts]
        scores: list[float] = []
        for text in texts:
            d_tokens = [_normalize(t) for t in tokenize(text) if t not in _STOPWORDS]
            if not d_tokens:
                scores.append(0.0)
                continue
            overlap = len(q_tokens & set(d_tokens))
            # Joint density bonus rewards focused documents sharing multiple query hooks
            density = overlap / max(4.0, len(d_tokens) ** 0.5)
            scores.append(round(overlap + density, 5))
        return scores


def get_reranker(settings, *, fake: bool | None = None) -> Reranker:
    use_fake = settings.use_fake_embeddings if fake is None else fake
    if use_fake:
        return FakeCrossEncoderReranker()
    return CrossEncoderReranker(settings.rerank_model)
