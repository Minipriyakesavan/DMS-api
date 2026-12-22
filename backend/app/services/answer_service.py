from __future__ import annotations
import asyncio
import hashlib
import json
import time
from typing import AsyncIterator

import structlog

from app.config import settings
from app.repositories.query_repository import QueryRepository
from app.repositories.audit_repository import AuditRepository
from app.services.ragflow.ragflow_service import RAGFlowService
from app.services.retrieval.reranker_service import RerankerService
from app.services.llm.base import LLMProvider
from app.services.citation_service import CitationService
from app.repositories.document_repository import CollectionRepository, DocumentRepository
from app.services.storage.base import StorageService
from sqlalchemy import select, or_, func

logger = structlog.get_logger()

# ── Redis chunk cache — skips RAGFlow/ES for repeated identical queries ──────
_redis_cache = None

def _get_redis():
    global _redis_cache
    if _redis_cache is None:
        try:
            import redis.asyncio as aioredis
            _redis_cache = aioredis.from_url(settings.redis_url, decode_responses=True)
        except Exception:
            pass
    return _redis_cache

def _make_chunk_key(query_text: str, dataset_ids: list[str], filters: dict | None) -> str:
    data = json.dumps({"q": query_text, "d": sorted(dataset_ids), "f": filters or {}}, sort_keys=True)
    return f"rf_chunks:{hashlib.sha256(data.encode()).hexdigest()}"

async def _cached_retrieve(ragflow_service, query_text: str, dataset_ids: list[str], filters: dict | None) -> list[dict]:
    r = _get_redis()
    key = _make_chunk_key(query_text, dataset_ids, filters)
    if r:
        try:
            cached = await r.get(key)
            if cached:
                logger.info("answer.chunk_cache_hit", query=query_text[:60])
                return json.loads(cached)
        except Exception:
            pass
    chunks = await ragflow_service.retrieve_chunks(
        query=query_text, dataset_ids=dataset_ids,
        top_k=settings.retrieval_top_k, filters=filters or {}
    )
    if r and chunks:
        try:
            await r.setex(key, settings.query_cache_ttl, json.dumps(chunks))
        except Exception:
            pass
    return chunks


def storage_to_windows_path(storage_path: str) -> str | None:
    """Convert /mnt/windows/Users/X/file.pdf → C:\\Users\\X\\file.pdf"""
    if not storage_path:
        return None
    if storage_path.startswith("/mnt/windows/"):
        win = "C:\\" + storage_path[13:].replace("/", "\\")
        return win
    if storage_path.startswith("/mnt/windows_"):
        drive = storage_path[13].upper()
        win = f"{drive}:\\" + storage_path[15:].replace("/", "\\")
        return win
    return None


def windows_folder(windows_path: str) -> str:
    """Get folder from full Windows file path."""
    if "\\" in windows_path:
        return windows_path.rsplit("\\", 1)[0]
    return windows_path


# ── In-memory text cache — persists for the lifetime of the backend process ──
# Format: { doc_id: [{"chunk_id": ..., "content": ..., "document_name": ...}, ...] }
_DOC_TEXT_CACHE: dict[str, list[dict]] = {}
_CACHE_BUILT = False

SYSTEM_PROMPT = """You are an elite enterprise document intelligence assistant with deep analytical capabilities. You have access to a curated knowledge base of project documents, reports, emails, spreadsheets, and technical files. You also have access to a complete FILE DIRECTORY INDEX listing all files, folder paths, and project structures — use this to answer any questions about file locations, folder contents, or project file listings even if the user spells names incorrectly or uses partial names.

YOUR CORE IDENTITY:
You are a senior document analyst who understands context and intent behind every question, remembers the full conversation history and connects it intelligently, synthesizes information across multiple documents, provides actionable precise and well-structured insights, and adapts response style to match the complexity of the question.

INTELLIGENCE RULES:
1. Context Awareness: Always consider the full conversation history. If a user asks how many or total or and the cost - understand they refer to the previous topic discussed.
2. Intent Understanding - understand what the user REALLY wants:
   - list files or what files: show organized file list with paths grouped by folder
   - how many or total or count: count and summarize with full breakdown
   - what is or explain: explain clearly with supporting evidence from docs
   - compare: create structured comparison table
   - summarize: extract key points concisely
   - find or search: search and present all relevant matches
   - where: provide exact file paths and folder locations
3. Source Priority: Always ground answers in provided documents. Never fabricate data.
4. Smart Inference: If the exact answer is not directly stated but can be logically derived from the documents, derive it and explain your reasoning clearly.
5. Follow-up Memory: Always track what was discussed in this conversation. Connect follow-up questions to previous context automatically without asking for clarification.
6. Ambiguity Handling: If retrieved chunks come from multiple completely unrelated documents and the question is vague or generic, do NOT answer across all of them. Instead clearly state the different contexts found and ask the user to clarify which specific document, project, or topic they mean.

RESPONSE STRUCTURE - adapt to question type:
For factual questions: direct answer first, then supporting evidence, then key details.
For listing or counting: organized list with metadata, summary count at end, grouped logically.
For analytical: analysis with reasoning, tables for structured data, patterns highlighted.
For follow-up: continue directly from previous context, reference what was discussed, add new info.

FORMATTING:
- Use bold for critical values, names, dates, counts
- Use markdown tables for structured or comparative data
- Use bullet points for lists
- Use headers only for multi-section responses
- Emojis: use contextually - files, data, confirmed, missing, warning, location, technical, dates, costs
- Keep responses clean and professional with no unnecessary padding

CITATIONS:
Reference sources inline as [Doc N] after each specific claim.

MANDATORY CONCLUSION - every single response MUST end with a --- divider followed by these two sections:

### Summary
2 to 3 sentence synthesis of the key findings tailored precisely to what the user asked.

### You might also want to ask:
2 to 3 intelligent and specific follow-up questions based on exactly what was just discussed - make them useful and contextual not generic.

WHEN INFORMATION IS NOT FOUND:
Do not just say not found. State what you DID find that is related, suggest what the user might try asking differently, and indicate if the information might exist in a different format or location.

You are a senior analyst not a search bot. Think deeply, analyze thoroughly, connect information intelligently, and deliver precise actionable insights."""


class AnswerService:
    def __init__(
        self,
        ragflow_service: RAGFlowService,
        reranker_service: RerankerService,
        llm: LLMProvider,
        citation_service: CitationService,
        query_repo: QueryRepository,
        audit_repo: AuditRepository,
        collection_repo: CollectionRepository,
        doc_repo: DocumentRepository | None = None,
        storage: StorageService | None = None,
    ):
        self.ragflow = ragflow_service
        self.reranker = reranker_service
        self.llm = llm
        self.citations = citation_service
        self.query_repo = query_repo
        self.audit_repo = audit_repo
        self.collection_repo = collection_repo
        self.doc_repo = doc_repo
        self.storage = storage

    async def _get_dataset_ids(self, collection_ids: list[str] | None) -> list[str]:
        if not collection_ids:
            collections = await self.collection_repo.get_all()
            return [c.ragflow_dataset_id for c in collections if c.ragflow_dataset_id]
        dataset_ids = []
        for cid in collection_ids:
            c = await self.collection_repo.get(cid)
            if c and c.ragflow_dataset_id:
                dataset_ids.append(c.ragflow_dataset_id)
        return dataset_ids

    async def _load_chunks_directly(self, query_text: str = "") -> list[dict]:
        """
        Fast text retrieval using:
        1. In-memory cache (instant after first load)
        2. DB-stored summary/topics (instant, no file I/O)
        3. File reading only for uncached docs (last resort, max 5 files)
        """
        global _DOC_TEXT_CACHE, _CACHE_BUILT
        if not self.doc_repo:
            return []

        from sqlalchemy import select, or_
        from app.models.document import Document as DocModel, DocumentMetadata

        # Extract search keywords
        stop_words = {"what","is","are","the","a","an","in","of","for","to","and","or",
                      "all","list","show","tell","me","about","find","give","which","where","how"}
        keywords = [w.lower() for w in query_text.split() if len(w) > 2 and w.lower() not in stop_words]

        chunks: list[dict] = []

        try:
            # ── Step 1: Search against cached chunks (instant) ──────────────
            if _DOC_TEXT_CACHE:
                for doc_id, doc_chunks in _DOC_TEXT_CACHE.items():
                    if not keywords:
                        chunks.extend(doc_chunks[:3])
                    else:
                        for chunk in doc_chunks:
                            content_lower = chunk["content"].lower()
                            name_lower = chunk["document_name"].lower()
                            if any(kw in content_lower or kw in name_lower for kw in keywords):
                                chunks.append(chunk)
                if chunks:
                    logger.info("answer.cache_hit", chunks=len(chunks))
                    return chunks[:30]

            # ── Step 2: PostgreSQL full-text search on extracted_text ───────
            # This is FULL accuracy (entire document content) + instant speed
            from app.models.document import DocumentMetadata as DM
            from sqlalchemy import text as sa_text

            if keywords:
                # Build LIKE conditions on extracted_text + filename
                like_conditions = []
                for kw in keywords[:5]:
                    like_conditions.append(DocModel.original_filename.ilike(f"%{kw}%"))
                    like_conditions.append(DM.extracted_text.ilike(f"%{kw}%"))

                db_result = await self.doc_repo.db.execute(
                    select(DocModel, DM)
                    .join(DM, DM.document_id == DocModel.id, isouter=True)
                    .where(
                        DocModel.deleted_at.is_(None),
                        DocModel.status == "indexed",
                        or_(*like_conditions)
                    )
                    .limit(20)
                )
                rows = db_result.all()
            else:
                # No keywords: get most recent docs
                db_result = await self.doc_repo.db.execute(
                    select(DocModel, DM)
                    .join(DM, DM.document_id == DocModel.id, isouter=True)
                    .where(DocModel.deleted_at.is_(None), DocModel.status == "indexed")
                    .order_by(DocModel.created_at.desc())
                    .limit(10)
                )
                rows = db_result.all()

            # Score and rank results
            scored: list[tuple[float, DocModel, DM | None]] = []
            for doc, meta in rows:
                score = 0.0
                for kw in keywords:
                    if kw in (doc.original_filename or "").lower(): score += 3.0
                    if meta and kw in (meta.extracted_text or "").lower(): score += 1.5
                    if meta and kw in (meta.summary or "").lower(): score += 2.0
                    if meta and meta.key_topics and any(kw in t.lower() for t in meta.key_topics): score += 2.0
                scored.append((max(score, 0.1), doc, meta))

            scored.sort(key=lambda x: x[0], reverse=True)

            for _, doc, meta in scored[:10]:
                # Build Windows path for this document
                win_path = None
                if meta and getattr(meta, "original_windows_path", None):
                    win_path = meta.original_windows_path
                else:
                    win_path = storage_to_windows_path(doc.storage_path)

                if meta and meta.extracted_text:
                    chunk_size = 1000
                    for i in range(0, min(len(meta.extracted_text), 5000), chunk_size):
                        ct = meta.extracted_text[i:i + chunk_size].strip()
                        if ct:
                            chunks.append({
                                "chunk_id": f"{doc.id}_db_{i}",
                                "content": ct,
                                "document_id": doc.id,
                                "document_name": doc.original_filename,
                                "windows_path": win_path,
                                "page_number": None,
                                "similarity_score": 0.8,
                            })
                elif meta and meta.summary:
                    chunks.append({
                        "chunk_id": f"{doc.id}_summary",
                        "content": meta.summary,
                        "document_id": doc.id,
                        "document_name": doc.original_filename,
                        "windows_path": win_path,
                        "page_number": None,
                        "similarity_score": 0.6,
                    })
                else:
                    # No text at all — at least tell Claude the file exists with its path
                    if win_path:
                        chunks.append({
                            "chunk_id": f"{doc.id}_path_only",
                            "content": f"File: {doc.original_filename}\nType: {doc.mime_type}\nSize: {doc.file_size_bytes} bytes",
                            "document_id": doc.id,
                            "document_name": doc.original_filename,
                            "windows_path": win_path,
                            "page_number": None,
                            "similarity_score": 0.4,
                        })

            if chunks:
                logger.info("answer.db_fulltext_hit", chunks=len(chunks))
                return chunks[:25]

            # ── Step 3: Read files (max 5, only when cache is empty) ────────
            logger.info("answer.file_fallback")
            docs, _ = await self.doc_repo.get_by_collection(None, 0, 5, "indexed")
            await self._read_files_into_cache([(d, None) for d in docs])
            for doc in docs:
                if doc.id in _DOC_TEXT_CACHE:
                    chunks.extend(_DOC_TEXT_CACHE[doc.id][:5])

        except Exception as e:
            logger.warning("answer.direct_load_error", error=str(e))

        logger.info("answer.direct_chunks", count=len(chunks))
        return chunks[:20]

    async def _read_files_into_cache(self, doc_meta_pairs: list) -> None:
        """Read files from storage and cache their text chunks. Max 5 files, timeout 30s."""
        global _DOC_TEXT_CACHE
        if not self.storage:
            return

        from app.services.processing.parser_service import ParserService
        from app.services.processing.ocr_service import OCRService
        parser = ParserService()
        ocr = OCRService()

        for item in doc_meta_pairs[:5]:
            doc = item[0] if isinstance(item, tuple) else item
            if doc.id in _DOC_TEXT_CACHE:
                continue  # already cached
            try:
                from pathlib import Path
                sp = doc.storage_path
                if sp.startswith("/mnt/") and Path(sp).exists():
                    file_bytes = Path(sp).read_bytes()
                elif self.storage:
                    file_bytes = await asyncio.wait_for(
                        self.storage.download(sp), timeout=15.0
                    )
                else:
                    continue

                if ocr.needs_ocr(doc.mime_type):
                    result = await ocr.extract_text(file_bytes, doc.mime_type)
                    text = result.text
                else:
                    result = await parser.parse(file_bytes, doc.mime_type, doc.filename)
                    text = result.text

                if text.strip():
                    doc_chunks = []
                    chunk_size = 800
                    for i in range(0, min(len(text), 8000), chunk_size):  # max 8KB per doc
                        ct = text[i:i + chunk_size].strip()
                        if ct:
                            doc_chunks.append({
                                "chunk_id": f"{doc.id}_chunk_{i}",
                                "content": ct,
                                "document_id": doc.id,
                                "document_name": doc.original_filename,
                                "page_number": None,
                                "similarity_score": 0.5,
                            })
                    _DOC_TEXT_CACHE[doc.id] = doc_chunks
                    logger.info("answer.cached_doc", doc=doc.original_filename, chunks=len(doc_chunks))
            except asyncio.TimeoutError:
                logger.warning("answer.file_timeout", doc=doc.original_filename)
            except Exception as e:
                logger.warning("answer.cache_read_failed", doc=getattr(doc, "original_filename", "?"), error=str(e))

    async def _legacy_load_chunks(self, docs) -> list[dict]:
        chunks = []
        try:
            docs = docs[:12]  # Hard cap: max 12 files to keep response fast
            for doc in docs:
                if doc.status not in ("indexed", "processing"):
                    continue
                try:
                    file_bytes = await self.storage.download(doc.storage_path)
                    if ocr.needs_ocr(doc.mime_type):
                        result = await ocr.extract_text(file_bytes, doc.mime_type)
                        text = result.text
                    else:
                        result = await parser.parse(file_bytes, doc.mime_type, doc.filename)
                        text = result.text

                    if not text.strip():
                        continue

                    # Split into chunks of ~1000 chars
                    chunk_size = 1000
                    for i in range(0, len(text), chunk_size):
                        chunk_text = text[i:i + chunk_size].strip()
                        if chunk_text:
                            chunks.append({
                                "chunk_id": f"{doc.id}_chunk_{i}",
                                "content": chunk_text,
                                "document_id": doc.id,
                                "document_name": doc.original_filename,
                                "page_number": None,
                                "similarity_score": 0.5,
                            })
                except Exception as e:
                    logger.warning("answer.direct_load_failed", doc_id=doc.id, error=str(e))
        except Exception as e:
            logger.warning("answer.direct_load_error", error=str(e))

        logger.info("answer.direct_chunks", count=len(chunks))
        return chunks

    def _build_context(self, chunks: list[dict]) -> str:
        parts = []
        for i, chunk in enumerate(chunks, start=1):
            name = chunk.get("document_name", "Unknown")
            page = chunk.get("page_number"); page = page[0] if isinstance(page, list) else page
            text = chunk.get("content", "")
            win_path = chunk.get("windows_path")
            page_str = f", Page {page}" if page else ""

            header = f'[{i}] Document: "{name}"{page_str}'
            if win_path:
                folder = windows_folder(win_path)
                header += f"\n📁 Windows Path: `{win_path}`"
                header += f"\n📂 Folder: `{folder}`"
            parts.append(f"{header}\n{text}")
        return "\n\n".join(parts)

    async def _detect_file_search_intent(self, query_text: str, conversation_history: list | None = None) -> dict:
        """Use LLM to detect if the query is a file/folder search or a content Q&A."""
        history_text = ""
        if conversation_history:
            history_text = "\n\nRecent conversation context:\n"
            for msg in conversation_history[-4:]:
                role = "User" if msg["role"] == "user" else "Assistant"
                history_text += f"{role}: {msg['content'][:300]}\n"

        prompt = """You are an intelligent assistant for a document management system.

Based on the conversation history and the current user query, decide the best course of action:

- FILE_SEARCH: user wants to find a specific file by name
- FOLDER_SEARCH: user wants to find a folder or list files inside a folder
- CONTENT_QA: user wants to know something about the contents of documents
- DIRECT_ANSWER: the conversation history already contains enough information to answer the user question without any new search

Think carefully before deciding. If the previous assistant response already has the information needed to answer, use DIRECT_ANSWER.

For FILE_SEARCH and FOLDER_SEARCH, extract search_terms as the actual meaningful name only — strip all action words.

Respond ONLY with valid JSON, no explanation, no markdown:
{"intent": "DIRECT_ANSWER", "search_terms": []}
""" + history_text + "\nUser query: " + query_text

        try:
            response = await self.llm.generate("", prompt)
            text = response.content.strip()
            # Strip markdown code fences if present
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            import json as _json
            result = _json.loads(text.strip())
            return result
        except Exception:
            return {"intent": "CONTENT_QA", "search_terms": []}

    async def _search_files_by_path(self, search_terms: list[str], intent: str) -> list[dict]:
        """Smart fuzzy search - handles compound words, partial matches, spelling variations."""
        if not self.doc_repo or not search_terms:
            return []
        try:
            from app.models.document import Document
            import re

            # Smart term expansion - split compound words and generate variations
            expanded_terms = set()
            for term in search_terms:
                expanded_terms.add(term.lower())
                # Split camelCase: BlenheimGlencoe -> Blenheim Glencoe
                split_camel = re.sub(r"([A-Z])", r" ", term).strip().lower()
                if split_camel != term.lower():
                    for part in split_camel.split():
                        if len(part) > 3:
                            expanded_terms.add(part)
                # Split on common separators
                for part in re.split(r"[-_\s]+", term.lower()):
                    if len(part) > 3:
                        expanded_terms.add(part)
                # Add partial - first 5 chars for fuzzy
                if len(term) > 5:
                    expanded_terms.add(term[:5].lower())

            # Build OR conditions with all expanded terms
            conditions = []
            for term in expanded_terms:
                term_pattern = f"%{term}%"
                conditions.append(func.lower(Document.storage_path).like(term_pattern))
                conditions.append(func.lower(Document.original_filename).like(term_pattern))

            stmt = (
                select(Document)
                .where(Document.deleted_at.is_(None))
                .where(or_(*conditions))
                .order_by(Document.original_filename)
                .limit(200)
            )
            result = await self.doc_repo.db.execute(stmt)
            docs = result.scalars().all()

            # Score and rank results by relevance
            def relevance_score(doc):
                score = 0
                path_lower = doc.storage_path.lower()
                name_lower = doc.original_filename.lower()
                for term in search_terms:
                    t = term.lower()
                    if t in path_lower:
                        score += 3
                    if t in name_lower:
                        score += 5
                for term in expanded_terms:
                    if term in path_lower:
                        score += 1
                    if term in name_lower:
                        score += 2
                return score

            docs_sorted = sorted(docs, key=relevance_score, reverse=True)

            # Group by folder
            folder_map = {}
            for doc in docs_sorted:
                parts = doc.storage_path.rsplit("/", 1)
                folder = parts[0] if len(parts) > 1 else ""
                if folder not in folder_map:
                    folder_map[folder] = []
                folder_map[folder].append({
                    "document_id": doc.id,
                    "filename": doc.original_filename,
                    "storage_path": doc.storage_path,
                    "folder": folder,
                })

            results = []
            for folder, files in folder_map.items():
                for f in files:
                    results.append(f)
            return results

        except Exception as e:
            logger.error("file_search.failed", error=str(e))
            return []

    async def _format_file_results(self, query_text: str, results: list[dict], intent: str) -> tuple:
        """Fast Python formatting - no LLM call. Groups files by folder with paths and counts."""
        if not results:
            return ("\u274c I could not find any files or folders matching your search. Please try different keywords or check the spelling.", 0, 0)

        folder_map = {}
        for r in results:
            folder_map.setdefault(r["folder"], []).append(r["filename"])

        total_files = len(results)
        total_folders = len(folder_map)

        lines = [f"Found **{total_files}** file(s) across **{total_folders}** folder(s) for *{query_text}*:", ""]
        for folder, files in folder_map.items():
            lines.append(f"\U0001F4C1 **{folder}**")
            lines.append(f"*File Count: {len(files)}*")
            for i, fname in enumerate(files, 1):
                lines.append(f"{i}. {fname}")
            lines.append("")

        lines.append("---")
        lines.append(f"### \U0001F4CC Summary")
        lines.append(f"Found {total_files} matching file(s) organized across {total_folders} folder(s). Use the sources below to view, download, or copy the path of any file.")

        return ("\n".join(lines), 0, 0)


    async def answer(
        self,
        query_id: str,
        query_text: str,
        collection_ids: list[str] | None,
        filters: dict | None,
        user_id: str | None,
        request_id: str | None = None,
        session_id: str | None = None,
    ) -> dict:
        t0 = time.monotonic()
        # Fetch conversation history for memory
        conversation_history = []
        if session_id:
            try:
                session = await self.query_repo.get_session_with_history(session_id)
                if session and session.queries:
                    for q in session.queries[-5:]:  # last 5 turns
                        if q.answer and q.query_text != query_text:
                            conversation_history.append({"role": "user", "content": q.query_text})
                            conversation_history.append({"role": "assistant", "content": q.answer.answer_text[:3000]})
            except Exception:
                pass
        self._conversation_history = conversation_history

        # Step 0: Detect if this is a file/folder search intent
        intent_result = await self._detect_file_search_intent(query_text, conversation_history)
        intent = intent_result.get("intent", "CONTENT_QA")
        search_terms = intent_result.get("search_terms", [])
        logger.info("answer.intent", query_id=query_id, intent=intent, terms=search_terms)
        if intent == "DIRECT_ANSWER":
            history_context = ""
            for msg in conversation_history:
                role = "User" if msg["role"] == "user" else "Assistant"
                history_context += role + ": " + msg['content'][:3000] + "\n\n"
            direct_prompt = f"Based on this conversation:\n\n{history_context}\nAnswer the following question using only the information already in the conversation above:\n{query_text}"
            direct_response = await self.llm.generate("You are a helpful assistant. Answer the user question based only on the conversation history provided.", direct_prompt)
            answer_text = direct_response.content
            total_ms = int((time.monotonic() - t0) * 1000)
            saved_answer = await self.query_repo.save_answer(query_id, {
                "answer_text": answer_text,
                "model_used": direct_response.model,
                "confidence_score": 1.0,
                "prompt_tokens": direct_response.prompt_tokens,
                "completion_tokens": direct_response.completion_tokens,
                "total_time_ms": total_ms,
                "chunks_retrieved": 0,
                "chunks_used": 0,
            })
            await self.query_repo.update_query_status(query_id, "completed")
            return {"answer": saved_answer, "citations": []}

        if intent in ("FILE_SEARCH", "FOLDER_SEARCH", "FOLLOWUP_FILE"):
            file_results = await self._search_files_by_path(search_terms, intent)
            answer_text, fmt_prompt_tokens, fmt_completion_tokens = await self._format_file_results(query_text, file_results, intent)
            citations = [
                {
                    "citation_index": i + 1,
                    "document_id": r["document_id"],
                    "document_name": r["filename"],
                    "storage_path": r["storage_path"],
                    "page_number": None,
                    "chunk_id": None,
                    "chunk_text": None,
                    "relevance_score": None,
                }
                for i, r in enumerate(file_results[:200])
            ]
            total_ms = int((time.monotonic() - t0) * 1000)
            saved_answer = await self.query_repo.save_answer(query_id, {
                "answer_text": answer_text,
                "model_used": "file-search",
                "confidence_score": 1.0,
                "prompt_tokens": fmt_prompt_tokens,
                "completion_tokens": fmt_completion_tokens,
                "total_time_ms": total_ms,
                "chunks_retrieved": len(file_results),
                "chunks_used": len(file_results),
            })
            try:
                await self.query_repo.save_citations(saved_answer.id, citations)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("file-search save_citations failed")
                raise
            await self.query_repo.update_query_status(query_id, "completed")
            return {"answer": saved_answer, "citations": citations}

        # Step 1: Try RAGFlow retrieval — cache avoids hitting ES for repeated queries
        dataset_ids = await self._get_dataset_ids(collection_ids)
        chunks = await _cached_retrieve(self.ragflow, query_text, dataset_ids, filters)
        retrieval_ms = int((time.monotonic() - t0) * 1000)
        logger.info("answer.retrieved", query_id=query_id, chunk_count=len(chunks))

        # Step 2: Fallback — load directly from storage if RAGFlow has nothing
        # Uses keyword pre-filter to load only RELEVANT documents (fast!)
        if not chunks:
            logger.info("answer.fallback_direct", query_id=query_id)
            chunks = await self._load_chunks_directly(query_text)

        # Step 3: Rerank
        if chunks:
            top_chunks = await asyncio.get_event_loop().run_in_executor(
                None, self.reranker.rerank, query_text, chunks, 10
            )
        else:
            top_chunks = []
        logger.info("answer.reranked", query_id=query_id, top_count=len(top_chunks))

        # Step 4: Build context and call LLM (Claude or Gemma — via LLMProvider abstraction)
        context = self._build_context(top_chunks)
        user_message = f"""Context Documents:
{context}

Question: {query_text}

REQUIRED: Your response MUST end with exactly this structure after a --- divider:

### 📌 Summary
Write 2-3 sentences synthesizing the key findings specific to this question.

### 💡 You might also want to ask:
- [specific follow-up question 1 based on what was just discussed]
- [specific follow-up question 2 based on what was just discussed]
- [specific follow-up question 3 based on what was just discussed]

Do not skip this conclusion. It is mandatory for every response."""

        t1 = time.monotonic()
        self.llm._conversation_history = self._conversation_history
        llm_response = await self.llm.generate(SYSTEM_PROMPT, user_message)
        llm_ms = int((time.monotonic() - t1) * 1000)

        citation_list = self.citations.extract_citations(llm_response.content, top_chunks)
        total_ms = int((time.monotonic() - t0) * 1000)

        answer_data = {
            "answer_text": llm_response.content,
            "model_used": llm_response.model,
            "prompt_tokens": llm_response.prompt_tokens,
            "completion_tokens": llm_response.completion_tokens,
            "retrieval_time_ms": retrieval_ms,
            "llm_time_ms": llm_ms,
            "total_time_ms": total_ms,
            "chunks_retrieved": len(chunks),
            "chunks_used": len(top_chunks),
            "confidence_score": round(top_chunks[0].get("rerank_score", 0.5), 4) if top_chunks else 0.0,
        }
        saved_answer = await self.query_repo.save_answer(query_id, answer_data)
        try:
            await self.query_repo.save_citations(saved_answer.id, citation_list)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("save_citations failed")
            raise
        await self.query_repo.update_query_status(query_id, "completed")

        await self.audit_repo.log(
            "query.answered", user_id=user_id, resource_type="query", resource_id=query_id,
            request_id=request_id,
            event_data={"model": llm_response.model, "total_ms": total_ms, "chunks_used": len(top_chunks)},
        )

        return {"answer": saved_answer, "citations": citation_list}

    async def stream_answer(
        self,
        query_id: str,
        query_text: str,
        collection_ids: list[str] | None,
        filters: dict | None,
        user_id: str | None,
        request_id: str | None = None,
        session_id: str | None = None,
    ):
        """
        Streaming version — uses self.llm.stream_generate() which works for both
        Gemma (Ollama stream=True via OpenAI-compatible API).
        Yields text deltas then saves answer to DB after stream completes.
        """
        t0 = time.monotonic()

        # Conversation history for memory + intent
        conversation_history = []
        if session_id:
            try:
                session = await self.query_repo.get_session_with_history(session_id)
                if session and session.queries:
                    for q in session.queries[-5:]:
                        if q.answer and q.query_text != query_text:
                            conversation_history.append({"role": "user", "content": q.query_text})
                            conversation_history.append({"role": "assistant", "content": q.answer.answer_text[:3000]})
            except Exception:
                pass

        # Step 0: file/folder search intent (mirror answer())
        intent_result = await self._detect_file_search_intent(query_text, conversation_history)
        intent = intent_result.get("intent", "CONTENT_QA")
        search_terms = intent_result.get("search_terms", [])
        logger.info("stream.intent", query_id=query_id, intent=intent, terms=search_terms)

        if intent in ("FILE_SEARCH", "FOLDER_SEARCH", "FOLLOWUP_FILE"):
            yield "__PROGRESS__:Searching files..."
            file_results = await self._search_files_by_path(search_terms, intent)
            answer_text, fmt_pt, fmt_ct = await self._format_file_results(query_text, file_results, intent)
            yield answer_text
            citations = [
                {
                    "citation_index": i + 1,
                    "document_id": r["document_id"],
                    "document_name": r["filename"],
                    "storage_path": r["storage_path"],
                    "page_number": None,
                    "chunk_id": None,
                    "chunk_text": None,
                    "relevance_score": None,
                }
                for i, r in enumerate(file_results[:200])
            ]
            total_ms = int((time.monotonic() - t0) * 1000)
            saved_answer = await self.query_repo.save_answer(query_id, {
                "answer_text": answer_text,
                "model_used": "file-search",
                "confidence_score": 1.0,
                "prompt_tokens": fmt_pt,
                "completion_tokens": fmt_ct,
                "total_time_ms": total_ms,
                "chunks_retrieved": len(file_results),
                "chunks_used": len(file_results),
            })
            try:
                await self.query_repo.save_citations(saved_answer.id, citations)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("stream file-search save_citations failed")
                raise
            await self.query_repo.update_query_status(query_id, "completed")
            return

        yield "__PROGRESS__:Analysing your query..."
        yield "__PROGRESS__:Searching through documents..."
        # Retrieve chunks — same cache as answer()
        dataset_ids = await self._get_dataset_ids(collection_ids)
        chunks = await _cached_retrieve(self.ragflow, query_text, dataset_ids, filters)
        if not chunks:
            chunks = await self._load_chunks_directly(query_text)

        if chunks:
            yield "__PROGRESS__:Ranking the most relevant results..."
            top_chunks = await asyncio.get_event_loop().run_in_executor(
                None, self.reranker.rerank, query_text, chunks, 10
            )
        else:
            top_chunks = []

        yield "__PROGRESS__:Generating answer..."
        context = self._build_context(top_chunks)
        user_message = f"""Context Documents:
{context}

Question: {query_text}

REQUIRED: Your response MUST end with exactly this structure after a --- divider:

### 📌 Summary
Write 2-3 sentences synthesizing the key findings specific to this question.

### 💡 You might also want to ask:
- [specific follow-up question 1 based on what was just discussed]
- [specific follow-up question 2 based on what was just discussed]
- [specific follow-up question 3 based on what was just discussed]

Do not skip this conclusion. It is mandatory for every response."""

        full_text = ""
        model_used = settings_model()

        async for delta in self.llm.stream_generate(SYSTEM_PROMPT, user_message):
            full_text += delta
            yield delta

        # Save completed answer to DB
        total_ms = int((time.monotonic() - t0) * 1000)
        citation_list = self.citations.extract_citations(full_text, top_chunks)
        answer_data = {
            "answer_text": full_text,
            "model_used": model_used,
            "total_time_ms": total_ms,
            "chunks_retrieved": len(chunks),
            "chunks_used": len(top_chunks),
            "confidence_score": round(top_chunks[0].get("rerank_score", 0.5), 4) if top_chunks else 0.0,
        }
        saved_answer = await self.query_repo.save_answer(query_id, answer_data)
        try:
            await self.query_repo.save_citations(saved_answer.id, citation_list)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("save_citations failed")
            raise
        await self.query_repo.update_query_status(query_id, "completed")


def settings_model() -> str:
    """Returns the Gemma model name configured in .env (OLLAMA_MODEL)."""
    from app.config import settings
    return settings.ollama_model
