# Technical — Session Format

Each conversation lives in one append-only JSON Lines (`.jsonl`) file managed by `src/pebble/session.py`. The file records a complete tree of events on disk, while `Session.build_context()` (via `session_context()`) turns the active root-to-leaf path into an OpenAI-compatible `messages` list.

## Storage path and filenames

Sessions are grouped by working directory inside `~/.pebble/sessions/`:

```text
~/.pebble/sessions/--<mangled-cwd>--/<YYYYMMDD-HHMMSS>_<uuid8>.jsonl
```

- **Path mangling (`sessions_dir`):** Non-alphanumeric runs in `str(cwd)` are replaced with `--` and wrapped in `--...--` (for example, `/home/alice/my-repo` becomes `--home--alice--my--repo--`). Because mangling is intentionally lossy, Pebble treats the `cwd` stored *inside* the JSONL entries as the authoritative directory name rather than reversing the folder name.
- **Time-ordered filenames (`Session.create`):** Prefixing filenames with `YYYYMMDD-HHMMSS` lets `load_latest()` pick the most recent session for a directory simply by sorting filenames.
- **Moving vs. switching:** `Session.move()` relocates the `.jsonl` file into the destination folder on `/cd`, whereas `/sessions` loads a file in place and changes `Path.cwd()` to match that session's recorded `cwd`.

## Common entry envelope

Every line appended via `Session.append()` is one self-contained JSON object with four base fields:

```json
{"type": "...", "id": "a1b2c3d4e5f6", "parentId": "0f1e2d3c4b5a", "ts": "2026-12-11T09:15:02.123456+00:00"}
```

- `id`: 12 lowercase hex characters (`uuid4().hex[:12]`).
- `parentId`: `null` on the opening `"session"` line, or the previous leaf entry's `id`.
- `ts`: UTC ISO-8601 timestamp.

When `Session` loads a file, blank lines and any malformed/truncated final JSON line (such as from an abrupt process crash) are skipped so earlier entries remain intact.

## Entry types reference

### Context-reaching entries

These entries participate when assembling the OpenAI `messages` payload (plus `"usage"`, which stores telemetry):

```jsonl
{"type": "session", "id": "001", "parentId": null, "ts": "...", "cwd": "/home/alice/api"}
{"type": "user", "id": "002", "parentId": "001", "ts": "...", "content": "Check why tests fail"}
{"type": "skill", "id": "003", "parentId": "002", "ts": "...", "name": "pytest-debug", "content": "---\nname: ..."}
{"type": "assistant", "id": "004", "parentId": "003", "ts": "...", "content": "Let me run the suite."}
{"type": "tool_call", "id": "005", "parentId": "004", "ts": "...", "callId": "call_1", "name": "bash", "arguments": "{\"command\": \"pytest\"}"}
{"type": "tool_result", "id": "006", "parentId": "005", "ts": "...", "callId": "call_1", "content": "1 failed\nexit code 1", "secs": 1.4}
{"type": "usage", "id": "007", "parentId": "006", "ts": "...", "promptTokens": 1204, "completionTokens": 92, "tokPerSec": 41.2, "costUsd": 0.00031}
{"type": "compaction", "id": "008", "parentId": "007", "ts": "...", "summary": "Task: fix test...", "keptFrom": "009", "turns": 4, "tok": 812, "inTok": 28140, "secs": 6.2}
```

Notes on backward compatibility and edge cases:
- **`tool_call` / `tool_result`:** Joined by `callId`. Tool calls are always paired with results during execution. Older session files created before duration tracking lack `"secs"` and replay with a `0.0s` fallback; an aborted `tool_call` with no matching `tool_result` renders no card on replay.
- **`skill`:** Mapped to a `user`-role message so servers never reject an unprompted `tool` message.
- **`compaction`:** `summary` is the brief text, `keptFrom` is the entry ID where verbatim history resumes, `turns` counts summarized `user` entries, `tok` records the brief's output tokens (used as the gauge until the next chat request), and `inTok` records the input tokens fed to the summarizer.
- **`usage`:** Stores `costUsd: null` when the model has no pricing metadata.

### Record-only entries

These entries drive startup restoration, `/sessions` grouping, and the footer, and never become messages in the model's context:

```jsonl
{"type": "model", "id": "010", "parentId": "009", "ts": "...", "model": "qwen3", "connection": "https://ollama.com/v1"}
{"type": "thinking", "id": "011", "parentId": "010", "ts": "...", "level": "high"}
{"type": "cd", "id": "012", "parentId": "011", "ts": "...", "cwd": "/home/alice/other-repo"}
{"type": "label", "id": "013", "parentId": "012", "ts": "...", "label": "login bugfix"}
```

## Worked example: JSONL to OpenAI `messages`

Consider a session where the user ran `/compact` and kept turns starting at entry `004`:

```jsonl
{"type": "session", "id": "001", "parentId": null, "ts": "...", "cwd": "/repo"}
{"type": "user", "id": "002", "parentId": "001", "ts": "...", "content": "Read README"}
{"type": "assistant", "id": "003", "parentId": "002", "ts": "...", "content": "Done."}
{"type": "user", "id": "004", "parentId": "003", "ts": "...", "content": "Now fix app.py"}
{"type": "assistant", "id": "005", "parentId": "004", "ts": "...", "content": ""}
{"type": "tool_call", "id": "006", "parentId": "005", "ts": "...", "callId": "call_a", "name": "read", "arguments": "{\"path\":\"app.py\"}"}
{"type": "tool_result", "id": "007", "parentId": "006", "ts": "...", "callId": "call_a", "content": "1: print('hi')", "secs": 0.1}
{"type": "compaction", "id": "008", "parentId": "007", "ts": "...", "summary": "User read README.", "keptFrom": "004", "turns": 1, "tok": 120, "inTok": 900, "secs": 1.2}
{"type": "label", "id": "009", "parentId": "008", "ts": "...", "label": "fix app"}
```

`session_context()` walks from leaf (`009`) back to root (`001`), stops at the nearest `compaction` (`008`), seeds the brief, slices from `keptFrom` (`004`) onward, groups `tool_call` (`006`) into the `assistant` message (`005`), skips `label` (`009`), and produces:

```json
[
  {"role": "user", "content": "[session compacted — brief of the conversation so far]\nUser read README."},
  {"role": "user", "content": "Now fix app.py"},
  {
    "role": "assistant",
    "content": null,
    "tool_calls": [
      {"id": "call_a", "type": "function", "function": {"name": "read", "arguments": "{\"path\":\"app.py\"}"}}
    ]
  },
  {"role": "tool", "tool_call_id": "call_a", "content": "1: print('hi')"}
]
```

If `keptFrom` is missing or points to a nonexistent ID, `session_context()` safely degrades to including only entries created *after* the `compaction` entry.

## Derived session reads

`Session` exposes lightweight derived properties and helpers used by the UI:

- **`Session.cwd`:** Walks entries in reverse and returns the newest `"cd"` or `"session"` entry's `cwd`.
- **`Session.title`:** Uses the newest `"label"` entry if present, otherwise the first `"user"` prompt collapsed onto one line, truncated at 48 characters + `…` (falling back to `s-<tag>`).
- **`Session.usage_totals()`:** Sums `promptTokens`, `completionTokens`, and `costUsd` across `"usage"` entries, returning the most recent non-empty `tokPerSec`.
- **`Session.last_prompt_tokens()`:** Walks entries in reverse, returning the first `"usage"` entry's `promptTokens` or the nearest `"compaction"` entry's `tok`.
- **`all_sessions(user_dir)`:** Scans `~/.pebble/sessions/*/*.jsonl`, skips files lacking a recorded `cwd`, groups by `session.cwd`, sorts sessions newest-first by filename, and sorts folder groups by their newest session.
