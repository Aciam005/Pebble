# Mechanics — footer telemetry

The one-line `StatusBar` at the bottom (`src/pebble/widgets.py:201`) shows the session,
model, token totals, speed, cost, the context gauge, and the cwd. Its numbers come from
two places: live counters updated per stream leg in `src/pebble/app.py`, and the session
file, which restores them on resume (`src/pebble/session.py`).

```
usage event per leg → _record_usage appends a usage entry (tokens, tokPerSec, costUsd)
→ refresh_status re-renders after EVERY leg
resume → Session.usage_totals() + last_prompt_tokens() restore the footer from the file
```

## Cells, left to right

`render_stats` (`widgets.py:210`): the session title (the `/name` label else the first
prompt — arbitrary text, so through `plain()`, `widgets.py:21`) · model · `↑in ↓out tok`
session totals · the last reply's tok/s · the session's cost in dollars · `thinking:`
level — then the context gauge (`context_bar`, `widgets.py:183`) and, pinned to the
right corner, the cwd.

## Usage record

Every `usage` entry in the session file carries `promptTokens`, `completionTokens`,
`tokPerSec` (the last response's generation speed, measured from the first content
byte), and `costUsd` (`_record_usage`, `src/pebble/app.py:1089`). `usage_totals`
(`session.py:123`) sums the file — tokens in/out, the last speed, the total spend — so
the footer restores on resume (`_resume_session`, `app.py:245`); `/new` resets the
counters (`_reset_session_stats`, `app.py:225`). Live, the footer re-renders after every
stream leg (`refresh_status` called at `app.py:1008`), not only at the loop's end, so a
multi-leg tool response updates tokens and gauge in real time.

## Context gauge

`context_bar(used, limit)` (`widgets.py:183`) renders a 10-cell bar of the **last
request's** `promptTokens` — `last_prompt_tokens` (`session.py:134`), not the running
sum: the last request is the context. A compaction's `tok` pins the gauge until the next
request measures the truth (see [compaction.md](compaction.md)). The limit is the
model's discovered `contextLength` from `~/.pebble/model_prefs.json`; `CONTEXT_LIMIT` =
500k (`widgets.py:180`) is the peg only when the provider exposes none. Colors: blue
under half, amber under 80%, red past it — so the bar itself says when to `/new` (and,
at ≥ 50%, suggests `/compact` once per session, `_suggest_compact` at `app.py:346`).
Unknown before the first reply renders `—`, never a fake 0. Restored on resume, reset
on `/new`.

## Cost

`_record_usage` prices each leg via `_leg_cost` (`app.py:1077`) from the model's cached
per-token prices (`promptPrice` / `completionPrice`) and records it as `costUsd` on the
`usage` entry; `usage_totals` sums it back on resume. A provider without prices (Ollama)
renders `—`, never a misleading `$0.00` (`refresh_status`, `app.py:327`).

## Key references

- `StatusBar` / `render_stats` — `src/pebble/widgets.py:201` / `210`; `context_bar` — `widgets.py:183`
- `CONTEXT_LIMIT` (500k peg) — `widgets.py:180`; `plain()` — `widgets.py:21`
- `_record_usage` / `_leg_cost` — `src/pebble/app.py:1089` / `1077`; `refresh_status` — `app.py:327`
- `usage_totals` / `last_prompt_tokens` — `src/pebble/session.py:123` / `134`

Pinning tests: `test_footer_context_bar_tracks_the_last_request`,
`test_context_bar_fills_and_warns_by_load`, `test_model_caps_drive_the_gauge_cost_and_resume`,
`test_usage_totals_sums_tokens_and_keeps_the_last_speed`,
`test_last_prompt_tokens_is_the_last_request_not_the_sum`,
`test_last_prompt_tokens_reads_the_compaction`, `test_footer_updates_between_agent_legs`
(all in `tests/test_app.py`).
