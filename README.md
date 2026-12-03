# Pebble
Agent-067

Pebble is becoming an **actual coding agent TUI, inspired by Pi**, built with [Textual](https://github.com/Textualize/textual).
Today the chat is real: `/connect` and `/models` save OpenAI-compatible connections through
provider profiles (a custom endpoint, or [Ollama](https://docs.ollama.com/api/introduction)
with its cloud URL `https://ollama.com/v1` prefilled), and prompts stream replies from
`POST {base}/chat/completions` — reasoning live in a thinking block, the answer in markdown,
token usage in the footer. Conversations live in memory only; tool calls land later.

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
| `Shift+Tab` | cycle the model's thinking level (per-model pick, editor border color) |
| `Escape` | stop the response / close a menu |
| `Ctrl+Q` | quit |

## Connect & models

| command | does |
|---|---|
| `/connect` | pick a provider profile (Ollama prefills `https://ollama.com/v1`), enter URL + key, save the connection |
| `/models` | gather models from every connection and pick one; Ollama models then offer their API-reported thinking levels, remembered per model |

Connections are stored in `user/` in the project path — created at startup, gitignored —
with `reasoning_effort` saved as `high`; a remembered per-model pick overrides it per
request. Ollama thinking-level picks are remembered per connection + model in
`user/model_prefs.json`.

## Chat

Prompts stream the model's reasoning (collapsible, Ctrl+T) and reply into the transcript.
The footer counts session tokens since `/new` as `↑in ↓out tok` plus the last reply's
generation speed in tok/s — and cost stays `$0.00` until providers expose prices by API.
The thinking level each request sends is the model's remembered pick (from the `/models`
menu or Shift+Tab), else the connection's default. Nothing is saved between runs.

## Test

```
uv run pytest
```
