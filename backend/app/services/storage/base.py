from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import BinaryIO


@dataclass
class StorageResult:
    path: str
    url: str | None
    size_bytes: int
    checksum: str
    provider: str
    metadata: dict = field(default_factory=dict)


@dataclass
class FileInfo:
    path: str
    size_bytes: int
    content_type: str
    last_modified: str | None = None
    metadata: dict = field(default_factory=dict)


class StorageService(ABC):
    @abstractmethod
    async def upload(
        self,
        file_data: bytes | BinaryIO,
        path: str,
        content_type: str,
        metadata: dict | None = None,
    ) -> StorageResult: ...

    @abstractmethod
    async def download(self, path: str) -> bytes: ...

    @abstractmethod
    async def delete(self, path: str) -> bool: ...

    @abstractmethod
    async def get_signed_url(self, path: str, expires_in: int = 3600) -> str: ...

    @abstractmethod
    async def file_exists(self, path: str) -> bool: ...

    @abstractmethod
    async def list_files(self, prefix: str) -> list[FileInfo]: ...

    def build_document_path(self, collection_id: str, document_id: str, filename: str) -> str:
        safe_name = filename.replace(" ", "_").replace("..", "")
        return f"collections/{collection_id}/documents/{document_id}/{safe_name}"