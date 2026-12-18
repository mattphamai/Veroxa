"""Qdrant Dual-Vector semantic matchmaking + BM25 RRF + Cross-Encoder Reranking.

Embeds BOTH:
1. `Who I Am` (`entity_type="profile"`, `vector_role="who_i_am"`)
2. `Who I Vibe With` (`entity_type="desired_vibe"`, `vector_role="who_i_vibe_with"`)
into Qdrant (`roxa_vibes` collection, 384-dim cosine) with metadata filtering by
mode (`dating` vs `social`) and `city`.

Replaces swipe decks with a high-signal Daily Slate ranked by:
- Bidirectional cosine similarity: `cos(my_desired, their_actual)` AND `cos(their_desired, my_actual)`
- BM25 + Reciprocal Rank Fusion (RRF) lexical overlap on values & lifestyle tags
- `cross-encoder/ms-marco-MiniLM-L-6-v2` reranking
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Any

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


def bidirectional_harmonic_score(forward_sim: float, reverse_sim: float) -> float:
    """Reward mutual two-way alignment over one-sided attraction."""
    f = max(0.0, min(1.0, forward_sim))
    r = max(0.0, min(1.0, reverse_sim))
    if f <= 1e-6 or r <= 1e-6:
        return round(0.35 * max(f, r), 4)
    harmonic = (2.0 * f * r) / (f + r)
    arithmetic = 0.5 * (f + r)
    return round(0.85 * harmonic + 0.15 * arithmetic, 4)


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


@dataclass
class DualVectorSlateHit:
    user_id: str
    my_desired_to_their_actual: float
    their_desired_to_my_actual: float
    bidirectional_cosine: float
    rrf_score: float
    rerank_score: float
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
        vibe_dna: dict[str, Any] | None = None,
    ) -> str:
        """Build the user's 'Who I Am' semantic vector document."""
        prompt_lines = " ".join(
            f"{p.get('question', '')}: {p.get('answer', '')}"
            for p in (vibe_prompts or [])
        )
        posts_blob = " ".join(recent_posts or [])
        tags_blob = ", ".join(vibe_tags or [])
        dna_blob = ""
        if vibe_dna:
            values = ", ".join(vibe_dna.get("core_values") or [])
            humor = vibe_dna.get("humor_style", "")
            cadence = vibe_dna.get("communication_cadence", "")
            who_am = vibe_dna.get("who_i_am_summary", "")
            excerpts = " ".join(vibe_dna.get("opted_in_excerpts") or [])
            dna_blob = (
                f" {who_am} Values: {values}. Humor: {humor}. "
                f"Cadence: {cadence}. {excerpts}"
            )
        return (
            f"{display_name}. {bio} Interests: {tags_blob}. "
            f"Looking for: {looking_for}. Status: {status_text}. "
            f"{prompt_lines} {posts_blob}{dna_blob}"
        ).strip()

    @staticmethod
    def build_desired_vibe_document(
        *,
        looking_for: str,
        vibe_tags: list[str],
        bio: str = "",
        vibe_dna: dict[str, Any] | None = None,
    ) -> str:
        """Build the user's 'Who I Vibe With' semantic vector document."""
        tags_blob = ", ".join(vibe_tags or [])
        if vibe_dna and vibe_dna.get("who_i_vibe_with_summary"):
            values = ", ".join(vibe_dna.get("core_values") or [])
            cadence = vibe_dna.get("communication_cadence", "")
            humor = vibe_dna.get("humor_style", "")
            return (
                f"{vibe_dna['who_i_vibe_with_summary']} "
                f"Shared values: {values}. Complementary humor: {humor}. "
                f"Communication rhythm: {cadence}. Interests: {tags_blob}. "
                f"Looking for: {looking_for}."
            ).strip()
        return (
            f"Looking for: {looking_for}. Shared interests: {tags_blob}. {bio}"
        ).strip()

    def upsert_profile(
        self,
        *,
        user_id: str,
        city: str,
        current_mode: str,
        vibe_tags: list[str],
        document: str,
        desired_document: str | None = None,
        vibe_dna: dict[str, Any] | None = None,
    ) -> None:
        """Upsert both 'Who I Am' and 'Who I Vibe With' 384-dim vectors into `roxa_vibes`."""
        with start_span(
            "qdrant.upsert_dual_profile",
            {"user_id": user_id},
            settings=self.settings,
        ):
            eff_desired = (desired_document or document).strip()
            vecs = self.embedder.embed([document, eff_desired])
            actual_vec, desired_vec = vecs[0], vecs[1]
            modes = _modes_list(current_mode)
            dna = vibe_dna or {}

            actual_point = qmodels.PointStruct(
                id=_point_uuid("profile", user_id),
                vector=actual_vec,
                payload={
                    "entity_type": "profile",
                    "vector_role": "who_i_am",
                    "user_id": user_id,
                    "city": city,
                    "modes": modes,
                    "vibe_tags": list(vibe_tags),
                    "core_values": list(dna.get("core_values") or []),
                    "communication_cadence": str(
                        dna.get("communication_cadence") or ""
                    ),
                    "humor_style": str(dna.get("humor_style") or ""),
                    "dealbreakers": list(dna.get("dealbreakers") or []),
                    "document": document,
                    "desired_document": eff_desired,
                },
            )
            desired_point = qmodels.PointStruct(
                id=_point_uuid("desired_vibe", user_id),
                vector=desired_vec,
                payload={
                    "entity_type": "desired_vibe",
                    "vector_role": "who_i_vibe_with",
                    "user_id": user_id,
                    "city": city,
                    "modes": modes,
                    "vibe_tags": list(vibe_tags),
                    "document": eff_desired,
                },
            )
            self.client.upsert(
                collection_name=self.collection,
                points=[actual_point, desired_point],
            )

    def pair_similarity(self, doc_a: str, doc_b: str) -> float:
        with start_span("qdrant.pair_similarity", settings=self.settings):
            vecs = self.embedder.embed([doc_a, doc_b])
            return round(_cosine(vecs[0], vecs[1]), 4)

    def _query_actual_profiles(
        self,
        *,
        q_vec: list[float],
        viewer_id: str,
        mode: str,
        city: str | None,
        limit: int,
    ) -> list[Any]:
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
                limit=limit,
                with_payload=True,
            )
            return list(res.points)
        return list(
            self.client.search(
                collection_name=self.collection,
                query_vector=q_vec,
                query_filter=q_filter,
                limit=limit,
                with_payload=True,
            )
        )

    def _retrieve_desired_vectors(
        self, candidate_uids: list[str], payloads_by_uid: dict[str, dict]
    ) -> dict[str, list[float]]:
        """Fetch stored `Who I Vibe With` vectors from Qdrant `roxa_vibes`."""
        point_id_to_uid = {
            _point_uuid("desired_vibe", uid): uid for uid in candidate_uids
        }
        out: dict[str, list[float]] = {}
        try:
            records = self.client.retrieve(
                collection_name=self.collection,
                ids=list(point_id_to_uid.keys()),
                with_vectors=True,
                with_payload=False,
            )
            for rec in records:
                uid = point_id_to_uid.get(str(rec.id))
                vec = rec.vector
                if uid and isinstance(vec, list) and vec:
                    out[uid] = [float(x) for x in vec]
        except Exception:
            pass

        missing = [u for u in candidate_uids if u not in out]
        if missing:
            fallback_docs = [
                str(
                    payloads_by_uid[u].get("desired_document")
                    or payloads_by_uid[u].get("document")
                    or ""
                )
                for u in missing
            ]
            embedded = self.embedder.embed(fallback_docs)
            for u, vec in zip(missing, embedded):
                out[u] = vec
        return out

    def search_profiles(
        self,
        *,
        viewer_id: str,
        query_text: str,
        mode: str = "dating",
        city: str | None = None,
        top_k: int = 12,
    ) -> list[VibeMatchHit]:
        """Search compatible profiles via Qdrant metadata-filtered cosine + BM25 RRF + Cross-Encoder."""
        with start_span(
            "qdrant.search_profiles",
            {"viewer_id": viewer_id, "mode": mode, "city": city or "any"},
            settings=self.settings,
        ) as span:
            q_vec = self.embedder.embed([query_text])[0]
            points = self._query_actual_profiles(
                q_vec=q_vec,
                viewer_id=viewer_id,
                mode=mode,
                city=city,
                limit=max(top_k * 2, 20),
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
            span.set_output(hits=len(hits), reranked=bool(rerank_scores))
            return hits

    def search_bidirectional_slate(
        self,
        *,
        viewer_id: str,
        viewer_actual_doc: str,
        viewer_desired_doc: str,
        viewer_tags: list[str] | None = None,
        viewer_values: list[str] | None = None,
        mode: str = "dating",
        city: str | None = None,
        slate_size: int = 4,
    ) -> list[DualVectorSlateHit]:
        """Rank a small, high-signal Daily Slate by Dual-Vector bidirectional fit + BM25 RRF + Cross-Encoder."""
        with start_span(
            "qdrant.bidirectional_slate",
            {
                "viewer_id": viewer_id,
                "mode": mode,
                "slate_size": slate_size,
            },
            settings=self.settings,
        ) as span:
            my_desired_vec, my_actual_vec = self.embedder.embed(
                [viewer_desired_doc, viewer_actual_doc]
            )
            points = self._query_actual_profiles(
                q_vec=my_desired_vec,
                viewer_id=viewer_id,
                mode=mode,
                city=city,
                limit=max(slate_size * 5, 24),
            )
            if not points:
                span.set_output(hits=0)
                return []

            forward_by_uid: dict[str, float] = {}
            payloads_by_uid: dict[str, dict] = {}
            for pt in points:
                payload = dict(pt.payload or {})
                uid = str(payload.get("user_id", ""))
                if not uid or uid == viewer_id:
                    continue
                forward_by_uid[uid] = max(0.0, float(pt.score))
                payloads_by_uid[uid] = payload

            cand_uids = list(payloads_by_uid.keys())
            desired_vecs = self._retrieve_desired_vectors(
                cand_uids, payloads_by_uid
            )
            reverse_by_uid = {
                uid: _cosine(desired_vecs[uid], my_actual_vec)
                for uid in cand_uids
            }
            bidir_by_uid = {
                uid: bidirectional_harmonic_score(
                    forward_by_uid[uid], reverse_by_uid[uid]
                )
                for uid in cand_uids
            }

            bidir_ranked = sorted(
                cand_uids, key=lambda uid: bidir_by_uid[uid], reverse=True
            )

            # BM25 lexical matching across values + lifestyle tags + actual profile text
            lexical_query = " ".join(
                [
                    viewer_desired_doc,
                    " ".join(viewer_values or []),
                    " ".join(viewer_tags or []),
                ]
            ).strip()
            corpus = [
                " ".join(
                    [
                        str(payloads_by_uid[u].get("document", "")),
                        " ".join(payloads_by_uid[u].get("core_values") or []),
                        " ".join(payloads_by_uid[u].get("vibe_tags") or []),
                    ]
                )
                for u in cand_uids
            ]
            bm25_scores = BM25(corpus).scores(lexical_query)
            bm25_ranked = [
                uid
                for uid, s in sorted(
                    zip(cand_uids, bm25_scores), key=lambda pair: -pair[1]
                )
                if s > 0
            ]
            fused = reciprocal_rank_fusion(bidir_ranked, bm25_ranked)

            pre_ordered = sorted(
                cand_uids,
                key=lambda u: (bidir_by_uid[u], fused.get(u, 0.0)),
                reverse=True,
            )

            rerank_scores: dict[str, float] = {}
            if (
                self.settings.rerank_enabled
                and self.reranker is not None
                and pre_ordered
            ):
                pool = pre_ordered[: max(slate_size * 3, 12)]
                pool_docs = [
                    str(payloads_by_uid[u].get("document", "")) for u in pool
                ]
                ce_raw = self.reranker.score(viewer_desired_doc, pool_docs)
                max_ce = max((abs(x) for x in ce_raw), default=1.0) or 1.0
                for u, ce in zip(pool, ce_raw):
                    rerank_scores[u] = ce
                # Joint ranking: bidirectional mutual fit + normalized cross-encoder + RRF
                pre_ordered = sorted(
                    pool,
                    key=lambda u: (
                        round(
                            0.65 * bidir_by_uid[u]
                            + 0.25 * (rerank_scores.get(u, 0.0) / max_ce)
                            + 0.10 * (fused.get(u, 0.0) * 30.0),
                            5,
                        ),
                        bidir_by_uid[u],
                    ),
                    reverse=True,
                )

            selected = pre_ordered[:slate_size]
            hits = [
                DualVectorSlateHit(
                    user_id=uid,
                    my_desired_to_their_actual=round(forward_by_uid[uid], 4),
                    their_desired_to_my_actual=round(reverse_by_uid[uid], 4),
                    bidirectional_cosine=bidir_by_uid[uid],
                    rrf_score=round(fused.get(uid, 0.0), 5),
                    rerank_score=round(rerank_scores.get(uid, 0.0), 5),
                    payload=payloads_by_uid[uid],
                )
                for uid in selected
            ]
            span.set_output(hits=len(hits), reranked=bool(rerank_scores))
            return hits
