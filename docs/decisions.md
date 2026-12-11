# Design Decisions

Pebble is intentionally minimal and predictable. Many behaviors that might look like missing automation or small quirks are deliberate trade-offs made to keep sessions trustworthy, fast, and easy to reason about.

## Append-only JSONL session trees

**What Pebble does:** Every conversation is stored as one JSONL file where each event (user message, assistant reply, tool call, tool result, compaction, usage, or metadata) is appended as a single line linked to its parent entry by `id` and `parentId`.

**Why:** Appending line by line means an unexpected crash or mid-stream abort never corrupts earlier turns—a half-written final line is simply skipped when reading the file back. Recording `id`/`parentId` links gives every session a tree structure capable of supporting future rewind or branching features without changing the storage format. Deleting a session is just deleting its file.

**Trade-offs:** Derived summaries such as total tokens, cost, and the session title currently scan the whole file instead of walking only the active branch. That keeps the code simple today, though it will need to become branch-aware if Pebble adds a UI for rewinding and branching conversations.

## Global home, folder-scoped work

**What Pebble does:** All configuration, saved connections, skills, per-model preferences, and session files live inside `~/.pebble/` (configurable via `PebbleApp(user_dir=...)` for isolated tests), while tools, `AGENTS.md`, and session lookups operate against the working directory where you launch Pebble.

**Why:** A single `uv tool install --editable .` puts `pb` on your `PATH` and lets one installation serve every repository on your machine. Credentials and skills follow you everywhere, while launching `pb` inside a project automatically resumes that project's most recent conversation and `/sessions` lets you jump across projects.

**Trade-offs:** Because global state lives outside the repo, running `pb` directly from your home directory (`$HOME`) would collide with `~/.pebble` during `@` workspace file indexing unless handled explicitly—so the file walker excludes the Pebble home directory by name.

## Manual compaction, never automatic

**What Pebble does:** When the footer's context gauge reaches 50% of the model's limit (turning amber), Pebble displays a one-time notification suggesting `/compact`. It never compacts automatically behind your back.

**Why:** Automatic mid-task summarization can silently erase exact variable names, error traces, or subtle instructions right when the agent needs them, which erodes trust. Keeping `/compact` explicit ensures you decide when to trade verbatim history for a brief. Writing the `compaction` entry only after a non-empty summary finishes keeps the process all-or-nothing, and leaves the pre-compaction history intact in the JSONL file for future rewind support.

**Trade-offs:** You must pay attention to the gauge or run `/compact` yourself (or start `/new`) before a long session overflows the model's context window.

## Startup-only skill loading

**What Pebble does:** Pebble scans `~/.pebble/skills/*/SKILL.md` once when the application mounts.

**Why:** Keeping the skill catalog static for the lifetime of a run ensures the system prompt's skill index and the `/` command palette stay consistent throughout the session, and prevents broken skill files from interrupting an active chat.

**Trade-offs:** If you create or edit a skill folder mid-session, you need to restart Pebble for the `/` palette and system prompt index to pick it up.

## No iteration cap on the tool loop

**What Pebble does:** As long as the model keeps emitting tool calls, Pebble keeps executing them and feeding results back into the next request leg.

**Why:** Complex coding tasks routinely require 10–30 sequential reads, edits, and test runs. Any arbitrary limit would interrupt legitimate work, while `Escape` is always one keypress away to stop a runaway loop cleanly.

**Trade-offs:** If a model gets stuck repeating the same failing action, the loop will continue until you press `Escape`.

## Pragmatic `bash` safety valves

**What Pebble does:** The `bash` tool defaults to a 120-second timeout, kills the entire subprocess tree on `Escape`, and caps inline results to the last 200 lines and 32,768 characters (spooling full output to an OS temp file).

**Why:**
- **Default timeout:** Even though the tool schema advertises `timeout` as optional with no default, a forgotten interactive command or hanging server would otherwise freeze the agent loop indefinitely.
- **Tail cap & spool:** Verbose test suites or builds can emit tens of thousands of lines. Keeping the last 200 lines inline preserves the failure summary while protecting the context window, and spooling the full output to a temporary log lets the model `read` earlier lines with `offset` and `limit` if needed.
- **Process-tree kill:** Simply terminating the outer shell leaves child processes (like test runners) alive and holding pipes open.

**Trade-offs:**
- The 32,768-character cap measures string characters rather than UTF-8 byte length.
- Pebble does not delete temp spool files (`pebble-bash-*.log`); it relies on the OS temp directory cleanup.
- On POSIX systems, Pebble starts commands in their own session (`start_new_session=True`) so `killpg` cleans up child processes, though any descendant that explicitly calls `setsid` to detach itself can still escape.

## Select-to-copy via OSC 52

**What Pebble does:** Drag-selecting text in the transcript copies it to the clipboard on mouse release and shows a brief top-right toast.

**Why:** Terminal TUIs often intercept mouse events for scrolling and selection, making it awkward to copy code snippets or error output. Using Textual's clipboard support (OSC 52) lets selection-copy work even over SSH sessions.

**Trade-offs:** Legacy Windows Console Host (`conhost.exe`) ignores OSC 52 sequences (though Textual's internal clipboard still updates). Inside the prompt editor itself, native `TextArea` selection behavior is preserved and does not trigger the transcript's copy-on-release toast.

## Honest telemetry over guesswork

**What Pebble does:**
- Providers without per-token pricing metadata (such as Ollama) show `—` in the footer cost cell rather than `$0.00`.
- Before a session's first reply, the context gauge shows `—` rather than `0`.
- Only when a provider exposes no context window limit anywhere does the context gauge fall back to a `500k` reference peg.

**Why:** Displaying `$0.00` for an unpriced cloud or local model implies free usage when prices are simply unknown, and a `0`-token gauge looks like data when none has been measured yet. Similarly, using a real discovered limit ensures a `16k` model shows red overload at `28k/16k` instead of deceptively calm blue against a hardcoded default.

## Intentionally scoped implementations

Several smaller subsystems deliberately avoid heavyweight dependencies or edge-case complexity until needed:

- **Minimal YAML frontmatter parser:** Skills parse `key: value` headers and indented wrapped strings with simple matching rather than bundling a full YAML library. Advanced YAML constructs (such as folded scalars) are out of scope unless a YAML parser is added later.
- **Ollama runtime `num_ctx`:** When a user has not explicitly configured `num_ctx` on an Ollama model, `/api/show` does not expose Ollama's runtime default (~4,096 tokens), so Pebble falls back to the model's trained maximum (`model_info.<arch>.context_length`).
- **Per-activation `@` file snapshot:** Opening the `@` palette refreshes the workspace file list in the background (capped at 5,000 files), but keeps that snapshot steady while the palette stays open. Files created while you are already browsing `@` appear the next time you dismiss (`Escape`) and re-open `@`.
- **Shell-style prompt history:** Walking up and down through past prompts is bash-style rather than zsh-style—if you recall an old prompt, edit it without sending, and keep walking through history, that temporary edit is discarded.
- **Tolerant spinner phrases:** If you hand-edit `~/.pebble/spinner_texts.json` into invalid JSON or empty it, Pebble leaves your file untouched and falls back to its built-in phrases rather than overwriting your edits or failing to boot.
