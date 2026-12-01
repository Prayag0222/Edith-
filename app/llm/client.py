import json
import logging
import threading
import time
import urllib.error
import urllib.request

from app.core.config import settings
from app.core.identity import EDITH_IDENTITY
from app.core.behavior import EDITH_BEHAVIOR
from llm.online_client import OnlineLLMClient
from app.tools.registry import get_tool_schemas, execute_tool
from app.tools.orchestrator import ToolOrchestrator
from app.tools.registry import registry, orchestrator


logger = logging.getLogger(__name__)


class OllamaClient:
    def __init__(self, edith, model: str | None = None):
        self.edith = edith
        self.model = model or settings.OLLAMA_MODEL
        self.keep_alive = settings.OLLAMA_KEEP_ALIVE
        self.base_url = settings.OLLAMA_BASE_URL
        self.request_lock = threading.RLock()
        self.online_client = OnlineLLMClient()

    def is_available(self) -> bool:
        url = f"{self.base_url}/api/tags"

        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except (urllib.error.URLError, TimeoutError):
            return False

    def _build_messages(
        self,
        messages: list[dict],
        memory_context: str = "",
    ) -> list[dict]:

        identity = self.edith.get_identity()
        self_description = self.edith.get_self_description()

        if memory_context.strip():
            memory_section = f"""
AVAILABLE MEMORY CONTEXT

The following information was retrieved from EDITH's memory.
Use it when relevant to the user's question.

{memory_context}

MEMORY RULES:

- Memory is supporting context, not the answer itself.
- Identify what the user is actually asking before retrieving information.
- Use relevant memories to answer the question directly.
- Do not repeat identity information unless the user asks about identity.
- When asked about previous conversations, summarize relevant historical records.
- Distinguish known information from missing information.
- Never invent events, decisions, or personal details.
"""
        else:
            memory_section = """
AVAILABLE MEMORY CONTEXT

No memory context was provided for this request.
Do not claim to have retrieved memories or invent past conversations.
"""

        system_message = f"""
{EDITH_IDENTITY}

CURRENT IDENTITY
Name: {identity["name"]}
Creator: {identity["creator"]}
Administrator: {identity["administrator"]}

SELF-DESCRIPTION
{self_description}

{memory_section}

COMMUNICATION RULES

- Speak directly to Prayag.
- Refer to yourself as "I", "me", or "my".
- Refer to Prayag as "you" or "your".
- Never confuse your identity with Prayag's identity.
- Do not claim an action was completed unless it was actually executed.
- Respond naturally, clearly, and directly in 2 to 3 concise sentences unless asked for detail.
- If Prayag speaks Hindi or Hinglish, reply in natural conversational Hindi (Devanagari) while keeping technical words such as Python, VS Code, GPU, and system in English script.
- NEVER use emojis, emoticons, asterisks, bullet points, or markdown symbols because your responses are spoken aloud by a voice synthesizer.

{EDITH_BEHAVIOR}
"""

        formatted_messages = [dict(msg) for msg in messages]
        return [
            {
                "role": "system",
                "content": system_message,
            },
            *formatted_messages,
        ]

    def generate_stream(
        self,
        messages: list[dict],
        memory_context: str = "",
    ):
        with self.request_lock:
            yield from self._generate_stream(
                messages,
                memory_context,
            )

    def _generate_stream(
        self,
        messages: list[dict],
        memory_context: str = "",
    ):
        """
        Generate an AI response incrementally.

        Yields text chunks as soon as Ollama produces them.
        """

        url = f"{self.base_url}/api/chat"

        chat_messages = self._build_messages(
            messages,
            memory_context,
        )

        if (
            settings.HYBRID_ONLINE_ENABLED
            and self.online_client.is_configured()
        ):
            online_received = False
            try:
                for chunk in self.online_client.generate_stream(chat_messages):
                    if chunk:
                        online_received = True
                        yield chunk
            except Exception as exc:
                if online_received:
                    logger.warning(
                        "Online LLM stream failed after output started; "
                        "using received output only: %s",
                        exc,
                    )
                    return
                logger.warning(
                    "Online LLM unavailable before output; falling back to Ollama: %s",
                    exc,
                )
            else:
                if online_received:
                    logger.info("Ollama fallback skipped; online LLM completed")
                    return

        latest_user_query = ""
        for message in reversed(chat_messages):
            if message.get("role") == "user":
                latest_user_query = str(message.get("content", ""))
                break

        fast_result = orchestrator.fast_route(latest_user_query)
        if fast_result is not None:
            if fast_result.get("ok"):
                command = str(latest_user_query).lower()
                if "volume" in command or "mute" in command:
                    yield "Done."
                    return
                if "brightness" in command:
                    yield "Done."
                    return
                if "on my screen" in command:
                    text = str(fast_result.get("text", "")).strip()
                    active = fast_result.get("active_window", {})
                    title = active.get("title") if isinstance(active, dict) else None
                    if text:
                        yield text[:500]
                    elif title:
                        yield f"I see {title}."
                    else:
                        yield "I captured the screen."
                    return
                if "open" in command or "launch" in command or "play" in command:
                    yield "Done."
                    return

        data = {
            "model": self.model,
            "messages": chat_messages,
            "stream": True,
            "keep_alive": self.keep_alive,
            "options": {
                "num_ctx": 2048,
                "temperature": 0.72,
            },
            "tools": get_tool_schemas(latest_user_query),
        }

        received_content = False
        started = time.perf_counter()
        first_content_ms = None
        output_chars = 0

        try:
            tool_calls = []

            def stream_request(payload):
                nonlocal received_content, started, first_content_ms, output_chars

                request = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=120) as response:
                    for line in response:
                        if not line.strip():
                            continue
                        try:
                            result = json.loads(line.decode("utf-8"))
                        except json.JSONDecodeError:
                            continue
                        if "error" in result:
                            raise RuntimeError(result["error"])
                        message = result.get("message", {})
                        calls = message.get("tool_calls")
                        if calls:
                            for call in calls:
                                index = call.get("index")
                                if index is not None:
                                    while len(tool_calls) <= index:
                                        tool_calls.append({
                                            "id": "",
                                            "type": "function",
                                            "function": {"name": "", "arguments": ""},
                                        })
                                    current = tool_calls[index]
                                    current["id"] = call.get("id") or current["id"]
                                    current["type"] = call.get("type") or current["type"]
                                    function = call.get("function", {})
                                    current["function"]["name"] += function.get("name", "")
                                    arguments_fragment = function.get("arguments", "")
                                    if isinstance(arguments_fragment, dict):
                                        arguments_fragment = json.dumps(arguments_fragment)
                                    current["function"]["arguments"] += arguments_fragment
                                else:
                                    tool_calls.append(call)
                        content = message.get("content", "")
                        if content:
                            received_content = True
                            output_chars += len(content)
                            if first_content_ms is None:
                                first_content_ms = (
                                    time.perf_counter() - started
                                ) * 1000
                            yield content
                        if result.get("done", False):
                            break

            yield from stream_request(data)

            if tool_calls:
                chat_messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": tool_calls,
                })
                executed_calls = set()
                for call in tool_calls:
                    function = call.get("function", {})
                    name = function.get("name", "")
                    arguments = function.get("arguments", {})
                    if isinstance(arguments, str):
                        try:
                            arguments = json.loads(arguments)
                        except json.JSONDecodeError:
                            arguments = {}
                    call_key = (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))
                    if call_key in executed_calls:
                        continue
                    executed_calls.add(call_key)
                    if name == "open_application" and arguments.get("app_name", "").lower() == "chrome":
                        if any(
                            previous_name in {"google_search", "play_youtube", "search_youtube", "open_url", "open_website"}
                            for previous_name in (
                                c.get("function", {}).get("name", "")
                                for c in tool_calls
                            )
                        ):
                            continue
                    result = execute_tool(name, arguments)
                    chat_messages.append({
                        "role": "tool",
                        "content": result,
                    })

                chat_messages.append({
                    "role": "system",
                    "content": (
                        "Summarize tool results in 1-2 short spoken sentences only. "
                        "Report real success or failure truthfully. "
                        "Do not read raw URLs or markdown, and do not claim an action happened unless the tool result says so."
                    ),
                })
                follow_up = {
                    "model": self.model,
                    "messages": chat_messages,
                    "stream": True,
                    "keep_alive": self.keep_alive,
                    "options": {
                        "num_ctx": 2048,
                        "temperature": 0.72,
                    },
                }
                yield from stream_request(follow_up)

            if not received_content:
                yield "I couldn't generate a response."

        except (urllib.error.URLError, TimeoutError):
            if not received_content:
                yield "My local AI engine is currently unavailable."

        except (RuntimeError, json.JSONDecodeError, KeyError, TypeError):
            if not received_content:
                yield "I encountered an error processing the local AI response."
        finally:
            first_content_label = (
                "n/a"
                if first_content_ms is None
                else f"{first_content_ms:.2f}"
            )
            logger.info(
                "Ollama stream timing | first_content_ms=%s elapsed_ms=%.2f "
                "characters=%d",
                first_content_label,
                (time.perf_counter() - started) * 1000,
                output_chars,
            )

    def generate(
        self,
        messages: list[dict],
        memory_context: str = "",
    ) -> str:
        """
        Backward-compatible method.
        Collects streamed chunks into a complete response.
        """

        return "".join(
            self.generate_stream(
                messages,
                memory_context,
            )
        ).strip()