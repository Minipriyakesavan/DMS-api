from __future__ import annotations
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class QueryRequest(BaseModel):
    query_text: str
    collection_ids: list[str] | None = None
    filters: dict | None = None
    session_id: str | None = None

    @field_validator("query_text")
    @classmethod
    def validate_query(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Query must be at least 3 characters")
        if len(v) > 2000:
            raise ValueError("Query must be at most 2000 characters")
        return v


class CitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    citation_index: int
    document_id: str | None = None
    document_name: str
    page_number: int | None = None
    chunk_id: str | None = None
    chunk_text: str | None = None
    relevance_score: float | None = None


class AnswerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    query_id: str
    answer_text: str
    confidence_score: float | None = None
    model_used: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_time_ms: int | None = None
    chunks_retrieved: int | None = None
    chunks_used: int | None = None
    citations: list[CitationResponse] = []
    created_at: datetime


class QueryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    session_id: str | None = None
    query_text: str
    status: str
    created_at: datetime
    answer: AnswerResponse | None = None


class QuerySessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str | None = None
    created_at: datetime
    updated_at: datetime
    queries: list[QueryResponse] = []