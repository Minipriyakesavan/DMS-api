from __future__ import annotations
import io
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParseResult:
    text: str
    pages: list[dict] = field(default_factory=list)
    doc_metadata: dict[str, Any] = field(default_factory=dict)
    structure: dict[str, Any] = field(default_factory=dict)


class ParserService:
    async def parse(self, file_bytes: bytes, mime_type: str, filename: str) -> ParseResult:
        if mime_type == "application/pdf":
            return self._parse_pdf(file_bytes)
        elif mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
            return self._parse_docx(file_bytes)
        elif mime_type == "application/vnd.openxmlformats-officedocument.presentationml.presentation":
            return self._parse_pptx(file_bytes)
        elif mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
            return self._parse_xlsx(file_bytes)
        elif mime_type in ("message/rfc822",):
            return self._parse_email(file_bytes)
        elif mime_type.startswith("text/"):
            return self._parse_text(file_bytes)
        return ParseResult(text="", doc_metadata={"filename": filename})

    def _parse_pdf(self, data: bytes) -> ParseResult:
        import fitz
        import pdfplumber
        doc = fitz.open(stream=data, filetype="pdf")
        pages = []
        all_text = []
        meta = doc.metadata or {}
        for i, page in enumerate(doc, start=1):
            text = page.get_text("text")
            pages.append({"page_num": i, "text": text})
            all_text.append(text)
        doc.close()
        return ParseResult(
            text="\n".join(all_text), pages=pages,
            doc_metadata={
                "title": meta.get("title"), "author": meta.get("author"),
                "page_count": len(pages),
                "word_count": sum(len(p["text"].split()) for p in pages),
            }
        )

    def _parse_docx(self, data: bytes) -> ParseResult:
        from docx import Document
        doc = Document(io.BytesIO(data))
        headings = []
        paragraphs = []
        for para in doc.paragraphs:
            if para.style.name.startswith("Heading"):
                headings.append(para.text)
            paragraphs.append(para.text)
        text = "\n".join(paragraphs)
        props = doc.core_properties
        return ParseResult(
            text=text, pages=[{"page_num": 1, "text": text}],
            doc_metadata={
                "title": props.title, "author": props.author,
                "word_count": len(text.split()),
            },
            structure={"headings": headings},
        )

    def _parse_pptx(self, data: bytes) -> ParseResult:
        from pptx import Presentation
        prs = Presentation(io.BytesIO(data))
        slides = []
        all_text = []
        for i, slide in enumerate(prs.slides, start=1):
            slide_text = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    t = shape.text_frame.text
                    slide_text.append(t)
                    all_text.append(t)
            slides.append({"page_num": i, "text": "\n".join(slide_text)})
        text = "\n\n".join(all_text)
        return ParseResult(
            text=text, pages=slides,
            doc_metadata={"page_count": len(slides), "word_count": len(text.split())},
        )

    def _parse_xlsx(self, data: bytes) -> ParseResult:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheets = []
        all_text = []
        for sheet in wb.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                row_text = "\t".join(str(c) if c is not None else "" for c in row)
                rows.append(row_text)
                all_text.append(row_text)
            sheets.append({"page_num": len(sheets) + 1, "text": "\n".join(rows), "sheet_name": sheet.title})
        wb.close()
        text = "\n\n".join(all_text)
        return ParseResult(
            text=text, pages=sheets,
            doc_metadata={"page_count": len(sheets), "word_count": len(text.split())},
        )

    def _parse_email(self, data: bytes) -> ParseResult:
        import email
        msg = email.message_from_bytes(data)
        parts = []
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    parts.append(part.get_payload(decode=True).decode("utf-8", errors="ignore"))
        else:
            parts.append(msg.get_payload(decode=True).decode("utf-8", errors="ignore"))
        text = "\n".join(parts)
        return ParseResult(
            text=text, pages=[{"page_num": 1, "text": text}],
            doc_metadata={
                "title": msg.get("subject"), "author": msg.get("from"),
                "word_count": len(text.split()),
            },
        )

    def _parse_text(self, data: bytes) -> ParseResult:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", errors="ignore")
        return ParseResult(
            text=text, pages=[{"page_num": 1, "text": text}],
            doc_metadata={"word_count": len(text.split())},
        )