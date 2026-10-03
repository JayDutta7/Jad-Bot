import os
import uuid
from datetime import datetime

try:
    import chromadb
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False
    import sqlite3

class MemoryService:
    def __init__(self, db_dir="./chroma_db", fallback_db="jad_memories.db"):
        self.chroma_available = CHROMA_AVAILABLE
        self.fallback_db = fallback_db
        
        if self.chroma_available:
            self.client = chromadb.PersistentClient(path=db_dir)
            self.collection = self.client.get_or_create_collection(name="jad_user_memory")
        else:
            self._init_sqlite_fallback()

    def _init_sqlite_fallback(self):
        with sqlite3.connect(self.fallback_db) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    category TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
            """)
            conn.commit()

    def save_memory(self, text: str, category: str = "general") -> str:
        memory_id = str(uuid.uuid4())
        timestamp = datetime.now().isoformat()
        
        if self.chroma_available:
            self.collection.add(
                documents=[text],
                metadatas=[{"category": category, "timestamp": timestamp}],
                ids=[memory_id]
            )
        else:
            with sqlite3.connect(self.fallback_db) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO memories (id, text, category, timestamp) VALUES (?, ?, ?, ?)",
                    (memory_id, text, category, timestamp)
                )
                conn.commit()
                
        return memory_id

    def recall_memories(self, query: str, n_results: int = 3) -> list[str]:
        if self.chroma_available:
            results = self.collection.query(
                query_texts=[query],
                n_results=n_results
            )
            if results and "documents" in results and results["documents"]:
                return results["documents"][0]
            return []
        else:
            # Simple fallback SQLite search
            keywords = query.lower().split()
            with sqlite3.connect(self.fallback_db) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT text FROM memories")
                all_memories = cursor.fetchall()
                
            scored_memories = []
            for (mem_text,) in all_memories:
                score = sum(1 for kw in keywords if kw in mem_text.lower())
                if score > 0:
                    scored_memories.append((score, mem_text))
            
            scored_memories.sort(key=lambda x: x[0], reverse=True)
            return [mem for _, mem in scored_memories[:n_results]]
