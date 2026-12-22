from __future__ import annotations
from fastapi import Request
from fastapi.responses import JSONResponse


class DMSException(Exception):
    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, detail: str, error_code: str | None = None):
        self.detail = detail
        if error_code:
            self.error_code = error_code
        super().__init__(detail)


class AuthenticationError(DMSException):
    status_code = 401
    error_code = "authentication_failed"


class AuthorizationError(DMSException):
    status_code = 403
    error_code = "forbidden"


class NotFoundError(DMSException):
    status_code = 404
    error_code = "not_found"


class ConflictError(DMSException):
    status_code = 409
    error_code = "conflict"


class ValidationError(DMSException):
    status_code = 422
    error_code = "validation_error"


class StorageError(DMSException):
    status_code = 500
    error_code = "storage_error"


class ProcessingError(DMSException):
    status_code = 500
    error_code = "processing_error"


class RAGFlowError(DMSException):
    status_code = 502
    error_code = "ragflow_error"


class LLMError(DMSException):
    status_code = 502
    error_code = "llm_error"


async def dms_exception_handler(request: Request, exc: DMSException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "type": f"https://dms.example.com/errors/{exc.error_code}",
            "title": exc.error_code.replace("_", " ").title(),
            "status": exc.status_code,
            "detail": exc.detail,
        },
    )