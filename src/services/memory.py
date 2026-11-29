"""Vector / SQLite Memory Service with proper connection lifecycle."""
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator, List, Optional
from zoneinfo import ZoneInfo

try:
    import chromadb  # type: ignore
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False

try:
    from src.core.config import CHROMA_MEM_DIR, MEMORIES_DB_PATH, TIMEZONE
except ImportError:
    CHROMA_MEM_DIR = "./chroma_db"
    MEMORIES_DB_PATH = "jad_memories.db"
    TIMEZONE = "Asia/Kolkata"


class MemoryService:
    """Stores and recalls semantic/keyword memories with SQLite fallback."""

    def __init__(self, db_dir: Optional[str] = None, fallback_db: Optional[str] = None):
        self.chroma_available = CHROMA_AVAILABLE
        self.fallback_db = os.path.abspath(fallback_db or MEMORIES_DB_PATH)
        self.db_dir = os.path.abspath(db_dir or CHROMA_MEM_DIR)

        if self.chroma_available:
            os.makedirs(self.db_dir, exist_ok=True)
            self.client = chromadb.PersistentClient(path=self.db_dir)
            self.collection = self.client.get_or_create_collection(name="jad_user_memory")
        else:
            db_parent = os.path.dirname(self.fallback_db)
            if db_parent and not os.path.exists(db_parent):
                os.makedirs(db_parent, exist_ok=True)
            self._init_sqlite_fallback()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.fallback_db, timeout=10.0)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _now_iso(self) -> str:
        try:
            return datetime.now(ZoneInfo(TIMEZONE)).isoformat()
        except Exception:
            return datetime.now().isoformat()

    def _init_sqlite_fallback(self) -> None:
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    category TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
            """)

    def save_memory(self, text: str, category: str = "general") -> str:
        clean_text = str(text or "").strip()
        if not clean_text:
            raise ValueError("Memory text cannot be empty.")

        memory_id = str(uuid.uuid4())
        timestamp = self._now_iso()
        clean_cat = str(category or "general").strip().lower()

        if self.chroma_available:
            self.collection.add(
                documents=[clean_text],
                metadatas=[{"category": clean_cat, "timestamp": timestamp}],
                ids=[memory_id],
            )
        else:
            with self._get_connection() as conn:
                conn.execute(
                    "INSERT INTO memories (id, text, category, timestamp) VALUES (?, ?, ?, ?)",
                    (memory_id, clean_text, clean_cat, timestamp),
                )

        return memory_id

    def recall_memories(self, query: str, n_results: int = 3) -> List[str]:
        safe_n = max(1, min(int(n_results), 25))
        if self.chroma_available:
            results = self.collection.query(query_texts=[str(query)], n_results=safe_n)
            if results and "documents" in results and results["documents"]:
                return list(results["documents"][0])
            return []

        keywords = str(query or "").lower().split()
        if not keywords:
            return []
        with self._get_connection() as conn:
            all_memories = conn.execute("SELECT text FROM memories").fetchall()

        scored_memories = []
        for (mem_text,) in all_memories:
            score = sum(1 for kw in keywords if kw in mem_text.lower())
            if score > 0:
                scored_memories.append((score, mem_text))

        scored_memories.sort(key=lambda x: x[0], reverse=True)
        return [mem for _, mem in scored_memories[:safe_n]]
