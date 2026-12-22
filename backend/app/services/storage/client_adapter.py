from __future__ import annotations
import hashlib
from typing import BinaryIO

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.core.exceptions import StorageError
from app.services.storage.base import FileInfo, StorageResult, StorageService


# Implement against actual client storage API contract when documentation is received.
# This adapter follows the abstraction contract; all methods call the client-provided API.

class ClientStorageAdapter(StorageService):
    def __init__(self, base_url: str, api_key: str, bucket: str):
        self.base_url = base_url.rstrip("/")
        self.bucket = bucket
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=60.0,
        )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(min=1, max=10),
        retry=retry_if_exception_type(httpx.HTTPStatusError),
    )
    async def upload(self, file_data: bytes | BinaryIO, path: str, content_type: str, metadata: dict | None = None) -> StorageResult:
        data = file_data if isinstance(file_data, bytes) else file_data.read()
        try:
            resp = await self._client.post(
                "/upload",
                files={"file": (path, data, content_type)},
                data={"bucket": self.bucket, "path": path},
            )
            resp.raise_for_status()
            result = resp.json()
            checksum = hashlib.sha256(data).hexdigest()
            return StorageResult(
                path=result.get("path", path),
                url=result.get("url"),
                size_bytes=len(data),
                checksum=result.get("checksum", checksum),
                provider="client",
                metadata=metadata or {},
            )
        except httpx.HTTPError as e:
            raise StorageError(f"Upload failed: {e}") from e

    async def download(self, path: str) -> bytes:
        try:
            resp = await self._client.get(f"/files/{path}")
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPError as e:
            raise StorageError(f"Download failed: {e}") from e

    async def delete(self, path: str) -> bool:
        try:
            resp = await self._client.delete(f"/files/{path}")
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def get_signed_url(self, path: str, expires_in: int = 3600) -> str:
        try:
            resp = await self._client.get(
                "/signed-url", params={"path": path, "expires": expires_in, "bucket": self.bucket}
            )
            resp.raise_for_status()
            return resp.json()["url"]
        except httpx.HTTPError as e:
            raise StorageError(f"Signed URL failed: {e}") from e

    async def file_exists(self, path: str) -> bool:
        try:
            resp = await self._client.head(f"/files/{path}")
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def list_files(self, prefix: str) -> list[FileInfo]:
        try:
            resp = await self._client.get("/files", params={"prefix": prefix, "bucket": self.bucket})
            resp.raise_for_status()
            return [
                FileInfo(
                    path=f["path"], size_bytes=f.get("size", 0),
                    content_type=f.get("content_type", "application/octet-stream"),
                    last_modified=f.get("last_modified"),
                )
                for f in resp.json().get("files", [])
            ]
        except httpx.HTTPError as e:
            raise StorageError(f"List failed: {e}") from e