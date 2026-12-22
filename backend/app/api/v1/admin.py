from __future__ import annotations
import hashlib
import os
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.permissions import require_admin, get_current_user
from app.database import get_db
from app.models.document import Document
from app.models.user import User
from app.models.query import Query

router = APIRouter()

# ALL supported file extensions for directory ingestion
INGEST_EXTENSIONS = {
    # Documents
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".pps",
    ".xlsx", ".xls", ".csv", ".txt", ".rtf", ".odt",
    # Emails
    ".eml", ".msg",
    # Images
    ".jpg", ".jpeg", ".png", ".tiff", ".tif", ".bmp",
    ".gif", ".webp", ".heic", ".heif", ".raw",
    # Videos
    ".mp4", ".avi", ".mov", ".wmv", ".mkv", ".flv",
    ".webm", ".m4v", ".mpeg", ".mpg",
    # Audio
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".wma",
}

MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".txt": "text/plain", ".rtf": "text/rtf",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".tiff": "image/tiff", ".tif": "image/tiff",
    ".bmp": "image/bmp", ".gif": "image/gif", ".webp": "image/webp",
    ".heic": "image/heic", ".heif": "image/heif",
    ".mp4": "video/mp4", ".avi": "video/x-msvideo",
    ".mov": "video/quicktime", ".wmv": "video/x-ms-wmv",
    ".mkv": "video/x-matroska", ".flv": "video/x-flv",
    ".webm": "video/webm", ".m4v": "video/x-m4v",
    ".mpeg": "video/mpeg", ".mpg": "video/mpeg",
    ".mp3": "audio/mpeg", ".wav": "audio/wav",
    ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".flac": "audio/flac", ".wma": "audio/x-ms-wma",
    ".eml": "message/rfc822", ".msg": "application/vnd.ms-outlook",
}

MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024  # 500MB per file limit


def windows_to_linux_path(windows_path: str) -> str:
    """
    Convert input path to a Linux path accessible inside the Docker container.

    Supported formats:
      - Windows local (dev):  C:\\Users\\... → /mnt/windows/Users/...
      - Server Linux path:    /opt/dms/data/2020 → /mnt/data/2020
      - Direct container path: /mnt/data/... → /mnt/data/...
      - Relative data path:  2020 → /mnt/data/2020
    """
    p = windows_path.strip()

    # Already a container Linux path — use as-is
    if p.startswith("/mnt/"):
        return p

    # Absolute Linux path on server — map to /mnt/data
    if p.startswith("/"):
        # Strip common server prefixes and map to /mnt/data
        for prefix in ["/opt/dms/data", "/data", "/opt/data", "/home"]:
            if p.startswith(prefix):
                rest = p[len(prefix):].lstrip("/")
                return f"/mnt/data/{rest}" if rest else "/mnt/data"
        # Unknown Linux path — try /mnt/data as fallback
        folder_name = p.rstrip("/").split("/")[-1]
        return f"/mnt/data/{folder_name}"

    # Windows path with drive letter: C:\Users\... → /mnt/windows/Users/...
    p_fwd = p.replace("\\", "/")
    if len(p_fwd) >= 2 and p_fwd[1] == ":":
        drive = p_fwd[0].lower()
        rest = p_fwd[2:].lstrip("/")
        return f"/mnt/windows/{rest}" if drive == "c" else f"/mnt/windows_{drive}/{rest}"

    # Relative path — treat as subfolder under /mnt/data
    return f"/mnt/data/{p}"


def compute_checksum(filepath: Path, chunk_size: int = 65536) -> str:
    """Compute SHA256 without loading entire file into memory."""
    sha = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(chunk_size):
            sha.update(chunk)
    return sha.hexdigest()


def scan_directory(dir_path: Path) -> dict:
    """Recursively scan directory, return supported/skipped file lists."""
    supported = []
    skipped_count = 0
    total_size = 0

    for root, dirs, filenames in os.walk(dir_path):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not d.startswith("$"))
        for fname in sorted(filenames):
            if fname.startswith(".") or fname.startswith("$"):
                continue
            fpath = Path(root) / fname
            try:
                ext = fpath.suffix.lower()
                size = fpath.stat().st_size
                rel = str(fpath.relative_to(dir_path))
                if ext in INGEST_EXTENSIONS and size <= MAX_FILE_SIZE_BYTES:
                    supported.append({
                        "name": fname,
                        "relative_path": rel,
                        "absolute_path": str(fpath),
                        "size": size,
                        "extension": ext.lstrip(".").upper(),
                        "mime_type": MIME_MAP.get(ext, "application/octet-stream"),
                    })
                    total_size += size
                else:
                    skipped_count += 1
            except (PermissionError, OSError):
                skipped_count += 1

    return {
        "supported": supported,
        "skipped_count": skipped_count,
        "total_size": total_size,
    }


@router.post("/open-path")
async def open_path_in_explorer(body: dict):
    """
    Open a Windows path in File Explorer.
    Works because Docker Desktop on Windows has WSL2 interop with Windows executables.
    """
    windows_path = body.get("path", "").strip()
    if not windows_path:
        return JSONResponse({"error": "path required"}, status_code=400)

    # Convert Linux path to Windows path if needed
    if windows_path.startswith("/mnt/windows/"):
        windows_path = "C:\\" + windows_path[13:].replace("/", "\\")
    elif windows_path.startswith("/mnt/"):
        drive = windows_path[5]
        windows_path = f"{drive.upper()}:\\" + windows_path[7:].replace("/", "\\")

    # Get folder path (strip filename if it's a file)
    from pathlib import PureWindowsPath
    p = PureWindowsPath(windows_path)
    folder = str(p.parent) if p.suffix else windows_path

    try:
        import subprocess
        # Try WSL2 interop: run Windows explorer.exe from inside Linux container
        result = subprocess.run(
            ["/mnt/c/Windows/explorer.exe", folder],
            capture_output=True, timeout=5
        )
        return {"status": "opened", "path": folder}
    except FileNotFoundError:
        # Explorer not accessible from container — return path for frontend to handle
        return {"status": "copy", "path": folder, "windows_path": windows_path}
    except Exception as e:
        return {"status": "copy", "path": folder, "windows_path": windows_path, "note": str(e)}


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    db_ok = False
    try:
        await db.execute(select(func.now()))
        db_ok = True
    except Exception:
        pass

    ragflow_ok = False
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{settings.ragflow_base_url}/api/health")
            ragflow_ok = resp.status_code == 200
    except Exception:
        pass

    redis_ok = False
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.redis_url)
        await r.ping()
        await r.aclose()
        redis_ok = True
    except Exception:
        pass

    return {
        "status": "healthy" if all([db_ok, redis_ok]) else "degraded",
        "services": {"database": db_ok, "redis": redis_ok, "ragflow": ragflow_ok},
    }


@router.get("/stats", dependencies=[Depends(require_admin)])
async def get_stats(db: AsyncSession = Depends(get_db)):
    total_docs = (await db.execute(
        select(func.count(Document.id)).where(Document.deleted_at.is_(None))
    )).scalar_one()
    indexed = (await db.execute(
        select(func.count(Document.id)).where(Document.status == "indexed", Document.deleted_at.is_(None))
    )).scalar_one()
    failed = (await db.execute(
        select(func.count(Document.id)).where(Document.status == "failed", Document.deleted_at.is_(None))
    )).scalar_one()
    total_users = (await db.execute(
        select(func.count(User.id)).where(User.deleted_at.is_(None))
    )).scalar_one()
    total_queries = (await db.execute(select(func.count(Query.id)))).scalar_one()
    return {
        "total_documents": total_docs,
        "indexed_documents": indexed,
        "failed_documents": failed,
        "total_users": total_users,
        "total_queries": total_queries,
    }


@router.post("/scan-directory", dependencies=[Depends(require_admin)])
async def scan_directory_api(body: dict):
    """Preview all files in a directory before ingestion."""
    raw_path = body.get("path", "").strip()
    if not raw_path:
        return JSONResponse({"error": "path is required"}, status_code=400)

    linux_path = windows_to_linux_path(raw_path)
    dir_path = Path(linux_path)

    if not dir_path.exists():
        return JSONResponse({
            "error": f"Directory not found: {raw_path}",
            "linux_path": linux_path,
            "tip": (
                "On the server, copy your data folder to /opt/dms/data/ first.\n"
                "Example: scp -r /your/data adminuser@SERVER_IP:/opt/dms/data/\n"
                "Then enter the path as: /opt/dms/data/your-folder"
            )
        }, status_code=404)

    if not dir_path.is_dir():
        return JSONResponse({"error": "Path is not a directory"}, status_code=400)

    result = scan_directory(dir_path)
    supported = result["supported"]

    return {
        "directory": raw_path,
        "linux_path": linux_path,
        "supported_count": len(supported),
        "skipped_count": result["skipped_count"],
        "total_size_bytes": result["total_size"],
        "files": supported[:200],  # preview first 200
        "has_more": len(supported) > 200,
    }


@router.post("/ingest-directory")
async def ingest_directory(
    body: dict,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest all files from a directory into DMS.
    Files are referenced from their original Windows path (no copying for large files).
    Celery workers process them in background.
    """
    import uuid as uuid_mod
    from app.models.document import Document as DocModel, DocumentMetadata, ProcessingJob
    from app.repositories.document_repository import CollectionRepository

    raw_path = body.get("path", "").strip()
    collection_id = body.get("collection_id", "")
    document_type = body.get("document_type", "")
    department = body.get("department", "")
    confidentiality = body.get("confidentiality", "internal")
    tags_str = body.get("tags", "")

    if not raw_path or not collection_id:
        return JSONResponse({"error": "path and collection_id are required"}, status_code=400)

    linux_path = windows_to_linux_path(raw_path)
    dir_path = Path(linux_path)

    if not dir_path.exists() or not dir_path.is_dir():
        return JSONResponse({
            "error": f"Directory not found. Path tried: {linux_path}",
            "hint": "Restart backend: docker compose up -d backend"
        }, status_code=404)

    coll_repo = CollectionRepository(db)
    collection = await coll_repo.get(collection_id)
    if not collection:
        return JSONResponse({"error": "Collection not found"}, status_code=404)

    # Scan all files
    result = scan_directory(dir_path)
    all_files = result["supported"]
    tags = [t.strip() for t in tags_str.split(",") if t.strip()]

    queued = 0
    duplicates = 0
    errors = []

    for file_info in all_files:
        fpath = Path(file_info["absolute_path"])
        fname = file_info["name"]
        mime = file_info["mime_type"]

        try:
            # Compute checksum in chunks (no OOM for large files)
            checksum = compute_checksum(fpath)

            # Skip duplicates
            dup = (await db.execute(
                select(DocModel).where(
                    DocModel.checksum_sha256 == checksum,
                    DocModel.deleted_at.is_(None)
                )
            )).scalar_one_or_none()
            if dup:
                duplicates += 1
                continue

            doc_id = str(uuid_mod.uuid4())
            safe_name = fname.replace(" ", "_")

            # Store the ORIGINAL path from the Windows mount
            # Celery worker reads from this path directly (C: drive is also mounted in celery-worker)
            storage_path = file_info["absolute_path"]  # e.g. /mnt/windows/Users/.../file.pdf

            doc = DocModel(
                id=doc_id,
                collection_id=collection_id,
                filename=safe_name,
                original_filename=fname,
                mime_type=mime,
                file_size_bytes=file_info["size"],
                storage_path=storage_path,
                checksum_sha256=checksum,
                status="uploaded",
                uploaded_by=current_user.id,
            )
            db.add(doc)
            await db.flush()

            dm = DocumentMetadata(
                document_id=doc_id,
                tags=tags,
                department=department or None,
                document_type=document_type or None,
                confidentiality=confidentiality,
            )
            db.add(dm)

            job = ProcessingJob(document_id=doc_id, job_type="ingestion")
            db.add(job)
            await db.flush()

            # Queue Celery task
            try:
                from app.workers.document_tasks import document_ingestion_task
                document_ingestion_task.delay(doc_id)
            except Exception:
                pass

            queued += 1

            # Commit in batches of 50 to avoid huge transactions
            if queued % 50 == 0:
                await db.commit()

        except Exception as e:
            errors.append(f"{fname}: {str(e)[:80]}")

    await db.commit()

    return {
        "status": "success",
        "queued": queued,
        "duplicates_skipped": duplicates,
        "errors": len(errors),
        "error_samples": errors[:5],
        "collection": collection.name,
        "message": f"✅ {queued} files queued for background processing. {duplicates} duplicates skipped.",
    }
