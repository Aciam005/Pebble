"""POST {base}/chat/completions — the streamed conversation, OpenAI-compatible.

Streaming bodies are not part of the spec, so reasoning deltas are read from
both known spellings: `reasoning` (Ollama, OpenRouter) and `reasoning_content`
(DeepSeek-style). Verified live against ollama.com: usage arrives in a final
chunk with an empty `choices` list, after `data: [DONE]`-terminated deltas.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Generator
from pathlib import Path

from .connections import load_model_reasoning

STREAM_TIMEOUT = 300  # seconds between bytes; a silent stream must error, not hang


def reasoning_effort(conn: dict, user_dir: Path, model: str) -> str | None:
    """The thinking level a request sends: the model's remembered pick, else the
    connection default. Ollama maps booleans via aliases: any effort → true,
    "none" → false; model-defined names are applied exactly."""
    pick = load_model_reasoning(user_dir, conn["api_url"], model)
    if pick is None:
        return conn.get("reasoning_effort")
    return {True: "high", False: "none"}.get(pick, pick)


def stream_chat(
    conn: dict,
    model: str,
    messages: list[dict],
    effort: str | None = None,
    stop: threading.Event | None = None,
    tools: list[dict] | None = None,
) -> Generator[tuple[str, object], None, None]:
    """Blocking generator of ("reasoning" | "content" | "tool_call" | "usage",
    value) events. Tool calls arrive complete — streamed fragments accumulated
    per index, arguments concatenated verbatim like content deltas — after the
    deltas. Run in a thread; check `stop` between events to abort.
    shortcut: after an abort the reader thread lingers until the next byte or
    STREAM_TIMEOUT closes the socket — nothing mid-read can be interrupted.
    """
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if effort:
        payload["reasoning_effort"] = effort
    if tools:  # tool_choice defaults to "auto" when tools are present
        payload["tools"] = [{"type": "function", "function": tool} for tool in tools]
    headers = {"Content-Type": "application/json"}
    if conn.get("api_key"):
        headers["Authorization"] = f"Bearer {conn['api_key']}"
    req = urllib.request.Request(
        conn["api_url"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )
    calls: dict[int, dict] = {}  # streaming fragments, keyed by tool_calls index
    with urllib.request.urlopen(req, timeout=STREAM_TIMEOUT) as resp:
        for raw in resp:
            if stop is not None and stop.is_set():
                return
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue  # SSE comments / keepalives
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("usage"):
                yield ("usage", chunk["usage"])
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
            reasoning = delta.get("reasoning") or delta.get("reasoning_content")
            if reasoning:
                yield ("reasoning", reasoning)
            if delta.get("content"):
                yield ("content", delta["content"])
            for call in delta.get("tool_calls") or []:
                fragment = calls.setdefault(
                    call.get("index", 0), {"id": "", "name": "", "arguments": ""}
                )
                if call.get("id"):
                    fragment["id"] = call["id"]
                function = call.get("function") or {}
                if function.get("name"):
                    fragment["name"] = function["name"]
                if function.get("arguments"):
                    fragment["arguments"] += function["arguments"]
        for index in sorted(calls):  # complete calls, emitted after the stream
            yield ("tool_call", calls[index])
