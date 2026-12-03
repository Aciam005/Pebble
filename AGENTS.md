# AGENTS.md

Pebble is becoming an **actual coding agent TUI, inspired by Pi**, built with [Textual](https://github.com/Textualize/textual).
Today the interface is real and so are `/connect` and `/models`: connections are saved in `user/`
as provider profiles — generic OpenAI-compatible, or Ollama with its cloud URL prefilled — and
model lists are fetched from OpenAI-compatible endpoints. Replies are still canned theatre
from `mock_agent.py` — the next step is wiring them to `POST {base}/chat/completions`
(streamed, sending the connection's `reasoning_effort`, or the model's remembered thinking
level from `user/model_prefs.json` when one was picked).


## Commands

```
uv sync          # install (creates .venv, uv.lock is committed)
uv run pebble    # run the TUI
uv run pytest    # run the tests
```

## End product (the TUI)

| File | Role |
|---|---|
| `src/pebble/app.py` | The app: layout, keybindings, command palette, the real `/connect` / `/models` / thinking-level workers, the mock response worker |
| `src/pebble/screens.py` | Modal screens: `/connect` profile picker + credentials form, `/models` picker, per-model thinking-levels picker |
| `src/pebble/connections.py` | Connection profiles (`PROFILES`) + storage (`user/connections.json`, `user/model_prefs.json`) + `GET {base}/models` + Ollama `POST {origin}/api/show` |
| `src/pebble/widgets.py` | Transcript/editor/status widgets (`Banner`, `UserMessage`, `ThinkingBlock`, `ToolCall`, `PromptInput`, `StatusBar`) |
| `src/pebble/styles.tcss` | All visuals: colors, borders (editor border color = thinking level) |
| `src/pebble/mock_agent.py` | The canned "agent": scripted `(think / tool / say)` turns — data, not logic; stands in until the real chat phase |
| `src/pebble/__init__.py` | Package marker only |
| `pyproject.toml` | uv project, `pebble` entry point, dev deps |
| `README.md` | User-facing run instructions + key table |

## Tests and generated files (not part of the TUI)

- `tests/test_app.py` — headless Pilot tests. They drive the app and assert on *mock* behaviour
  (canned reply appears, escape aborts, chunked text reconstructs exactly). They never touch a model or network.
  The Ollama profile / thinking-menu tests monkeypatch `fetch_models` and `fetch_reasoning_levels` the same way.
  `test_chunks_reconstruct_every_script_exactly` is a regression test for a real past bug: streamed chunks once
  glued words together at seams ("reproduceit"). If you touch `chunk()` or the scripts, keep it passing.
- `uv.lock`, `.venv/` — generated. Never hand-edit; `.venv/` is gitignored.
- `user/` — saved connections and per-model thinking-level picks (`connections.json`, `model_prefs.json`; gitignored, created at startup). Tests point it at a tmp folder, so they never touch the network.

## Invariants — read before changing anything

- **`chunk()` contract**: the streamed pieces of a `say` step must join back to the original text exactly
  (each piece but the last carries a trailing space, because `Markdown.append` concatenates raw).
- **Keys mirror Pi**: Enter send, Shift+Enter newline, Ctrl+O tool output, Ctrl+T thinking,
  Shift+Tab thinking level, Escape stop / close menus, Ctrl+Q quit.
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

