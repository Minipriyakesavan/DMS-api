from __future__ import annotations
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.document import Collection, Document, DocumentMetadata, ProcessingJob
from app.repositories.base import BaseRepository


class DocumentRepository(BaseRepository[Document]):
    def __init__(self, db: AsyncSession):
        super().__init__(Document, db)

    async def get_by_ragflow_id(self, ragflow_document_id: str) -> Document | None:
        result = await self.db.execute(
            select(Document).where(
                Document.ragflow_document_id == ragflow_document_id,
                Document.deleted_at.is_(None),
            ).limit(1)
        )
        return result.scalars().first()

    async def get_by_collection(
        self, collection_id: str | None, skip: int, limit: int, status: str | None = None
    ) -> tuple[list[Document], int]:
        q = select(Document).where(Document.deleted_at.is_(None))
        if collection_id:
            q = q.where(Document.collection_id == collection_id)
        if status:
            q = q.where(Document.status == status)
        count_q = select(func.count()).select_from(q.subquery())
        count = (await self.db.execute(count_q)).scalar_one()
        result = await self.db.execute(q.offset(skip).limit(limit).order_by(Document.created_at.desc()))
        return list(result.scalars().all()), count

    async def get_with_metadata(self, document_id: str) -> Document | None:
        result = await self.db.execute(
            select(Document)
            .where(Document.id == document_id, Document.deleted_at.is_(None))
            .options(selectinload(Document.metadata_record))
        )
        return result.scalar_one_or_none()

    async def get_by_checksum(self, checksum: str) -> Document | None:
        result = await self.db.execute(
            select(Document)
            .where(Document.checksum_sha256 == checksum, Document.deleted_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def upsert_metadata(self, document_id: str, metadata: dict) -> DocumentMetadata:
        result = await self.db.execute(
            select(DocumentMetadata).where(DocumentMetadata.document_id == document_id)
        )
        existing = result.scalar_one_or_none()
        if existing:
            for k, v in metadata.items():
                if v is not None:
                    setattr(existing, k, v)
            await self.db.flush()
            return existing
        dm = DocumentMetadata(document_id=document_id, **metadata)
        self.db.add(dm)
        await self.db.flush()
        return dm

    async def create_processing_job(self, document_id: str, job_type: str) -> ProcessingJob:
        job = ProcessingJob(document_id=document_id, job_type=job_type)
        self.db.add(job)
        await self.db.flush()
        return job

    async def update_job_status(
        self, job_id: str, status: str, error_message: str | None = None
    ) -> ProcessingJob | None:
        result = await self.db.execute(select(ProcessingJob).where(ProcessingJob.id == job_id))
        job = result.scalar_one_or_none()
        if job:
            job.status = status
            if error_message:
                job.error_message = error_message
            if status == "running" and not job.started_at:
                job.started_at = datetime.now(timezone.utc)
            if status in ("completed", "failed"):
                job.completed_at = datetime.now(timezone.utc)
            await self.db.flush()
        return job

    async def get_active_jobs(self, document_id: str) -> list[ProcessingJob]:
        result = await self.db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.document_id == document_id)
            .order_by(ProcessingJob.created_at)
        )
        return list(result.scalars().all())


class CollectionRepository(BaseRepository[Collection]):
    def __init__(self, db: AsyncSession):
        super().__init__(Collection, db)

    async def get_all(self) -> list[Collection]:
        result = await self.db.execute(select(Collection).order_by(Collection.name))
        return list(result.scalars().all())

    async def get_by_name(self, name: str) -> Collection | None:
        result = await self.db.execute(select(Collection).where(Collection.name == name))
        return result.scalar_one_or_none()