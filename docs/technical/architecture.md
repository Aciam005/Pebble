# Technical — Architecture

Pebble separates terminal presentation from pure protocol, storage, and tool execution modules. Every non-UI subsystem (`chat.py`, `tools.py`, `session.py`, `connections.py`, `skills.py`) uses only the Python standard library and can be exercised independently of Textual.

## Concurrency and threading model

Because Textual runs a single asyncio event loop for rendering, focus, and key handling, blocking I/O must never run directly on the loop thread:

```
  Textual asyncio event loop (PebbleApp, widgets, modals)
    ├── Exclusive "response" worker ──▶ SSE streaming via asyncio.to_thread(next, stream)
    │                               └─▶ Tool execution via asyncio.to_thread(execute, ...)
    ├── Non-exclusive workers       ──▶ Modal flows (push_screen_wait)
    │                               └─▶ Workspace @ file walking via asyncio.to_thread
    └── Modal background worker     ──▶ Parallel /models fetch via asyncio.as_completed
```

- **Exclusive response worker:** Chat turns and `/compact` runs share Textual's exclusive `"response"` worker group, paired with a fresh `threading.Event` stop signal. Starting a new turn cancels any previous response worker and triggers its stop event; teardown hides the working bar only when the finishing worker still owns the active stop event.
- **Offloading blocking work:** `stream_chat()`, `execute()` (including `bash` subprocesses), `fetch_models()`, `fetch_reasoning_levels()`, and `workspace_files()` are synchronous functions driven off the event loop via `asyncio.to_thread()`.
- **Modal worker lifecycle:** Modal flows (`/connect`, `/models`, `/thinking`, `/sessions`) run as workers because Textual's `push_screen_wait()` requires a worker context. When a modal closes normally, the worker returns focus to `#prompt` at the end of the happy path rather than inside a `finally` block—because `CancelledError` during app shutdown unwinds when `#prompt` may already be unmounted.

## Screen and widget hierarchy

At runtime, `PebbleApp` composes five top-level regions vertically, with modal screens pushed above the main screen when requested:

```
  PebbleApp
  ├── Transcript (#transcript)         — Banner, UserMessage, ThinkingBlock, ToolCall,
  │     └── #jump-dock > #jump           CompactionCard, Markdown, error rows + Jump button
  ├── OptionList (#palette)            — Shared `/` command & `@` file overlay (hidden by default)
  ├── WorkingLine (#working)           — Animated diamond + spinner/tool label (hidden by default)
  ├── PromptInput (#prompt)            — Multiline TextArea with palette/history routing
  └── StatusBar (#status)              — Left stats, context gauge, right-pinned cwd

  Modal screens (pushed via push_screen / push_screen_wait):
  └── ProviderModal ─▶ ConnectModal · ModelsModal · SessionsModal · ReasoningModal · ContextModal
```

## Module boundaries

| Layer | Modules | Responsibilities |
|---|---|---|
| **App & UI** | `src/pebble/app.py`, `src/pebble/screens.py`, `src/pebble/widgets.py`, `src/pebble/styles.tcss` | `PebbleApp` lifecycle, key routing, command dispatch, replay, modal pickers, custom widgets, and TCSS styling |
| **Protocol & Tools** | `src/pebble/chat.py`, `src/pebble/tools.py` | OpenAI-compatible SSE client, `reasoning_effort` resolution, tool JSON schemas, coercion, validation, and OS execution |
| **Persistence & Discovery** | `src/pebble/session.py`, `src/pebble/connections.py`, `src/pebble/skills.py` | Append-only JSONL tree storage, OpenAI context builder, `~/.pebble/` config/prefs/caps, and `SKILL.md` loader |
| **Packaging & Version** | `src/pebble/__init__.py`, `pyproject.toml` | Single-source `__version__` read dynamically by Hatchling and rendered in `Banner`; exposes both `pebble` and `pb` scripts |

## Where to look for common changes

| Task | Starting point |
|---|---|
| Add a built-in slash command | `COMMANDS` and `PebbleApp.run_command` in `src/pebble/app.py` |
| Add or adjust an agent tool | `TOOLS`, `coerce`, `validate`, and `execute` in `src/pebble/tools.py` |
| Add a provider preset or capability field | `PROFILES`, `model_caps`, and `fetch_reasoning_levels` in `src/pebble/connections.py` |
| Change how entries map into OpenAI messages | `session_context` in `src/pebble/session.py` |
| Change what restores on session resume | `Session` reads in `src/pebble/session.py` and replay/resume in `src/pebble/app.py` |
| Modify palette triggers, `@` completion, or history | `PromptInput` in `src/pebble/widgets.py` and palette/history handlers in `src/pebble/app.py` |
| Adjust layout, borders, colors, or modal sizing | `src/pebble/styles.tcss` and `src/pebble/widgets.py` |
| Add offline tests for a feature | `tests/test_app.py` (see [Testing](testing.md)) |

## Single-source versioning

`src/pebble/__init__.py` defines `__version__` as the single source of truth. `pyproject.toml` configures Hatchling with `dynamic = ["version"]` pointing at `src/pebble/__init__.py`, and `Banner` imports `__version__` directly so the UI banner and installed package metadata always stay in sync.
