from __future__ import annotations
import threading
import structlog

from app.config import settings

logger = structlog.get_logger()


class RerankerService:
    def __init__(self, model_name: str | None = None, device: str | None = None):
        self._model_name = model_name or settings.reranker_model
        self._device = device or settings.reranker_device
        self._model = None
        self._lock = threading.Lock()

    def _get_model(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import CrossEncoder
                    logger.info("reranker.loading", model=self._model_name)
                    self._model = CrossEncoder(self._model_name, device=self._device)
                    logger.info("reranker.ready")
        return self._model

    def rerank(self, query: str, chunks: list[dict], top_n: int | None = None) -> list[dict]:
        if not chunks:
            return []
        top_n = top_n or settings.reranker_top_n
        model = self._get_model()
        pairs = [(query, c.get("content", "")) for c in chunks]
        try:
            scores = model.predict(pairs, batch_size=settings.reranker_batch_size)
        except Exception as e:
            logger.error("reranker.failed", error=str(e))
            # Fallback: return top_n by original similarity score
            sorted_chunks = sorted(chunks, key=lambda c: c.get("similarity_score", 0), reverse=True)
            return sorted_chunks[:top_n]

        scored = [(float(s), c) for s, c in zip(scores, chunks)]
        scored.sort(key=lambda x: x[0], reverse=True)
        result = []
        for score, chunk in scored[:top_n]:
            c = chunk.copy()
            c["rerank_score"] = score
            result.append(c)
        return result