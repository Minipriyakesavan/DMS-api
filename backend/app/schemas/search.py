from __future__ import annotations
from pydantic import BaseModel, field_validator


class SearchRequest(BaseModel):
    query: str
    collection_ids: list[str] | None = None
    filters: dict | None = None
    page: int = 1
    page_size: int = 20

    @field_validator("query")
    @classmethod
    def validate_query(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Query cannot be empty")
        return v.strip()

    @field_validator("page_size")
    @classmethod
    def validate_page_size(cls, v: int) -> int:
        return min(max(v, 1), 100)


class SearchResultItem(BaseModel):
    document_id: str
    document_name: str
    chunk_text: str
    page_number: int | None = None
    relevance_score: float
    collection_id: str | None = None
    highlight: str | None = None


class SearchResponse(BaseModel):
    results: list[SearchResultItem]
    total: int
    page: int
    page_size: int
    has_next: bool
    query_time_ms: int