# Overview

Pebble is a Pi-inspired coding agent TUI built on [Textual](https://github.com/Textualize/textual).
You type a prompt; Pebble streams the model's reasoning and reply into a transcript, executes the
tool calls (`read` / `write` / `edit` / `bash`) for real, feeds their results back into the stream,
and records everything in an append-only session file that the next launch resumes.

Run it from the repo with `uv run pebble`, or install once as a global tool — `pebble` and `pb`
are the same entry point (`pyproject.toml:11-14`) — callable from any folder.

## The data flow

```
prompt → submit_prompt → _respond agent loop → stream_chat (SSE) → tools execute
       → session JSONL (append-only) → footer telemetry
```

One turn, step by step:

1. **Input.** `PromptInput` (a `TextArea`, `src/pebble/widgets.py:238`) — Enter sends,
   Shift+Enter newlines, `/` and `@` open the palette overlay. `PebbleApp.submit_prompt`
   (`src/pebble/app.py:403`) dispatches commands via `run_command` (`app.py:638`), or appends
   a `user` entry to the session and calls `start_response` (`app.py:865`).
2. **The agent loop.** `start_response` → `_start_worker` (`app.py:873`) arms a fresh stop
   event, shows the working bar, and runs `_respond` (`app.py:962`) as an exclusive worker in
   the `"response"` group — Escape aborts whatever runs there.
3. **Context, assembled per request.** `_respond` builds `[system] + session.build_context()`
   each leg: `system_message()` (`app.py:897`) is `SYSTEM_PROMPT` + the cwd's `AGENTS.md`
   re-read from disk every turn + the skills index + tool schemas are attached at request time.
   Nothing is cached between turns.
4. **Streaming.** `stream_chat` (`src/pebble/chat.py:32`) is a blocking generator of
   `("reasoning" | "content" | "tool_call" | "usage", value)` SSE events over
   `POST {base}/chat/completions`; `_iter_stream` (`app.py:130`) drives it off the event-loop
   thread. Deltas append to the widgets verbatim — never re-split.
5. **Tools.** A `tool_call` event is recorded, then `_run_tool` (`app.py:1046`) coerces →
   validates → executes it (`src/pebble/tools.py:197`); the terse result is appended as a
   `tool_result` and fed back into the next stream leg. Validation failure is feedback, not
   a crash. `bash` output is capped and spooled, and Escape tree-kills a running command.
6. **The record.** Every event lands as one JSON line in the session file
   (`Session.append`, `src/pebble/session.py:88`) — append-only, a tree of `id`/`parentId`
   entries. `build_context()` walks leaf → root into OpenAI messages.
7. **Telemetry.** `usage` events go through `_record_usage` (`app.py:1089`) into a session
   `usage` entry (tokens, tok/s, cost) and `refresh_status` (`app.py:327`) re-renders the
   footer after every leg — not only at the loop's end.

## Module map

| file | lines | role |
|---|---|---|
| `src/pebble/app.py` | 1,256 | the app: `PebbleApp` — layout, keys, palette, command flows, agent loop, compaction, session switch, replay |
| `src/pebble/screens.py` | 403 | modal screens: `/connect`, `/models`, `/thinking`, `/sessions`, `/context` |
| `src/pebble/widgets.py` | 283 | transcript, banner, working bar, thinking/tool/compaction cards, editor, footer, `plain()` |
| `src/pebble/tools.py` | 391 | `SYSTEM_PROMPT`, `TOOLS` schemas, `coerce`/`validate`/`execute`, `bash` cap + kill |
| `src/pebble/session.py` | 243 | the JSONL session tree: append, context walk, move, totals, grouping |
| `src/pebble/connections.py` | 265 | provider `PROFILES`, storage in `~/.pebble`, `/models` + `/api/show` fetches, caps |
| `src/pebble/chat.py` | 97 | `reasoning_effort` resolution + `stream_chat` SSE generator |
| `src/pebble/skills.py` | 80 | `load_skills`, the system-prompt index, `SKILL_TOKEN` |
| `src/pebble/styles.tcss` | 180 | all visuals |
| `src/pebble/__init__.py` | 3 | `__version__` — the single version source |
| `tests/test_app.py` | 3,243 | 106 headless tests, no network |

See [technical/architecture.md](technical/architecture.md) for the file-by-file reference with
function-level pointers.

## Global home vs cwd

The split that makes one `pb` install serve every project:

- **State** lives in one global home, `~/.pebble/` (the default `user_dir`; a constructor
  argument so tests pass a tmp folder): connections, per-model prefs, the last model pick,
  spinner texts, `skills/`, and `sessions/` organized by working directory.
- **Work** happens in the launch folder: tool paths, `AGENTS.md`, and the session-cwd keys
  all read `Path.cwd()` at use time.

Launching `pb` in a folder resumes that folder's newest session — the recorded model pick and
the footer's counters come back from the file (`_resume_session`, `app.py:245`).

## Where to read next

- How a subsystem behaves → `mechanics/` (agent loop, sessions, compaction, tools, streaming,
  palette, skills, footer).
- What breaks if you change code carelessly → [pitfalls.md](pitfalls.md) — read before editing.
- Formats, storage layout, providers, tests, styles → `technical/`.
