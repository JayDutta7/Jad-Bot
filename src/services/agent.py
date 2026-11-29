"""Jad-Bot GenAI Agent: Function Calling & Action Execution with Gemini.

Integrates Google GenAI SDK / REST with callable tools (`add_task`, `list_tasks`,
`get_calendar_events`, `log_note_or_reflection`), separates system instructions from
user input, validates responses & tool arguments, redacts secrets, and falls back
gracefully offline.
"""
import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from src.core.config import GEMINI_API_KEY, GEMINI_MODEL, USER_TITLE, get_time_of_day_greeting
from src.core.logging_config import redact_sensitive
from src.core.memory import get_memory
from src.services.news import clean_tts_text
from src.services.tools.task_manager import (
    AGENT_TOOL_ALLOWED_ARGS,
    AGENT_TOOL_SCHEMAS,
    AGENT_TOOLS,
    add_task,
    complete_task,
    get_calendar_events,
    list_tasks,
    log_note_or_reflection,
)

logger = logging.getLogger("JadBot.Agent")

COMPAT_FALLBACK_MODEL = "gemini-2.5-flash"


class JadAgent:
    """Intelligent autonomous agent powered by Gemini with function calling and memory context."""

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self.api_key = (api_key if api_key is not None else (GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY", ""))).strip()
        self.model_name = (model_name or GEMINI_MODEL or "gemini-2.5-flash").strip()
        self.memory = get_memory()
        self.tools = AGENT_TOOLS
        self._sdk_client = None
        self._legacy_genai = None
        self._sdk_type = "offline"
        self._init_sdk_if_available()

    def _init_sdk_if_available(self) -> None:
        """Initializes Google GenAI client if library is installed and API key is present."""
        if not self.api_key:
            logger.info("[Agent] GEMINI_API_KEY is not set. Agent will operate with local offline intelligence.")
            return

        try:
            from google import genai  # type: ignore
            self._sdk_client = genai.Client(api_key=self.api_key)
            self._sdk_type = "google-genai"
            logger.info("[Agent] Initialized Google GenAI SDK client for model: %s", self.model_name)
            return
        except ImportError:
            pass
        except Exception as exc:
            logger.debug("[Agent] google-genai client init note: %s", redact_sensitive(str(exc), [self.api_key]))

        try:
            import google.generativeai as genai_legacy  # type: ignore
            genai_legacy.configure(api_key=self.api_key)
            self._legacy_genai = genai_legacy
            self._sdk_type = "google-generativeai"
            logger.info("[Agent] Initialized google-generativeai legacy client for model: %s", self.model_name)
            return
        except ImportError:
            pass
        except Exception as exc:
            logger.debug("[Agent] google-generativeai init note: %s", redact_sensitive(str(exc), [self.api_key]))

        self._sdk_type = "rest_fallback"

    def execute_tool_call(self, tool_name: str, arguments: Any) -> str:
        """Executes a registered Python tool by name after filtering arguments safely."""
        if not isinstance(tool_name, str) or tool_name not in self.tools:
            return f"Error: Tool '{tool_name}' is not recognized."

        if not isinstance(arguments, dict):
            return f"Error: Invalid arguments format for tool '{tool_name}'."

        allowed_keys = AGENT_TOOL_ALLOWED_ARGS.get(tool_name, set())
        filtered_args = {k: v for k, v in arguments.items() if k in allowed_keys}

        func = self.tools[tool_name]
        logger.info("[Agent Tool Executing]: %s(keys=%s)", tool_name, list(filtered_args.keys()))
        try:
            result = func(**filtered_args)
            return str(result)
        except Exception as exc:
            logger.error("[Agent Tool Error]: Failed executing %s: %s", tool_name, exc)
            return f"Error executing tool {tool_name}."

    def generate_response(self, user_message: str, channel: str = "voice") -> str:
        """Alias for process_message for compatibility with voice orchestrators."""
        return self.process_message(user_message, channel=channel)

    def process_message(self, user_message: str, channel: str = "cli") -> str:
        """Main interaction entrypoint with system prompt isolation and graceful fallbacks."""
        clean_user_text = str(user_message or "").strip()[:2000]
        if not clean_user_text:
            return f"I'm listening, {USER_TITLE}. How can I assist you?"

        self.memory.add_message(role="user", content=clean_user_text, channel=channel)

        if self._sdk_type == "google-genai" and self._sdk_client:
            reply = self._call_google_genai_sdk(clean_user_text)
            if reply:
                final_reply = clean_tts_text(reply)
                self.memory.add_message(role="assistant", content=final_reply, channel=channel)
                return final_reply

        if self._sdk_type == "google-generativeai" and self._legacy_genai:
            reply = self._call_legacy_genai_sdk(clean_user_text)
            if reply:
                final_reply = clean_tts_text(reply)
                self.memory.add_message(role="assistant", content=final_reply, channel=channel)
                return final_reply

        if self.api_key:
            reply = self._call_gemini_rest_api(clean_user_text)
            if reply:
                final_reply = clean_tts_text(reply)
                self.memory.add_message(role="assistant", content=final_reply, channel=channel)
                return final_reply

        final_reply = self._offline_heuristic_reply(clean_user_text)
        self.memory.add_message(role="assistant", content=final_reply, channel=channel)
        return final_reply

    def _call_google_genai_sdk(self, prompt: str) -> Optional[str]:
        """Invokes Gemini using the modern google-genai SDK with strict system/user separation."""
        try:
            from google.genai import types  # type: ignore

            system_instruction = self.memory.build_system_prompt()
            callable_tool_funcs = [
                add_task,
                list_tasks,
                get_calendar_events,
                log_note_or_reflection,
            ]

            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=callable_tool_funcs,
                temperature=0.6,
            )

            response = self._sdk_client.models.generate_content(
                model=self.model_name,
                contents=[types.Content(role="user", parts=[types.Part.from_text(text=prompt)])],
                config=config,
            )

            if hasattr(response, "function_calls") and response.function_calls:
                tool_results: List[str] = []
                for fc in response.function_calls:
                    name = getattr(fc, "name", "")
                    raw_args = getattr(fc, "args", {})
                    args = dict(raw_args) if raw_args else {}
                    output = self.execute_tool_call(name, args)
                    tool_results.append(f"[{name}]: {output}")

                summary_input = (
                    "Summarize the following completed action results naturally in 1-2 sentences:\n"
                    + "\n".join(tool_results)
                )
                follow_up_resp = self._sdk_client.models.generate_content(
                    model=self.model_name,
                    contents=[
                        types.Content(role="user", parts=[types.Part.from_text(text=prompt)]),
                        types.Content(role="user", parts=[types.Part.from_text(text=summary_input)]),
                    ],
                    config=types.GenerateContentConfig(system_instruction=system_instruction, temperature=0.4),
                )
                return getattr(follow_up_resp, "text", None)

            if hasattr(response, "text") and response.text:
                return response.text
        except Exception as exc:
            logger.warning("[Agent SDK Fallback]: %s. Trying alternate endpoint.", redact_sensitive(str(exc), [self.api_key]))
            return None

        return None

    def _call_legacy_genai_sdk(self, prompt: str) -> Optional[str]:
        """Invokes Gemini using google-generativeai SDK with tool calling."""
        try:
            system_instruction = self.memory.build_system_prompt()
            callable_tool_funcs = [
                add_task,
                list_tasks,
                get_calendar_events,
                log_note_or_reflection,
            ]

            model = self._legacy_genai.GenerativeModel(
                model_name=self.model_name,
                system_instruction=system_instruction,
                tools=callable_tool_funcs,
            )
            chat = model.start_chat(enable_automatic_function_calling=True)
            response = chat.send_message(prompt)
            if response and getattr(response, "text", None):
                return response.text
        except Exception as exc:
            logger.warning("[Agent Legacy SDK Notice]: %s", redact_sensitive(str(exc), [self.api_key]))
            return None
        return None

    def _extract_rest_parts(self, result: object) -> Optional[List[Dict[str, Any]]]:
        """Validates Gemini REST JSON schema safely and extracts parts."""
        if not isinstance(result, dict):
            return None
        candidates = result.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return None
        first = candidates[0]
        if not isinstance(first, dict):
            return None
        content = first.get("content")
        if not isinstance(content, dict):
            return None
        parts = content.get("parts")
        if not isinstance(parts, list):
            return None
        return [p for p in parts if isinstance(p, dict)]

    def _call_gemini_rest_api(self, prompt: str, retry_attempted: bool = False) -> Optional[str]:
        """Calls Gemini REST API using x-goog-api-key header, separated system_instruction, and validation."""
        system_instruction = self.memory.build_system_prompt()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"

        payload = {
            "system_instruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"function_declarations": AGENT_TOOL_SCHEMAS}],
        }

        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key,
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                result = json.loads(resp.read(524288).decode("utf-8"))

            parts = self._extract_rest_parts(result)
            if not parts:
                return None

            for part in parts:
                if "functionCall" in part and isinstance(part["functionCall"], dict):
                    fn_call = part["functionCall"]
                    fn_name = fn_call.get("name", "")
                    fn_args = fn_call.get("args", {})

                    tool_output = self.execute_tool_call(fn_name, fn_args)

                    synthesis_payload = {
                        "system_instruction": {"parts": [{"text": system_instruction}]},
                        "contents": [
                            {"role": "user", "parts": [{"text": prompt}]},
                            {"role": "model", "parts": [part]},
                            {
                                "role": "function",
                                "parts": [
                                    {
                                        "functionResponse": {
                                            "name": fn_name,
                                            "response": {"output": tool_output},
                                        }
                                    }
                                ],
                            },
                        ],
                    }

                    try:
                        syn_req = urllib.request.Request(
                            url,
                            data=json.dumps(synthesis_payload).encode("utf-8"),
                            headers={
                                "Content-Type": "application/json",
                                "x-goog-api-key": self.api_key,
                            },
                            method="POST",
                        )
                        with urllib.request.urlopen(syn_req, timeout=12) as syn_resp:
                            syn_data = json.loads(syn_resp.read(524288).decode("utf-8"))
                        syn_parts = self._extract_rest_parts(syn_data) or []
                        texts = [p.get("text", "") for p in syn_parts if isinstance(p.get("text"), str)]
                        joined = " ".join(texts).strip()
                        if joined:
                            return joined
                    except Exception as syn_exc:
                        logger.debug("[Agent Synthesis Notice]: %s", redact_sensitive(str(syn_exc), [self.api_key]))
                    return str(tool_output)

                if isinstance(part.get("text"), str) and part["text"].strip():
                    return part["text"]

        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                logger.warning("[Agent REST API Auth Error]: HTTP %s (check GEMINI_API_KEY).", exc.code)
                return None
            if exc.code == 429:
                logger.warning("[Agent REST API Quota/Rate Limit]: HTTP 429.")
                return None
            if exc.code == 404 and not retry_attempted and self.model_name != COMPAT_FALLBACK_MODEL:
                logger.info("[Agent] Model %s not found; retrying once with %s.", self.model_name, COMPAT_FALLBACK_MODEL)
                self.model_name = COMPAT_FALLBACK_MODEL
                return self._call_gemini_rest_api(prompt, retry_attempted=True)
            logger.warning("[Agent REST API HTTPError]: HTTP %s", exc.code)
            return None
        except Exception as exc:
            logger.warning("[Agent REST API Notice]: %s", redact_sensitive(str(exc), [self.api_key]))
            return None

        return None

    def _offline_heuristic_reply(self, text: str) -> str:
        """Offline conversational parser executing real tools via intent matching."""
        lower = text.lower().strip()
        greeting = get_time_of_day_greeting()

        if any(lower.startswith(p) for p in ["add task", "todo", "new task", "remind me to", "create task", "add todo"]):
            clean_title = re.sub(
                r"^(?:add\s+task|todo|new\s+task|remind\s+me\s+to|create\s+task|add\s+todo)\s*(?::|to)?\s*",
                "",
                text,
                flags=re.I,
            ).strip()
            priority = "high" if "urgent" in lower or "high" in lower else "medium"
            if clean_title:
                res = add_task(title=clean_title, priority=priority, due_date="today")
                return f"{res} I've noted that on your agenda, {USER_TITLE}."
            return f"What task would you like me to add for you, {USER_TITLE}?"

        if any(k in lower for k in ["tasks", "todo list", "what are my tasks", "show tasks", "list tasks", "my priorities"]):
            status = "completed" if "completed" in lower or "done" in lower else "pending"
            return list_tasks(status=status)

        if any(k in lower for k in ["calendar", "schedule", "events", "meetings", "what's on for today", "agenda"]):
            target_day = "tomorrow" if "tomorrow" in lower else "today"
            return get_calendar_events(day=target_day)

        if any(lower.startswith(p) for p in ["log reflection", "reflection", "note", "gratitude", "log note", "journal"]):
            clean_note = re.sub(
                r"^(?:log\s+reflection|reflection|note|gratitude|log\s+note|journal)\s*(?::|-)?\s*",
                "",
                text,
                flags=re.I,
            ).strip()
            if clean_note:
                res = log_note_or_reflection(clean_note)
                return f"{res} Saved to your personal journal, {USER_TITLE}."
            return f"What would you like me to log for you, {USER_TITLE}?"

        match_done = re.search(r"(?:complete|finish|done|mark done)\s+(?:task\s+)?#?(\d+)", lower)
        if match_done:
            return complete_task(int(match_done.group(1)))

        if any(k in lower for k in ["news", "headline", "headlines", "world news"]):
            from src.services.news import get_morning_news_speech
            return get_morning_news_speech()

        if any(k in lower for k in ["weather", "temperature", "forecast", "climate", "rain"]):
            from src.services.weather import get_current_weather
            w = get_current_weather()
            return w.get("spoken_text", "Live weather telemetry is currently unavailable.")

        if any(lower.startswith(g) for g in ["hello", "hi", "hey", "good morning", "good evening", "good afternoon"]):
            return f"{greeting} {USER_TITLE}! I am standing by. You can ask me to add tasks, check your calendar, or read today's headlines."

        return f"I have received your request, {USER_TITLE}. You can manage tasks, check your schedule, or log notes at any time."


def get_agent() -> JadAgent:
    """Returns a JadAgent instance."""
    return JadAgent()
