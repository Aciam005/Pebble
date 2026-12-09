# Mechanics — the agent loop

One prompt becomes a reply — possibly after several tool calls — by looping: assemble the
context, stream a response, execute any tool calls the model made, feed their results back,
and stream again until a response comes back without tool calls. Everything lives in
`src/pebble/app.py`; the stream itself is [streaming.md](streaming.md), the tools are
[tools.md](tools.md).

```
prompt → start_response → _start_worker → _respond loop:
stream → record calls → _run_tool (coerce/validate/execute) → append results → resume
→ response with no calls ends the turn → _finish_worker hides the bar
```

## The loop

`submit_prompt` (`src/pebble/app.py:403`) dispatches commands through `run_command`
(`app.py:638`); a plain prompt is echoed as a `UserMessage`, appended as a `user` entry,
and handed to `start_response` (`app.py:865`), which starts `_respond` (`app.py:962`) via
`_start_worker` (`app.py:873`).

Each leg of the `while True` loop in `_respond` (`app.py:962`):

1. Build the request: `[system_message()] + session.build_context()` — the context is
   assembled per leg, nothing cached between turns (`system_message` at `app.py:897`).
2. `stream_chat(conn, model, messages, effort, stop, TOOLS)` streams; `_iter_stream`
   (`app.py:130`) drives the blocking generator off the event-loop thread. `reasoning`
   deltas append to a live `ThinkingBlock`, `content` deltas to a `Markdown` reply — both
   verbatim (see [streaming.md](streaming.md)), with `_keep_bottom()` after every event
   so the transcript follows while the user is at the bottom.
3. `usage` is recorded per leg by `_record_usage` (`app.py:1089`) and the footer
   re-renders after every leg, not only at the loop's end (`refresh_status` at
   `app.py:327`, called at `app.py:1008`).
4. If the leg ended without tool calls (`app.py:1010`), the turn is over.
5. Otherwise the reply is appended as an `assistant` entry (`app.py:1013`), every call an
   `tool_call` entry, then each call runs through `_run_tool` (`app.py:1046`) in a worker
   thread (`asyncio.to_thread`, `app.py:1025`), its `tool_result` appended with the real
   duration `secs` (`app.py:1028`) and a collapsed `ToolCall` card mounted in the
   transcript. The loop then resumes with a fresh stream leg — and a fresh working-bar
   phrase (`app.py:1036`).

## Workers and abort

`_start_worker` (`app.py:873`) is the shared scaffold: it sets the previous stop event (a
replaced response stops reading its old stream), arms a fresh `threading.Event`, shows
the working bar with its label, and runs the coroutine as an exclusive worker in the
`"response"` group. Escape dispatches `action_abort` (`app.py:1238`): set the stop event,
cancel the worker, mount a `⏹ stopped` row.

Abort is cooperative: the blocking reader in `stream_chat` checks `stop` between bytes
and exits at its next byte; a stalled stream lingers up to `STREAM_TIMEOUT` (300 s,
`src/pebble/chat.py:19`) before the socket closes. A partial reply is kept — the
`finally` at `app.py:1042` appends whatever `reply_text` accumulated, so the next request
continues from it.

## The working bar

One persistent `WorkingLine` widget (`src/pebble/widgets.py:87`, `#working` in
`styles.tcss`) is owned by the current response. `start_response` shows it with a random
phrase from `~/.pebble/spinner_texts.json` (`app.py:871`); while a tool call executes, the
label is the live action — `_tool_label` (`app.py:1066`) renders `bash · uv run pytest` /
`edit · <path>` — and after the tool loop a fresh phrase is picked (`app.py:1036`), so
every resumed stream leg gets a new one. The bar's `finally` hides it only when the stop
event is still its own (`_finish_worker`, `app.py:890`): a replaced response's cancelled
worker must not hide its successor's bar.

## Error policy

Two kinds of failure, two different surfaces:

- **Transport errors** — unreachable server, auth failure, bad JSON (`OSError` /
  `ValueError` in `_respond`) — become a visible `✗` row in the transcript via
  `_say_error` (`app.py:886`). Never swallowed, never a hang.
- **Tool and validation errors** — an unknown tool, invalid JSON arguments, a failed
  validation, a missing file — are *content*: `_run_tool` (`app.py:1046`) returns them as
  the terse tool result (`path: missing`), the model retries from it. Every `tool_call`
  entry is always followed by its `tool_result`, even on failure. Never a `✗` row, never
  a crash.

## Key references

- `start_response` — `src/pebble/app.py:865`; `_start_worker` — `app.py:873`
- `_respond` (the loop) — `app.py:962`; `_run_tool` — `app.py:1046`; `_tool_label` — `app.py:1066`
- `_record_usage` — `app.py:1089`; `_finish_worker` (hide-only-if-own-stop) — `app.py:890`
- `action_abort` (Escape) — `app.py:1238`; `WorkingLine` — `src/pebble/widgets.py:87`

Pinning tests: `test_tool_calls_execute_and_feed_back`,
`test_validation_failure_is_fed_back_not_executed`, `test_escape_stops_the_stream`,
`test_working_bar_shows_a_phrase_and_hides_when_done`,
`test_footer_updates_between_agent_legs` (all in `tests/test_app.py`).
