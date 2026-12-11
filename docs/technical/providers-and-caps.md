# Technical — Providers and Capabilities

Pebble models providers as **data, not subclasses**, discovers model capabilities from standard and provider-specific endpoints when you pick a model, and caches everything under `~/.pebble/model_prefs.json` so runtime rendering needs zero network calls.

## Data-driven provider profiles

`PROFILES` in `src/pebble/connections.py` maps a profile ID to preset metadata used by `/connect` and model selection:

```python
PROFILES = {
    "custom": {"label": "Custom (OpenAI-Compatible)"},
    "ollama": {
        "label": "Ollama",
        "url": "https://ollama.com/v1",
        "show": True,
    },
}
```

- `label`: Displayed in step 1 of `/connect` (`ProviderModal`).
- `url` (optional): Prefilled into the base URL input of step 2 (`ConnectModal`), remaining editable (for example, to switch to `http://localhost:11434/v1`).
- `show` (optional): Gates whether selecting a model probes `{origin}/api/show` for per-model thinking metadata and context length.

Adding a new preset provider (such as OpenRouter or another cloud endpoint) requires only adding an entry to `PROFILES`—no new classes or conditional branches. Connections saved before profiles existed omit `"profile"` in `connections.json` and default gracefully to `"custom"`.

## Parallel `/models` gathering

When you run `/models`, `ModelsModal` queries every saved connection concurrently so a single unreachable or slow server never stalls healthy ones:

```
  connection A (fast) ──▶ asyncio.as_completed ──▶ append rows & refresh list immediately
  connection B (hung) ──▶ 15s GATHER_TIMEOUT   ──▶ append disabled "✗ host: timed out" row
```

- **Concurrent workers:** Each connection runs `fetch_models(conn)` (`GET {api_url}/models` with a 10-second socket timeout and conditional `Bearer` header) inside `asyncio.to_thread()`, wrapped in an outer 15-second `GATHER_TIMEOUT`.
- **Completion-order streaming:** Results land in completion order. As each connection finishes, the modal updates `self.rows`, extracts capabilities into `self.caps`, and rebuilds the visible options immediately while re-applying any search filter you already started typing.
- **Anchored highlights:** Rebuilding an `OptionList` normally resets the scroll offset and highlight to index `0`. Before refreshing, `ModelsModal` remembers the currently highlighted `(model, connection)` pair and restores it if it still exists in the filtered list—so a late-completing connection appending rows at the bottom never yanks you back to the top. Only a filter edit that hides your selected item resets the highlight to the first row.
- **Visible errors:** Connection failures and timeouts appear as disabled `✗ ...` diagnostic rows when the search box is empty, rather than disappearing in a short-lived toast.
- **Race-safe dismissal:** Background gathering checks an explicit `_dismissed` flag rather than Textual's `is_mounted` property (which can lag behind worker startup in live terminal runs).

## Shared picker navigation

Both `ModelsModal` (`/models`) and `SessionsModal` (`/sessions`) share the same type-first keyboard design in `src/pebble/screens.py`:

- **Search stays focused:** On mount, focus goes straight to `#search` (`Input`) so typing filters immediately without a click.
- **Clicks never steal arrows:** Both pickers mark their `OptionList` with `can_focus = False`. Clicking an enabled row triggers `OptionSelected` and picks it, while clicking a disabled folder heading or `✗` error row leaves focus on `#search` so `↑`/`↓` and `Enter` continue working.
- **Wrapping highlight with scroll follow:** Screen-level `↑` and `↓` bindings call a shared highlight-stepping helper that skips disabled rows (folder headers, error lines), wraps cleanly at the top and bottom ends, and calls `scroll_to_highlight()` on every press so the viewport never drifts away from the selection.

## Capability discovery and extraction

Pebble gathers model metadata from two places—never blocking or failing a model selection if metadata is missing:

### 1. OpenAI `/models` metadata (`model_caps`)

Some providers (such as OpenRouter, LiteLLM, and vLLM) embed context window sizes and pricing directly inside each `data[]` object returned by `GET {api_url}/models`. `model_caps()` extracts:

| Source fields in `/models` entry | Stored capability key | Notes |
|---|---|---|
| `context_length` or `max_model_len` | `contextLength` | Positive integers only |
| `pricing.prompt` | `promptPrice` | Converted to `float` (per token USD); skipped if missing/non-numeric |
| `pricing.completion` | `completionPrice` | Converted to `float` (per token USD); skipped if missing/non-numeric |

A bare `{"id": "my-model"}` response simply produces `{}`.

### 2. Ollama `/api/show` probing (`fetch_reasoning_levels`)

When the chosen connection's profile sets `show: True`, picking a model makes one `POST {origin}/api/show` call (replacing any `/v1` path suffix with `/api/show`, which works for both `https://ollama.com/v1` and `http://localhost:11434/v1`) and extracts two kinds of metadata:

1. **Thinking levels:** Reads `thinking.values` and `thinking.default`, ignoring empty values or `[false]`.
2. **Context window:** Prefers an explicit `num_ctx` configured by the user (reading either a dict `parameters["num_ctx"]` or Ollama's raw `PARAMETER` text block such as `num_ctx 32768`), falling back to `model_info["<arch>.context_length"]` (the model's trained maximum). If `num_ctx` is unset, Ollama's ~4,096 runtime default is not exposed by `/api/show`, so the trained maximum is used instead.

A response that returns context metadata without `thinking.values` (a context-only payload) still saves `contextLength` while skipping the thinking-level popup, and any network or JSON error during `/api/show` leaves the picked model active.

## Caching and thinking menus

```
  Pick model in /models
    ├─▶ Save last_model.json & merge /models caps into model_prefs.json
    └─▶ If profile has show:true ─▶ POST /api/show
          ├─▶ Cache contextLength (if present) into model_prefs.json
          └─▶ If thinking.values present ─▶ Open ReasoningModal ─▶ Save "thinking" pref
```

- **Zero runtime round-trips:** `PebbleApp.model_caps()` reads directly from `model_prefs.json` each time the footer renders, so restored sessions display the right context bar and costs offline. Cached caps update whenever you re-pick a model.
- **`/thinking` reuse:** Running `/thinking` reuses `ReasoningModal`—using the cached `/api/show` levels (or fetching them once if unknown on a `show` profile), falling back to the generic `THINKING_LEVELS` (`"none"`, `"medium"`, `"high"`) when a provider exposes none. Confirming saves to `model_prefs.json`, appends a record-only `thinking` entry to the session, and updates the editor border and footer immediately; pressing `Escape` keeps the current level.
