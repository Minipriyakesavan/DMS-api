from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import get_current_user, require_admin
from app.database import get_db
from app.repositories.document_repository import CollectionRepository
from app.schemas.document import CollectionCreate, CollectionResponse

router = APIRouter()


@router.get("/", response_model=list[CollectionResponse])
async def list_collections(db: AsyncSession = Depends(get_db)):
    repo = CollectionRepository(db)
    return await repo.get_all()


@router.post("/", response_model=CollectionResponse, dependencies=[Depends(require_admin)])
async def create_collection(body: CollectionCreate, db: AsyncSession = Depends(get_db)):
    repo = CollectionRepository(db)
    existing = await repo.get_by_name(body.name)
    if existing:
        raise HTTPException(status_code=409, detail=f"Collection '{body.name}' already exists")
    return await repo.create({"name": body.name, "description": body.description, "is_public": body.is_public})


@router.get("/{collection_id}", response_model=CollectionResponse)
async def get_collection(collection_id: str, db: AsyncSession = Depends(get_db)):
    repo = CollectionRepository(db)
    c = await repo.get(collection_id)
    if not c:
        raise HTTPException(status_code=404, detail="Collection not found")
    return c


@router.delete("/{collection_id}", dependencies=[Depends(require_admin)])
async def delete_collection(collection_id: str, db: AsyncSession = Depends(get_db)):
    repo = CollectionRepository(db)
    c = await repo.get(collection_id)
    if not c:
        raise HTTPException(status_code=404, detail="Collection not found")
    await repo.delete(c)
    return {"message": "Collection deleted"}