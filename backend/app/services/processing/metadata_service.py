from __future__ import annotations
from typing import Any

from app.services.processing.parser_service import ParseResult


class MetadataService:
    async def extract_metadata(
        self,
        document_id: str,
        parse_result: ParseResult,
        filename: str,
        mime_type: str,
    ) -> dict[str, Any]:
        text = parse_result.text
        word_count = len(text.split()) if text else 0
        language = self._detect_language(text)

        meta: dict[str, Any] = {
            "word_count": word_count,
            "language": language,
            "page_count": parse_result.doc_metadata.get("page_count"),
            "doc_title": parse_result.doc_metadata.get("title"),
            "doc_author": parse_result.doc_metadata.get("author"),
        }
        return {k: v for k, v in meta.items() if v is not None}

    def _detect_language(self, text: str) -> str:
        if not text or len(text.strip()) < 50:
            return "en"
        try:
            from langdetect import detect
            return detect(text[:5000])
        except Exception:
            return "en"