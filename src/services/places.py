import logging
from src.core.config import CRW_API_KEY

try:
    from crw import CrwClient
    CRW_AVAILABLE = True
except ImportError:
    CRW_AVAILABLE = False

class PlacesService:
    def __init__(self):
        self.crw_client = None
        if CRW_AVAILABLE:
            try:
                if CRW_API_KEY:
                    self.crw_client = CrwClient(api_url="https://fastcrw.com/api", api_key=CRW_API_KEY)
                else:
                    self.crw_client = CrwClient()
            except Exception as e:
                logging.warning(f"Failed to initialize CrwClient for Places: {e}")

    def find_places(self, query: str, location: str = "", category: str = "food") -> list[dict]:
        if not self.crw_client:
            return [{"name": "Search Unavailable", "description": "Live search is not configured.", "address": ""}]
            
        search_query = f"best {category} {query} in {location}".strip()
        try:
            response = self.crw_client.search(search_query)
            items = response.get("results", []) if isinstance(response, dict) else response
            
            results = []
            for r in items[:3]:
                results.append({
                    "name": r.get("title", "No Title"),
                    "description": r.get("content", r.get("markdown", "")),
                    "url": r.get("url", ""),
                    "address": "See URL for details"
                })
            return results
        except Exception as e:
            logging.error(f"Places search error: {e}")
            return [{"error": f"Failed to find places: {e}"}]
