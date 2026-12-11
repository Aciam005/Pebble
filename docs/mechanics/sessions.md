# Mechanics — Sessions

Pebble separates **what is recorded** from **what the model sees**:

- **The session file is the complete record.** Every event—prompts, replies, tool calls, tool outputs, model switches, directory changes, and usage totals—is appended one JSON line at a time to a file on disk.
- **The root-to-leaf path is the context.** Before each request, Pebble walks the active branch from the current leaf back to the root (stopping at the newest compaction brief, if any) to build the OpenAI `messages` list.

## Storage layout and startup resume

Sessions live under `~/.pebble/sessions/`, grouped into subdirectories named after each working directory (with non-alphanumeric runs mangled into `--`):

```
~/.pebble/sessions/
├── --home--alice--projects--api--/
│   ├── 20261210-142011_a1b2c3d4.jsonl
│   └── 20261211-091502_e5f60718.jsonl   ◀── newest for /home/alice/projects/api
└── --home--alice--projects--web--/
    └── 20261209-183044_99887766.jsonl
```

Because filenames begin with a `YYYYMMDD-HHMMSS` timestamp, sorting alphabetically finds the newest session. When you launch Pebble in `/home/alice/projects/api`, it automatically opens the newest `.jsonl` file in that folder's directory—or starts a fresh session if none exists yet.

Session files are strictly append-only. If a crash leaves a partial, half-written JSON line at the end of a file, Pebble simply skips that broken line on load and preserves everything before it. Deleting a session is as simple as deleting its file.

## What goes into a session tree

Every entry gets a unique `id`, a `parentId` pointing to the previous leaf, and a UTC timestamp. Entries fall into two categories:

| Category | Entry types | What they do |
|---|---|---|
| **Context-reaching** | `user`, `assistant`, `tool_call`, `tool_result`, `skill`, `compaction` | Walked when assembling the OpenAI `messages` array sent to the model. |
| **Record / telemetry** | `session`, `model`, `thinking`, `cd`, `label`, `usage` | Never sent as chat messages; used to restore the active model, thinking tier, working directory, session title, and footer stats. |

When assembling context:
- `user` entries become `user` messages.
- `skill` entries become `user`-role messages (`[skill: <name>]...`) rather than `tool` messages, because servers reject `tool` messages that have no matching assistant `tool_call`.
- `assistant` entries group any immediately following `tool_call` entries into their `tool_calls` array, and each `tool_result` matches back via `callId`.
- If a `compaction` entry exists on the path, the walk stops there—emitting the brief as a `user` message followed only by entries kept from its boundary onward.

## Resume and transcript replay

When Pebble resumes a session (at startup or via `/sessions`), it restores four things from the file:

1. **Footer counters:** Cumulative input/output tokens, last generation speed, total cost, and the context gauge from recorded `usage` (and `compaction`) entries.
2. **Model pick:** The session's most recent `model` entry (falling back to `~/.pebble/last_model.json`), provided that connection still exists in `connections.json`.
3. **Thinking border:** The remembered thinking level for that `(connection, model)` pair.
4. **Visual transcript:** Replays the active path so you can immediately see where you left off.

Not every entry type renders identically on replay:

| Entry | Live appearance | Replay appearance |
|---|---|---|
| `user` | Prompt line (`❯ ...`) | Same prompt line |
| `assistant` | Streamed Markdown | Rendered Markdown |
| `compaction` | `⧗ compacted ...` header + Markdown brief | Same `CompactionCard` |
| `tool_call` + `tool_result` | Collapsed card (`tool  args  (1.2s)`) + output + UI diff | Collapsed card with recorded `secs` (or `0.0s` for older files) and result text; **no diff**, because diffs are UI-only and never stored in JSONL; aborted calls without a `tool_result` mount no card |
| Reasoning & `skill` | Collapsible thinking block / skill card | Stored in file, omitted from replay |

## `/cd` vs. `/sessions`

Both commands can change your working directory, but they serve opposite workflows:

| Command | Purpose | What happens to the active session | What happens to cwd |
|---|---|---|---|
| `/cd <path>` | Move your current work into another directory | **Moves the active session file** into the new folder's session directory and appends a `cd` entry | Changes process `cwd` (tools, `AGENTS.md`, and `@` files follow immediately) |
| `/sessions` | Jump to a different past session | **Leaves the previous session file in its own folder** and loads the selected one | If the chosen session belongs to another folder, changes `cwd` to match it (refusing if that directory no longer exists) |

### Why `/sessions` groups by recorded metadata

Mangling filesystem paths into `--home--alice--my-app--` is lossy—both `/my/app` and `/my-app` could collide if you only reversed folder names. Instead, `/sessions` inspects every session file under `~/.pebble/sessions/` and groups sessions by the **true working directory recorded inside the file** (the newest `cd` entry, falling back to the initial `session` entry).

In the `/sessions` picker:
- Your current directory's group always appears first, marked with `►`.
- The active session is flagged `· current`.
- Typing filters immediately across session titles and short IDs (`s-xxxxxxxx`), hiding empty folder groups.
- Picking a session is refused while a response or compaction is actively streaming, preventing an in-flight stream from writing into the wrong session file.

## Naming sessions with `/name`

By default, a session takes its title from your first prompt (collapsed onto one line and truncated at 48 characters, or `s-<id>` before the first prompt). Running `/name <label>` appends a record-only `label` entry:

- The newest `label` becomes the session's title across the `/sessions` picker, search filtering, and the footer's leftmost cell.
- Running `/name` with no argument toasts the current session title.
- Labels never enter the model's context.

## Related pages

- [Compaction](compaction.md) — how `/compact` summarizes older history while keeping the same session file
- [Session Format](../technical/session-format.md) — exact JSONL line schemas and a worked context-assembly trace
- [Footer Telemetry](footer-telemetry.md) — how session totals and context usage restore across restarts
