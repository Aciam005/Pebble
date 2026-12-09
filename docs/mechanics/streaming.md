# Mechanics — streaming

The SSE chat layer is `src/pebble/chat.py` — one function, `stream_chat`, that turns
`POST {base}/chat/completions` into a blocking generator of events. The app drives it off
the event-loop thread (`_iter_stream`, `src/pebble/app.py:130`) inside the
[agent loop](agent-loop.md).

```
stream_chat(conn, model, messages, effort, stop, tools)
→ ("reasoning" | "content" | "tool_call" | "usage", value) events
→ _respond appends each verbatim into ThinkingBlock / Markdown / the call list
```

## `stream_chat`

`stream_chat` (`src/pebble/chat.py:32`) is a blocking generator of
`("reasoning" / "content" / "tool_call" / "usage", value)` events over
`POST {base}/chat/completions` (`api_url` + `/chat/completions`, trailing slash trimmed).
The payload always carries `model`, `messages`, `stream: true` and
`stream_options: {"include_usage": True}`; `reasoning_effort` and `tools` are included
only when sent (`chat.py:54-56`).

## The verbatim-delta rule

Chunks go into `Markdown.append` / `ThinkingBlock.append` exactly as the API sent them,
never re-split — `Markdown.append` concatenates raw, and reshaping chunks is how words
once glued together at seams ("reproduceit"). The same rule holds for tool-call argument
fragments (below).

## Reasoning — both spellings

Streaming bodies are not part of the spec, so reasoning deltas are read from both known
spellings: `reasoning` (Ollama, OpenRouter) and `reasoning_content` (DeepSeek-style)
(`chat.py:80`). Verified live against ollama.com: usage arrives in a final chunk with an
empty `choices` list, after the `[DONE]`-terminated deltas.

## Tool calls — fragments per index, emitted complete after the stream

`delta.tool_calls` fragments accumulate in a dict keyed by the call's `index`
(`chat.py:86`): `id` and `name` are set when present, `arguments` concatenated raw
(verbatim, same rule as content). After the stream ends, the complete calls are emitted
one by one, ordered by index (`chat.py:96`) — the app records and executes them only
once the leg finishes ([agent-loop.md](agent-loop.md)).

## Line handling and the stop event

Only `data:` lines are parsed — SSE comments / keepalives are skipped (`chat.py:71`);
`data: [DONE]` breaks the loop (`chat.py:74`); a chunk with `usage` yields
`("usage", chunk["usage"])` (`chat.py:77`). The stop event is checked between bytes
(`chat.py:68`): set it and the reader returns at its next byte. A silent stream must
error, not hang — `STREAM_TIMEOUT` (300 s between bytes, `chat.py:19`) closes the socket.
After an abort the reader thread lingers until the next byte or that timeout; nothing
mid-read can be interrupted.

## Request shape

- `Authorization: Bearer <api_key>` is sent only when a key exists (`chat.py:57-59`).
- `tools` is wrapped as `[{"type": "function", "function": tool}]` and sent only when
  given (`tool_choice` then defaults to `"auto"`); `reasoning_effort` only when non-empty.
- `reasoning_effort` is resolved by `reasoning_effort` (`chat.py:22`): the model's
  remembered pick from `~/.pebble/model_prefs.json`, else the connection's
  `reasoning_effort` default. Ollama booleans map through aliases: any effort → `true`,
  `"none"` → `false`; model-defined names are applied exactly (`chat.py:29`).

## Key references

- `stream_chat` — `src/pebble/chat.py:32`; `reasoning_effort` — `chat.py:22`; `STREAM_TIMEOUT` — `chat.py:19`
- `_iter_stream` (blocking generator → async) — `src/pebble/app.py:130`

Pinning tests (the SSE layer is unit-tested against a faked `urlopen`, not a monkeypatched
`stream_chat`): `test_stream_chat_parses_the_sse_stream`,
`test_stream_chat_accumulates_tool_call_fragments_per_index`, `test_stream_chat_stops_at_the_event`,
`test_reasoning_effort_maps_the_remembered_pick` (all in `tests/test_app.py`).
