# AGENTS.md

Pebble is becoming an **actual coding agent TUI, inspired by Pi**, built with [Textual](https://github.com/Textualize/textual).
Today it's an agent: `/connect` and `/models` save OpenAI-compatible connections in `~/.pebble`
(a global home, shared by every folder) as provider profiles — generic, or Ollama with its cloud URL prefilled — and prompts stream
replies from `POST {base}/chat/completions` (reasoning live in a thinking block, the answer
appended verbatim, session token usage in the footer). The thinking level sent is the model's
remembered pick from `~/.pebble/model_prefs.json`, else the connection's `reasoning_effort`.
Tool calls (`read` / `write` / `edit` / `bash`) execute for real and feed their results back
into the stream; sessions are append-only JSONL trees in `~/.pebble/sessions/`, resumed on
launch. QoL pass: the command palette completes with ↑/↓ + Tab, `/cd` moves the working
directory (the session moves with it), the last model pick returns on start-up and `/new`,
and the `/models` list filters as you type. Second pass: `/thinking` opens the levels menu
(the Shift+Tab cycle is gone), `/context` shows what the model sees by category, and the
banner shed its mock-era "loaded" line. Third pass: the transcript's loading-dots spinner
is gone — a spinning-diamond working bar (a random phrase from `~/.pebble/spinner_texts.json`)
runs above the editor while the model works, the footer's token and speed counters resume
with the session file, and drag-selecting text copies it on release (toast top-right).
Session pass: `/sessions` opens a picker of every session, grouped by working folder
(the current one leads and is marked) — type filters by name, a pick in another folder
moves the cwd there without relocating the current session — and the footer gained a
context gauge: the last request's prompt tokens, blue/amber/red by load. Skills pass: Anthropic-style folders in `~/.pebble/skills/` (a
`SKILL.md` with frontmatter, optional `scripts/` `references/` `assets/`) load at
startup — each becomes `/skill:<folder>` in the palette, the system prompt lists only
title/description/path so the model can load one itself by reading the file, and a
prompt naming `/skill:<name>` (mid-text, command-with-args, or bare) appends the
user's text plus the skill's content to the conversation and answers. Home pass: state
moved into one global home, `~/.pebble` (like `~/.claude` — connections, skills, sessions
follow you into every folder), and `pb` joins `pebble` as an entry point —
`uv tool install --editable .` puts the TUI on PATH, so `pb` in any folder launches there
and resumes that folder's newest session. Tool pass: edit/write results carry a unified
diff revealed tinted on the Ctrl+O card, the working bar names the running call live
(`◆ bash · uv run pytest`), `bash` caps its output (last 200 lines / 32 KB, the full text
spooled to a temp file the model reads back) and dies within a tick of Escape, and the
system prompt names the real shell per platform. Follow pass: the transcript follows
the stream as it plays, any scroll away stops the following and surfaces a Jump to
Bottom button (docked bottom-right, above the footer), and pressing it — or scrolling
back to the end — resumes the following; the version is single-sourced in
`src/pebble/__init__.py` (`__version__`: the banner renders it, pyproject reads it
via hatch), bumped +0.0.1 with every feature/fix pass. Palette pass: `Tab` puts
the cursor at the command's end so arguments append, `Enter` or clicking a row
runs the highlighted suggestion (or pre-fills `"/cd "` with a trailing space when
picked from a prefix), `#palette` auto-sizes (`height: auto; max-height: 50%`)
and keeps focus in `#prompt` (`can_focus = False`), rows escape markup via
`plain()`, and `(no match)` is disabled. Caps pass: `/models` gathers every connection
in parallel (a hung endpoint no longer freezes the healthy ones — rows land as each
resolves), and each model's discovered capabilities — context length from Ollama's
`/api/show` (`num_ctx`, else the trained max) or from the `/models` data[]
(`context_length`/`max_model_len`, OpenRouter-style `pricing.prompt`/`pricing.completion`)
— are cached per model in `~/.pebble/model_prefs.json` at pick time; the footer's gauge
runs against the model's real limit (the 500k peg only when a provider exposes none),
and the cost cell shows the session's true spend (`—` when the provider has no prices),
recorded per usage entry as `costUsd` and restored on resume. Browse pass: `/models`
browsing is sturdy end to end — ↑/↓ wrap the list ends with the window following every
press (`_move_highlight`, shared with `/sessions`), a connection landing mid-browse
keeps the user's highlighted row, a click that picks nothing (an error row, a folder
heading) never steals the arrows (`can_focus = False`, the palette's own trick), and
the modal menu fits its own children (`max-height: 16` → `18` — the 3-row bordered
search Input had pushed the 8-row list over the menu's border, so the scroll-follow
window counted rows the user couldn't cleanly see and the highlight looked one row
short of the list). Compaction pass: `/compact` asks the model to summarize the session
so far into a state-of-the-work brief (task, decisions, files touched, open threads) and
continues the same session on top of it — one `compaction` entry becomes the context's new
root (the current exchange stays verbatim), the transcript gains a `⧗ compacted N turns —
X tok in → Y tok out` header over the brief rendered like any normal reply, the footer gauge
drops to the brief's size, and the amber gauge suggests the command once per session.
Label pass: `/name <text>` appends a record-only `label` entry and the session's
title becomes the newest label (else the first prompt as before) — the `/sessions`
rows and its search (the title is the search field) plus the footer's session cell
(which showed the s-tag until now) read one human name, bare `/name` prints the
current one, and the entry never reaches the context. Replay pass: a resumed session
replays its tool history — `_replay` joins each `tool_call`/`tool_result` pair by
`callId` into the same collapsed card the live stream mounted (emitting on the result
keeps an aborted call cardless, exactly as it stayed live), `tool_result` entries
record `secs` going forward so resumed cards show real durations (pre-secs files
replay with the `0.0s` placeholder), and diffs stay UI-only — a replayed card carries
result text, never a diff. Files pass: typing `@` anywhere in a prompt opens the same
`#palette` overlay over workspace-relative paths under the cwd — `workspace_files`
prunes `.git`/`.venv`/`node_modules`/`__pycache__` and the home's own folder, the index
walks off the loop thread on every fresh activation (the palette entering file mode:
each @ open re-walks, so files created after launch — by tools, another editor, anything
— appear on the next open, the old rows showing until the walk lands, which re-renders
only while the palette is still open — a dismissed one never resurrects), the trigger's
cwd comparison rebuilds for a new folder (a `/cd`, a session switch), rows filter as
you type (case-insensitive substring),
and ↑/↓ + Tab/Enter (or a click) complete the path in place — the `@` stays, the
whole mention tinted `bold cyan` in the editor (`PromptInput.get_line`, TextArea's
render-only styling hook — the session records plain text), the cursor right after
it so typing continues seamlessly (the completion's own `Changed` is swallowed, else
the inserted `@path` would read as a fresh token and re-open the palette, and the
next Enter would complete instead of send); with the palette closed, ↑/↓ on the editor's
first/last line browse prior prompts from the session (the unsent draft stashed,
restored verbatim at the bottom, `history_move`), and Escape dismisses the palette
without clearing the editor — the draft survives, a second Escape clears it.


## Commands

```
uv sync          # install (creates .venv, uv.lock is committed)
uv run pebble    # run the TUI
uv run pytest    # run the tests
uv tool install --editable .  # optional: pb on PATH, runs this checkout live — again with --force only when deps or entry points change
```

## End product (the TUI)

| File | Role |
|---|---|
| `src/pebble/app.py` | The app: layout, keybindings, command palette, the `/connect` / `/models` / `/thinking` / `/sessions` / `/compact` workers, the `/context` rows, the agent loop (`_respond`: stream → validate + execute tools → feed back → resume, `_keep_bottom` following the transcript each event while it still follows), the compaction flow (`_compact_boundary` picks the protocol-safe kept tail, `_compact_flow` summarizes and appends all-or-nothing, `_compact_card` renders the harness header — tokens in → out — over the brief like any reply, `_start_worker` is the shared stream scaffold, `_suggest_compact` fires the amber toast), the working bar's show/hide and its live `tool · detail` label while a call runs, the footer restore on mount (usage totals + the context bar), the caps cache (`_models_flow` saves the gather's caps, `_resolve_model_levels` merges the show context, `_record_usage` prices each leg into `costUsd`), the session switch (`_switch_session`: another folder chdirs, the abandoned session stays put), the `/name` command (a record-only label append; the footer cell reads the title), the resume replay of tool pairs (`_replay` joins tool_call/tool_result by callId into collapsed cards, `secs` recorded per result), the @ file palette (`_file_palette` filters the index, re-walked off the loop thread on every fresh activation so post-launch files appear on the next open; `_complete_file` replaces the @token in place — Tab/Enter/click, cursor after the path), prompt history (`history_move`: ↑/↓ from the edge lines, the draft stashed and restored verbatim), and the select-to-copy handler |
| `src/pebble/screens.py` | Modal screens: `/connect` profile picker + credentials form, `/models` picker with type-to-filter search and a gather that runs every connection in parallel (rows land per completion, caps collected per model), arrows that wrap the list ends with the window following (`_move_highlight`, shared with `/sessions`), per-model thinking-levels picker, `/sessions` picker (folder headings + name search), `/context` category breakdown |
| `src/pebble/connections.py` | Connection profiles (`PROFILES`) + storage (`~/.pebble/connections.json`, `~/.pebble/model_prefs.json` — thinking picks and discovered caps share one dict entry per connection+model, `~/.pebble/last_model.json`, `~/.pebble/spinner_texts.json`) + `GET {base}/models` (raw `data[]` entries) + `model_caps` (context/pricing extraction) + Ollama `POST {origin}/api/show` (thinking levels + `_show_context_length`: `num_ctx`, else the trained max) |
| `src/pebble/chat.py` | The chat request: `reasoning_effort` resolution + `stream_chat`, a blocking generator of `("reasoning" / "content" / "tool_call" / "usage", value)` SSE events |
| `src/pebble/tools.py` | The agent's tools: `SYSTEM_PROMPT` (shell guidance built per platform — the same branch `bash` uses) + `TOOLS` schemas (data) + `coerce` / `validate` / `execute` — validation failure is feedback, not a crash; `execute` returns `(result, diff)`, the diff feeding only the ToolCall card; `bash` runs PowerShell on win32, `/bin/sh` elsewhere, caps its result (last 200 lines / 32 KB, the full text spooled to a temp file the note tells the model to `read` back), and tree-kills within a tick of the response's stop event |
| `src/pebble/session.py` | Sessions: one append-only JSONL file per session (a tree of `id`/`parentId` entries), `buildContext()` walks leaf → root into OpenAI messages — the nearest `compaction` entry is the walk's new root (its summary → one user message, entries above its `keptFrom` boundary stay in the file); `move` relocates the file on `/cd`; `usage_totals()` restores the footer on resume (usage entries carry `tokPerSec` and `costUsd`) and `last_prompt_tokens()` feeds the context bar (a compaction's `tok` is the gauge until the next request); `cwd`/`title` read the record for the sessions menu (`title`: the newest `/name` label, else the first prompt), which `all_sessions()` gathers grouped by folder |
| `src/pebble/skills.py` | Skills: `load_skills` scans `~/.pebble/skills/*/SKILL.md` (frontmatter `name`/`description`, the folder name drives the command; broken folders never block a boot), `skills_prompt` renders the system prompt's title/description/path index, `SKILL_TOKEN` is how a prompt names one |
| `src/pebble/widgets.py` | Transcript/editor/status widgets (`Transcript` — the scrolling feed: `follow` recomputed from scroll position, the Jump to Bottom button docked bottom-right inside it, `Banner` rendering `__version__`, `UserMessage`, `WorkingLine`, `ThinkingBlock`, `ToolCall` — the Ctrl+O card, tinting edit/write diffs via `diff_markup`, `CompactionCard` — `/compact`'s harness header (tokens in → out) over the brief rendered like any reply, `PromptInput` (↑/↓ hand off palette → history → cursor; `get_line` tints `@` mentions `bold cyan` — `MENTION`, render-only, the text stays plain), `StatusBar` + `context_bar` — the gauge runs against the model's discovered limit, the 500k peg only when a provider exposes none; the cost cell is the session's real spend, `—` when unpriced; the session cell shows the session's title — a `/name` label or first prompt, arbitrary text, so `plain()` wraps it) + the `plain()` markup escape every arbitrary string passes through, and the generic `THINKING_LEVELS` |
| `src/pebble/styles.tcss` | All visuals: colors, borders (editor border color = thinking level), the working bar, the top-docked toast rack, and the modal menu sized to fit its own children (`max-height: 18` — at 16 the clamped list painted over the menu's border and the follow window fell one row short of the visible rows) |
| `src/pebble/__init__.py` | Package marker + `__version__` — the single version source (the banner renders it, pyproject reads it via hatch) |
| `pyproject.toml` | uv project, `pebble` + `pb` entry points, dev deps, dynamic version read from `src/pebble/__init__.py` |
| `README.md` | User-facing run instructions + key table |

## Tests and generated files (not part of the TUI)

- `tests/test_app.py` — headless Pilot tests. They drive the app and assert on *fake-stream*
  behaviour (reply and reasoning reconstruct exactly, usage reaches the footer —
  per stream leg, not only at the agent loop's end, escape aborts,
  tool calls execute and feed back (the bar naming the running call live, a fresh
  phrase resuming after the tools, the write's diff tinted on the card), validation
  failures reach the model without executing,
  the transcript follows the stream (a scroll away stops it, the Jump to Bottom
  button resumes it),
  sessions resume across restarts) and on the QoL passes (palette arrows + Tab completion,
  `/cd` moves the session — `monkeypatch.chdir` restores the process cwd — the last model
  returns on a fresh boot and `/new`, the `/models` search filters as you type, the
  gather running connections in parallel (a hung first connection never freezes the
  healthy one's rows — the fast model lists while the slow hangs, rows land in
  completion order, a landing mid-browse keeps the user's highlighted row in view,
  the arrows wrap the list ends with the window tracking the wrap — and a
  click that picks nothing never steals the arrows from the search, and the modal
  menu actually fitting its own list — the menu's max-height covers label + the 3-row
  bordered Input + the list, or the clamped list paints over the menu's border and
  the follow window falls one row short of the visible rows), the
  `/thinking` menu with its generic fallback, Shift+Tab staying
  dead, the `/context` rows,
  the working bar shown mid-stream and hidden after (its phrase rendered beside the
  diamond), the footer restoring from the file
  across a restart, the `/sessions` menu (the current folder's group first and marked,
  a cross-folder pick chdirs and resumes — search filters, Escape keeps the session, the
  current session is a no-op, a streaming response refuses the switch), the footer's
  context bar (the last request's size, rendered region order, reset on `/new` and
  restore on resume), a caps-driven footer (the pick caches the gather's context limit
  and prices, the gauge runs `28k/16k` red, usage records `costUsd`, both restore on
  a fresh boot, an unpriced provider renders `—`, an Ollama context-only show payload
  opens no thinking menu but caches its limit), select-to-copy with its plain-click
  no-op, and toasts docking
  top-right), and on the skills pass (the title/description/path index in the system
  prompt and absent with no skills, a mid-text `/skill:<name>` token appending the
  user's text then the skill's content before one response, the command-with-args and
  bare forms with the args echoing like any prompt, an unknown skill a no-op, skills
  absent from the replay, and the palette
  listing + completing `/skill:` commands), and on the files pass (the @ overlay listing
  workspace files with junk and the home pruned, an @ inside a word never triggering,
  the filter narrowing as you type, Tab/Enter/click completing `@path` in place (the
  @ kept, the mention tinted — span pinned on `get_line`, the cursor after it,
  Enter-right-after-a-completion sending, and Enter-on-no-match sending the prompt
  verbatim), Escape
  dismissing without losing the draft, the index following `/cd`, every fresh @
  activation re-walking so post-launch files appear on the next open (a
  mid-activation keystroke staying on the snapshot), `workspace_files`' unit pass —
  pruning, posix sorting, the cap, and the
  history loop: ↑/↓ cycling with the stashed draft restored at the bottom, the
  edge-line gates keeping multiline cursor moves, and the reset after a send). They never touch a model or network: the chat tests monkeypatch `pebble.app.stream_chat`,
  the models/menu tests `fetch_models` / `fetch_reasoning_levels`, the same way. Tool
  coercion/validation/execution (`execute`'s `(result, diff)` return with the edit/write
  diffs, `_cap`'s last-200/32 KB + spool, `_bash`'s stop-event kill, the platform-named
  `SYSTEM_PROMPT`), the session tree (including `usage_totals`,
  `last_prompt_tokens`, `cwd`/`title`, `all_sessions`), the compaction pass (the walk
  stopping at the nearest entry with the kept tail verbatim and a corrupt boundary
  degrading, the gauge reading the summary's `tok`, the `/compact` flow — the fixed-prompt
  no-tools summarize call, the entry's fields, the `⧗` header + brief card, the gauge
  drop, the next
  request leading with the brief — the marathon fallback, the mid-stream refusal, the
  all-or-nothing abort, the once-per-session amber suggestion, and the card + gauge +
  brief restoring across a restart), the `/name` pass (the label winning the title,
  newest label first, the 48-char truncation, the entry staying out of the context;
  the flow: the palette arg pre-fill, the footer cell and its markup-safe brackets,
  bare `/name` printing the current one, the `/sessions` row + search, the restart
  restore), and the replay pass (the tool pair re-rendering as a collapsed card with
  the file's recorded `secs` on its title, the result text and never a diff, the
  context untouched — `secs` on the hand-built tool_result ignored by the mapping —
  and the old-format edges: a pre-secs file replaying with the `0.0s` placeholder, a
  dangling tool_call mounting no card), `load_skills`' frontmatter
  parsing and skip rules, `skill` entries mapping to user-role messages, the context bar's fill and
  thresholds, `user_dir`'s `~/.pebble` default, and the markup
  escape (`plain()`'s parser round-trip, the truncated-bracket `ToolCall` title, the
  tinted diff card) and the banner's `__version__` render are
  unit-tested directly. The SSE layer is unit-tested against a faked `urlopen` (no
  monkeypatched `stream_chat`): `stream_chat` itself — both reasoning spellings,
  usage/`[DONE]`/keepalive lines, tool-call fragments accumulated per index with
  arguments concatenated verbatim, the stop event, the request URL/headers/payload
  (Authorization only with a key, `tools`/`reasoning_effort` only when sent) — plus
  `reasoning_effort`'s remembered-pick mapping and the connections storage
  (`save_connection` dedupe, `load_spinner_texts` surviving every broken file,
  `fetch_models`/`fetch_reasoning_levels` reading only real metadata (`model_caps`
  parsing the provider spellings, the show payload's context preferring `num_ctx` over
  the trained max), the model-pref (thinking picks and caps merging into one entry)
  and last-model round trips). The escape-abort test holds the stream open on an
  event instead of racing a timed fake stream — `pilot.press`/`pause` wait for CPU
  idle, which a 20ms-cadence stream can starve until it ends.
- `uv.lock`, `.venv/` — generated. Never hand-edit; `.venv/` is gitignored.
- `uv.lock`, `.venv/` — generated. Never hand-edit; `.venv/` is gitignored.
- `~/.pebble/` — the global home (created at startup, one install serves every folder; the
  old cwd-relative `user/` is gone): saved connections, per-model thinking-level picks
  and discovered caps (context limit, per-token prices — one dict entry per
  connection+model in `model_prefs.json`), the last picked model, and the working bar's
  phrases (`connections.json`, `model_prefs.json`, `last_model.json`,
  `spinner_texts.json`),
  `skills/` — one folder per skill (a `SKILL.md` plus optional scripts/references/assets;
  the folder is created at startup, skills load from it then),
  and `sessions/` — one append-only JSONL file per session, organized by working directory.
  Tests pass a tmp folder as `user_dir`, so they never touch the network or the real home.

## Invariants — read before changing anything

- **Deltas are appended verbatim**: stream chunks go into `Markdown.append` / `ThinkingBlock.append`
  exactly as the API sent them, never re-split — `Markdown.append` concatenates raw, so reshaping
  chunks is how words once glued together at seams ("reproduceit").
- **Keys mirror Pi**: Enter send, Shift+Enter newline, Ctrl+O tool output, Ctrl+T thinking,
  Escape stop / close menus, Ctrl+Q quit — while the command
  palette is open, ↑/↓ move its suggestion and Tab completes it; with it closed, ↑/↓ at
  the editor's first/last line browse prompt history (the draft restored at the bottom),
  and releasing a mouse drag-selection copies it.
- **Binding actions are `action_*` methods**: a binding dispatches to the method named
  `action_<name>` — a plain method of the same name silently never runs. Shift+Tab was dead
  in the mock era this way (the binding is since gone); the palette's ↑/↓/Tab bindings on
  `PromptInput` are the live example, pinned by `test_palette_arrows_and_tab_complete`.
- **Type queries inside a `Collapsible` match the title first**: `CollapsibleTitle` is itself
  a `Static` subclass and first in the DOM, so `query_one(Static)` returned it — reasoning
  streamed into the title and was wiped on collapse, leaving every block's body empty. Hold a
  direct reference to any widget you update (`ThinkingBlock._body`);
  `test_prompt_streams_reasoning_reply_and_usage` asserts the rendered body, not just the attribute.
- **Modal Escape**: the app-level `escape` binding must stay **non-priority** — app priority
  bindings run before screen bindings and would swallow the modals' Escape-to-close.
- **Workers never use `is_mounted` as a stop signal**: the flag lags the mount, so a worker's
  first tick can read a just-opened modal as already gone — this hung `/models` live while every
  headless test passed. Use an explicit dismissal flag; `test_gather_survives_the_mount_race`
  is the regression test.
- **`push_screen_wait` only works inside a worker** — `wait_for_dismiss` raises `NoActiveWorker`
  otherwise. That is why the `/connect`, `/models`, and `/thinking` flows run as workers.
- **The thinking-level menu is best-effort**: a failed, empty, or `values: [false]` `/api/show`
  must never block or undo a model pick — the model stays selected, no menu.
  `test_model_without_thinking_metadata_skips_the_menu` pins this.
- **`/thinking` is the levels menu**: the same `ReasoningModal` the `/models` pick shows —
  levels from the cached `/api/show` metadata, fetched when unknown (show profiles only),
  else the generic none/medium/high. A pick is remembered per model and recorded as a
  `thinking` entry; Escape keeps the current level.
- **Shift+Tab is deliberately dead**: Textual's `Screen` binds it to `focus_previous`, so
  deleting the old cycle binding alone would hand the key to that default and pull focus
  off the editor into the transcript. The no-op binding on `PromptInput` exists to swallow
  it — `test_shift_tab_is_a_noop_after_a_model_pick` pins key and focus.
- **Profiles are data**: a new provider (Opencode GO, …) is a new `PROFILES` entry whose flags
  drive the UI — the `url` prefills the connect form, `show` gates the thinking menu. No
  per-provider classes or branches, and connections saved before profiles must keep working
  (a missing `profile` key reads as `custom`).
- **Chat errors are visible, never silent**: an unreachable server, an auth failure, or bad
  JSON becomes a `✗` row in the transcript, not a swallowed exception or a hang.
- **Abort is cooperative**: Escape sets the stop event and cancels the worker; the blocking
  reader thread exits at its next byte (or `STREAM_TIMEOUT` closes the socket). A partial reply
  is kept in the session. shortcut: a stalled stream lingers up to STREAM_TIMEOUT after Escape.
- **The session file is the record, the path is the context**: entries are appended one JSON
  line at a time, never rewritten — every entry gets `id`/`parentId` at its current leaf, and
  `buildContext()` walks leaf → root into OpenAI messages (tool_call entries group into the
  assistant message that made them; record-only types — model/thinking/usage/cd/label — stay in the
  file, not the context). Deleting a session = deleting its file. Launch resumes the newest
  file for the cwd — the recorded model pick comes back with it, and `_replay` re-renders
  prompts, replies, compaction cards, and the tool history: each `tool_call`/`tool_result`
  pair, joined by `callId`, mounts as the same collapsed card the live stream mounted —
  result text and the recorded `secs`, no diff (an aborted call has no result and mounts
  no card, live's own behavior). Reasoning and skill history stay in the file.
  shortcut: no rewind/branching UI yet — the tree format already supports it.
- **Compaction is the other half of the gauge loop**: the bar says when to act, `/compact`
  is the act — one summarize request (`COMPACT_PROMPT`, no tools, no thinking) over
  everything below a protocol-safe boundary, then a single `compaction` entry
  (`summary`/`keptFrom`/`turns`/`tok`/`inTok`/`secs`) appended after the leg's `usage`.
  All-or-nothing: entries land only on a complete, non-empty brief — an abort, an error,
  or an empty summary leaves the file as it was, and the pre-compaction path survives for
  a future rewind. The boundary is the last `user` entry, else the last `assistant` one
  (a one-prompt marathon summarizes its tool loop, keeping the final reply) — never mid
  tool_call/tool_result pair, which servers reject. `session_context` stops at the
  nearest compaction: the summary maps to one user message (the skill precedent), the
  `keptFrom` tail rides verbatim on top; `last_prompt_tokens` walks reversed so the
  entry's `tok` is the gauge until the next request measures the truth — the summarize
  leg's own prompt tokens are the OLD context and must never pin the bar red. The card is
  a normal message: `CompactionCard` (`VerticalGroup` / `height: auto`, not `Vertical`'s
  `height: 1fr`, which collapses to 1 row in a full `#transcript` and clips the `Markdown`
  brief) — a harness header (`⧗ compacted N turns — X tok in →
  Y tok out`, built from the entry's `inTok`/`tok`, never the model's words) above the
  brief as a `Markdown` body, so nothing to reveal and no Ctrl+O; replay re-renders it.
  The flow rides the shared `_start_worker` scaffold (Escape aborts it like any response,
  and a mid-stream `/compact` is refused the way `/sessions` is), and the amber gauge
  (≥ 50% of the model's limit) suggests `/compact` once per session — auto-compaction
  stays off: a surprise summarize mid-task erodes trust. `test_compact_summarizes_and_continues`
  pins the flow, `test_compact_card_renders_brief_in_full_transcript` the non-clipped card
  layout, `test_session_context_stops_at_the_compaction` the walk,
  `test_compact_marathon_keeps_the_final_reply` the fallback,
  `test_compact_aborts_without_touching_the_session` the all-or-nothing,
  `test_amber_gauge_suggests_compact_once` the suggestion, and
  `test_compact_survives_a_restart` the restore.
- **Coercion before validation, rejection is feedback**: the schema is the single source of
  truth — coerce what's forgivable (`"50"` → `50`, `"true"` → `true`, lone value → one-item
  array, null optional dropped), then validate; a failure becomes a terse tool result
  (`path: missing`) the model retries from. Tool and validation errors are *content*, never
  a `✗` row or a crash — only transport errors are. `test_validation_failure_is_fed_back_not_executed` pins it.
- **Tool-call arguments accumulate verbatim, per index**: streamed `delta.tool_calls`
  fragments concatenate raw (same rule as content deltas — reshaping is how words once
  glued at seams) and calls are emitted complete after the stream; every `tool_call` entry
  is always followed by its `tool_result`, even when validation or execution failed.
- **Tool diffs are for the human, not the model**: `execute` returns `(result, diff)` and
  only the terse result reaches the session and the `tool` role — echoing a diff back
  would double the turn (a whole new file's content, again). The diff is
  `difflib.unified_diff` of pre-write vs post-write content (old side read before the
  write; `None` when nothing changed), rendered tinted on the Ctrl+O card (+green / −red
  / `@@`+headers gray, every line through `plain()` first — the markup rule holds for
  diffs too). It is never recorded in the session file: replayed cards rebuild from the
  recorded result text, so nothing would read it back. `test_toolcall_card_tints_the_diff` and the execute test
  pin it.
- **`bash` output is capped and spooled**: past 200 lines or ~32 KB the tool result keeps
  only the last 200 lines (the tail — failures land at the end), under a note naming the
  temp file holding the full output and telling the model to `read` it back with
  offset/limit — one verbose command must not eat the context window.
  shortcut: the byte cap counts chars, not UTF-8 bytes; spool files are never deleted by
  Pebble — OS temp cleaning owns them. `test_bash_caps_output_and_spools_the_full_text`
  pins caps, tail, and spool.
- **Escape kills the running command**: `execute` takes the response's stop event and
  `_bash` polls it between 0.1 s `communicate(timeout=…)` calls, tree-killing the moment
  it's set — `taskkill /F /T` on win32, `killpg` against the child's own session on POSIX
  (hence `start_new_session` in the `Popen`). The cancelled worker discards the stopped
  result; the point is the subprocess dies in a tick, not 120 s later.
  shortcut: POSIX children that `setsid` themselves escape the killpg — the shell itself
  always dies. `test_bash_dies_when_the_stop_event_is_set` pins the timing.
- **The system prompt names the real shell**: `SYSTEM_PROMPT`'s shell guidance is built
  from the same `sys.platform` branch `_bash` uses — PowerShell cmdlets on win32, POSIX
  on `/bin/sh` — so a Unix model doesn't burn its first call on `Get-ChildItem`.
  `test_system_prompt_names_the_real_shell` pins it.
- **The context is assembled per request**: system prompt + `AGENTS.md` (re-read from disk
  every turn — the model may edit it mid-session) + the skills index + the session path +
  tool schemas. Nothing
  is cached between turns. `/context` displays this exact assembly by category, measured
  when it runs — read-only, no worker, Escape closes.
- **The home is global, the work is the cwd**: all state (connections, prefs, skills,
  sessions) lives under one `~/.pebble` home — the default `user_dir`, a constructor
  argument so tests pass a tmp folder — while `AGENTS.md`, tool paths, and the
  session-cwd keys read the launch folder at use time. The split is what makes one `pb`
  install serve every project: launched anywhere, Pebble resumes that folder's newest
  session, and `/sessions` still lists every folder's history.
- **Skills are data on disk; the record carries them**: `~/.pebble/skills/<folder>/SKILL.md`
  (Anthropic's format) loads once at startup (shortcut: no hot reload — restart picks up
  new skills); a folder without a `SKILL.md`, a name with spaces, or a corrupt file is
  skipped, never a boot crash. The system prompt shows only title/description/path — the
  model loads one itself with the plain `read` tool (progressive disclosure into
  `scripts/`/`references/` works the same way). A prompt naming `/skill:<name>` —
  mid-text, as a command with args, or bare — appends the user's text first, then each
  named skill's content as `skill` entries at the leaf, and starts one response; `skill`
  entries map to user-role messages (a tool-role one has no assistant `tool_call` to
  answer — servers reject that), skip the replay (reasoning does too; tool history is
  the one record type that replays, and from its own tool_call/tool_result entries), and never reach the
  system prompt. `test_skill_tokens_load_and_stream` pins the flow.
- shortcut: no cap on tool-loop iterations — a runaway model loops until Escape; add a
  counter if it ever burns tokens in practice.
- **Never name a widget/screen method after a Textual internal**: the compositor calls
  `Widget._render()` itself — a filter helper by that name on `ModelsModal` made every
  `/models` open die with `visual=None`, and the crash pointed at the wrong place (the
  render pipeline, not the helper). `test_models_search_filters_as_you_type` guards the
  flow; the rule guards every future helper.
- **Arbitrary text goes through `plain()` before any markup string**: Textual parses ANY
  unescaped `[` as a tag start — rich's `escape()` only neutralizes complete `[tag]`
  pairs, and a `[System.Environment]` cut in half by the `ToolCall` title's 57-char
  limit once swallowed the title's `[dim]` and orphaned its `[/]` (`MarkupError` killed
  the response worker mid-stream). `plain()` escapes every bracket; the footer's session
  cell joined this rule the day it started carrying the `/name` label — the old s-tag
  was markup-safe by accident;
  `test_plain_escapes_every_bracket_for_textual_markup` pins the round-trip and
  `test_toolcall_title_survives_a_truncated_bracket_pair` the crash itself.
- **The palette owns ↑/↓/Tab while it is open**: they are priority bindings on
  `PromptInput`; the palette visible → move its highlight (wrapping) / complete the editor
  with the selected command and put the cursor at the end (`_set_prompt`, so arguments
  append instead of prepending; `load_text` fires `Changed`, so the palette re-renders
  around the exact match); `Enter` executes the highlighted suggestion (or pre-fills
  `"/cd "` when `/cd` is selected from a prefix, keeping bare `"/cd"` + `Enter` as the
  usage check), clicking a row selects via `OptionSelected` without stealing focus
  (`can_focus = False`), `#palette` auto-sizes (`height: auto; max-height: 50%`), every
  row escapes command and description with `plain()`, and `(no match)` is disabled;
  palette closed → keys delegate to `TextArea`'s own cursor actions, so the editor never
  loses its keys. `test_palette_arrows_and_tab_complete` and the palette UX tests pin
  both sides.
- **The palette has two modes, one overlay**: `_palette_mode` is `"command"` or `"file"`,
  and `_palette_names` stays the row-identity list for both — `palette_move`,
  `_palette_selected`, the `can_focus` click path, auto-sizing and `plain()` escaping
  are shared untouched. An `@token` ending at the cursor (`(?<!\S)@`, so an @ inside a
  word — an email — never triggers; typing only, no cursor-move watching) switches to
  file mode: `workspace_files` walks the cwd (pruning the junk four and the home's own
  folder — a `pb` run from `$HOME` must not index its own state) via a non-exclusive
  worker + `asyncio.to_thread` (the response worker survives). **Every fresh activation
  re-walks** — the palette entering file mode is the refresh signal, so files created
  after launch (tools, another editor, a build) appear on the next @ open, the stale
  rows showing until the walk lands; a walk re-renders only while the palette is still
  open (a dismissed one never resurrects on a background refresh), and within one
  activation the rows are its snapshot — shortcut: a file created mid-typing needs one
  reopen (Escape, @). The trigger's cwd comparison IS the `/cd`/switch rebuild — a
  wrong-folder index never shows (`(indexing…)` instead).
  The replaced span covers the token's text only — the `@` stays, so the completed
  mention is `@path` (a cursor parked mid-token still replaces the whole thing),
  `TextArea.replace` + an explicit cursor land right after the path, and the
  completion's own `Changed` is swallowed (`_palette_skip`): the inserted `@path`
  matches the trigger pattern, so unswallowed it would re-open the palette and the
  next Enter would complete instead of send — any real keystroke (editing the
  mention re-filters, a space ends the token) refreshes normally. The mention is
  tinted by `PromptInput.get_line` (`MENTION`, `bold cyan`) — render-only styling,
  the session and the context record the plain text. Enter falls through to a
  normal send on `(no match)` — Enter never blocks sending. Escape dismisses the overlay without touching the editor
  (both modes — it used to clear the editor; a half-typed prompt is data), a second
  Escape clears. `test_at_token_*`, `test_at_rewalks_on_each_open_so_new_files_appear`,
  and `test_file_index_follows_cd_and_tool_writes` pin it.
- **↑/↓ browse prompt history at the edge lines**: with the palette closed,
  `history_move` owns ↑ only from the editor's first line and ↓ only from its last
  (multiline editing keeps its keys mid-text) — prior `user` entries, newest first,
  the unsent draft stashed on the way up and restored verbatim at the bottom; the
  cycle wraps (↑ past the oldest → the draft), ↓ on the live draft is a plain cursor
  move, and a sent or Escape-cleared editor starts the browse over. Editing a recalled
  prompt then walking on discards the edit (bash, not zsh per-position drafts).
  `test_prompt_history_*` pins the loop, the gates, and the reset.
- **`/cd` moves the work and the record**: `os.chdir` + `Session.move` relocate the file
  into the new cwd's session folder, a record-only `cd` entry notes it, and everything that
  reads `Path.cwd()` at use time (tool paths, `AGENTS.md`, new sessions) simply follows.
  Bare `/cd` or a missing directory is a usage error, never a move.
- **The last model pick outlives the process**: saved to `~/.pebble/last_model.json` on every
  `/models` pick; startup restores the resumed session's pick first, else the last-used one
  (only while its connection still exists); `/new` re-applies the remembered couple. The
  thinking half needs no extra storage — it is the per-model pref `current_effort()` reads.
- **A modal menu must fit its own children**: `#menu`'s `max-height` covers its real
  content — border 2 + padding 2 + label+margin 2 + the **3-row** bordered search
  `Input` (+margin) 4 + the 8-row list = 18. At 16 the menu clamped: the list's layout
  budget shrank while its painted region spilled over the menu's padding and border, so
  the scroll-follow window counted rows the user couldn't cleanly see — the highlight
  looked one row short of the window. `test_the_modal_fits_its_own_list` pins that the
  list's region lives inside the menu's box. When a picker's window math misbehaves,
  measure the painted regions first — CSS overflow beats compositor theories.
- **The models menu is type-first**: the search `Input` is focused on mount (typing filters
  immediately — no click), ↑/↓ are screen bindings routed to the list, Enter on the Input
  picks the highlighted row. **A click never steals the arrows**: the list is
  `can_focus = False` (the palette's own trick) — clicking a non-picking spot (an error
  row, a folder heading) used to focus the OptionList, whose own ↑/↓ bindings then
  bypassed `_move_highlight` and its re-sync scroll.
  **The arrows wrap, and the window follows**: ↑/↓ go through
  `_move_highlight` (shared with `/sessions`) — one enabled row per press, wrapping
  around the ends (deliberate: the original "wrap flings me to the bottom" complaint
  was really the follow-scroll dying on a menu that didn't fit its own list — see the
  menu-fit invariant); every press also
  re-scrolls to the highlight, so the view can never drift off it. The gather runs every
  connection in parallel
  (`asyncio.as_completed` over one task per connection, each with its own
  `GATHER_TIMEOUT`) and calls `_refresh_options` as each lands — a hung endpoint never
  freezes the healthy ones, and a filter typed mid-gather re-applies to every landing.
  **A landing must not move the user's row**: `_refresh_options` remembers the
  highlighted `(model, conn)` before the rebuild and restores it when it survives
  (a landing only appends rows) — `clear_options()` zeroes scroll and highlight, and
  resetting to 0 mid-browse left the highlighted row and the visible window
  disagreeing. Only a rebuild that drops the row (a filter) starts at the top.
  Rows land in completion order, and each pick dismisses `(model, conn, caps)` — the
  caps the gather found in `data[]` (context length, per-token prices), riding the pick
  to the app. `test_gather_runs_connections_in_parallel` pins the freeze fix,
  `test_a_landing_mid_browse_keeps_the_highlighted_row` the position,
  `test_arrows_wrap_and_the_window_follows` the wrap, and
  `test_a_click_that_picks_nothing_keeps_the_arrows_on_the_search` the focus.
- **Caps are discovered once, cached forever, read at render time**: `fetch_models`
  returns raw `data[]` entries and `model_caps` extracts `contextLength` +
  `promptPrice`/`completionPrice` wherever the provider put them; Ollama's `/api/show`
  (via `fetch_reasoning_levels`, one call for thinking and context both) yields
  `num_ctx` when the user set it, else the trained max — a context-only payload
  (`{}`, no `values`) opens no thinking menu but still caches its limit. All of it
  merges into the model's `model_prefs.json` entry (a dict — the thinking pick and the
  caps share it; old scalar entries migrate, never lost), saved at pick time in
  `_models_flow`/`_resolve_model_levels`. `refresh_status` reads the cache each render
  — no network round-trip, and a stale cache only refreshes on the next pick.
- **The working bar is one persistent widget, owned by the current response**:
  `start_response` picks a random phrase from `~/.pebble/spinner_texts.json` (seeded with
  defaults on first launch; a missing, corrupt, or emptied file falls back to them, never
  a boot crash — loaded once in `on_mount`) and shows `#working`; while a call executes,
  the label is the live action — `_tool_label`: `bash · <command>` / `edit · <path>`,
  set per call — and the phrase re-pick lands after the tool loop, so a fresh text covers
  every resumed stream leg (`test_tool_calls_execute_and_feed_back` pins the re-pick,
  `test_footer_updates_between_agent_legs` the live label read from inside the tool
  thread); `_respond`'s `finally`
  hides it **only when its stop event is still `self._stop`** — a replaced response's
  cancelled worker must not hide its successor's bar. The transcript `LoadingIndicator`
  (mounted per stream leg) is gone; the bar's interval ticks but skips re-rendering while
  hidden. The phrase goes through `plain()` — the file is user-editable.
  `test_working_bar_shows_a_phrase_and_hides_when_done` pins show, phrase, and hide.
- **The transcript follows, scrolling away opts out**: `Transcript.watch_scroll_y`
  recomputes `follow` from position (`is_vertical_scroll_end`) on every scroll — wheel,
  scrollbar drag, keys, and programmatic alike — and shows the docked Jump to Bottom
  button exactly while following is off; every stream event and every `say` mount goes
  through `_keep_bottom`, which scrolls only while `follow` holds (`scroll_end` defers
  past the next refresh, so it always lands at the true bottom, never a frame short).
  Pressing the button — or scrolling back to the end, the same position check — resumes
  following (`jump_to_end`), and `/new` resets to following; the button is transcript
  infrastructure, so `_reset_transcript` filters it out when clearing history.
  Dock placement ignores `align` — a docked leaf always lands at x=0 — so the button
  rides a full-width docked wrapper (`#jump-dock`, `width: 1fr`) whose
  `align: right bottom` right-places it, the toast rack's own trick.
  Position-based means headless tests drive it with a plain `scroll_to`.
  `test_transcript_follows_and_jump_button` pins the whole flow.
- **Children of a `Horizontal` need explicit widths**: Textual's base widget fills the
  container, so the first child pushes the rest off-screen — the old `ThinkingLine`'s
  `LoadingIndicator` (`width: 100%`) silently hid its "thinking…" label, and the working
  bar's diamond did the same to its phrase while every stored-content assert stayed green.
  `#working .diamond` is `width: 1`, its label `width: auto` (`#status` pins its cells the
  same way); and pin the RENDERED region, never just the stored content — the working-bar
  test asserts the label sits beside the diamond, sized to its phrase.
- **The footer resumes from the session file**: every `usage` entry records `tokPerSec`
  alongside the token counts, `on_mount` restores `tokens_in`/`tokens_out`/`tok_s` via
  `Session.usage_totals()` (sums the file — fine while the tree has no branching UI),
  and `/new` resets them. No other UI state persists across restarts. Live, the footer
  re-renders after every stream leg (`refresh_status` in the loop, not only the
  `finally`) — a multi-leg tool response updates tokens and the context gauge in real
  time; `test_footer_updates_between_agent_legs` pins it.
- **Releasing a mouse selection copies it**: Textual posts `TextSelected` on every mouse-up;
  the app handler copies `screen.get_selected_text()` and toasts "Copied to Clipboard!"
  for 2s — an empty selection (a plain click) is a no-op. shortcut: OSC 52 — plain
  conhost ignores it (the internal clipboard is still set), and the editor keeps native
  `TextArea` selection, which does not fire `TextSelected`.
  `test_selecting_text_copies_to_clipboard_and_toasts` pins both paths.
- **The toast rack docks top**: Textual's default docks bottom (over the editor); one CSS
  rule in `styles.tcss` re-docks it, so every notification — the copy toast included —
  lands top-right. `test_toasts_land_top_right` pins it (`run_test(notifications=True)` —
  headless runs mount no rack by default; the test imports `Toast` from Textual's private
  `textual.widgets._toast` — it has no public export, so a major Textual bump needs a
  look there).
- **A session switch groups by the record, never the mangled folder names**:
  `all_sessions()` keys each file by the cwd its own entries name (newest `cd` → the
  `session` origin — the disk folder name is lossy), the modal leads with the current
  folder's group (marked, current session flagged), everyone else by recent activity, and
  a pick in another folder `os.chdir`s there *without* moving the abandoned session (its
  folder is where it belongs — `/cd` relocates a session, a switch leaves it). While a
  response streams, `/sessions` refuses — a swapped `self.session` would append the
  in-flight reply into the wrong file.
  `test_sessions_menu_resumes_across_folders` pins the flow.
- **The footer's context bar is the API's own count**: the last `usage` entry's
  `promptTokens` (`last_prompt_tokens`, not the running sum) against the model's
  discovered limit (`CONTEXT_LIMIT` = 500k only when the provider exposes none), blue
  under half / amber under 80% / red past it so the bar says when to `/new` — a 16k
  model at 28k reads `28k/16k` red, not calm blue against a fake peg. Unknown before a
  session's first reply renders `—`, never a fake 0; restored on resume, reset on `/new`.
  The cost cell beside it is the session's priced spend — `_record_usage` prices each
  leg from the cached per-token prices and records it as `costUsd` on the `usage` entry
  (`usage_totals` sums it back on resume); a provider without prices (Ollama) renders
  `—`, never a misleading `$0.00`.
  OptionList prompts are markup-parsed — the sessions menu runs every title and path
  through `plain()` (`test_footer_context_bar_tracks_the_last_request` pins value, order,
  reset; `test_context_bar_fills_and_warns_by_load` the thresholds; and
  `test_model_caps_drive_the_gauge_cost_and_resume` the real limit, the real dollars,
  and their restore).
- **The version bumps every pass**: `__version__` in `src/pebble/__init__.py` is the
  single source — the banner renders it, pyproject declares `dynamic = ["version"]` and
  reads it via `[tool.hatch.version]`, and `uv sync` refreshes uv.lock and the
  installed dist after a bump. Every feature/fix pass increments the last digit by 1
  (0.0.9 → 0.0.10, digits never carry), skipped only when the user says otherwise.
  `test_banner_shows_the_package_version` pins banner↔`__version__`.

