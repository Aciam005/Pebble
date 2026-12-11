# Mechanics — Streaming

Pebble talks to every configured provider over the OpenAI-compatible Server-Sent Events (SSE) protocol (`POST {api_url}/chat/completions`). A blocking HTTP generator reads SSE chunks off Textual's main event loop in a worker thread, turning raw JSON deltas into four typed events (`reasoning`, `content`, `tool_call`, `usage`) while keeping the UI responsive.

```
  POST {api_url}/chat/completions (stream: true)
       │
       ▼  SSE line reader (worker thread, 300s timeout, cooperative stop)
  ┌────┴────────────────────────────────────────────────────────┐
  │ "reasoning"  ─▶ append verbatim to live ThinkingBlock       │
  │ "content"    ─▶ append verbatim to Markdown reply           │
  │ "usage"      ─▶ update session tokens, tok/s, cost, gauge   │
  │ "tool_call"  ─▶ accumulate fragments per index; emit on end │
  └─────────────────────────────────────────────────────────────┘
```

## Request shape and conditional fields

Each streaming request sends JSON containing `model`, `messages`, `stream: true`, and `stream_options: {"include_usage": true}`:

- **`Authorization` header:** `Bearer <api_key>` is included *only* when the connection has a non-empty API key (local Ollama servers often require none).
- **`tools`:** Included only when tools are active, each wrapped as `{"type": "function", "function": ...}`. When `/compact` runs its summarization leg, `tools` is omitted.
- **`reasoning_effort`:** Included only when a non-empty level applies (and omitted during `/compact`).

### Resolving thinking effort

Before starting a turn, Pebble checks whether the selected `(connection, model)` has a saved pick in `~/.pebble/model_prefs.json`. If not, it falls back to the connection's default (`"high"`).

Providers expose thinking controls in different formats:
- Models with named levels (such as `"low"`, `"medium"`, `"high"`) pass their names through unchanged.
- Ollama models that advertise boolean thinking controls display `"on"` / `"off"` in the UI and translate to `"high"` / `"none"` in the `reasoning_effort` field on the wire.

## Why deltas are always appended verbatim

As SSE chunks arrive, Pebble appends every `reasoning` and `content` chunk **raw and unmodified** directly into `ThinkingBlock` and Textual's `Markdown` widget.

Textual's `Markdown.append()` concatenates incoming strings without inserting whitespace between chunks. If a stream sends `"reproduce"` followed by `" it"`, trimming or re-splitting chunks at boundaries would collapse that leading space and glue the words together into `"reproduceit"`. Keeping every delta verbatim—even when a chunk is a single space or newline—preserves exact formatting and valid JSON tool arguments.

## Handling provider variations

OpenAI-compatible backends vary slightly in how they stream extra fields, so the parser normalizes two common differences:

1. **Both reasoning field names:** Streaming deltas read `delta.reasoning` (used by Ollama and OpenRouter) *or* `delta.reasoning_content` (used by DeepSeek-style endpoints).
2. **Trailing usage chunks:** Providers often deliver token usage in a final `data:` chunk with an empty `choices` list right before `data: [DONE]`. Pebble extracts `chunk["usage"]` regardless of whether `choices` has entries, while ignoring blank keepalive lines and SSE comments.

## Reassembling streamed tool calls

When a model calls tools—sometimes multiple tools in parallel—each SSE chunk carries only a small fragment of the tool's ID, name, or JSON arguments tagged by `index`.

Pebble maintains a dictionary keyed by `index`, overwrites `id` and `name` when present, and **concatenates `arguments` verbatim** in arrival order. Only after the SSE stream finishes (`data: [DONE]` or EOF) does Pebble emit complete `tool_call` events sorted by `index`, ensuring the agent loop never tries to parse or run half-streamed JSON.

## Timeouts and cooperative cancellation

The SSE reader sets a **300-second socket timeout** between incoming bytes so a silent, wedged server raises a visible transport error instead of hanging forever.

Between every incoming line, the reader checks the active turn's `stop` event:
- Pressing `Escape` (or submitting a new prompt mid-stream) sets `stop` and cancels the Textual worker.
- The background reader thread returns immediately at its next incoming byte—though if a network socket is completely silent, a cancelled reader thread can linger in the background up to the 300-second socket timeout until the OS closes it.

## Transcript auto-follow and Jump to Bottom

While chunks stream in, you usually want the transcript pinned to the latest line—unless you scroll upward to read earlier output:

- **Auto-follow by default:** Whenever Pebble mounts a card or appends a streaming delta, it scrolls to the bottom **only if following is currently enabled**.
- **Scrolling away opts out:** Any upward scroll—mouse wheel, scrollbar drag, keyboard scroll, or programmatic scroll—recomputes whether the viewport is at the very bottom. As soon as you leave the bottom, auto-follow turns off and a **Jump to Bottom** button appears docked in the bottom-right corner of the transcript.
- **Resuming follow:** Clicking **Jump to Bottom**, scrolling all the way back to the end, or starting `/new` turns auto-follow back on and hides the button.

## Related pages

- [Agent Loop](agent-loop.md) — how streamed events drive multi-leg tool execution
- [Providers & Capabilities](../technical/providers-and-caps.md) — how models, context limits, and thinking levels are discovered
- [Engineering Pitfalls](../pitfalls.md) — why `ThinkingBlock` holds direct child references and never reshapes deltas
