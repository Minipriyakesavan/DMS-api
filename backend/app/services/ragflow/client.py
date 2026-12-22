from __future__ import annotations
import structlog

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.config import settings
from app.core.exceptions import RAGFlowError

logger = structlog.get_logger()


class RAGFlowClient:
    def __init__(self, base_url: str, api_key: str):
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=settings.ragflow_request_timeout,
        )

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(min=1, max=5))
    async def _request(self, method: str, path: str, **kwargs) -> dict:
        try:
            resp = await self._client.request(method, path, **kwargs)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            logger.error("ragflow.http_error", status=e.response.status_code, path=path)
            raise RAGFlowError(f"RAGFlow API error {e.response.status_code}: {e.response.text}") from e
        except httpx.RequestError as e:
            raise RAGFlowError(f"RAGFlow connection error: {e}") from e

    # ── Dataset (Knowledge Base) ────────────────────────────────────
    async def create_dataset(self, name: str, description: str = "", language: str = "English") -> dict:
        return await self._request("POST", "/api/v1/datasets", json={
            "name": name, "description": description, "language": language,
            "chunk_method": "naive", "embedding_model": "BAAI/bge-large-en-v1.5",
        })

    async def get_dataset(self, dataset_id: str) -> dict:
        return await self._request("GET", f"/api/v1/datasets/{dataset_id}")

    async def list_datasets(self) -> list[dict]:
        result = await self._request("GET", "/api/v1/datasets")
        return result.get("data", [])

    async def delete_dataset(self, dataset_id: str) -> bool:
        try:
            await self._request("DELETE", f"/api/v1/datasets", json={"ids": [dataset_id]})
            return True
        except RAGFlowError:
            return False

    # ── Documents ────────────────────────────────────────────────────
    async def upload_document(self, dataset_id: str, file_bytes: bytes, filename: str, content_type: str) -> dict:
        client = httpx.AsyncClient(
            base_url=str(self._client.base_url),
            headers={"Authorization": self._client.headers["Authorization"]},
            timeout=120.0,
        )
        try:
            resp = await client.post(
                f"/api/v1/datasets/{dataset_id}/documents",
                files={"file": (filename, file_bytes, content_type)},
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise RAGFlowError(f"RAGFlow upload failed: {e}") from e
        finally:
            await client.aclose()

    async def parse_documents(self, dataset_id: str, document_ids: list[str]) -> dict:
        return await self._request(
            "POST", f"/api/v1/datasets/{dataset_id}/chunks",
            json={"document_ids": document_ids}
        )

    async def get_document_status(self, dataset_id: str, document_id: str) -> dict:
        return await self._request("GET", f"/api/v1/datasets/{dataset_id}/documents", params={"id": document_id})

    async def delete_document(self, dataset_id: str, document_id: str) -> bool:
        try:
            await self._request(
                "DELETE", f"/api/v1/datasets/{dataset_id}/documents",
                json={"ids": [document_id]}
            )
            return True
        except RAGFlowError:
            return False

    # ── Retrieval ────────────────────────────────────────────────────
    async def retrieve(
        self,
        dataset_ids: list[str],
        question: str,
        top_k: int = 20,
        similarity_threshold: float | None = None,
        vector_similarity_weight: float = 0.3,
        keyword_similarity_weight: float = 0.7,
        rerank_id: str | None = None,
        filters: dict | None = None,
    ) -> dict:
        body: dict = {
            "question": question,
            "dataset_ids": dataset_ids,
            "top_k": top_k,
            "similarity_threshold": similarity_threshold if similarity_threshold is not None else settings.ragflow_similarity_threshold,
            "vector_similarity_weight": vector_similarity_weight,
            "keyword_similarity_weight": keyword_similarity_weight,
        }
        if rerank_id:
            body["rerank_id"] = rerank_id
        if filters:
            body["filters"] = filters
        return await self._request("POST", "/api/v1/retrieval", json=body)

    async def close(self) -> None:
        await self._client.aclose()