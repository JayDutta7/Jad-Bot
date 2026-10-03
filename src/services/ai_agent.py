"""Jad-Bot Gemini Live Q&A with Google Search Grounding.

Uses the Google GenAI SDK (`gemini-2.5-flash`) with Google Search Grounding
to answer real-time, time-sensitive, and general knowledge questions.
Formats dual outputs:
1. Markdown-friendly reply with search sources for the Web UI transcript.
2. Natural, plain-text spoken reply optimized for Text-to-Speech synthesis.
"""
import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from src.core.config import GEMINI_API_KEY, GEMINI_MODEL, USER_TITLE
from src.services.news import clean_tts_text
from src.services.tools.task_manager import add_task, get_calendar_events, list_tasks, log_note_or_reflection

logger = logging.getLogger("JadBot.AIAgent")

SYSTEM_INSTRUCTION = (
    "You are J.A.D., an ultra-intelligent, concise, and helpful personal daily AI assistant. "
    "The user is speaking to you or viewing a dashboard. Keep answers conversational, factual, "
    f"and under 3 sentences unless complex technical detail is requested. Address the user as {USER_TITLE}. "
    "When answering real-time or time-sensitive questions (news, sports, weather, current events), "
    "rely on the search tool grounding."
)


class GeminiSearchAgent:
    """Answers real-time questions via Gemini 2.5 Flash with Google Search Grounding."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY", "")
        self.model = model or GEMINI_MODEL or "gemini-2.5-flash"
        self._sdk_client = None
        self._init_sdk()

    def _init_sdk(self):
        """Initializes google-genai Client if installed and API key present."""
        if not self.api_key:
            logger.info("[AIAgent] GEMINI_API_KEY not configured. Running in fallback mode.")
            return

        try:
            from google import genai
            self._sdk_client = genai.Client(api_key=self.api_key)
            logger.info("[AIAgent] Initialized Google GenAI SDK with model: %s", self.model)
        except ImportError:
            logger.info("[AIAgent] 'google-genai' SDK not installed; using standard library REST engine with Search Grounding.")
            self._sdk_client = None
        except Exception as e:
            logger.debug("[AIAgent] SDK initialization notice: %s", e)
            self._sdk_client = None

    def ask(self, user_prompt: str) -> Dict[str, Any]:
        """Processes user prompt and returns {status, reply, spoken_reply, grounding_chunks}."""
        clean_prompt = user_prompt.strip()
        if not clean_prompt:
            return {
                "status": "ok",
                "reply": f"How may I help you, {USER_TITLE}?",
                "spoken_reply": f"How may I help you, {USER_TITLE}?",
                "grounding_chunks": []
            }

        # 1. Fast-path intent matching for personal task/calendar actions
        task_action_reply = self._handle_task_actions_if_matched(clean_prompt)
        if task_action_reply:
            return {
                "status": "ok",
                "reply": task_action_reply,
                "spoken_reply": clean_tts_text(task_action_reply),
                "grounding_chunks": []
            }

        # 2. Try official Google GenAI SDK with Search Grounding
        if self._sdk_client and self.api_key:
            res = self._ask_via_sdk(clean_prompt)
            if res:
                return res

        # 3. Try Gemini REST API with Live Google Search Grounding
        if self.api_key:
            res = self._ask_via_rest(clean_prompt)
            if res:
                return res

        # 4. Offline heuristic / local fallback
        return self._offline_fallback_reply(clean_prompt)

    def _ask_via_sdk(self, prompt: str) -> Optional[Dict[str, Any]]:
        """Invokes Gemini 2.5 Flash using official google-genai SDK with Search Grounding."""
        try:
            from google.genai import types

            response = self._sdk_client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.3,
                ),
            )

            raw_text = response.text or ""
            grounding_chunks = []

            # Extract search grounding sources from response candidates
            if hasattr(response, "candidates") and response.candidates:
                c = response.candidates[0]
                if hasattr(c, "grounding_metadata") and c.grounding_metadata:
                    gm = c.grounding_metadata
                    if hasattr(gm, "grounding_chunks") and gm.grounding_chunks:
                        for chunk in gm.grounding_chunks:
                            web = getattr(chunk, "web", None)
                            if web:
                                title = getattr(web, "title", "Source")
                                uri = getattr(web, "uri", "")
                                if uri and {"title": title, "url": uri} not in grounding_chunks:
                                    grounding_chunks.append({"title": title, "url": uri})

            spoken = clean_tts_text(raw_text)
            return {
                "status": "ok",
                "reply": raw_text.strip(),
                "spoken_reply": spoken,
                "grounding_chunks": grounding_chunks[:4]
            }
        except Exception as e:
            logger.warning("[AIAgent SDK Error]: %s. Falling back to REST grounding engine.", e)
            return None

    def _ask_via_rest(self, prompt: str) -> Optional[Dict[str, Any]]:
        """Queries Google Gemini REST endpoint directly with Google Search Grounding."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"

        payload = {
            "system_instruction": {
                "parts": [{"text": SYSTEM_INSTRUCTION}]
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": prompt}]
                }
            ],
            "tools": [
                {
                    "googleSearch": {}
                }
            ]
        }

        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=12) as response:
                res_data = json.loads(response.read().decode("utf-8"))

            candidates = res_data.get("candidates", [])
            if not candidates:
                return None

            c = candidates[0]
            parts = c.get("content", {}).get("parts", [])
            text_pieces = [p.get("text", "") for p in parts if "text" in p]
            full_text = " ".join(text_pieces).strip()

            # Extract search grounding sources
            grounding_chunks = []
            gm = c.get("groundingMetadata", {})
            for chunk in gm.get("groundingChunks", []):
                web = chunk.get("web", {})
                if web and web.get("uri"):
                    grounding_chunks.append({
                        "title": web.get("title") or "Source",
                        "url": web.get("uri")
                    })

            if full_text:
                spoken = clean_tts_text(full_text)
                return {
                    "status": "ok",
                    "reply": full_text,
                    "spoken_reply": spoken,
                    "grounding_chunks": grounding_chunks[:4]
                }
        except urllib.error.HTTPError as e:
            # If 404 on model name, try gemini-1.5-flash as compatibility fallback
            if e.code == 404 and self.model != "gemini-1.5-flash":
                self.model = "gemini-1.5-flash"
                return self._ask_via_rest(prompt)
            logger.warning("[AIAgent REST HTTPError]: %s", e)
        except Exception as e:
            logger.warning("[AIAgent REST Error]: %s", e)

        return None

    def _handle_task_actions_if_matched(self, text: str) -> Optional[str]:
        """Executes task manager tools if query is an actionable productivity command."""
        lower = text.lower().strip()

        # Add task
        if any(lower.startswith(p) for p in ["add task", "todo", "new task", "remind me to", "create task"]):
            clean_title = re.sub(r'^(?:add\s+task|todo|new\s+task|remind\s+me\s+to|create\s+task)\s*(?::|to)?\s*', '', text, flags=re.I).strip()
            priority = "high" if "urgent" in lower or "high" in lower else "medium"
            if clean_title:
                res = add_task(title=clean_title, priority=priority, due_date="today")
                return f"{res} Added to your agenda, {USER_TITLE}."

        # List tasks
        if any(k in lower for k in ["what are my tasks", "list tasks", "my tasks", "show tasks", "todo list"]):
            status = "completed" if "completed" in lower else "pending"
            return list_tasks(status=status)

        # Calendar
        if any(k in lower for k in ["calendar", "schedule", "my agenda", "what's on for today", "meetings"]):
            day = "tomorrow" if "tomorrow" in lower else "today"
            return get_calendar_events(day=day)

        # Log reflection
        if any(lower.startswith(p) for p in ["log reflection", "reflection", "journal", "note"]):
            clean_note = re.sub(r'^(?:log\s+reflection|reflection|journal|note)\s*(?::|-)?\s*', '', text, flags=re.I).strip()
            if clean_note:
                res = log_note_or_reflection(clean_note)
                return f"{res} Logged into your journal, {USER_TITLE}."

        return None

    def _offline_fallback_reply(self, prompt: str) -> Dict[str, Any]:
        """Provides a natural spoken reply when Google GenAI is offline or key is missing."""
        lower = prompt.lower().strip()

        if any(k in lower for k in ["news", "headline", "headlines", "world news"]):
            from src.services.news import get_morning_news_speech
            news = get_morning_news_speech()
            return {"status": "ok", "reply": news, "spoken_reply": news, "grounding_chunks": []}

        if any(k in lower for k in ["weather", "temperature", "forecast", "rain", "umbrella"]):
            from src.services.weather import get_current_weather
            w = get_current_weather()
            txt = w.get("spoken_text", f"Weather is currently {w.get('temp_c')} degrees Celsius.")
            return {"status": "ok", "reply": txt, "spoken_reply": txt, "grounding_chunks": []}

        fallback_text = (
            f"I have received your request, {USER_TITLE}. "
            "I am ready to assist you with tasks, calendar events, weather reports, and world news."
        )
        return {
            "status": "ok",
            "reply": fallback_text,
            "spoken_reply": fallback_text,
            "grounding_chunks": []
        }


# Global singleton
_search_agent_instance: Optional[GeminiSearchAgent] = None


def get_search_agent() -> GeminiSearchAgent:
    """Returns singleton instance of GeminiSearchAgent."""
    global _search_agent_instance
    if _search_agent_instance is None:
        _search_agent_instance = GeminiSearchAgent()
    return _search_agent_instance


def ask_grounded_gemini(message: str) -> Dict[str, Any]:
    """Helper function to query Gemini with Search Grounding."""
    return get_search_agent().ask(message)
