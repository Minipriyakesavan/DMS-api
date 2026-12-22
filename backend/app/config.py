from __future__ import annotations
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    app_name: str = "Enterprise DMS"
    app_env: str = "development"
    app_debug: bool = False
    secret_key: str = "dev-secret-key-change-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # Database
    database_url: str = "postgresql+asyncpg://dms_user:password@localhost:5432/dms_db"
    postgres_host: str = "postgres"
    postgres_port: int = 5432

    # Redis
    redis_url: str = "redis://redis:6379/0"

    # RAGFlow
    ragflow_base_url: str = "http://ragflow:9380"
    ragflow_api_key: str = ""

    # Gemma 4 26B via Ollama (OpenAI-compatible endpoint on port 11434)
    # Ollama runs on the client's GPU server:
    #   OLLAMA_HOST=0.0.0.0:11434 ollama serve
    #   ollama pull gemma4:26b
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_api_key: str = "ollama"
    ollama_model: str = "gemma4-16k"
    ollama_max_tokens: int = 4096
    ollama_temperature: float = 0.0

    # Storage
    storage_provider: str = "local"
    storage_base_url: str = ""
    storage_api_key: str = ""
    storage_bucket: str = "documents"
    local_storage_path: str = "/tmp/dms_uploads"

    # OCR
    ocr_engine: str = "tesseract"
    ocr_confidence_threshold: float = 70.0
    azure_vision_endpoint: str = ""
    azure_vision_key: str = ""

    # Reranker
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_device: str = "cpu"
    reranker_batch_size: int = 32
    retrieval_top_k: int = 20
    reranker_top_n: int = 5

    # RAGFlow performance
    ragflow_request_timeout: int = 30
    ragflow_similarity_threshold: float = 0.2
    query_cache_ttl: int = 1800

    # Celery
    celery_broker_url: str = "redis://redis:6379/1"
    celery_result_backend: str = "redis://redis:6379/2"
    celery_max_retries: int = 3

    # Email
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "noreply@yourdomain.com"

    # CORS
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    # Admin seed
    admin_email: str = "admin@yourdomain.com"
    admin_password: str = ""
    admin_full_name: str = "System Administrator"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()