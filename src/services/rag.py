"""Document RAG Service with path validation, size limits, and structured logging."""
import logging
import os
import uuid
from typing import Any, Dict, List, Optional

try:
    import chromadb  # type: ignore
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False

try:
    from pypdf import PdfReader  # type: ignore
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False

try:
    from src.core.config import BASE_DIR, CHROMA_DOCS_DIR
    from src.core.validation import SchemaValidationError, validate_safe_path
except ImportError:
    BASE_DIR = os.getcwd()
    CHROMA_DOCS_DIR = "./chroma_docs_db"
    from src.core.validation import SchemaValidationError, validate_safe_path

logger = logging.getLogger("JadBot.RAG")
MAX_PDF_BYTES = 50 * 1024 * 1024  # 50 MB


class DocumentRAGService:
    """Ingests PDF documents securely and queries relevant document chunks."""

    def __init__(self, db_dir: Optional[str] = None, allowed_doc_dirs: Optional[List[str]] = None):
        self.chroma_available = CHROMA_AVAILABLE
        self.pypdf_available = PYPDF_AVAILABLE
        self.db_dir = os.path.abspath(db_dir or CHROMA_DOCS_DIR)
        self.allowed_doc_dirs = allowed_doc_dirs

        if self.chroma_available:
            os.makedirs(self.db_dir, exist_ok=True)
            self.client = chromadb.PersistentClient(path=self.db_dir)
            self.collection = self.client.get_or_create_collection(name="jad_documents")

    def _chunk_text(self, text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
        chunks: List[str] = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunks.append(text[start:end])
            if end == len(text):
                break
            start += max(1, chunk_size - overlap)
        return chunks

    def ingest_pdf(self, file_path: str, doc_name: str) -> int:
        if not self.pypdf_available or not self.chroma_available:
            return 0

        try:
            safe_path = validate_safe_path(
                file_path,
                allowed_dirs=self.allowed_doc_dirs,
                allowed_extensions=[".pdf"],
            )
            if not os.path.isfile(safe_path):
                logger.warning("[RAG] PDF file not found: %s", safe_path)
                return 0
            if os.path.getsize(safe_path) > MAX_PDF_BYTES:
                logger.warning("[RAG] PDF exceeds maximum 50MB size limit.")
                return 0

            reader = PdfReader(safe_path)
            chunks_added = 0
            clean_doc_name = str(doc_name or os.path.basename(safe_path)).strip()[:120]

            for i, page in enumerate(reader.pages):
                text = page.extract_text()
                if text:
                    for chunk in self._chunk_text(text):
                        chunk_id = str(uuid.uuid4())
                        self.collection.add(
                            documents=[chunk],
                            metadatas=[{"doc_name": clean_doc_name, "page_number": i + 1}],
                            ids=[chunk_id],
                        )
                        chunks_added += 1
            return chunks_added
        except SchemaValidationError as exc:
            logger.warning("[RAG Path Rejected]: %s", exc)
            return 0
        except Exception as exc:
            logger.warning("[RAG Ingest Error]: %s", exc)
            return 0

    def query_documents(self, query: str, n_results: int = 3) -> List[Dict[str, Any]]:
        if not self.chroma_available:
            return []

        safe_n = max(1, min(int(n_results), 20))
        try:
            results = self.collection.query(query_texts=[str(query)], n_results=safe_n)
            response: List[Dict[str, Any]] = []
            if results and "documents" in results and results["documents"]:
                docs = results["documents"][0]
                metas = results.get("metadatas", [[]])[0] if results.get("metadatas") else []
                for i, doc_text in enumerate(docs):
                    response.append({
                        "content": doc_text,
                        "metadata": metas[i] if i < len(metas) else {},
                    })
            return response
        except Exception as exc:
            logger.warning("[RAG Query Error]: %s", exc)
            return []
