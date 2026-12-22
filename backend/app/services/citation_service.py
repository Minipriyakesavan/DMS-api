from __future__ import annotations
import re


class CitationService:
    def extract_citations(self, answer_text: str, chunks: list[dict]) -> list[dict]:
        """Find [N] references in answer_text and map to chunks (1-indexed)."""
        pattern = re.compile(r"\[([\d,\s]+)\]")
        indices_used = sorted(set(
            int(n.strip())
            for match in pattern.findall(answer_text)
            for n in match.split(",")
            if n.strip().isdigit()
        ))
        citations = []
        for idx in indices_used:
            chunk_index = idx - 1
            if 0 <= chunk_index < len(chunks):
                chunk = chunks[chunk_index]
                citations.append({
                    "citation_index": idx,
                    "document_id": chunk.get("document_id"),
                    "document_name": chunk.get("document_name", "Unknown Document"),
                    "storage_path": chunk.get("storage_path", ""),
                    "page_number": (lambda p: p[0] if isinstance(p, list) else p)(chunk.get("page_number")),
                    "chunk_id": chunk.get("chunk_id"),
                    "chunk_text": chunk.get("content", "")[:500],
                    "relevance_score": chunk.get("rerank_score", chunk.get("similarity_score")),
                })
        return citations