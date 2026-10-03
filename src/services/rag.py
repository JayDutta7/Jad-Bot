import os
import uuid

try:
    import chromadb
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False

try:
    from pypdf import PdfReader
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False

class DocumentRAGService:
    def __init__(self, db_dir="./chroma_docs_db"):
        self.chroma_available = CHROMA_AVAILABLE
        self.pypdf_available = PYPDF_AVAILABLE
        
        if self.chroma_available:
            self.client = chromadb.PersistentClient(path=db_dir)
            self.collection = self.client.get_or_create_collection(name="jad_documents")

    def _chunk_text(self, text: str, chunk_size=500, overlap=50) -> list[str]:
        chunks = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunks.append(text[start:end])
            if end == len(text):
                break
            start += chunk_size - overlap
        return chunks

    def ingest_pdf(self, file_path: str, doc_name: str) -> int:
        if not self.pypdf_available or not self.chroma_available:
            return 0
            
        try:
            reader = PdfReader(file_path)
            chunks_added = 0
            
            for i, page in enumerate(reader.pages):
                text = page.extract_text()
                if text:
                    chunks = self._chunk_text(text)
                    for chunk in chunks:
                        chunk_id = str(uuid.uuid4())
                        self.collection.add(
                            documents=[chunk],
                            metadatas=[{"doc_name": doc_name, "page_number": i + 1}],
                            ids=[chunk_id]
                        )
                        chunks_added += 1
            return chunks_added
        except Exception as e:
            print(f"Error ingesting PDF: {e}")
            return 0

    def query_documents(self, query: str, n_results: int = 3) -> list[dict]:
        if not self.chroma_available:
            return []
            
        try:
            results = self.collection.query(
                query_texts=[query],
                n_results=n_results
            )
            
            response = []
            if results and "documents" in results and results["documents"]:
                for i in range(len(results["documents"][0])):
                    response.append({
                        "content": results["documents"][0][i],
                        "metadata": results["metadatas"][0][i] if "metadatas" in results and results["metadatas"] else {}
                    })
            return response
        except Exception as e:
            print(f"Error querying documents: {e}")
            return []
