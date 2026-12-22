from __future__ import annotations
import asyncio
import structlog

from app.workers.celery_app import celery_app

logger = structlog.get_logger()


async def _run_pipeline(document_id: str) -> None:
    """Run document processing with a fresh DB engine — avoids asyncpg loop conflicts."""
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
    from app.config import settings
    from app.repositories.document_repository import DocumentRepository
    from app.services.storage import get_storage_service
    from app.services.processing.ocr_service import OCRService
    from app.services.processing.parser_service import ParserService
    from app.services.processing.metadata_service import MetadataService
    from app.services.processing.pipeline import DocumentProcessingPipeline

    # Fresh engine per task: pool_pre_ping=False avoids asyncpg binding to a different loop
    engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=False,
        pool_size=2,
        max_overflow=0,
    )
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with SessionLocal() as db:
            doc_repo = DocumentRepository(db)
            pipeline = DocumentProcessingPipeline(
                doc_repo=doc_repo,
                storage=get_storage_service(),
                ocr_service=OCRService(),
                parser_service=ParserService(),
                metadata_service=MetadataService(),
            )
            await pipeline.process_document(document_id)
            await db.commit()
    finally:
        await engine.dispose()


@celery_app.task(bind=True, max_retries=3, default_retry_delay=60, queue="documents")
def document_ingestion_task(self, document_id: str):
    logger.info("task.start", task="document_ingestion", document_id=document_id)
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_run_pipeline(document_id))
        finally:
            loop.close()
            asyncio.set_event_loop(None)
        logger.info("task.complete", task="document_ingestion", document_id=document_id)
    except Exception as exc:
        logger.error("task.failed", task="document_ingestion", document_id=document_id, error=str(exc))
        raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1))
