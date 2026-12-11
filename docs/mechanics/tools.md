# Mechanics — Tools

Pebble gives the model four real workspace tools: `read`, `write`, `edit`, and `bash`. Each tool is defined once as a JSON schema in `src/pebble/tools.py`, and that schema drives prompt generation, argument coercion, validation, and execution.

| Tool | Purpose | Key safeguards |
|---|---|---|
| `read` | Read UTF-8 text files with 1-indexed line numbers | Defaults to first 2,000 lines; supports `offset`/`limit`; tells model how many lines remain |
| `write` | Create or overwrite files (auto-creating parent directories) | Computes a pre-write vs. post-write unified diff for the UI card |
| `edit` | Apply targeted exact-text replacements (`edits[]`) | Every `oldText` must match **exactly once** before anything is written; produces a UI diff |
| `bash` | Run shell commands in the current working directory | Platform-matched shell, 120s default timeout, tail cap + temp spool, `Escape` tree-kill |

> [!NOTE]
> While `read`'s schema mentions image attachments, `.jpg`, `.jpeg`, `.png`, `.gif`, and `.webp` files currently return `"images are not supported yet"`.

## Forgiving coercion, strict validation

Models frequently emit slightly mistyped JSON tool arguments—quoting numbers as strings, stringifying booleans, or sending `null` for optional fields. Before rejecting a call, Pebble runs a schema-driven coercion pass followed by validation:

| Input from model | Coercion step | Validation outcome |
|---|---|---|
| `{"path": "app.py", "limit": "50"}` | `"50"` → `50` | Valid |
| `{"path": "app.py", "edits": {"oldText": "a", "newText": "b"}}` | Single object → `[{"oldText": "a", "newText": "b"}]` | Valid |
| `{"path": "app.py", "offset": null}` | `null` dropped (if optional, disappears; if required, caught as missing) | Valid |
| `{"flag": "true"}` (for a boolean property) | `"true"` → `true` | Valid |
| `{"path": "app.py", "extraKey": 123}` | Unknown keys pass through untouched | Valid |
| `{"limit": 50}` (missing required `path`) | Nothing to coerce | Returns `"path: missing"` |
| `{"path": 123}` | Cannot coerce `123` to string | Returns `"path: expected string, got number"` |

## Rejection is feedback, not a crash

If the model calls an unknown tool, sends invalid JSON, or fails schema validation, Pebble **never crashes and never prints a `✗` transport error row**. Instead, the terse error string (for example, `edits[0].oldText: not found in src/app.py`) becomes the `tool_result` sent back to the model.

Because every `tool_call` entry is paired with a `tool_result`—even on failure—the session stays protocol-valid and the model immediately sees what went wrong and retries on the next leg.

## Filesystem tools and UI-only diffs

All relative paths passed to `read`, `write`, and `edit` resolve against the current working directory (`Path.cwd()`), so `/cd` and `/sessions` switches take effect immediately.

- **`read`:** Numbers lines starting at 1 (`1: ...`). When a file exceeds `offset + limit` (default 2,000 lines), Pebble appends `(N more lines)` so the model knows to paginate with `offset` and `limit`.
- **`write`:** Reads any existing UTF-8 content beforehand, creates missing parent folders, writes the new content, and returns a terse summary (`wrote path (N lines)`).
- **`edit`:** Loads the file and applies each `{oldText, newText}` replacement sequentially in memory. If *any* `oldText` matches zero locations or more than one location, Pebble aborts without modifying the file and tells the model which edit failed.

### Why diffs stay out of the model's context

Both `write` and `edit` return a pair `(result_text, diff)` computed with `difflib.unified_diff` (or `None` if content did not change):

- **The model and session file** receive *only* `result_text` (`edited app.py (2 edits)`). Echoing an entire diff back into the next prompt leg would double token consumption right after the model already generated the new text.
- **The transcript `ToolCall` card** displays `result_text` plus the syntax-tinted diff (`+` lines in green, `-` lines in red, `@@` and file headers in gray, all bracket-escaped with `plain()`). When you press `Ctrl+O`, you see the visual diff; when you restart Pebble later, replayed cards rebuild from the recorded `result_text` without diffs.

## `bash`: platform shell, output capping, and tree-kill

Pebble tailors `bash` execution and system instructions to your OS:

- **Platform shell alignment:** On Windows (`win32`), `bash` runs `powershell -NoProfile -Command <command>`; on macOS and Linux, it runs `/bin/sh -c <command>` in its own process session (`start_new_session=True`). Pebble's system prompt uses the exact same OS check so the model uses `Get-ChildItem`/`Select-String` on Windows and `ls`/`grep`/`find` on POSIX from its very first command.
- **120-second default timeout:** Even though the tool schema describes `timeout` as optional with no default, Pebble enforces a 120-second fallback timeout (unless the model specifies a custom `timeout`) so a forgotten interactive command cannot hang the agent loop forever.
- **Output capping and spooling:** Verbose builds or test runs can easily blow past a context window. If combined `stdout` and `stderr` stay within **200 lines and 32,768 characters**, Pebble returns the output inline (or `(no output)` if empty). Past either threshold:
  1. Pebble writes the *entire* output to a temporary log file (`pebble-bash-*.log` in the OS temp directory; OS temp cleanup manages its lifetime).
  2. It keeps only the **last 200 lines**—sliced to the trailing 32,768 characters if a single line is huge—because test failures and stack traces usually land at the end.
  3. It prepends a note naming the temp file path so the model can inspect earlier lines with `read` (`offset`/`limit`) if needed.
- **Instant `Escape` cancellation:** While waiting for a command to finish, Pebble polls `proc.communicate(timeout=0.1)` in a loop and checks the response's stop event every tenth of a second. Pressing `Escape` immediately kills the **entire process tree** (`taskkill /F /T /PID` on Windows, `os.killpg(..., SIGKILL)` on POSIX), preventing background child processes from lingering or holding pipes open.

## Related pages

- [Agent Loop](agent-loop.md) — how tool calls trigger multiple streaming legs and live working-bar labels
- [Engineering Pitfalls](../pitfalls.md) — why diffs stay UI-only and how `plain()` protects tool titles with `[` brackets
