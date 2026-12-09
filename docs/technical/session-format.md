# Technical — session file format

One append-only JSONL file per session. Writer/reader: `src/pebble/session.py`;
high-level behavior in [../mechanics/sessions.md](../mechanics/sessions.md) and
[../mechanics/compaction.md](../mechanics/compaction.md).

## Location and naming

`~/.pebble/sessions/--<mangled cwd>--/<YYYYMMDD-HHMMSS>_<uuid8>.jsonl` — one folder per
working directory, mangled by replacing every run of non-alphanumerics with `--`
(`sessions_dir`, `src/pebble/session.py:27`); the file name sorts by creation time
(`Session.create`, `session.py:81`). `/cd` moves the file between folders
(`Session.move`, `session.py:107`); launch picks the newest file for the cwd
(`load_latest`, `session.py:149`). Deleting a session = deleting its file.

## Line mechanics

One JSON object per line, appended only, never rewritten (`Session.append`,
`session.py:88`). Every entry carries:

```json
{"type": "…", "id": "<uuid hex[:12]>", "parentId": "<leaf id or null>", "ts": "<UTC ISO>", …}
```

The `id`/`parentId` chain makes the file a tree; the current leaf is the conversation
(`path_entries`, `session.py:174`). A torn line from a crash mid-write is skipped on
load; the rest survives (`Session.__init__`, `session.py:33`).

## Entry types, with example lines

Context-reaching types:

```jsonl
{"type": "session", "id": "…", "parentId": null, "ts": "…", "cwd": "/e/Facultate/Repo/Pebble"}
{"type": "user", "id": "…", "parentId": "…", "ts": "…", "content": "fix the login bug"}
{"type": "assistant", "id": "…", "parentId": "…", "ts": "…", "content": "I'll read the auth module."}
{"type": "tool_call", "id": "…", "parentId": "…", "ts": "…", "callId": "call_…", "name": "read", "arguments": "{\"path\": \"src/pebble/app.py\"}"}
{"type": "tool_result", "id": "…", "parentId": "…", "ts": "…", "callId": "call_…", "content": "1: …", "secs": 0.1}
{"type": "skill", "id": "…", "parentId": "…", "ts": "…", "name": "pancakes", "content": "---\nname: …"}
{"type": "compaction", "id": "…", "parentId": "…", "ts": "…", "summary": "…", "keptFrom": "<entry id>", "turns": 4, "tok": 812, "inTok": 28140, "secs": 6.2}
{"type": "usage", "id": "…", "parentId": "…", "ts": "…", "promptTokens": 1204, "completionTokens": 356, "tokPerSec": 41.2, "costUsd": 0.00031}
```

- `tool_call` / `tool_result` join by `callId`; every `tool_call` is always followed by
  its `tool_result`, even on validation/execution failure. Results record `secs`
  (going forward); pre-`secs` files replay with a `0.0s` placeholder, and a dangling
  `tool_call` (aborted) mounts no card on replay.
- `skill` entries map to user-role messages.
- `compaction`: `summary` / `keptFrom` / `turns` / `tok` (the brief's size — the gauge
  until the next request) / `inTok` (the summarize leg's prompt tokens) / `secs`.
- `usage`: prompt/completion tokens, `tokPerSec`, `costUsd` (`null` when unpriced).

Record-only types — in the file, never in the context:

```jsonl
{"type": "model", "…": "…", "model": "qwen3", "connection": "https://ollama.com/v1"}
{"type": "thinking", "…": "…", "level": "high"}
{"type": "cd", "…": "…", "cwd": "/e/Facultate/Repo/Other"}
{"type": "label", "…": "…", "label": "login fix"}
```

## Context assembly

`session_context(entries, leaf)` (`session.py:186`) walks leaf → root via
`path_entries` (`session.py:174`), reverses, and maps to OpenAI messages:
`user` → user message; `skill` → user-role message (`[skill: name]\n…`); `assistant` →
assistant message; `tool_call` entries group into the assistant message that made them
(`tool_calls: [{id, type: "function", function: {name, arguments}}]`); `tool_result` →
`role: "tool"` reply with `tool_call_id`. The nearest `compaction` entry is the walk's
new root: its summary becomes one user message
(`[session compacted — brief of the conversation so far]\n…`), the `keptFrom` tail rides
verbatim on top, and a corrupt boundary degrades to keeping only post-compaction turns.
Record-only types stay in the file.

## Derived reads

- `Session.usage_totals()` (`session.py:123`) — footer restore: token sums, last
  `tokPerSec`, summed `costUsd`.
- `Session.last_prompt_tokens()` (`session.py:134`) — the context gauge: last `usage`
  entry's `promptTokens`, else the nearest `compaction`'s `tok` (walked reversed).
- `Session.cwd` (`session.py:54`) / `Session.title` (`session.py:64`) — the sessions
  menu: recorded cwd (newest `cd` → the `session` origin), title (newest `label` else
  first prompt, one line, 48-char truncation).
- `all_sessions(user_dir)` (`session.py:158`) — every file grouped by its recorded cwd,
  sessions newest first, folders by their newest session.

## Key references

`Session` — `src/pebble/session.py:32` · `append` — `:88` · `build_context` — `:103` ·
`move` — `:107` · `usage_totals` — `:123` · `last_prompt_tokens` — `:134` ·
`load_latest` — `:149` · `all_sessions` — `:158` · `path_entries` — `:174` ·
`session_context` — `:186`

Pinning tests: `test_session_context_walks_the_leaf_to_root_path`,
`test_tool_entries_group_into_openai_messages`, `test_session_context_stops_at_the_compaction`,
`test_usage_totals_sums_tokens_and_keeps_the_last_speed`,
`test_last_prompt_tokens_is_the_last_request_not_the_sum`,
`test_session_cwd_and_title_read_the_record`, `test_label_titles_the_session`,
`test_all_sessions_groups_by_record_and_orders_newest_first`,
`test_resume_replays_the_tool_history`, `test_resume_replays_old_files_and_skips_dangling_calls`
(all in `tests/test_app.py`).
