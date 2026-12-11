# Technical — The `~/.pebble` Home

All persistent Pebble state lives under a single global home directory—`~/.pebble/` by default—so a single installation follows you into every workspace on your machine. `PebbleApp(user_dir=...)` accepts a custom `Path` in tests so the test suite runs completely isolated against a temporary directory.

## Directory layout

```text
~/.pebble/
├── connections.json     # Saved OpenAI-compatible provider connections
├── model_prefs.json     # Per-(connection, model) thinking pick & discovered capabilities
├── last_model.json      # Most recently picked {connection, model} pair
├── spinner_texts.json   # Phrases cycled in the working bar (seeded on first run)
├── skills/              # User-installed skill folders (<name>/SKILL.md)
└── sessions/            # Append-only session JSONL files grouped by --<cwd>--/
```

On startup, `ensure_user_dir()` creates `~/.pebble/` and `~/.pebble/skills/`, and `load_spinner_texts()` seeds `spinner_texts.json` if it does not yet exist. Storage functions live in `src/pebble/connections.py`.

## `connections.json`

Stores a JSON array of configured endpoints. Connections are deduplicated by `api_url` (re-saving the same URL updates its record), with trailing slashes trimmed and `name` derived automatically from the URL's host (`netloc`):

```json
[
  {
    "api_url": "https://ollama.com/v1",
    "api_key": "sk-...",
    "name": "ollama.com",
    "reasoning_effort": "high",
    "profile": "ollama"
  },
  {
    "api_url": "http://localhost:11434/v1",
    "api_key": "",
    "name": "localhost:11434",
    "reasoning_effort": "high",
    "profile": "custom"
  }
]
```

Older `connections.json` entries saved before provider profiles existed may omit `"profile"`; Pebble treats a missing profile key as `"custom"`.

## `model_prefs.json`

Stores a JSON object keyed by `"<api_url>|<model>"` (scoping preferences per provider URL so identical model names across different endpoints never collide). Each entry combines two independently updated halves:

```json
{
  "https://ollama.com/v1|qwen3:32b": {
    "thinking": "high",
    "contextLength": 131072
  },
  "https://openrouter.ai/api/v1|anthropic/claude-sonnet-4": {
    "thinking": "medium",
    "contextLength": 200000,
    "promptPrice": 0.000003,
    "completionPrice": 0.000015
  }
}
```

- **Thinking preference (`"thinking"`):** Saved when you choose a level in `/thinking` or after picking an Ollama model in `/models`. May be a string (`"high"`, `"medium"`, `"none"`) or a boolean (`true`/`false`) for Ollama models with boolean thinking metadata.
- **Discovered capabilities (`contextLength`, `promptPrice`, `completionPrice`):** Saved at model-pick time and read by the footer (`PebbleApp.model_caps()`) with zero network calls.
- **Merging and legacy migration:** Saving thinking preferences never overwrites cached capabilities, and saving capabilities never overwrites your thinking pick. Legacy entries written as bare scalars (for example, `"https://ollama.com/v1|qwen3": "high"`) are automatically normalized into `{"thinking": "high"}` on read or update.

## `last_model.json`

Stores the most recently picked model so your setup survives restarts and `/new`:

```json
{"connection": "https://ollama.com/v1", "model": "qwen3:32b"}
```

When restoring a model at startup, Pebble applies the following precedence:
1. The resumed session's own most recent `"model"` entry (if any).
2. Otherwise, `last_model.json`.
3. In both cases, the model is restored **only if its connection URL still exists** in `connections.json`.

Running `/new` also re-applies `last_model.json` so you do not have to re-pick a model for every fresh conversation. The corresponding thinking level needs no separate file—it comes from `model_prefs.json`.

## `spinner_texts.json`

Seeded on first launch with six default phrases as a JSON array of strings:

```json
[
  "Cogitating...",
  "Hitting Keyboards...",
  "Slamming head against wall...",
  "Reticulating splines...",
  "Bribing the tokens...",
  "Reading the manual..."
]
```

You can edit this file to customize the working bar phrases. If the file becomes malformed JSON, not a list, or empty, `load_spinner_texts()` leaves your file untouched and falls back to the built-in defaults so a typo never breaks startup. Because phrases come from a user-editable file, Pebble passes each label through `plain()` before rendering.
