# Technical — testing

The suite never touches a model or the network. Run it with:

```
uv run pytest
```

## Layout

`tests/test_app.py` — 3,243 lines, 106 tests — drives the app headless with Textual's
`Pilot` (`await app.run_test()` as an async context manager). A tmp folder is passed as
`PebbleApp(user_dir=tmp_path)`, so `~/.pebble` is never touched. The chat tests
monkeypatch `pebble.app.stream_chat`; the models/menu tests monkeypatch
`fetch_models` / `fetch_reasoning_levels` the same way.

## Faking the boundaries

- **Chat**: monkeypatch `pebble.app.stream_chat` with a fake-stream generator. The
  Pilot tests assert on *fake-stream* behavior: reply and reasoning reconstruct exactly
  (`test_prompt_streams_reasoning_reply_and_usage`), usage reaches the footer per
  stream leg, not only at the agent loop's end (`test_footer_updates_between_agent_legs`),
  escape aborts (`test_escape_stops_the_stream`), tool calls execute and feed back — the
  working bar naming the running call live, a fresh phrase resuming after the tools, the
  write's diff tinted on the card (`test_tool_calls_execute_and_feed_back`) —
  validation failures reach the model without executing
  (`test_validation_failure_is_fed_back_not_executed`), the transcript follows the
  stream (a scroll away stops it; the Jump to Bottom button resumes it,
  `test_transcript_follows_and_jump_button`), and sessions resume across restarts
  (`test_session_resumes_across_restarts`).
- **Models / menus**: monkeypatch `fetch_models` / `fetch_reasoning_levels` — the
  parallel gather (a hung first connection never freezes the healthy one's rows;
  `test_gather_runs_connections_in_parallel`), rows landing in completion order, a
  landing mid-browse keeping the highlighted row, arrows wrapping with the window
  tracking, a non-picking click keeping the arrows on the search, and the modal menu
  actually fitting its own list (`test_the_modal_fits_its_own_list`).
- **The SSE layer itself** is unit-tested against a faked `urlopen` (no monkeypatched
  `stream_chat`): both reasoning spellings, usage / `[DONE]` / keepalive lines,
  tool-call fragments accumulated per index with arguments concatenated verbatim, the
  stop event, and the request URL/headers/payload rules — `Authorization` only with a
  key, `tools` / `reasoning_effort` only when sent (`test_stream_chat_parses_the_sse_stream`,
  `test_stream_chat_accumulates_tool_call_fragments_per_index`,
  `test_stream_chat_stops_at_the_event`, `test_reasoning_effort_maps_the_remembered_pick`).
- **Unit-level**: tool coercion/validation/execution (`execute`'s `(result, diff)`
  return, `_cap`'s last-200/32 KB + spool, `_bash`'s stop-event kill, the
  platform-named `SYSTEM_PROMPT`), the session tree, skills loading, `plain()`'s
  parser round-trip, the context bar's fill and thresholds, `user_dir`'s default, the
  banner's `__version__` render.

## Timing traps

`pilot.press` / `pilot.pause` wait for CPU idle, which a 20 ms-cadence stream can starve
until it ends. The escape-abort test therefore holds the stream open on an event
instead of racing a timed fake stream (`test_escape_stops_the_stream`).

## Notifications

Toast tests need `run_test(notifications=True)` — headless runs mount no rack by
default — and import `Toast` from Textual's private `textual.widgets._toast` (no
public export; a major Textual bump needs a look there).
Pinned by `test_toasts_land_top_right`.

## Adding a test for a new feature

1. Fake at the nearest boundary — the stream (`stream_chat`), a fetch
   (`fetch_models` / `fetch_reasoning_levels`), or the filesystem (`user_dir` tmp
   folder).
2. Drive with `Pilot` (`press`, `pause`, `click`, `hover`, `scroll_to`).
3. Assert on rendered widgets (regions, `get_line` spans, stored content) or on the
   session file — whichever the behavior actually touches.
4. Name it `test_<behavior>_<what_it_pins>`.

## Key references

- the suite — `tests/test_app.py` (3,243 lines, 106 tests)
- app entry for tests — `PebbleApp(user_dir=…)`, `src/pebble/app.py:154`
- fake boundary — `pebble.app.stream_chat` imported at `app.py:31`; fetches at `app.py:33-49`

Run: `uv run pytest`.
