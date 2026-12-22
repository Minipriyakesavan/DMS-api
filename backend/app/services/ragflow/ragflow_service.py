from __future__ import annotations
import asyncio
import structlog

from app.core.exceptions import RAGFlowError
from app.repositories.document_repository import CollectionRepository, DocumentRepository
from app.services.ragflow.client import RAGFlowClient

logger = structlog.get_logger()


class RAGFlowService:
    def __init__(
        self,
        client: RAGFlowClient,
        doc_repo: DocumentRepository,
        collection_repo: CollectionRepository,
    ):
        self.client = client
        self.doc_repo = doc_repo
        self.collection_repo = collection_repo

    async def ensure_collection_dataset(self, collection_id: str, collection_name: str) -> str:
        collection = await self.collection_repo.get(collection_id)
        if collection and collection.ragflow_dataset_id:
            return collection.ragflow_dataset_id

        datasets = await self.client.list_datasets()
        existing = next((d for d in datasets if d.get("name") == collection_name), None)
        if existing:
            dataset_id = existing["id"]
        else:
            result = await self.client.create_dataset(
                name=collection_name,
                description=f"Dataset for DMS collection: {collection_name}",
            )
            dataset_id = result.get("data", {}).get("id") or result.get("id")

        if collection:
            collection.ragflow_dataset_id = dataset_id
        logger.info("ragflow.dataset_ready", collection_id=collection_id, dataset_id=dataset_id)
        return dataset_id

    async def index_document(
        self,
        document_id: str,
        collection_id: str,
        collection_name: str,
        file_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> str:
        dataset_id = await self.ensure_collection_dataset(collection_id, collection_name)

        result = await self.client.upload_document(dataset_id, file_bytes, filename, content_type)
        ragflow_doc_id = (result.get("data", [{}])[0] if isinstance(result.get("data"), list) else result.get("data", {})).get("id", "")

        if ragflow_doc_id:
            await self.client.parse_documents(dataset_id, [ragflow_doc_id])
            await self._wait_for_parsing(dataset_id, ragflow_doc_id)

        doc = await self.doc_repo.get(document_id)
        if doc:
            doc.ragflow_document_id = ragflow_doc_id
        logger.info("ragflow.indexed", document_id=document_id, ragflow_doc_id=ragflow_doc_id)
        return ragflow_doc_id

    async def _wait_for_parsing(self, dataset_id: str, document_id: str, max_wait: int = 600) -> None:
        elapsed = 0
        while elapsed < max_wait:
            await asyncio.sleep(10)
            elapsed += 10
            try:
                status_resp = await self.client.get_document_status(dataset_id, document_id)
                docs = status_resp.get("data", {}).get("docs", [])
                if docs:
                    run = docs[0].get("run")
                    if run == "DONE":
                        return
                    elif run == "FAIL":
                        raise RAGFlowError("RAGFlow parsing failed")
            except RAGFlowError:
                pass
        logger.warning("ragflow.parse_timeout", document_id=document_id)

    async def delete_document(self, document_id: str, collection_id: str) -> bool:
        doc = await self.doc_repo.get(document_id)
        if not doc or not doc.ragflow_document_id:
            return False
        collection = await self.collection_repo.get(collection_id)
        if not collection or not collection.ragflow_dataset_id:
            return False
        return await self.client.delete_document(collection.ragflow_dataset_id, doc.ragflow_document_id)

    async def retrieve_chunks(
        self,
        query: str,
        dataset_ids: list[str],
        top_k: int = 100,
        filters: dict | None = None,
    ) -> list[dict]:
        if not dataset_ids:
            return []
        try:
            result = await self.client.retrieve(
                dataset_ids=dataset_ids, question=query, top_k=top_k, filters=filters
            )
            chunks = result.get("data", {}).get("chunks", [])
            id_cache: dict[str, tuple[str, str]] = {}
            output = []
            for c in chunks:
                rf_doc_id = c.get("document_id", "")
                cached = id_cache.get(rf_doc_id)
                if cached is None and rf_doc_id:
                    real_doc = await self.doc_repo.get_by_ragflow_id(rf_doc_id)
                    real_doc_id = real_doc.id if real_doc else ""
                    real_path = real_doc.storage_path if real_doc else ""
                    id_cache[rf_doc_id] = (real_doc_id, real_path)
                    cached = (real_doc_id, real_path)
                real_doc_id, real_path = cached or ("", "")
                output.append({
                    "chunk_id": c.get("chunk_id", c.get("id", "")),
                    "content": c.get("content", c.get("content_with_weight", "")),
                    "document_id": real_doc_id or rf_doc_id,
                    "document_name": c.get("document_keyword", c.get("document_name", "")),
                    "storage_path": real_path,
                    "page_number": c.get("positions", [None])[0] if c.get("positions") else None,
                    "dataset_id": c.get("dataset_id", ""),
                    "similarity_score": c.get("similarity", 0.0),
                    "vector_score": c.get("vector_similarity", 0.0),
                    "keyword_score": c.get("term_similarity", 0.0),
                })
            return output
        except RAGFlowError:
            logger.error("ragflow.retrieve_failed", query=query[:100])
            return []