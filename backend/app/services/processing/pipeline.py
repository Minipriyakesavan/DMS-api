from __future__ import annotations
import structlog

from app.repositories.document_repository import CollectionRepository, DocumentRepository
from app.services.storage.base import StorageService
from app.services.processing.ocr_service import OCRService
from app.services.processing.parser_service import ParserService
from app.services.processing.metadata_service import MetadataService

logger = structlog.get_logger()


class DocumentProcessingPipeline:
    def __init__(
        self,
        doc_repo: DocumentRepository,
        storage: StorageService,
        ocr_service: OCRService,
        parser_service: ParserService,
        metadata_service: MetadataService,
        collection_repo: CollectionRepository | None = None,
    ):
        self.doc_repo = doc_repo
        self.storage = storage
        self.ocr = ocr_service
        self.parser = parser_service
        self.metadata = metadata_service
        self.collection_repo = collection_repo

    async def process_document(self, document_id: str) -> None:
        doc = await self.doc_repo.get_with_metadata(document_id)
        if not doc:
            logger.error("pipeline.doc_not_found", document_id=document_id)
            return

        logger.info("pipeline.start", document_id=document_id, filename=doc.filename)

        try:
            await self._update_status(doc, "processing")

            # Step 1: Read file — from Windows mount path OR from local uploads storage
            from pathlib import Path
            storage_path = doc.storage_path
            if storage_path.startswith("/mnt/") and Path(storage_path).exists():
                # File is on the mounted Windows drive — read directly
                file_bytes = Path(storage_path).read_bytes()
                logger.info("pipeline.read_from_mount", document_id=document_id, path=storage_path, size=len(file_bytes))
            else:
                # File is in local uploads storage
                file_bytes = await self.storage.download(storage_path)
                logger.info("pipeline.downloaded", document_id=document_id, size=len(file_bytes))

            # Step 2: OCR or parse
            needs_ocr = self.ocr.needs_ocr(doc.mime_type)
            is_ocr = False
            ocr_confidence = None
            ocr_engine = None

            if needs_ocr:
                ocr_result = await self.ocr.extract_text(file_bytes, doc.mime_type)
                is_ocr = True
                ocr_confidence = ocr_result.overall_confidence
                ocr_engine = ocr_result.engine_used
            else:
                parse_result = await self.parser.parse(file_bytes, doc.mime_type, doc.filename)
                # Fallback OCR for PDFs with no extractable text
                if doc.mime_type == "application/pdf" and len(parse_result.text.strip()) < 100:
                    ocr_result = await self.ocr.extract_text(file_bytes, doc.mime_type)
                    if len(ocr_result.text) > len(parse_result.text):
                        is_ocr = True
                        ocr_confidence = ocr_result.overall_confidence
                        ocr_engine = ocr_result.engine_used

            # Step 3: Metadata extraction
            parse_result = await self.parser.parse(file_bytes, doc.mime_type, doc.filename)
            meta_dict = await self.metadata.extract_metadata(document_id, parse_result, doc.filename, doc.mime_type)
            meta_dict["is_ocr_required"] = is_ocr
            if ocr_confidence is not None:
                meta_dict["ocr_confidence"] = ocr_confidence
            if ocr_engine:
                meta_dict["ocr_engine"] = ocr_engine

            # Save full extracted text to DB for fast search (no file reading needed for queries)
            extracted_text = parse_result.text if parse_result else ""
            meta_dict["extracted_text"] = extracted_text[:500_000] if extracted_text else None
            await self.doc_repo.upsert_metadata(document_id, meta_dict)
            logger.info("pipeline.metadata_extracted", document_id=document_id)

            # Step 4: Index in RAGFlow (best-effort — failure doesn't block the pipeline)
            if doc.collection_id:
                await self._index_in_ragflow(doc, file_bytes)

            await self._update_status(doc, "indexed")
            logger.info("pipeline.complete", document_id=document_id)

        except Exception as e:
            logger.error("pipeline.failed", document_id=document_id, error=str(e))
            await self._update_status(doc, "failed")
            raise

    async def _index_in_ragflow(self, doc, file_bytes: bytes) -> None:
        """Send document to RAGFlow for chunking and vector indexing."""
        try:
            from app.config import settings
            from app.services.ragflow.client import RAGFlowClient
            from app.services.ragflow.ragflow_service import RAGFlowService

            client = RAGFlowClient(settings.ragflow_base_url, settings.ragflow_api_key)
            coll_repo = self.collection_repo or CollectionRepository(self.doc_repo.db)
            ragflow_svc = RAGFlowService(client, self.doc_repo, coll_repo)

            collection = await coll_repo.get(doc.collection_id)
            if not collection:
                return

            ragflow_doc_id = await ragflow_svc.index_document(
                document_id=doc.id,
                collection_id=doc.collection_id,
                collection_name=collection.name,
                file_bytes=file_bytes,
                filename=doc.filename,
                content_type=doc.mime_type,
            )
            logger.info("pipeline.ragflow_indexed", document_id=doc.id, ragflow_doc_id=ragflow_doc_id)
        except Exception as e:
            # RAGFlow indexing failure is non-fatal — document is still processed locally
            logger.warning("pipeline.ragflow_index_failed", document_id=doc.id, error=str(e))

    async def _update_status(self, doc, status: str) -> None:
        doc.status = status
        await self.doc_repo.db.flush()
