# Mechanics — Palette and Input

Pebble's multiline prompt editor adapts its keyboard behavior to what you are doing—navigating the slash-command palette, completing `@` workspace file mentions, browsing prompt history, or writing multiline code prompts.

## Key routing at a glance

| Key | Palette open (`/` or `@`) | Palette closed |
|---|---|---|
| `↑` / `↓` | Move palette selection (wrapping at ends) | Browse prompt history when on first (`↑`) or last (`↓`) line; otherwise move cursor |
| `Tab` | Complete highlighted command or `@path` in place | Standard editor behavior |
| `Enter` | Run highlighted command (or pre-fill `/cd ` / `/name `); in file mode, complete `@path` (or send normally if `(no match)`) | Send prompt or run typed command |
| `Shift+Enter` | Insert newline | Insert newline |
| `Shift+Tab` | Swallowed no-op (keeps focus in editor) | Swallowed no-op (keeps focus in editor) |
| `Escape` | Dismiss palette **without** clearing your draft | First stops an active stream; otherwise clears the editor |

Both palette modes share a single auto-sized `OptionList` overlay docked immediately above the editor. Because the overlay sets `can_focus = False`, clicking a suggestion selects it without ever pulling keyboard focus away from the prompt editor.

## Slash-command mode (`/`)

Typing a single bare `/token` with no spaces or newlines opens the palette in **command mode**, showing all built-in commands (`/cd`, `/connect`, `/context`, `/compact`, `/models`, `/sessions`, `/thinking`, `/new`, `/name`, `/help`) plus a `/skill:<name>` entry for every loaded skill:

- **Prefix filtering:** Rows filter case-insensitively by prefix as you type, showing bold command names alongside dim descriptions (all bracket-escaped with `plain()`). If nothing matches, a disabled `(no match)` row appears.
- **`Tab` completion:** Replaces the editor text with the highlighted command and places the cursor **at the end of the line** (overriding `TextArea`'s default reset to `(0, 0)`), so you can immediately type arguments such as `/cd ../other` or `/skill:review fix bug`. Because replacing the text triggers a change event, the palette narrows around the completed command.
- **`Enter` or click behavior:**
  - Most commands execute immediately.
  - Commands that expect an argument (`/cd`, `/name`) behave smartly: selecting them from a partial prefix (or clicking them) pre-fills `"/cd "` or `"/name "` with a trailing space so you can type the argument, whereas pressing `Enter` when you already typed the exact bare command (`/cd` or `/name`) runs its usage hint or current-title check.

## Workspace file mentions (`@`)

Typing `@` at the start of a line or after whitespace (for instance, `explain @src/peb`) switches the shared palette into **file mode**. An `@` embedded inside a word—such as `alice@example.com`—never triggers the file palette.

```
  You type: "inspect @app"
                       ▲ cursor here
  ┌─────────────────────────────────────────┐
  │ src/pebble/app.py                       │  ◀── dim dir + bold filename
  │ tests/test_app.py                       │
  └─────────────────────────────────────────┘
```

### How indexing stays fresh without slowing typing

- **Background walk:** Every time the palette enters file mode (a fresh `@` activation), Pebble spawns a background thread walk of `Path.cwd()` while keeping the UI responsive. First-time opens or openings right after `/cd` or a cross-folder `/sessions` switch show `(indexing…)` until the walk finishes; subsequent opens show the prior rows immediately and update in place when the fresh walk lands—unless you already dismissed the palette, in which case a background walk never pops it back open.
- **Pruned directories and caps:** The walker skips `.git`, `.venv`, `node_modules`, `__pycache__`, and Pebble's own home folder name (so running `pb` from `$HOME` does not index `~/.pebble/`). Paths are normalized to sorted POSIX relative paths capped at 5,000 indexed files, and filtering displays up to 100 case-insensitive substring matches.
- **Snapshot within an open menu:** While one `@` menu stays open, filtering runs against that snapshot; if a tool or external editor creates a file while you are mid-typing, press `Escape` and type `@` again to trigger a fresh walk.

### Completing `@path` mentions

Pressing `Tab`, `Enter` (when a matching file is highlighted), or clicking a row completes the mention in place:

1. **Preserves the `@` prefix:** Only the token text *after* `@` (including any continuation characters past the cursor if you were editing mid-token) is replaced, leaving `@path` intact and parking the cursor right after the inserted path.
2. **Swallows its own change event:** Because `@src/pebble/app.py` still matches the `@token` pattern, Pebble suppresses the synthetic `Changed` event emitted by the replacement. Otherwise the palette would immediately re-open and the *next* `Enter` would select a file instead of sending your prompt. Typing a character to refine the path or pressing `Space` restores normal palette tracking.
3. **Never blocks sending:** If file mode is showing `(no match)` and you press `Enter`, Pebble falls through and sends your prompt normally.
4. **Render-only highlighting:** The editor visually tints `@path` tokens in **bold cyan** when rendering lines on screen, while keeping the underlying text stored in the session file completely plain.

## Prompt history (`↑` / `↓`)

When the palette is closed, `↑` and `↓` browse prior `user` entries from the active session—carefully respecting multiline editing:

- **Edge-line gating:** `↑` recalls history **only when the cursor is on the first line**, and `↓` walks forward **only when the cursor is on the last line**. Inside a multiline prompt, `↑` and `↓` move your cursor between lines as normal.
- **Draft stashing:** The moment you press `↑` from a live draft, Pebble stashes your unsent text verbatim. Pressing `↓` past the newest history entry restores your exact draft.
- **Wrapping and resets:** History walks newest-first and wraps around (`↑` past the oldest entry loops back to your stashed draft), while `↓` on the live draft acts as a plain cursor move. Sending a prompt or clearing the editor resets the history position. Like bash history, if you edit a recalled prompt and navigate away without sending, that temporary edit is discarded.

## Layered `Escape`

Pressing `Escape` in the main screen peels back one layer at a time:

1. If a modal screen (`/models`, `/connect`, `/sessions`, `/thinking`, `/context`) is open, `Escape` closes the modal first.
2. Otherwise, if a response or compaction is streaming, `Escape` aborts the worker and kills any running `bash` command tree.
3. Otherwise, if the `/` or `@` palette is open, `Escape` dismisses the palette while **preserving everything you typed**.
4. Otherwise (idle and palette closed), `Escape` clears the editor and resets prompt history.

## Related pages

- [Skills](skills.md) — how `/skill:<name>` commands join the `/` palette
- [Engineering Pitfalls](../pitfalls.md) — why `can_focus = False` and `Shift+Tab` no-op bindings prevent focus theft
