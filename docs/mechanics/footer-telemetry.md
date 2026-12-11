# Mechanics — Footer Telemetry

The single-line status bar at the bottom of Pebble gives you a continuous readout of where you are, what the session has cost, how fast the model is generating, and how full the model's context window is.

```
  session name • qwen3 • ↑12,450 ↓1,840 tok • 42.3 tok/s • $0.04 • thinking: high │ ctx [████░░░░░░] 12k/128k │ ~/projects/api
  └─────────────────────────── left stats cell (1fr) ───────────────────────────┘   └──── context gauge ────┘   └─ cwd (right) ─┘
```

## Reading the status bar cells

From left to right, the footer shows:

1. **Session title:** Your `/name` label if you set one, otherwise the first prompt collapsed onto one line (truncated at 48 characters), or `s-<id>` before the first prompt.
2. **Active model:** The selected model ID, or `no model` until you pick one with `/models`.
3. **Session token totals (`↑in ↓out tok`):** Cumulative prompt tokens sent (`↑`) and completion tokens received (`↓`) across the current session since `/new`.
4. **Generation speed (`tok/s`):** Tokens per second for the most recent reply, timed from the first streamed content byte until that stream leg finishes (or `—` before a reply has completed).
5. **Session cost (`$X.XX` or `—`):** Total USD spent across the session when your provider publishes per-token pricing in `/models`. Providers that publish no pricing metadata—such as Ollama—display `—` rather than a misleading `$0.00`.
6. **Thinking level (`thinking: <level>`):** The effective thinking effort for the next request (`none`/`off`, `low`, `medium`, `high`, `on`, or `—` if no model is chosen).
7. **Context gauge (`ctx [...]`):** A 10-block visual fill bar showing how full the model's context window is.
8. **Working directory:** The active `Path.cwd()` pinned to the far right corner, updating immediately on `/cd` or cross-folder `/sessions` switches.

## Why the context gauge tracks the *last request*

The cumulative `↑in` counter adds up tokens across *every* request leg in a session (useful for billing and total work done). By contrast, the context gauge measures **only the most recent request's `promptTokens`** (`last_prompt_tokens`) against the model's context limit.

Why? Every new API request resends the active conversation history, so the last request's prompt size—not the cumulative sum—represents how close you actually are to overflowing the model's context window.

### Thresholds, limits, and compaction

| Gauge state | Condition | Meaning |
|---|---|---|
| `ctx [░░░░░░░░░░] —` | No request served yet | Unknown before the first reply (never displays a fake `0`) |
| **Blue** (`#9ecbff`) | `< 50%` of limit | Plenty of headroom remaining |
| **Amber** (`#d29a3a`) | `50% – 79%` of limit | Triggers a one-time notification suggesting `/compact` |
| **Red** (`#f26d6d`) | `≥ 80%` of limit | Near or past the limit; time to `/compact` or `/new` |

Where does the denominator come from?
- Pebble uses the model's **discovered context limit** cached in `~/.pebble/model_prefs.json` at pick time—either `context_length`/`max_model_len` from `/models` or Ollama's `num_ctx` (falling back to trained maximum) from `/api/show`.
- If a provider exposes no limit at all, Pebble uses a **`500k` fallback peg**.
- Right after you run `/compact`, the gauge temporarily reads the new brief's output size (`tok`) rather than the old bloated context size that was fed *into* the summarizer, then updates again on your next real request.

## Live updates, restart persistence, and resets

- **Updates per leg:** During a multi-step tool turn, Pebble records usage and refreshes the footer after **every stream leg**, not only after the entire turn finishes—so you watch tokens, cost, and context load climb in real time while the agent works.
- **Restores from the session file:** Every `usage` entry in the JSONL file stores `promptTokens`, `completionTokens`, `tokPerSec`, and `costUsd`. Reopening Pebble or switching to an old session via `/sessions` recalculates totals and restores the context gauge directly from disk with no network call.
- **Resets on `/new`:** Starting a fresh session zeroes the counters, clears speed/cost, resets the gauge to `—`, and re-arms the one-time amber `/compact` suggestion.

## Related pages

- [Compaction](compaction.md) — acting on the amber gauge with `/compact`
- [Providers & Capabilities](../technical/providers-and-caps.md) — how context limits and per-token prices are discovered and cached
- [Session Format](../technical/session-format.md) — how `usage` entries store telemetry for resume
