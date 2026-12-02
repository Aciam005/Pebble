# AGENTS.md

Pebble is a **visuals-only mock of a Pi-style coding agent TUI**, built with [Textual](https://github.com/Textualize/textual).
The whole point: it *looks* like a working agent, but every "response" is canned theatre. Never wire it to a real
model, API, or network — that would defeat the project's purpose.

## Commands

```
uv sync          # install (creates .venv, uv.lock is committed)
uv run pebble    # run the TUI
uv run pytest    # run the tests
```

## End product (the TUI)

| File | Role |
|---|---|
| `src/pebble/app.py` | The app: layout, keybindings, command palette, the mock response worker |
| `src/pebble/widgets.py` | Transcript/editor/status widgets (`Banner`, `UserMessage`, `ThinkingBlock`, `ToolCall`, `PromptInput`, `StatusBar`) |
| `src/pebble/styles.tcss` | All visuals: colors, borders (editor border color = thinking level) |
| `src/pebble/mock_agent.py` | The canned "agent": scripted `(think / tool / say)` turns — data, not logic |
| `src/pebble/__init__.py` | Package marker only |
| `pyproject.toml` | uv project, `pebble` entry point, dev deps |
| `README.md` | User-facing run instructions + key table |

## Tests and generated files (not part of the TUI)

- `tests/test_app.py` — headless Pilot tests. They drive the app and assert on *mock* behaviour
  (canned reply appears, escape aborts, chunked text reconstructs exactly). They never touch a model or network.
  `test_chunks_reconstruct_every_script_exactly` is a regression test for a real past bug: streamed chunks once
  glued words together at seams ("reproduceit"). If you touch `chunk()` or the scripts, keep it passing.
- `uv.lock`, `.venv/` — generated. Never hand-edit; `.venv/` is gitignored.

## Invariants — read before changing anything

- **Nothing real.** No API calls, no file access beyond `Path.cwd().name` for the footer, no persistence.
  "Tool calls" are pre-written strings in `mock_agent.py`.
- **`chunk()` contract**: the streamed pieces of a `say` step must join back to the original text exactly
  (each piece but the last carries a trailing space, because `Markdown.append` concatenates raw).
- **Keys mirror Pi**: Enter send, Shift+Enter newline, Ctrl+O tool output, Ctrl+T thinking,
  Shift+Tab thinking level, Escape stop, Ctrl+Q quit.
- New "agent behaviour" means adding a script to `_SCRIPTS` — not adding logic.
