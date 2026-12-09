# Mechanics — sessions

The session file is the record; the path is the context. Every event of a conversation is
one appended JSON line in one file per session, and the model sees only the root-to-leaf
path of that tree. Storage and the context walk live in `src/pebble/session.py`; the flows
(`/cd`, `/sessions`, `/name`, resume) in `src/pebble/app.py`. The exact line schema is
[../technical/session-format.md](../technical/session-format.md).

```
launch/resume → load_latest(cwd) → _replay renders the record
user action → Session.append (one JSON line at the leaf) → build_context() leaf→root walk
/cd → Session.move relocates the file   /sessions → all_sessions() grouped by recorded cwd
```

## File layout

One folder per working directory under `~/.pebble/sessions/`, named `--<mangled cwd>--`
(`sessions_dir`, `src/pebble/session.py:27`), one JSONL file per session named
`YYYYMMDD-HHMMSS_<uuid8>.jsonl` (`Session.create`, `session.py:81`). The file is appended
one line at a time, never rewritten (`Session.append`, `session.py:88`). Deleting a
session = deleting its file. Launch resumes the newest file for the cwd
(`load_latest`, `session.py:149`) — or creates one.

## Entries and the tree

Every entry gets `id` / `parentId` / `ts` at the current leaf (`session.py:88`), so the
file is a tree whose current branch is the conversation. Entry types:

- **In the context**: `session` (metadata), `user`, `assistant` (content + reasoning +
  tool calls), `tool_call` / `tool_result` (joined by `callId`), `skill`, `compaction`,
  and `usage` — usage reaches the context only as a count, not a message.
- **Record-only** (in the file, never in the context): `model`, `thinking`, `cd`,
  `label`. They drive resume, the footer, and the sessions menu.

A torn line from a crash mid-write is skipped on load; the rest of the file survives
(`Session.__init__`, `session.py:33`).

## `build_context()` — what the model sees

`session_context` (`src/pebble/session.py:186`) walks leaf → root via `path_entries`
(`session.py:174`), reverses, and maps to OpenAI messages: `user` → user message, `skill`
→ a user-role message (a tool-role one has no assistant `tool_call` to answer — servers
reject that), `assistant` → assistant message, `tool_call` entries group into the
assistant message that made them, `tool_result` → `role: "tool"` replies. The nearest
`compaction` entry is the walk's new root: its summary becomes one user message and the
`keptFrom` tail rides verbatim on top (see [compaction.md](compaction.md)). Record-only
types never reach the context.

## Resume and replay

`_resume_session` (`src/pebble/app.py:245`) restores the footer from the file
(`usage_totals`, `last_prompt_tokens`), brings back the recorded model pick
(`_restore_model`, `app.py:259`), then `_replay` (`app.py:277`) re-renders the path:
prompts as `UserMessage`, replies as `Markdown`, compaction entries as `CompactionCard`,
and each `tool_call`/`tool_result` pair — joined by `callId` — as the same collapsed
`ToolCall` card the live stream mounted, with the recorded `secs` and result text only
(never a diff: diffs are UI-only, so a replayed card carries none; an aborted call has
no result and mounts no card, exactly as it stayed live). Reasoning and skill history
stay in the file.

## Moving and switching

- `/cd <path>` (`_change_dir`, `app.py:705`): `os.chdir` + `Session.move`
  (`session.py:107`) relocate the file into the new cwd's folder, plus a record-only `cd`
  entry. Everything that reads `Path.cwd()` at use time (tool paths, `AGENTS.md`, new
  sessions) simply follows. Bare `/cd` or a missing directory is a usage error, never a
  move.
- `/sessions` (`_sessions_flow`, `app.py:836`; `SessionsModal` in
  `src/pebble/screens.py:242`): `all_sessions` (`session.py:158`) gathers every file,
  grouped by the cwd its own record names — never the mangled folder names, which are
  lossy. The current folder's group leads (marked `►`), the current session flagged
  `· current`; typing filters by title + name; a pick in another folder `chdir`s there
  *without* relocating the abandoned session (`_switch_session`, `app.py:846`) — its
  folder is where it belongs; `/cd` relocates a session, a switch leaves it. While a
  response streams, `/sessions` is refused (`_reject_if_streaming`, `app.py:217`): a
  swapped `self.session` would append the in-flight reply into the wrong file.

## Naming

`/name <text>` (`_name_session`, `app.py:719`) appends a record-only `label` entry. The
session's title — newest label, else the first prompt on one line, truncated at 48 chars
(`Session.title`, `session.py:64`) — drives the `/sessions` rows and their search, and
the footer's session cell. Bare `/name` prints the current title. The label never reaches
the context.

## Key references

- `Session` — `src/pebble/session.py:32`; `append` — `session.py:88`; `build_context` — `session.py:103`
- `session_context` — `session.py:186`; `path_entries` — `session.py:174`
- `load_latest` — `session.py:149`; `all_sessions` — `session.py:158`
- `_resume_session` / `_replay` — `src/pebble/app.py:245` / `app.py:277`
- `_change_dir` / `_switch_session` / `_name_session` — `app.py:705` / `app.py:846` / `app.py:719`

Pinning tests: `test_session_resumes_across_restarts`, `test_resume_replays_the_tool_history`,
`test_resume_replays_old_files_and_skips_dangling_calls`, `test_sessions_menu_resumes_across_folders`,
`test_cd_moves_the_session_and_the_footer_shows_the_path`,
`test_name_labels_the_session_and_the_surfaces_show_it`, `test_sessions_refused_while_a_response_streams`
(all in `tests/test_app.py`).
