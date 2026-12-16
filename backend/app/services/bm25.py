"""BM25 + Reciprocal Rank Fusion (RRF) lexical scorer.

Adapted directly from legacy Roxa `app/retrieval/search.py` to combine Qdrant
dense vector matchmaking with crisp exact-keyword matching for niche interests
("KBBQ", "bouldering", "vinyl", "house music", "ceramics").
"""
from __future__ import annotations

import math

from app.services.embeddings import tokenize

RRF_K = 60


class BM25:
    """Compact BM25 scorer over a corpus of profile/post texts."""

    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.doc_tokens = [tokenize(d) for d in documents]
        self.doc_len = [len(t) for t in self.doc_tokens]
        self.avg_len = (sum(self.doc_len) / len(self.doc_len)) if documents else 0.0
        self._idf: dict[str, float] = {}
        n = len(documents)
        df: dict[str, int] = {}
        for tokens in self.doc_tokens:
            for token in set(tokens):
                df[token] = df.get(token, 0) + 1
        for token, freq in df.items():
            self._idf[token] = math.log(1 + (n - freq + 0.5) / (freq + 0.5))

    def scores(self, query: str) -> list[float]:
        query_tokens = tokenize(query)
        out: list[float] = []
        for tokens, length in zip(self.doc_tokens, self.doc_len):
            if not tokens:
                out.append(0.0)
                continue
            tf: dict[str, int] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            score = 0.0
            for qt in query_tokens:
                if qt not in tf:
                    continue
                freq = tf[qt]
                denom = freq + self.k1 * (
                    1 - self.b + self.b * length / max(self.avg_len, 1e-9)
                )
                score += self._idf.get(qt, 0.0) * (freq * (self.k1 + 1)) / denom
            out.append(score)
        return out


def reciprocal_rank_fusion(
    vector_ids: list[str], keyword_ids: list[str], k: int = RRF_K
) -> dict[str, float]:
    """Fuse dense vector rankings and BM25 keyword rankings into unified RRF scores."""
    fused: dict[str, float] = {}
    for rank, item_id in enumerate(vector_ids, start=1):
        fused[item_id] = fused.get(item_id, 0.0) + 1.0 / (k + rank)
    for rank, item_id in enumerate(keyword_ids, start=1):
        fused[item_id] = fused.get(item_id, 0.0) + 1.0 / (k + rank)
    return fused
