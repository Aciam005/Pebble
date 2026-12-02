# Pebble
Agent-067

A **visual mock of a Pi-style coding agent TUI** built with [Textual](https://github.com/Textualize/textual).
It looks like a working agent — transcript, tool calls, thinking blocks, command palette, status footer —
but every response is canned theatre. No API, no model, no network.

## Run

```
uv sync
uv run pebble
```

## Keys

| key | action |
|---|---|
| `Enter` | send prompt / run command |
| `Shift+Enter` | newline (needs a terminal with enhanced keyboard support, e.g. Windows Terminal) |
| `/` | command palette (type `/` in the editor) |
| `Ctrl+O` | expand / collapse tool output |
| `Ctrl+T` | show / hide thinking blocks |
| `Shift+Tab` | cycle thinking level (editor border color) |
| `Escape` | stop the mock response |
| `Ctrl+Q` | quit |

## Test

```
uv run pytest
```
