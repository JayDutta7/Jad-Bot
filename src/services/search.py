import os
import logging
from src.core.config import CRW_API_KEY

try:
    from crw import CrwClient
    CRW_AVAILABLE = True
except ImportError:
    CRW_AVAILABLE = False

class SearchService:
    def __init__(self):
        self.client = None
        if CRW_AVAILABLE:
            try:
                if CRW_API_KEY:
                    self.client = CrwClient(api_url="https://fastcrw.com/api", api_key=CRW_API_KEY)
                else:
                    self.client = CrwClient() # Zero-config mode
            except Exception as e:
                logging.warning(f"Failed to initialize CrwClient: {e}")
        else:
            logging.warning("fastCRW library missing. Search will be disabled.")

    def search(self, query: str, max_results: int = 4) -> list[dict]:
        if not self.client:
            return [{"title": "Search Unavailable", "content": "Live web search is not configured. Please install crw.", "url": ""}]
        
        try:
            # fastCRW .search method returns a list of result dictionaries directly or a dict with results
            response = self.client.search(query)
            results = []
            
            # Handle both list and dict response formats just in case
            items = response.get("results", []) if isinstance(response, dict) else response
            
            for r in items[:max_results]:
                results.append({
                    "title": r.get("title", "No Title"),
                    "content": r.get("content", r.get("markdown", "")),
                    "url": r.get("url", "")
                })
            return results
        except Exception as e:
            logging.error(f"Search API error: {e}")
            return [{"title": "Search Error", "content": f"Could not perform search: {e}", "url": ""}]
