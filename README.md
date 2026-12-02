# Pebble
Agent-067

Pebble is becoming an **actual coding agent TUI, inspired by Pi**, built with [Textual](https://github.com/Textualize/textual).
Today the interface is real — transcript, tool calls, thinking blocks, command palette, status
footer — and so are `/connect` and `/models`: they save real OpenAI-compatible connections
(e.g. [Ollama](https://docs.ollama.com/api/introduction) at `http://localhost:11434/v1`) and
fetch their model lists. Replies are still canned theatre until the chat phase lands.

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
| `Escape` | stop the response / close a menu |
| `Ctrl+Q` | quit |

## Connect & models

| command | does |
|---|---|
| `/connect` | pick a provider, enter its API URL + key, save the connection |
| `/models` | gather models from every connection and pick one |

Connections are stored in `user/` in the project path — created at startup, gitignored —
with `reasoning_effort` saved as `high` for the upcoming chat integration.

## Test

```
uv run pytest
```
