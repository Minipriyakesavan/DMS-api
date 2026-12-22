from __future__ import annotations
import hashlib
import os
from pathlib import Path
from typing import BinaryIO

import aiofiles

from app.services.storage.base import FileInfo, StorageResult, StorageService


class LocalStorageAdapter(StorageService):
    """Dev/test only — stores files on local filesystem."""

    def __init__(self, base_path: str):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _full_path(self, path: str) -> Path:
        return self.base_path / path

    async def upload(self, file_data: bytes | BinaryIO, path: str, content_type: str, metadata: dict | None = None) -> StorageResult:
        full_path = self._full_path(path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        data = file_data if isinstance(file_data, bytes) else file_data.read()
        async with aiofiles.open(full_path, "wb") as f:
            await f.write(data)
        checksum = hashlib.sha256(data).hexdigest()
        return StorageResult(
            path=path, url=None, size_bytes=len(data),
            checksum=checksum, provider="local", metadata=metadata or {}
        )

    async def download(self, path: str) -> bytes:
        full_path = self._full_path(path)
        async with aiofiles.open(full_path, "rb") as f:
            return await f.read()

    async def delete(self, path: str) -> bool:
        full_path = self._full_path(path)
        if full_path.exists():
            full_path.unlink()
            return True
        return False

    async def get_signed_url(self, path: str, expires_in: int = 3600) -> str:
        return f"file://{self._full_path(path)}"

    async def file_exists(self, path: str) -> bool:
        return self._full_path(path).exists()

    async def list_files(self, prefix: str) -> list[FileInfo]:
        prefix_path = self._full_path(prefix)
        files = []
        if prefix_path.exists():
            for f in prefix_path.rglob("*"):
                if f.is_file():
                    rel = str(f.relative_to(self.base_path))
                    files.append(FileInfo(
                        path=rel, size_bytes=f.stat().st_size,
                        content_type="application/octet-stream",
                    ))
        return files