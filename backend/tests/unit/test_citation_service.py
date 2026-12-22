"""Unit tests for CitationService — pure logic, no DB."""
from __future__ import annotations
import pytest

from app.services.citation_service import CitationService


CHUNKS = [
    {"chunk_id": "c1", "content": "Revenue grew 23% in Q3.", "document_name": "Q3_Report.pdf", "page_number": 12, "document_id": "doc-1", "rerank_score": 0.95},
    {"chunk_id": "c2", "content": "Board approved the acquisition.", "document_name": "Board_Minutes.pdf", "page_number": 3, "document_id": "doc-2", "rerank_score": 0.88},
    {"chunk_id": "c3", "content": "Cash reserves stand at $2.4B.", "document_name": "Financial_Summary.pdf", "page_number": 7, "document_id": "doc-3", "rerank_score": 0.72},
]


class TestCitationExtraction:
    def setup_method(self):
        self.svc = CitationService()

    def test_extracts_single_citation(self):
        answer = "Revenue grew significantly [1] in recent quarters."
        citations = self.svc.extract_citations(answer, CHUNKS)
        assert len(citations) == 1
        assert citations[0]["citation_index"] == 1
        assert citations[0]["document_name"] == "Q3_Report.pdf"
        assert citations[0]["page_number"] == 12

    def test_extracts_multiple_citations(self):
        answer = "Revenue grew [1] and the acquisition was approved [2]."
        citations = self.svc.extract_citations(answer, CHUNKS)
        assert len(citations) == 2
        indices = [c["citation_index"] for c in citations]
        assert 1 in indices and 2 in indices

    def test_deduplicates_repeated_citation(self):
        answer = "As noted in [1], revenue grew [1] strongly."
        citations = self.svc.extract_citations(answer, CHUNKS)
        assert len(citations) == 1

    def test_no_citation_returns_empty(self):
        answer = "There are no citations here."
        citations = self.svc.extract_citations(answer, CHUNKS)
        assert citations == []

    def test_out_of_range_citation_ignored(self):
        answer = "Reference [99] is out of range."
        citations = self.svc.extract_citations(answer, CHUNKS)
        assert citations == []

    def test_chunk_text_truncated_to_500(self):
        long_chunks = [
            {"chunk_id": "cx", "content": "A" * 1000, "document_name": "Doc.pdf",
             "page_number": 1, "document_id": "dx", "rerank_score": 0.9}
        ]
        citations = self.svc.extract_citations("See [1].", long_chunks)
        assert len(citations[0]["chunk_text"]) <= 500