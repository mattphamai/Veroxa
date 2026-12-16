"""Qdrant semantic vector matchmaking + BM25 Reciprocal Rank Fusion (RRF) service.

Embeds user bios, vibe prompt answers, tags, and local hangout posts into Qdrant
(`roxa_vibes` collection, 384-dim cosine) with metadata filtering by mode
(`social` vs `dating`) and `city`, fused with BM25 lexical matching.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.core.config import Settings
from app.core.logging_config import get_logger
from app.core.tracing import start_span
from app.services.bm25 import BM25, reciprocal_rank_fusion
from app.services.embeddings import Embedder
from app.services.rerank import Reranker, get_reranker

log = get_logger(__name__)


def _point_uuid(entity_type: str, entity_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"roxa:{entity_type}:{entity_id}"))


def _modes_list(current_mode: str) -> list[str]:
    mode = (current_mode or "both").lower()
    if mode == "both":
        return ["social", "dating"]
    return [mode]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def calibrate_vibe_score(raw_cosine: float, shared_tag_count: int = 0) -> int:
    """Map raw cosine similarity + shared tags to an intuitive 62..99% vibe score."""
    clamped = max(0.0, min(1.0, raw_cosine))
    base = 64.0 + (clamped * 28.0) + min(7.0, shared_tag_count * 2.2)
    return int(round(max(60.0, min(99.0, base))))


@dataclass
class VibeMatchHit:
    user_id: str
    vector_score: float
    rrf_score: float
    payload: dict


class QdrantVibeService:
    def __init__(
        self,
        settings: Settings,
        embedder: Embedder,
        reranker: Reranker | None = None,
    ) -> None:
        self.settings = settings
        self.embedder = embedder
        self.reranker = reranker or (
            get_reranker(settings) if settings.rerank_enabled else None
        )
        self.collection = settings.qdrant_collection
        self.is_in_memory = False
        self.client = self._connect()
        self._ensure_collection()

    def _connect(self) -> QdrantClient:
        url = (self.settings.qdrant_url or "").strip()
        if not url or url == ":memory:":
            self.is_in_memory = True
            return QdrantClient(":memory:")
        try:
            client = QdrantClient(
                url=url, timeout=1.5, check_compatibility=False
            )
            client.get_collections()
            log.info("Connected to Qdrant (%s)", url)
            return client
        except Exception as exc:
            log.warning(
                "Qdrant at %s unreachable (%s) — using embedded QdrantClient(':memory:').",
                url,
                exc,
            )
            self.is_in_memory = True
            return QdrantClient(":memory:")

    def _ensure_collection(self) -> None:
        existing = {c.name for c in self.client.get_collections().collections}
        if self.collection not in existing:
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=qmodels.VectorParams(
                    size=self.embedder.dim,
                    distance=qmodels.Distance.COSINE,
                ),
            )

    @staticmethod
    def build_profile_document(
        *,
        display_name: str,
        bio: str,
        vibe_tags: list[str],
        vibe_prompts: list[dict],
        looking_for: str,
        status_text: str = "",
        recent_posts: list[str] | None = None,
    ) -> str:
        prompt_lines = " ".join(
            f"{p.get('question', '')}: {p.get('answer', '')}"
            for p in (vibe_prompts or [])
        )
        posts_blob = " ".join(recent_posts or [])
        tags_blob = ", ".join(vibe_tags or [])
        return (
            f"{display_name}. {bio} Interests: {tags_blob}. "
            f"Looking for: {looking_for}. Status: {status_text}. "
            f"{prompt_lines} {posts_blob}"
        ).strip()

    def upsert_profile(
        self,
        *,
        user_id: str,
        city: str,
        current_mode: str,
        vibe_tags: list[str],
        document: str,
    ) -> None:
        with start_span(
            "qdrant.upsert_profile", {"user_id": user_id}, settings=self.settings
        ):
            vec = self.embedder.embed([document])[0]
            point = qmodels.PointStruct(
                id=_point_uuid("profile", user_id),
                vector=vec,
                payload={
                    "entity_type": "profile",
                    "user_id": user_id,
                    "city": city,
                    "modes": _modes_list(current_mode),
                    "vibe_tags": list(vibe_tags),
                    "document": document,
                },
            )
            self.client.upsert(collection_name=self.collection, points=[point])

    def pair_similarity(self, doc_a: str, doc_b: str) -> float:
        with start_span("qdrant.pair_similarity", settings=self.settings):
            vecs = self.embedder.embed([doc_a, doc_b])
            return round(_cosine(vecs[0], vecs[1]), 4)

    def search_profiles(
        self,
        *,
        viewer_id: str,
        query_text: str,
        mode: str = "dating",
        city: str | None = None,
        top_k: int = 12,
    ) -> list[VibeMatchHit]:
        """Search compatible profiles via Qdrant metadata-filtered cosine + BM25 RRF."""
        with start_span(
            "qdrant.search_profiles",
            {"viewer_id": viewer_id, "mode": mode, "city": city or "any"},
            settings=self.settings,
        ) as span:
            q_vec = self.embedder.embed([query_text])[0]
            must_conditions: list[qmodels.Condition] = [
                qmodels.FieldCondition(
                    key="entity_type", match=qmodels.MatchValue(value="profile")
                ),
                qmodels.FieldCondition(
                    key="modes", match=qmodels.MatchValue(value=mode.lower())
                ),
            ]
            if city:
                must_conditions.append(
                    qmodels.FieldCondition(
                        key="city", match=qmodels.MatchValue(value=city)
                    )
                )
            must_not_conditions: list[qmodels.Condition] = [
                qmodels.FieldCondition(
                    key="user_id", match=qmodels.MatchValue(value=viewer_id)
                )
            ]
            q_filter = qmodels.Filter(
                must=must_conditions, must_not=must_not_conditions
            )

            if hasattr(self.client, "query_points"):
                res = self.client.query_points(
                    collection_name=self.collection,
                    query=q_vec,
                    query_filter=q_filter,
                    limit=max(top_k * 2, 20),
                    with_payload=True,
                )
                points = res.points
            else:
                points = self.client.search(
                    collection_name=self.collection,
                    query_vector=q_vec,
                    query_filter=q_filter,
                    limit=max(top_k * 2, 20),
                    with_payload=True,
                )

            if not points:
                span.set_output(hits=0)
                return []

            vector_ids: list[str] = []
            docs: list[str] = []
            by_uid: dict[str, tuple[float, dict]] = {}
            for pt in points:
                payload = dict(pt.payload or {})
                uid = str(payload.get("user_id", ""))
                if not uid or uid == viewer_id:
                    continue
                vector_ids.append(uid)
                docs.append(str(payload.get("document", "")))
                by_uid[uid] = (float(pt.score), payload)

            # Hybrid BM25 + Qdrant Reciprocal Rank Fusion
            bm25_scores = BM25(docs).scores(query_text)
            bm25_ranked = [
                uid
                for uid, s in sorted(
                    zip(vector_ids, bm25_scores), key=lambda pair: -pair[1]
                )
                if s > 0
            ]
            fused = reciprocal_rank_fusion(vector_ids, bm25_ranked)

            ordered = sorted(
                by_uid.keys(),
                key=lambda uid: (fused.get(uid, 0.0), by_uid[uid][0]),
                reverse=True,
            )

            # Optional Hugging Face Cross-Encoder reranking over top fused candidates
            rerank_scores: dict[str, float] = {}
            if self.settings.rerank_enabled and self.reranker is not None and ordered:
                candidates_to_rerank = ordered[: max(top_k * 2, 12)]
                candidate_docs = [
                    str(by_uid[uid][1].get("document", ""))
                    for uid in candidates_to_rerank
                ]
                with start_span(
                    "qdrant.rerank",
                    {
                        "model": self.reranker.model_name,
                        "candidates": len(candidates_to_rerank),
                    },
                    settings=self.settings,
                ):
                    ce_scores = self.reranker.score(query_text, candidate_docs)
                    for uid, ce in zip(candidates_to_rerank, ce_scores):
                        rerank_scores[uid] = ce
                ordered = sorted(
                    candidates_to_rerank,
                    key=lambda uid: (
                        rerank_scores.get(uid, 0.0),
                        fused.get(uid, 0.0),
                        by_uid[uid][0],
                    ),
                    reverse=True,
                )

            ordered = ordered[:top_k]

            hits = [
                VibeMatchHit(
                    user_id=uid,
                    vector_score=round(max(0.0, by_uid[uid][0]), 4),
                    rrf_score=round(
                        rerank_scores.get(uid, fused.get(uid, 0.0)), 5
                    ),
                    payload=by_uid[uid][1],
                )
                for uid in ordered
            ]
            span.set_output(
                hits=len(hits), reranked=bool(rerank_scores)
            )
            return hits
