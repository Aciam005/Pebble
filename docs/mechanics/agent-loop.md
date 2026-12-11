# Mechanics — The Agent Loop

When you send a prompt, Pebble does not just make a single API call. Instead, it runs an iterative **agent loop**: it assembles the conversation context, streams a response from the model, executes any tool calls the model requests, feeds those results back, and repeats until the model finishes with a plain text reply and no further tool requests.

```
  User prompt
       │
       ▼
  Show working bar ("Cogitating...") & assemble system message
       │
       ▼
 ┌─▶ Rebuild context from session ─▶ Stream response (reasoning + markdown + tool calls)
 │                                         │
 │                                  Tool calls present?
 │                                    │            │
 │                                   yes           no
 │                                    │            ▼
 │                                    │     Update footer, hide working bar, end turn
 │                                    ▼
 │                          Record assistant turn & tool calls
 │                                    │
 │                                    ▼
 │                          For each call: update bar ("bash · pytest"),
 │                          coerce/validate/execute in worker thread,
 │                          record result (secs) & mount collapsed card
 │                                    │
 │                                    ▼
 └────────────────────────── Pick fresh spinner phrase for next stream leg
```

## A concrete two-leg turn

Suppose you ask: *"Why is `test_foo` failing, and can you fix it?"*

1. **Leg 1 — Investigation:** Pebble sends `[system_message] + session_context` to the model. The model thinks briefly (streaming into a live `ThinkingBlock`), explains it wants to run the test, and emits a `bash` tool call for `pytest -k test_foo`.
2. **Tool execution:** Once the stream finishes, Pebble updates the footer with Leg 1's tokens and speed, collapses the thinking block, records the `assistant` message and `tool_call` entry, and switches the working bar label to `bash · pytest -k test_foo`. It runs the command in a background thread, records the `tool_result` with its elapsed seconds, and mounts a collapsed `ToolCall` card in the transcript.
3. **Leg 2 — Answer:** Pebble picks a fresh spinner phrase for the working bar and streams again—this time with the test output included at the end of the session context. Seeing the failure, the model reads or edits a file (if needed) or returns a final Markdown explanation with no tool calls, which ends the turn and hides the working bar.

## Fresh context every turn

Nothing in the prompt payload is stale or cached between turns:

- **System message (once per user turn):** At the start of a turn, Pebble combines its built-in coding instructions, your working directory's `AGENTS.md` (re-read from disk so any edits you or the model made take effect right away), and the index of loaded skills.
- **Conversation history (every stream leg):** Before each request in the loop, Pebble walks the active branch of the session file from leaf to root to generate the OpenAI `messages` array.
- **Tool schemas:** The four tool definitions (`read`, `write`, `edit`, `bash`) are attached to every request in the agent loop.

Because telemetry is updated after **every stream leg**—not just at the very end of the turn—you see cumulative tokens, cost, generation speed, and the context gauge advance in real time across long multi-step tool runs.

## Aborting and replacing in-flight turns

The agent loop runs inside Textual's exclusive `"response"` worker group, paired with a per-turn stop event:

- **Pressing `Escape`** while a response streams sets that stop event, cancels the worker, and appends a `⏹ stopped` notice to the transcript.
  - If an SSE stream is actively reading, the reader thread exits on its next incoming chunk (or when the 300-second socket timeout closes an idle connection).
  - If a `bash` command is currently running, its polling loop detects the stop event within ~0.1 seconds and terminates the entire subprocess tree.
  - **Partial replies are preserved:** Any reply text already streamed before `Escape` is still appended as an `assistant` entry during cleanup so the next turn retains that context.
- **Submitting a new prompt while one streams** automatically triggers the previous turn's stop event and replaces the exclusive worker with the new turn.

## The working bar lifecycle

One persistent working bar widget (`◆ <phrase>`) lives just above the prompt editor and is shared across turns:

1. **Turn starts:** Pebble displays the bar with a random phrase loaded from `~/.pebble/spinner_texts.json`.
2. **During tool execution:** Before each tool runs, the bar switches to show the live operation (for example, `read · src/pebble/app.py` or `bash · uv run pytest`, truncated at 48 characters).
3. **Resuming the stream:** After all tool calls in a leg finish, Pebble picks a fresh random phrase for the next streaming leg.
4. **Teardown:** When the worker finishes or is cancelled, it hides the working bar **only if its own stop event is still the active one**—ensuring an old cancelled worker unwinding asynchronously never hides the bar of a newer replacement turn.

## Two tiers of error handling

Pebble treats network/protocol failures very differently from model mistakes:

| Failure kind | Examples | Behavior |
|---|---|---|
| **Transport / API error** | Server unreachable, HTTP 401/500, malformed SSE JSON | Stops the turn and mounts a visible red `✗ ...` error row in the transcript so failures never go silent. |
| **Tool or validation error** | Unknown tool name, invalid JSON arguments, missing required parameter, file not found, non-unique `edit` match | Returns a terse message (`path: file not found`, `edits[0].oldText: not found`) as the `tool_result` so the model reads the error and recovers on the next leg. |

Every `tool_call` entry appended to the session is guaranteed to be paired with a `tool_result` entry—even when validation or execution fails—keeping the message history valid for every OpenAI-compatible backend.

## Related pages

- [Streaming](streaming.md) — how SSE chunks become live reasoning, Markdown, and complete tool calls
- [Tools](tools.md) — coercion, validation, `bash` output capping, and tree-killing
- [Footer Telemetry](footer-telemetry.md) — how per-leg usage updates tokens, speed, cost, and the context gauge
