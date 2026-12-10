# Pebble

<img src="[image-url](https://github.com/Aciam005/Pebble/blob/main/mascot.png)" alt="Agent-067" style="width:50%; height:auto;">

Agent-067

Pebble is becoming an **actual coding agent TUI**, built with [Textual](https://github.com/Textualize/textual).
Today it's an agent: `/connect` and `/models` save OpenAI-compatible connections through
provider profiles (a custom endpoint, or [Ollama](https://docs.ollama.com/api/introduction)
with its cloud URL `https://ollama.com/v1` prefilled), prompts stream replies from
`POST {base}/chat/completions` — reasoning live in a thinking block, the answer in markdown,
token usage and a context gauge in the footer — and tool calls (`read` / `write` / `edit` / `bash`) execute for
real, their results feeding back into the stream. Sessions are append-only JSONL trees in
`~/.pebble/sessions/`, resumed on launch; the last model pick returns on every start-up,
`/cd` moves the working directory (the current session moves with it), and `/sessions`
resumes any past session from a menu grouped by working folder (the current one first)
— its rows named by each session's `/name` label, else its first prompt.
`/thinking` picks
the level from a menu, `/context` shows what the model sees, and `/compact` summarizes the
session so far into a brief the model continues from — the footer's amber gauge suggests it.
Skills — folders in
`~/.pebble/skills/` — become `/skill:<name>` commands, and the model can load them itself
from the system prompt's index. While the model works, a
spinning-diamond bar (a random phrase from `~/.pebble/spinner_texts.json`) runs above the
editor, and drag-selecting text copies it on release.

## Run

Dev, from the repo:

```
uv sync
uv run pebble
```

Or install it once as a global `pb` — callable from any folder, like `claude`:

```
uv tool install --editable .
pb
```

`pb` not found in a new terminal? Run `uv tool update-shell` once. The install is
**editable** — it runs this checkout live, so code changes apply on the next launch with
nothing to re-run; only a changed dependency or a new `[project.scripts]` entry point
needs `uv tool install --editable . --force` again.

State lives in `~/.pebble/`, created on first launch: connections and skills follow you
into every folder, sessions are kept per folder.

## Keys

| key | action |
|---|---|
| `Enter` | send prompt / run command (or highlighted palette suggestion) |
| `Shift+Enter` | newline (needs a terminal with enhanced keyboard support, e.g. Windows Terminal) |
| `/` | command palette (type `/` in the editor; click a row or press `Enter` to pick) |
| `@` | file palette (type `@` mid-prompt; `↑`/`↓` + `Tab`, `Enter` or a click inserts `@path` in place, highlighted) |
| `↑` / `↓` | move the palette's suggestion while it is open; with it closed, browse prompt history from the first/last line (the unsent draft is restored at the bottom) |
| `Tab` | complete the command — or the `@` path — with the selected suggestion |
| `Ctrl+O` | expand / collapse tool output |
| `Ctrl+T` | show / hide thinking blocks |
| `Escape` | stop the response / close a menu |
| `Ctrl+Q` | quit |
| Mouse drag | select transcript text — releasing the button copies it to the clipboard |

## Connect & models

| command | does |
|---|---|
| `/connect` | pick a provider profile (Ollama prefills `https://ollama.com/v1`), enter URL + key, save the connection |
| `/models` | gather models from every connection in parallel (a hung endpoint never delays the rest) and pick one — just type to filter the list; Ollama models then offer their API-reported thinking levels, remembered per model |
| `/thinking` | pick the model's thinking level from the same menu the `/models` choice shows — the API's levels, or none/medium/high when unknown |
| `/context` | show what the next request sends, by category: system prompt, `AGENTS.md`, skills, session, tools — sizes, counts, a share bar |
| `/sessions` | resume any past session — a menu grouped by working folder, the current folder first, type to filter by name (the session's `/name` label, else its first prompt); picking one from another folder changes the working directory to match it |
| `/name` | label the current session — `/sessions` rows, its search, and the footer's session cell show the label; bare `/name` prints the current one |
| `/cd` | change the working directory (relative or absolute); tools, `AGENTS.md`, and the current session follow it |
| `/skill:<name>` | load a skill from `~/.pebble/skills/` — bare, with a prompt (`/skill:pancakes make pancakes`), or named mid-prompt (`I want /skill:pancakes make pancakes`); the skill's instructions join the conversation, then the model answers |

Connections are stored in `~/.pebble/` — the global home, created at startup — with
`reasoning_effort` saved as `high`; a remembered per-model pick overrides it per
request. Ollama thinking-level picks are remembered per connection + model in
`~/.pebble/model_prefs.json`, and the last picked model in `~/.pebble/last_model.json` —
it returns on the next start-up and on `/new`.

## Chat

Prompts stream the model's reasoning (collapsible, Ctrl+T) and reply into the transcript,
while a spinning-diamond bar works above the editor — a random phrase each agent turn
(a fresh pick whenever the model loops through tool calls), from
`~/.pebble/spinner_texts.json` (seeded with defaults on first launch; edit the file to
customize). The footer leads with the session's name (its `/name` label, else its
first prompt), then counts session tokens since `/new` as `↑in ↓out tok` plus the last
reply's generation speed in tok/s — both restored on the next launch — and shows the
session's true cost in dollars when the provider exposes per-token prices in `/models`
(Ollama exposes none, so its cell stays `—`). Between the usage and the working directory
(the footer's right corner) sits a context gauge: a 10-cell bar of the last request's
prompt tokens against the model's discovered limit — Ollama's `num_ctx` (else the trained
max), or the `context_length`/`max_model_len` the cloud providers put in `/models` — blue
under half, amber under 80%, red past it, so the bar itself says when to `/new`; models
whose provider exposes nothing fall back to a 500k peg. Caps and prices are cached per
model in `~/.pebble/model_prefs.json` at pick time, so the gauge and the cost restore on
resume without a network round-trip. The thinking level each request sends is the model's remembered pick (from
the `/models` or `/thinking` menu), else the connection's default.

Selecting text with the mouse copies it to the clipboard on release; a two-second toast
in the top-right corner confirms it. shortcut: OSC 52 — plain conhost ignores it, and the
editor keeps its own native drag-select.

When the model calls a tool, Pebble coerces its arguments against the schema
(`"50"` → `50`), validates the rest, and runs it — a failed validation becomes terse
feedback the model retries from, never a crash. `bash` runs PowerShell on Windows,
`/bin/sh` elsewhere; every execution lands in the transcript as a collapsible row
(Ctrl+O). Each turn's context is the system prompt + the project's `AGENTS.md` +
the session's root-to-leaf path.

## Skills

Drop a skill folder in `~/.pebble/skills/` — the folder is created on first launch —
Anthropic's skill format: a `SKILL.md` with `name`/`description` frontmatter and the
instructions in its body, plus optional `scripts/`, `references/`, `assets/` folders.
Skills load at startup and each becomes a `/skill:<name>` command in the palette
(the folder name is the name).

The system prompt tells the model only each skill's title, description and path — it
loads one itself, by reading the file, whenever a task matches (and keeps reading into
`scripts/`/`references/` as the skill directs). Naming a skill in your prompt appends
the instructions to the conversation directly: `I want /skill:pancakes make pancakes`
sends your text, then the skill's content, then the model answers;
`/skill:pancakes` alone loads it; `/skill:pancakes make pancakes` treats the args as
the prompt. shortcut: skills are read at startup — add one mid-session and restart to
pick it up.

## Sessions

One append-only JSONL file per session, under `~/.pebble/sessions/--<cwd>--/`, organized by
working directory. Every line is one entry (message, tool call or result, model or
thinking-level switch, usage) linked to its parent — a tree, whose current leaf is the
conversation. Launching Pebble resumes the newest session for the directory (the model
pick comes back with it) and replays the record — prompts, replies, and every tool
call as the same collapsed card it rendered live (result text and real duration; the
tinted diffs are UI-only and don't survive a restart); `/new` starts a fresh file; `/cd` relocates the current session
into the new directory's folder, so it resumes there instead; deleting a session is
deleting its file. `/sessions` lists every session in every folder, grouped by the working
directory each file's own record names — the current folder first and marked, rows named
by each session's `/name` label, else its first prompt, type to filter; picking a session from another folder
changes the cwd there, and the current session is left where it belongs (a switch never
relocates it, unlike `/cd`). shortcut: no rewind/branching UI yet — the tree format already supports it.

## Test

```
uv run pytest
```

## Docs

Contributor docs live in [`docs/`](docs/README.md) — start at
[`docs/overview.md`](docs/overview.md) for the big picture, `docs/mechanics/` for how
each subsystem works, `docs/pitfalls.md` + `docs/decisions.md` for the invariants and
the "why" before changing code, and `docs/technical/` for formats, storage, providers,
tests, and styles. `AGENTS.md` stays the authoritative source for invariants and
commands; the docs explain and link to it.
