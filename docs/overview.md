# Overview

Pebble is a Pi-inspired coding agent terminal UI built on [Textual](https://github.com/Textualize/textual). You configure one or more OpenAI-compatible endpoints (including local or cloud Ollama), type prompts in a multiline editor, and watch Pebble stream the model's reasoning and Markdown answer while running real file and shell tools (`read`, `write`, `edit`, `bash`) in your working directory.

Every conversation is recorded in an append-only session file under your global `~/.pebble/` home. When you close Pebble and launch it again in the same project, it picks up your last session, model, token counters, and tool history right where you left off.

You can run Pebble from a checkout with `uv run pebble`, or install it globally as an editable tool (`uv tool install --editable .`) so both `pebble` and `pb` work from any directory.

## How the terminal UI is laid out

Pebble keeps the screen focused on a scrolling conversation feed above a compact command/prompt dock:

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Transcript                                                (scrollable)  │
│   Pebble v0.1.16 — Agent-067                                            │
│   ❯ Check why the tests are failing                                     │
│   ▶ thinking                                            (Ctrl+T)        │
│   ▶ read  src/pebble/tools.py  (0.1s)                   (Ctrl+O)        │
│   Markdown reply streams here...                                        │
│                                                    [ Jump to Bottom ]   │
├─────────────────────────────────────────────────────────────────────────┤
│ /models   pick from all connections          (or @ file suggestions)    │
├─────────────────────────────────────────────────────────────────────────┤
│ ◆ Cogitating...                                (hidden when idle)       │
├─────────────────────────────────────────────────────────────────────────┤
│ > Type a prompt, /command, or @file...         (border = thinking)      │
├─────────────────────────────────────────────────────────────────────────┤
│ session name • model • ↑in ↓out tok • tok/s • $cost • think | ctx | cwd │
└─────────────────────────────────────────────────────────────────────────┘
```

- **Transcript**: Holds the startup banner, echoed prompts, collapsible thinking blocks (`Ctrl+T`), collapsible tool call cards (`Ctrl+O`), Markdown replies, compaction cards, and error notices. If you scroll up while the model is streaming, auto-follow pauses and a **Jump to Bottom** button appears in the bottom-right corner.
- **Palette overlay**: Pops open dynamically above the editor when you type a `/` command or an `@` file mention, without stealing keyboard focus from your typing.
- **Working bar**: Shows an animated diamond and either a playful phrase (from `~/.pebble/spinner_texts.json`) or the currently running tool (`bash · uv run pytest`).
- **Prompt editor**: A multiline editor where `Enter` sends, `Shift+Enter` adds a newline, and the border color signals the active thinking tier (neutral, amber, or coral).
- **Status footer**: Displays the session name, active model, cumulative tokens, last generation speed, session cost, thinking level, a color-coded context fullness bar, and the current working directory.

## What happens during a turn

When you type a prompt and press `Enter`, Pebble runs an asynchronous loop that keeps going until the model produces a final answer with no pending tool calls:

```
  Prompt typed ─▶ Command? ──yes──▶ Run slash command (/models, /compact, /cd, ...)
                       │
                       no
                       ▼
             Append user prompt (+ any /skill:<name> payloads)
                       │
                       ▼
         ┌───▶ Assemble [system prompt + AGENTS.md + skills index] + session context
         │             │
         │             ▼
         │     Stream SSE response (reasoning + markdown + tool calls + usage)
         │             │
         │             ▼
         │     Tool calls returned? ──no──▶ Update footer, hide working bar, done
         │             │
         │            yes
         │             ▼
         │     Coerce & validate args ─▶ Execute tool ─▶ Append result & mount card
         └─────────────┘
```

1. **Input routing**: If your input is a slash command like `/models` or `/cd`, Pebble handles it immediately in the UI without sending a prompt to the model. Otherwise, Pebble echoes your prompt in the transcript, appends it to the session file, and starts an exclusive background response worker (so pressing `Escape` can cleanly cancel it).
2. **Fresh context assembly**: At the start of a turn, Pebble builds the system message by combining its built-in coding instructions, your project's `AGENTS.md` (re-read from disk every turn in case you or the agent edited it), and a lightweight index of available skills. For every request leg, it walks the session file from the current leaf back to the root to construct the OpenAI `messages` array.
3. **Live streaming**: A background thread streams Server-Sent Events from `POST {api_url}/chat/completions`. Reasoning chunks stream into an expanded thinking block (which folds automatically once the reply moves on), Markdown chunks stream verbatim into the reply widget, and usage telemetry updates the footer after every single leg.
4. **Real tool execution**: If the model asks to call `read`, `write`, `edit`, or `bash`, Pebble coerces minor type mismatches (such as `"50"` to `50`), validates against the schema, and runs the tool. Validation or execution errors are returned to the model as tool output so it can self-correct on the next leg rather than crashing the turn. For file writes and edits, a tinted unified diff appears inside the collapsible tool card for you to inspect, without bloating the model's context.
5. **Persistent record**: Every prompt, reply, tool call, tool result, compaction brief, and usage summary is appended immediately as one JSON line in the active session file.

## Global home vs. working directory

Pebble separates **user state** from **project workspace** so a single global `pb` installation works naturally across every repository on your machine:

| Scope | Location | What lives there |
|---|---|---|
| **Global home** | `~/.pebble/` (configurable for tests) | Saved API connections, per-model thinking preferences and discovered capabilities, last picked model, custom spinner phrases, global skills, and all session JSONL files |
| **Workspace** | Current working directory (`Path.cwd()`) | Your codebase, `AGENTS.md` project instructions, relative file paths for tools and `@` mentions, and the lookup key used to resume the newest session for that folder |

When you run `pb` in `/projects/api`, it automatically finds and resumes the latest session belonging to `/projects/api`. Using `/cd` moves both the process working directory and the active session file to the new folder, whereas switching sessions with `/sessions` moves your working directory to that historical session's folder while leaving the previous session where it belongs.

## Codebase at a glance

Pebble separates terminal UI concerns from pure protocol, storage, and tool logic:

| Module | Responsibility |
|---|---|
| `src/pebble/app.py` | Main `PebbleApp`: screen layout, command dispatch, `@` palette & prompt history, agent loop, compaction flow, replay, and select-to-copy |
| `src/pebble/screens.py` | Modal dialogs for `/connect`, `/models`, `/thinking`, `/sessions`, and `/context` |
| `src/pebble/widgets.py` | Transcript container with follow/Jump-to-Bottom, collapsible thinking & tool cards, compaction card, status footer, and prompt editor |
| `src/pebble/styles.tcss` | Dark palette styling, layout constraints, thinking-tier border colors, and top-right toast positioning |
| `src/pebble/chat.py` | OpenAI-compatible SSE client, reasoning-effort resolution, and cooperative stream cancellation |
| `src/pebble/tools.py` | Tool schemas, argument coercion and validation, filesystem tools, and `bash` output capping/tree-killing |
| `src/pebble/session.py` | Append-only JSONL tree persistence, root-to-leaf OpenAI context builder, usage aggregation, and cross-folder session listing |
| `src/pebble/connections.py` | Provider profile definitions, `~/.pebble/` persistence, `/models` capability extraction, and Ollama `/api/show` probing |
| `src/pebble/skills.py` | Startup discovery of `~/.pebble/skills/*/SKILL.md`, frontmatter parsing, and system-prompt indexing |
| `src/pebble/__init__.py` | Single source of truth for the package `__version__` string |
| `tests/test_app.py` | Offline headless `Pilot` integration and unit test suite with faked stream, HTTP, and home-directory boundaries |

## Where to read next

- **Dive into how features work**: Explore the [Mechanics](mechanics/agent-loop.md) pages (start with the [Agent Loop](mechanics/agent-loop.md) or [Sessions](mechanics/sessions.md)).
- **Understand the design philosophy**: Read [Design Decisions](decisions.md) and [Engineering Pitfalls](pitfalls.md).
- **Prepare to modify code**: Review [Technical Architecture](technical/architecture.md) and [Testing](technical/testing.md).
