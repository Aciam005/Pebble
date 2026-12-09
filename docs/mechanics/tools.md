# Mechanics — tools

The agent's `read` / `write` / `edit` / `bash` live in `src/pebble/tools.py`. The JSON
schema in `TOOLS` is the single source of truth: model arguments are coerced into shape,
then validated, then executed — and a rejection is a message back to the model, never a
crash. The loop that calls them is [agent-loop.md](agent-loop.md); the stream that
delivers the calls is [streaming.md](streaming.md).

```
tool_call event → _run_tool: json.loads → coerce → validate → execute
→ (result, diff): result appended as tool_result + fed back; diff tinted on the Ctrl+O card only
bash: PowerShell on win32 / /bin/sh elsewhere → _cap (last 200 lines / 32 KB + spool) → Escape tree-kills
```

## Schema as truth, coercion before validation

`TOOLS` (`src/pebble/tools.py:49`) holds the four schemas as data. `_run_tool`
(`src/pebble/app.py:1046`) parses the call's `arguments` JSON, then `coerce`
(`tools.py:116`) fixes what's forgivable — `"50"` → `50`, `"true"` → `true`, a lone value
→ a one-item array, `null` in an optional property dropped — and `validate`
(`tools.py:142`) checks the rest against the schema, returning terse model-readable
errors (`path: missing`). Unknown keys pass; rejecting them buys nothing.

## Rejection is feedback

A validation failure becomes the tool result itself (`\n`.join of the errors), so the
model reads it and retries — `test_validation_failure_is_fed_back_not_executed` pins
that nothing executes on a failed validation. Every `tool_call` entry is always followed
by its `tool_result`, even on failure. Tool and validation errors are *content*, never a
`✗` transcript row or an exception; only transport errors are `✗` rows (see
[agent-loop.md](agent-loop.md)).

## Results and diffs — the diff is UI-only

`execute` (`tools.py:197`) returns `(result, diff)` either way — an execution error is a
terse result string, never an exception. Only the terse result reaches the session
(`tool_result`) and the model's next request (`role: "tool"` message); echoing a whole
diff back would double the turn. The diff is `difflib.unified_diff` of pre-write vs
post-write content (`_unified`, `tools.py:251`; old side read before the write,
`_read_or_empty` at `tools.py:243`; `None` when nothing changed), rendered tinted on the
Ctrl+O card — `+green` / `−red` / `@@`+headers gray via `diff_markup`
(`src/pebble/widgets.py:128`), every line through `plain()` first. It is never recorded
in the session file: replayed cards rebuild from the recorded result text, so nothing
would read a diff back.

`read` (`tools.py:222`) numbers lines and shows the first 2000 by default with
`offset`/`limit` (`(N more lines)` note when truncated); `write` (`tools.py:268`) creates
parent directories and overwrites; `edit` (`tools.py:282`) applies each `edits[]` pair
and requires every `oldText` to match exactly one non-overlapping region.

## `bash`

`_bash` (`tools.py:351`) runs PowerShell on win32, `/bin/sh -c` elsewhere, with
`start_new_session` on POSIX so the child gets its own process group. The default timeout
is 120 s (the schema promises none, but a hung command would hang the agent loop).

- **Cap and spool.** `_cap` (`tools.py:312`) keeps output verbatim while it's within
  200 lines (`BASH_INLINE_LINES`, `tools.py:308`) and ~32 KB (`BASH_INLINE_BYTES`,
  `tools.py:309`); past that the result keeps only the last 200 lines — the tail, where
  failures land — under a note naming the temp file that holds the full output and
  telling the model to `read` it back with `offset`/`limit`. One verbose command must
  not eat the context window. The byte cap counts chars, not UTF-8 bytes.
- **Escape kills it.** The response's stop event rides into `execute`; `_bash` polls it
  between 0.1 s `communicate(timeout=…)` calls and tree-kills the moment it's set —
  `taskkill /F /T` on win32, `killpg` on POSIX (`_kill_tree`, `tools.py:336`) — within a
  tick, not 120 s later. The cancelled worker discards the stopped result.
  (`test_bash_dies_when_the_stop_event_is_set` pins the timing.)

## The system prompt names the real shell

`SYSTEM_PROMPT` (`tools.py:32`) is built from the same `sys.platform` branch `_bash`
uses — PowerShell cmdlets on win32, POSIX on `/bin/sh` — so a Unix model doesn't burn its
first call on `Get-ChildItem`. `test_system_prompt_names_the_real_shell` pins it.

## Key references

- `SYSTEM_PROMPT` — `src/pebble/tools.py:32`; `TOOLS` — `tools.py:49`
- `coerce` / `validate` / `execute` — `tools.py:116` / `tools.py:142` / `tools.py:197`
- `_cap` / `_kill_tree` / `_bash` — `tools.py:312` / `tools.py:336` / `tools.py:351`
- `_run_tool` (coerce → validate → execute) — `src/pebble/app.py:1046`

Pinning tests: `test_coerce_fixes_loose_model_output`, `test_validate_reports_terse_errors`,
`test_execute_read_write_edit_bash`, `test_bash_caps_output_and_spools_the_full_text`,
`test_bash_dies_when_the_stop_event_is_set`, `test_system_prompt_names_the_real_shell`,
`test_toolcall_card_tints_the_diff`, `test_validation_failure_is_fed_back_not_executed`
(all in `tests/test_app.py`).
