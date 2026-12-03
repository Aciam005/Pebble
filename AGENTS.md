# AGENTS.md

Pebble is becoming an **actual coding agent TUI, inspired by Pi**, built with [Textual](https://github.com/Textualize/textual).
Today the chat is real: `/connect` and `/models` save OpenAI-compatible connections in `user/`
as provider profiles — generic, or Ollama with its cloud URL prefilled — and prompts stream
replies from `POST {base}/chat/completions` (reasoning live in a thinking block, the answer
appended verbatim, session token usage in the footer). The thinking level sent is the model's
remembered pick from `user/model_prefs.json`, else the connection's `reasoning_effort`.
Conversations live in memory only — nothing is saved between runs. Tool calls and prices land later.


## Commands

```
uv sync          # install (creates .venv, uv.lock is committed)
uv run pebble    # run the TUI
uv run pytest    # run the tests
```

## End product (the TUI)

| File | Role |
|---|---|
| `src/pebble/app.py` | The app: layout, keybindings, command palette, the `/connect` / `/models` / thinking-level workers, the chat worker |
| `src/pebble/screens.py` | Modal screens: `/connect` profile picker + credentials form, `/models` picker, per-model thinking-levels picker |
| `src/pebble/connections.py` | Connection profiles (`PROFILES`) + storage (`user/connections.json`, `user/model_prefs.json`) + `GET {base}/models` + Ollama `POST {origin}/api/show` |
| `src/pebble/chat.py` | The chat request: `reasoning_effort` resolution + `stream_chat`, a blocking generator of `("reasoning" / "content" / "usage", value)` SSE events |
| `src/pebble/widgets.py` | Transcript/editor/status widgets (`Banner`, `UserMessage`, `ThinkingBlock`, `ToolCall`, `PromptInput`, `StatusBar`) |
| `src/pebble/styles.tcss` | All visuals: colors, borders (editor border color = thinking level) |
| `src/pebble/__init__.py` | Package marker only |
| `pyproject.toml` | uv project, `pebble` entry point, dev deps |
| `README.md` | User-facing run instructions + key table |

## Tests and generated files (not part of the TUI)

- `tests/test_app.py` — headless Pilot tests. They drive the app and assert on *fake-stream*
  behaviour (reply and reasoning reconstruct exactly, usage reaches the footer, escape aborts,
  history carries the previous turn). They never touch a model or network: the chat tests
  monkeypatch `pebble.app.stream_chat`, the models/menu tests `fetch_models` /
  `fetch_reasoning_levels`, the same way.
- `uv.lock`, `.venv/` — generated. Never hand-edit; `.venv/` is gitignored.
- `user/` — saved connections and per-model thinking-level picks (`connections.json`, `model_prefs.json`; gitignored, created at startup). Tests point it at a tmp folder, so they never touch the network.

## Invariants — read before changing anything

- **Deltas are appended verbatim**: stream chunks go into `Markdown.append` / `ThinkingBlock.append`
  exactly as the API sent them, never re-split — `Markdown.append` concatenates raw, so reshaping
  chunks is how words once glued together at seams ("reproduceit").
- **Keys mirror Pi**: Enter send, Shift+Enter newline, Ctrl+O tool output, Ctrl+T thinking,
  Shift+Tab thinking level, Escape stop / close menus, Ctrl+Q quit.
- **Binding actions are `action_*` methods**: a binding dispatches to the method named
  `action_<name>` — a plain method of the same name silently never runs. Shift+Tab was dead
  in the mock era this way; `test_shift_tab_cycles_the_models_levels_and_saves` pins it.
- **Type queries inside a `Collapsible` match the title first**: `CollapsibleTitle` is itself
  a `Static` subclass and first in the DOM, so `query_one(Static)` returned it — reasoning
  streamed into the title and was wiped on collapse, leaving every block's body empty. Hold a
  direct reference to any widget you update (`ThinkingBlock._body`);
  `test_prompt_streams_reasoning_reply_and_usage` asserts the rendered body, not just the attribute.
- **Modal Escape**: the app-level `escape` binding must stay **non-priority** — app priority
  bindings run before screen bindings and would swallow the modals' Escape-to-close.
- **Workers never use `is_mounted` as a stop signal**: the flag lags the mount, so a worker's
  first tick can read a just-opened modal as already gone — this hung `/models` live while every
  headless test passed. Use an explicit dismissal flag; `test_gather_survives_the_mount_race`
  is the regression test.
- **`push_screen_wait` only works inside a worker** — `wait_for_dismiss` raises `NoActiveWorker`
  otherwise. That is why the `/connect` and `/models` flows (and the thinking-level menu pushed
  from the `/models` worker) run as workers.
- **The thinking-level menu is best-effort**: a failed, empty, or `values: [false]` `/api/show`
  must never block or undo a model pick — the model stays selected, no menu.
  `test_model_without_thinking_metadata_skips_the_menu` pins this.
- **Profiles are data**: a new provider (Opencode GO, …) is a new `PROFILES` entry whose flags
  drive the UI — the `url` prefills the connect form, `show` gates the thinking menu. No
  per-provider classes or branches, and connections saved before profiles must keep working
  (a missing `profile` key reads as `custom`).
- **Chat errors are visible, never silent**: an unreachable server, an auth failure, or bad
  JSON becomes a `✗` row in the transcript, not a swallowed exception or a hang.
- **Abort is cooperative**: Escape sets the stop event and cancels the worker; the blocking
  reader thread exits at its next byte (or `STREAM_TIMEOUT` closes the socket). A partial reply
  is kept in history. shortcut: a stalled stream lingers up to STREAM_TIMEOUT after Escape.

