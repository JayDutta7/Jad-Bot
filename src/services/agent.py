"""Jad-Bot GenAI Agent: Function Calling & Action Execution with Gemini (gemini-2.5-flash).

Integrates Google GenAI SDK with callable tools (`add_task`, `list_tasks`, `get_calendar_events`,
`log_note_or_reflection`), injects persistent memory & context into the system prompt,
and provides graceful offline heuristics if API keys are missing.
"""
import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from src.core.config import GEMINI_API_KEY, GEMINI_MODEL, USER_TITLE, get_time_of_day_greeting
from src.core.memory import get_memory
from src.services.news import clean_tts_text
from src.services.tools.task_manager import (
    AGENT_TOOL_SCHEMAS,
    AGENT_TOOLS,
    add_task,
    complete_task,
    get_calendar_events,
    list_tasks,
    log_note_or_reflection,
)

logger = logging.getLogger("JadBot.Agent")


class JadAgent:
    """Intelligent autonomous agent powered by Gemini with function calling and memory context."""

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self.api_key = api_key or GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY", "")
        self.model_name = model_name or GEMINI_MODEL or "gemini-2.5-flash"
        self.memory = get_memory()
        self.tools = AGENT_TOOLS
        self._sdk_client = None
        self._init_sdk_if_available()

    def _init_sdk_if_available(self):
        """Initializes Google GenAI client if library is installed and API key is present."""
        if not self.api_key:
            logger.info("[Agent] GEMINI_API_KEY is not set. Agent will operate with local offline intelligence.")
            return

        # 1. Try modern google-genai SDK (v0.1+)
        try:
            from google import genai  # type: ignore
            self._sdk_client = genai.Client(api_key=self.api_key)
            self._sdk_type = "google-genai"
            logger.info("[Agent] Initialized Google GenAI SDK client for model: %s", self.model_name)
            return
        except ImportError:
            pass
        except Exception as e:
            logger.debug("[Agent] google-genai client init note: %s", e)

        # 2. Try classic google-generativeai SDK
        try:
            import google.generativeai as genai_legacy  # type: ignore
            genai_legacy.configure(api_key=self.api_key)
            self._legacy_genai = genai_legacy
            self._sdk_type = "google-generativeai"
            logger.info("[Agent] Initialized google-generativeai legacy client for model: %s", self.model_name)
            return
        except ImportError:
            pass
        except Exception as e:
            logger.debug("[Agent] google-generativeai init note: %s", e)

        self._sdk_type = "rest_fallback"

    def execute_tool_call(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Executes a registered Python tool by name with provided arguments."""
        if tool_name not in self.tools:
            return f"Error: Tool '{tool_name}' is not recognized."

        func = self.tools[tool_name]
        logger.info("[Agent Tool Executing]: %s(args=%s)", tool_name, arguments)
        try:
            result = func(**arguments)
            return str(result)
        except Exception as e:
            logger.error("[Agent Tool Error]: Failed executing %s: %s", tool_name, e)
            return f"Error executing tool {tool_name}: {str(e)}"

    def generate_response(self, user_message: str, channel: str = "voice") -> str:
        """Alias for process_message for compatibility with voice orchestrators."""
        return self.process_message(user_message, channel=channel)

    def process_message(self, user_message: str, channel: str = "cli") -> str:
        """Main interaction entrypoint:
        1. Logs user message to memory.
        2. Injects system prompt with context and user facts.
        3. Invokes Gemini with function calling (or local heuristics if offline).
        4. Logs assistant response and returns clean spoken text.
        """
        clean_user_text = user_message.strip()
        if not clean_user_text:
            return f"I'm listening, {USER_TITLE}. How can I assist you?"

        # Record user turn in memory
        self.memory.add_message(role="user", content=clean_user_text, channel=channel)

        # 1. Try via modern google-genai SDK
        if getattr(self, "_sdk_type", None) == "google-genai" and self._sdk_client:
            reply = self._call_google_genai_sdk(clean_user_text)
            if reply:
                final_reply = clean_tts_text(reply)
                self.memory.add_message(role="assistant", content=final_reply, channel=channel)
                return final_reply

        # 2. Try via legacy google-generativeai SDK
        if getattr(self, "_sdk_type", None) == "google-generativeai":
            reply = self._call_legacy_genai_sdk(clean_user_text)
            if reply:
                final_reply = clean_tts_text(reply)
                self.memory.add_message(role="assistant", content=final_reply, channel=channel)
                return final_reply

        # 3. Try REST API fallback if API key is present
        if self.api_key:
            reply = self._call_gemini_rest_api(clean_user_text)
            if reply:
                final_reply = clean_tts_text(reply)
                self.memory.add_message(role="assistant", content=final_reply, channel=channel)
                return final_reply

        # 4. Local heuristic fallback (works 100% offline without API key)
        final_reply = self._offline_heuristic_reply(clean_user_text)
        self.memory.add_message(role="assistant", content=final_reply, channel=channel)
        return final_reply

    def _call_google_genai_sdk(self, prompt: str) -> Optional[str]:
        """Invokes Gemini using the modern google-genai SDK with automatic or manual tool handling."""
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
                contents=prompt,
                config=config,
            )

            # Check if function calls were generated
            if hasattr(response, "function_calls") and response.function_calls:
                tool_results = []
                for fc in response.function_calls:
                    name = fc.name
                    args = dict(fc.args) if hasattr(fc, "args") else {}
                    output = self.execute_tool_call(name, args)
                    tool_results.append(f"Tool {name} result: {output}")

                # Follow-up synthesis call
                follow_up_prompt = (
                    f"User asked: '{prompt}'.\n"
                    f"Action results:\n" + "\n".join(tool_results) + "\n\n"
                    f"Provide a natural, conversational response for {USER_TITLE} explaining what was done."
                )
                follow_up_resp = self._sdk_client.models.generate_content(
                    model=self.model_name,
                    contents=follow_up_prompt,
                    config=types.GenerateContentConfig(system_instruction=system_instruction),
                )
                return follow_up_resp.text

            if hasattr(response, "text") and response.text:
                return response.text

        except Exception as e:
            logger.warning("[Agent SDK Fallback]: %s. Trying alternate endpoint.", e)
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
            if response and response.text:
                return response.text
        except Exception as e:
            logger.warning("[Agent Legacy SDK Notice]: %s", e)
            return None
        return None

    def _call_gemini_rest_api(self, prompt: str) -> Optional[str]:
        """Calls the Gemini REST API directly using Python's standard library with function calling declarations."""
        system_instruction = self.memory.build_system_prompt()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent?key={self.api_key}"

        # Function calling declarations schema
        function_declarations = AGENT_TOOL_SCHEMAS

        payload = {
            "system_instruction": {
                "parts": [{"text": system_instruction}]
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": prompt}]
                }
            ],
            "tools": [
                {
                    "function_declarations": function_declarations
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
            with urllib.request.urlopen(req, timeout=12) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            candidates = result.get("candidates", [])
            if not candidates:
                return None

            content = candidates[0].get("content", {})
            parts = content.get("parts", [])

            for part in parts:
                # If model requested a function call
                if "functionCall" in part:
                    fn_call = part["functionCall"]
                    fn_name = fn_call.get("name")
                    fn_args = fn_call.get("args", {})

                    tool_output = self.execute_tool_call(fn_name, fn_args)

                    # Send tool result back to Gemini for natural summary
                    synthesis_payload = {
                        "system_instruction": {"parts": [{"text": system_instruction}]},
                        "contents": [
                            {"role": "user", "parts": [{"text": prompt}]},
                            {"role": "model", "parts": [part]},
                            {
                                "role": "function",
                                "parts": [{
                                    "functionResponse": {
                                        "name": fn_name,
                                        "response": {"output": tool_output}
                                    }
                                }]
                            }
                        ]
                    }

                    try:
                        syn_req = urllib.request.Request(
                            url,
                            data=json.dumps(synthesis_payload).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST"
                        )
                        with urllib.request.urlopen(syn_req, timeout=12) as syn_resp:
                            syn_data = json.loads(syn_resp.read().decode("utf-8"))
                        syn_parts = syn_data.get("candidates", [])[0].get("content", {}).get("parts", [])
                        texts = [p.get("text", "") for p in syn_parts if "text" in p]
                        if texts:
                            return " ".join(texts)
                    except Exception:
                        return f"{tool_output}"

                if "text" in part:
                    return part["text"]

        except urllib.error.HTTPError as e:
            # Fall back to simpler model or direct offline reply if model name not supported on key tier
            if e.code == 404 and self.model_name != "gemini-1.5-flash":
                logger.info("[Agent] Model %s not found on endpoint. Retrying with gemini-1.5-flash.", self.model_name)
                self.model_name = "gemini-1.5-flash"
                return self._call_gemini_rest_api(prompt)
            logger.warning("[Agent REST API HTTPError]: %s", e)
            return None
        except Exception as e:
            logger.warning("[Agent REST API Notice]: %s", e)
            return None

        return None

    def _offline_heuristic_reply(self, text: str) -> str:
        """Robust offline conversational parser executing real tools via intent matching."""
        lower = text.lower().strip()
        greeting = get_time_of_day_greeting()

        # 1. Add Task Intent
        if any(lower.startswith(p) for p in ["add task", "todo", "new task", "remind me to", "create task", "add todo"]):
            clean_title = re.sub(r'^(?:add\s+task|todo|new\s+task|remind\s+me\s+to|create\s+task|add\s+todo)\s*(?::|to)?\s*', '', text, flags=re.I).strip()
            priority = "high" if "urgent" in lower or "high" in lower else "medium"
            if clean_title:
                res = add_task(title=clean_title, priority=priority, due_date="today")
                return f"{res} I've noted that on your agenda, {USER_TITLE}."
            return f"What task would you like me to add for you, {USER_TITLE}?"

        # 2. List Tasks Intent
        if any(k in lower for k in ["tasks", "todo list", "what are my tasks", "show tasks", "list tasks", "my priorities"]):
            status = "completed" if "completed" in lower or "done" in lower else "pending"
            res = list_tasks(status=status)
            return f"{res}"

        # 3. Calendar & Schedule Intent
        if any(k in lower for k in ["calendar", "schedule", "events", "meetings", "what's on for today", "agenda"]):
            target_day = "tomorrow" if "tomorrow" in lower else "today"
            events = get_calendar_events(day=target_day)
            return f"{events}"

        # 4. Log Reflection / Note Intent
        if any(lower.startswith(p) for p in ["log reflection", "reflection", "note", "gratitude", "log note", "journal"]):
            clean_note = re.sub(r'^(?:log\s+reflection|reflection|note|gratitude|log\s+note|journal)\s*(?::|-)?\s*', '', text, flags=re.I).strip()
            if clean_note:
                res = log_note_or_reflection(clean_note)
                return f"{res} Saved to your personal journal, {USER_TITLE}."
            return f"What would you like me to log for you, {USER_TITLE}?"

        # 5. Complete Task Intent
        match_done = re.search(r'(?:complete|finish|done|mark done)\s+(?:task\s+)?#?(\d+)', lower)
        if match_done:
            t_id = int(match_done.group(1))
            return complete_task(t_id)

        # 6. News Intent
        if any(k in lower for k in ["news", "headline", "headlines", "world news"]):
            from src.services.news import get_morning_news_speech
            return get_morning_news_speech()

        # 7. Weather Intent
        if any(k in lower for k in ["weather", "temperature", "forecast", "climate", "rain"]):
            from src.services.weather import get_current_weather
            w = get_current_weather()
            return w.get("spoken_text", f"Weather is currently {w.get('temp_c')} degrees with {w.get('condition')}.")

        # 8. Polite greetings
        if any(lower.startswith(g) for g in ["hello", "hi", "hey", "good morning", "good evening"]):
            return f"{greeting} {USER_TITLE}! I am standing by. You can ask me to add tasks, check your calendar, or read today's headlines."

        return f"I have received your request, {USER_TITLE}. You can manage tasks, check your schedule, or log notes at any time."


# Singleton accessor
def get_agent() -> JadAgent:
    """Returns a singleton JadAgent instance."""
    return JadAgent()
