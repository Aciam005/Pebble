<div align="center">

<img src="mascot.png" alt="Pebble mascot — Agent-067" width="180" />

# Pebble

**A terminal coding agent built with Textual.**

[Features](#features) · [Installation](#installation) · [Quick Start](#quick-start) · [Commands](#commands) · [Keybindings](#keybindings) · [Documentation](#documentation)

</div>

Pebble is a keyboard-driven terminal coding agent built with [Textual](https://github.com/Textualize/textual). It connects to any OpenAI-compatible API—including local and cloud [Ollama](https://docs.ollama.com/api/introduction)—streams model reasoning and Markdown replies, executes real workspace tools (`read`, `write`, `edit`, `bash`), and persists conversations as append-only session trees under `~/.pebble/`.

## Features

- **OpenAI-compatible providers & parallel discovery:** Save multiple endpoints via `/connect` (using the Ollama preset or a custom OpenAI-compatible URL) and fetch models across all configured endpoints concurrently via `/models`, with type-to-filter search and automatic capability and pricing discovery.
- **Workspace tools with visual diffs:** Execute `read`, `write`, `edit`, and `bash` with schema-driven argument coercion and validation—turning validation errors into structured model feedback rather than crashes. Inspect syntax-tinted unified diffs in collapsible tool cards (`Ctrl+O`), run platform-matched shells (`PowerShell` on Windows, `/bin/sh` on Linux/macOS) with a 120-second default timeout and output capping/spooling (last 200 lines / 32 KB), and kill the entire process tree immediately on `Escape`.
- **Streaming, reasoning & transcript ergonomics:** Stream Server-Sent Events (SSE) live into collapsible reasoning blocks (`Ctrl+T`) and verbatim Markdown replies. Configure per-model thinking effort (`/thinking`, reflected in the prompt editor border color), track progress in an animated working bar showing live tool labels and customizable phrases, auto-follow output with a **Jump to Bottom** button when scrolling up, and copy transcript selections on mouse release via OSC 52.
- **Smart input & workspace context:** Trigger an inline `/` command palette or `@` workspace file-mention palette (background-indexed with `.git`, `.venv`, `node_modules`, and `__pycache__` pruned, highlighted in the editor), navigate `↑`/`↓` prompt history from edge lines with automatic draft preservation, and re-read project `AGENTS.md` instructions on every turn.
- **Persistent sessions & manual compaction:** Store conversations in append-only JSONL trees under `~/.pebble/sessions/` and automatically resume the latest session for the current working directory—replaying prompts, replies, compaction briefs, and tool-call cards. Switch across project folders with `/sessions`, label conversations with `/name`, and summarize older turns on demand with `/compact`.
- **Extensible skills:** Package reusable workflows as `SKILL.md` folders under `~/.pebble/skills/` with lightweight system-prompt indexing for on-demand reading and explicit `/skill:<name>` invocation.
- **Live telemetry footer:** Monitor the session title, active model, cumulative token counts (`↑in ↓out`), generation speed (`tok/s`), session spend (`$X.XX` when pricing is exposed by the provider, `—` otherwise), thinking level, a 10-cell color-coded context gauge (blue `< 50%`, amber `50–79%` with a one-time `/compact` suggestion, red `≥ 80%`), and the current working directory.

## Installation

### Prerequisites

- Python 3.11 or newer
- [`uv`](https://docs.astral.sh/uv/)

### Global CLI Install (Recommended)

Install `pb` and `pebble` onto your `PATH` as an editable tool so updates in this repository take effect on the next launch:

```bash
uv tool install --editable .
pb
```

If `pb` is not recognized in a new terminal session, run `uv tool update-shell` once. Re-run `uv tool install --editable . --force` only when project dependencies or entry points in `pyproject.toml` change.

### Run from Source (Development)

```bash
uv sync
uv run pebble
```

## Quick Start

1. Launch `pb` (or `uv run pebble`) inside your project directory.
2. Run `/connect` to add an API endpoint: choose **Ollama** to prefill `https://ollama.com/v1` (or edit it to `http://localhost:11434/v1` for a local server), or choose **Custom (OpenAI-Compatible)** for providers such as OpenRouter, vLLM, or LiteLLM.
3. Run `/models` to pick a model—start typing immediately to filter the list. For Ollama endpoints, Pebble also probes per-model thinking levels and context limits via `/api/show`.
4. Type a prompt and press `Enter`. Reference workspace files inline with `@`, invoke commands with `/`, or inspect the active request payload with `/context`.

## Commands

| Command | Description |
|---|---|
| `/connect` | Add or update an OpenAI-compatible provider connection |
| `/models` | Gather models from all saved connections in parallel, filter by typing, and select one |
| `/thinking` | Pick the active model's thinking effort level (provider-reported tiers or `none`/`medium`/`high`) |
| `/context` | Inspect what the next request sends by category (`system`, `AGENTS.md`, `skills`, `session`, `tools`) |
| `/compact` | Summarize earlier turns into a state-of-the-work brief and continue in the same session |
| `/sessions` | Browse and resume past sessions grouped by working directory (switches `cwd` for other projects) |
| `/name [label]` | Set a human-readable label for the current session, or display the current title when run bare |
| `/new` | Start a fresh session while keeping the last selected model |
| `/cd <path>` | Change the working directory; tools, `AGENTS.md`, `@` file indexing, and the active session move with it |
| `/help` | Display keyboard shortcuts in the transcript |
| `/skill:<name> [prompt]` | Load a skill from `~/.pebble/skills/<name>/SKILL.md` (bare, with a prompt, or inline mid-prompt) |

## Keybindings

| Key / Input | Action |
|---|---|
| `Enter` | Send prompt, run highlighted `/` command, or complete highlighted `@` file path |
| `Shift+Enter` | Insert a newline (requires enhanced keyboard protocol support, e.g., Windows Terminal, Kitty, WezTerm, Ghostty, or iTerm2) |
| `/` | Open the slash-command palette |
| `@` | Open the workspace file-mention palette |
| `↑` / `↓` | Move selection while a palette is open; browse prompt history from the first/last editor line when closed (restoring unsent drafts) |
| `Tab` | Complete the highlighted `/` command or `@` path |
| `Ctrl+O` | Expand or collapse tool output cards |
| `Ctrl+T` | Expand or collapse thinking blocks |
| `Escape` | Close an open modal, stop an active stream or tool, dismiss the palette (keeping your draft), or clear the editor |
| `Ctrl+Q` | Quit Pebble |
| `Mouse drag` | Select transcript text and copy to clipboard on release via OSC 52 (the editor preserves native text selection) |

## Built-in Tools

| Tool | Purpose | Key behavior |
|---|---|---|
| `read` | Read UTF-8 files with 1-indexed line numbers | Defaults to the first 2,000 lines; supports `offset` and `limit` pagination |
| `write` | Create or overwrite files | Automatically creates missing parent directories and generates a UI unified diff |
| `edit` | Apply targeted exact-text replacements (`edits[]`) | Verifies every `oldText` matches once before writing; generates a UI unified diff |
| `bash` | Execute shell commands in the working directory | Uses `PowerShell` on Windows and `/bin/sh` on Linux/macOS; 120s default timeout; `Escape` tree-kill |

Before execution, Pebble coerces minor schema mismatches (such as numeric strings or single objects instead of one-item arrays) and returns validation or execution errors as terse tool output so the model can self-correct. Unified diffs are rendered exclusively in the collapsible UI cards (`Ctrl+O`) rather than echoed back into the model's context, and `bash` output exceeding 200 lines or 32,768 characters is truncated to the tail while spooling the full log to a temporary file the model can `read`.

## Skills

Drop reusable workflow folders into `~/.pebble/skills/` using the `SKILL.md` format:

```text
~/.pebble/skills/
└── code-review/
    ├── SKILL.md           # Frontmatter (name, description) + instructions
    ├── scripts/           # Optional helper scripts
    ├── references/        # Optional reference documentation
    └── assets/            # Optional templates or data files
```

Pebble scans skills at startup, lists only each skill's title, description, and path in the system prompt so the model can read them on demand, and registers `/skill:<name>` in the command palette. You can also invoke a skill directly—bare (`/skill:code-review`), with arguments (`/skill:code-review check auth.py`), or inline mid-prompt (`Please /skill:code-review this module`).

## Configuration & State

All persistent user data lives in `~/.pebble/` (created automatically on first launch), keeping configuration global while workspace tools, `AGENTS.md`, and session resumption scope to your active working directory:

```text
~/.pebble/
├── connections.json     # Saved provider endpoints and defaults
├── model_prefs.json     # Per-model thinking picks, context limits, and token pricing
├── last_model.json      # Most recently selected model (restored on launch and /new)
├── spinner_texts.json   # Customizable working-bar phrases (seeded on first launch)
├── skills/              # User skill folders (<name>/SKILL.md)
└── sessions/            # Append-only JSONL session trees grouped by working directory
```

## Development & Testing

Run the full test suite:

```bash
uv run pytest
```

The entire test suite runs offline using Textual's headless `Pilot` harness with faked stream/HTTP boundaries and isolated temporary home directories, requiring no live API keys or network calls.

## Documentation

- [`docs/README.md`](docs/README.md) — Documentation index and reading paths
- [`docs/overview.md`](docs/overview.md) — Terminal UI layout, turn lifecycle, and module map
- [`docs/mechanics/`](docs/mechanics/agent-loop.md) — Subsystem deep dives (agent loop, sessions, compaction, tools, streaming, palette & input, skills, and footer telemetry)
- [`docs/decisions.md`](docs/decisions.md) & [`docs/pitfalls.md`](docs/pitfalls.md) — Design trade-offs and engineering invariants
- [`docs/technical/`](docs/technical/architecture.md) — Architecture, JSONL session format, `~/.pebble/` layout, providers & capabilities, styles & widgets, and testing
- [`AGENTS.md`](AGENTS.md) — Authoritative contributor checklist and project invariants

## Acknowledgments

Pebble is built with [Textual](https://github.com/Textualize/textual) and draws inspiration from Pi.

## License

Licensed under the [MIT License](LICENSE).
