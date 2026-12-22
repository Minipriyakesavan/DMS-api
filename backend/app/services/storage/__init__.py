from app.config import settings
from app.services.storage.base import StorageService
from app.services.storage.local_adapter import LocalStorageAdapter
from app.services.storage.client_adapter import ClientStorageAdapter


def get_storage_service() -> StorageService:
    if settings.storage_provider == "local":
        return LocalStorageAdapter(settings.local_storage_path)
    elif settings.storage_provider == "client":
        return ClientStorageAdapter(
            settings.storage_base_url,
            settings.storage_api_key,
            settings.storage_bucket,
        )
    raise ValueError(f"Unknown storage provider: {settings.storage_provider}")


storage_service: StorageService = get_storage_service()