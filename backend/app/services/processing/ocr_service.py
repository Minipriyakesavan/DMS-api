from __future__ import annotations
import io
from dataclasses import dataclass, field

import fitz  # PyMuPDF
from PIL import Image

from app.config import settings


@dataclass
class PageText:
    page_num: int
    text: str
    confidence: float
    is_ocr: bool


@dataclass
class OCRResult:
    text: str
    pages: list[PageText] = field(default_factory=list)
    overall_confidence: float = 100.0
    engine_used: str = "direct"
    is_ocr: bool = False


class OCRService:
    def needs_ocr(self, mime_type: str) -> bool:
        return mime_type.startswith("image/")

    async def extract_text(self, file_bytes: bytes, mime_type: str) -> OCRResult:
        if mime_type == "application/pdf":
            return await self._process_pdf(file_bytes)
        elif mime_type.startswith("image/"):
            return await self._process_image(file_bytes)
        return OCRResult(text="", pages=[], overall_confidence=0.0, engine_used="unsupported")

    async def _process_pdf(self, pdf_bytes: bytes) -> OCRResult:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        pages: list[PageText] = []
        all_text: list[str] = []
        needs_ocr = False

        for page_num, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            if text:
                pages.append(PageText(page_num=page_num, text=text, confidence=100.0, is_ocr=False))
                all_text.append(text)
            else:
                needs_ocr = True
                ocr_text, conf = await self._ocr_pdf_page(page)
                pages.append(PageText(page_num=page_num, text=ocr_text, confidence=conf, is_ocr=True))
                all_text.append(ocr_text)

        doc.close()
        full_text = "\n\n".join(all_text)
        avg_conf = sum(p.confidence for p in pages) / len(pages) if pages else 0.0
        return OCRResult(
            text=full_text, pages=pages, overall_confidence=avg_conf,
            engine_used="pymupdf+tesseract" if needs_ocr else "pymupdf", is_ocr=needs_ocr,
        )

    async def _ocr_pdf_page(self, page) -> tuple[str, float]:
        mat = fitz.Matrix(2.0, 2.0)  # 2x scale for better OCR
        pix = page.get_pixmap(matrix=mat)
        img_bytes = pix.tobytes("png")
        return await self._run_tesseract(img_bytes)

    async def _process_image(self, image_bytes: bytes) -> OCRResult:
        text, confidence = await self._run_tesseract(image_bytes)
        page = PageText(page_num=1, text=text, confidence=confidence, is_ocr=True)
        return OCRResult(
            text=text, pages=[page], overall_confidence=confidence,
            engine_used="tesseract", is_ocr=True,
        )

    async def _run_tesseract(self, image_bytes: bytes) -> tuple[str, float]:
        try:
            import pytesseract
            img = Image.open(io.BytesIO(image_bytes))
            data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
            words = [w for w, c in zip(data["text"], data["conf"]) if w.strip() and c != -1]
            confs = [float(c) for c in data["conf"] if c != -1]
            text = " ".join(words)
            avg_conf = sum(confs) / len(confs) if confs else 0.0
            return text, avg_conf
        except Exception:
            return "", 0.0