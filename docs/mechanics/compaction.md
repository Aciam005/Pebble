# Mechanics — compaction

`/compact` asks the model to summarize the session so far into a state-of-the-work brief
and continues the same session on top of it: one `compaction` entry becomes the
context's new root, the transcript gains a `⧗ compacted N turns` card, and the footer
gauge drops to the brief's size. The flow lives in `src/pebble/app.py`; the entry schema
is [../technical/session-format.md](../technical/session-format.md).

```
amber gauge (≥ 50%) → suggests /compact once per session
/compact → _compact_boundary picks a protocol-safe cut → _compact_flow: one summarize
leg (COMPACT_PROMPT, no tools, no thinking) → all-or-nothing append of the compaction
entry → session_context stops at it → CompactionCard in the transcript → gauge drops
```

## When

The footer's context gauge turns amber at ≥ 50% of the model's discovered limit, and
`_suggest_compact` (`src/pebble/app.py:346`) toasts the `/compact` suggestion once per
session. Auto-compaction is deliberately off — a surprise summarize mid-task would erode
trust; the bar stays the standing signal and the command is the act.

## The boundary

`_compact_boundary` (`app.py:1114`) picks the index of the first *kept* entry in the
root-to-leaf path: the last `user` entry (the current exchange stays verbatim), else the
last `assistant` one — the marathon fallback, so a one-prompt session summarizes its
tool loop while keeping the final reply. Both are protocol-safe slice starts; never a
cut mid `tool_call`/`tool_result` pair, which servers reject. `None` means there is
nothing above the boundary worth summarizing (`/compact` then just says so).

## The flow

`_start_compact` (`app.py:682`) refuses while a response streams (`_reject_if_streaming`)
and rides the shared `_start_worker` scaffold (`app.py:873`), so Escape aborts it like
any response. `_compact_flow` (`app.py:1128`):

1. Builds the summarize request: `COMPACT_PROMPT` (`app.py:107`) as system, the context of
   everything *below* the boundary, and a `Write the brief now.` user message. No tools,
   no thinking effort.
2. Streams it, accumulating the brief.
3. All-or-nothing: an abort, an error, or an empty summary leaves the file exactly as it
   was — the pre-compaction path survives in the file for a future rewind. Only a
   complete, non-empty brief appends: the leg's `usage`, then one `compaction` entry
   (`summary` / `keptFrom` / `turns` / `tok` / `inTok` / `secs`, `app.py:1160`).

## The new context

`session_context` (`src/pebble/session.py:186`) walks leaf → root and stops at the
nearest `compaction` entry: the summary maps to one user message
(`[session compacted — brief of the conversation so far]\n…`), the `keptFrom` tail rides
verbatim on top, and everything above the boundary stays in the file, not the context. A
corrupt boundary degrades to keeping only post-compaction turns. `last_prompt_tokens`
(`session.py:134`) walks reversed, so the entry's `tok` is the gauge until the next
request measures the truth — the summarize leg's own prompt tokens are the OLD context
and must never pin the bar red (the gauge is set to `comp["tok"]` at `app.py:1170`).

## The UI

`_compact_card` (`app.py:1177`) builds a `CompactionCard`
(`src/pebble/widgets.py:166` — a `VerticalGroup` with `height: auto`, not `Vertical`'s
`1fr`, which collapses to one row in a full `#transcript` and clips the brief): a harness
header `⧗ compacted N turns — X tok in → Y tok out` built from the entry's `inTok`/`tok`,
never the model's words, above the brief rendered as a `Markdown` body like any normal
reply. Nothing to reveal, no Ctrl+O. Replay re-renders it, and the card + gauge + brief
all restore across a restart.

## Key references

- `_start_compact` — `src/pebble/app.py:682`; `_compact_boundary` — `app.py:1114`
- `_compact_flow` — `app.py:1128`; `_compact_card` — `app.py:1177`; `COMPACT_PROMPT` — `app.py:107`
- `_suggest_compact` (once-per-session amber toast) — `app.py:346`
- `CompactionCard` — `src/pebble/widgets.py:166`; compaction walk — `src/pebble/session.py:186`

Pinning tests: `test_compact_summarizes_and_continues`,
`test_compact_card_renders_brief_in_full_transcript`, `test_session_context_stops_at_the_compaction`,
`test_compact_marathon_keeps_the_final_reply`, `test_compact_refused_while_a_response_streams`,
`test_compact_aborts_without_touching_the_session`,
`test_compact_error_and_empty_summary_leave_session_untouched`,
`test_amber_gauge_suggests_compact_once`, `test_compact_survives_a_restart`
(all in `tests/test_app.py`).
