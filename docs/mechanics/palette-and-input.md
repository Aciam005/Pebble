# Mechanics — palette and input

The editor (`PromptInput`, a `TextArea`, `src/pebble/widgets.py:238`) routes its keys by
context: while the palette overlay is open it owns ↑/↓/Tab; with it closed, ↑/↓ at the
editor's edge lines browse prompt history; everything else is the editor's own. The
palette logic lives in `src/pebble/app.py`.

```
typing "/cmd" → refresh_palette → command mode   typing "@tok" → file mode
↑/↓ → palette_move (wrapping)   Tab → palette_complete   Enter/click → run or complete
palette closed → ↑/↓ at edge lines → history_move   Escape → dismiss palette, draft survives
```

## Two modes, one overlay

`#palette` is a single `OptionList`; `_palette_mode` is `"command"` or `"file"`, and
`_palette_names` is the row-identity list for both. Moving the highlight
(`palette_move`, `app.py:600`), selecting (`_palette_selected`, `app.py:370`), the
`can_focus = False` click path (`on_option_list_option_selected`, `app.py:624`),
auto-sizing (`height: auto; max-height: 50%` in `styles.tcss`), and `plain()` escaping
of every row are shared untouched between the modes. The overlay itself stays
`can_focus = False`, so a click selects a row without stealing the editor's keys.

## Command mode

A bare `/command` token (`_is_command_token`, `app.py:119`) opens the palette
(`_command_palette`, `app.py:470`): every command in `COMMANDS` (`app.py:72`) plus one
`/skill:<folder>` per loaded skill, filtered by the prefix, rows rendered as
bold command + dim description through `plain()` (`_palette_row`, `app.py:380`), with
`(no match)` as a disabled row.

- ↑/↓ move the highlight, wrapping (`palette_move`, `app.py:600`) — priority bindings
  on `PromptInput` (`widgets.py:240-254`).
- Tab completes the editor with the highlighted command and puts the cursor at its end
  (`palette_complete`, `app.py:610`; `_set_prompt`, `app.py:357` — `TextArea.load_text`
  resets the cursor to (0, 0), which made typing after Tab prepend), so arguments
  append. `load_text` fires `Changed`, so the palette re-renders around the exact match.
- Enter — or a click — runs the highlighted suggestion
  (`_activate_palette_command`, `app.py:389`). Commands that take an argument
  (`_ARG_COMMANDS` = `/cd`, `/name`) are pre-filled as `"/cd "` with a trailing space
  when picked from a prefix, keeping bare `/cd` + Enter as the usage check.

## File mode — the `@` palette

An `@token` ending at the cursor switches to file mode (`refresh_palette`, `app.py:455`;
the trigger `_AT` = `(?<!\S)@([\w./-]*)$`, `app.py:87`, so an `@` inside a word — an
email — never triggers; typing only, no cursor-move watching). `_file_palette`
(`app.py:488`) filters the index by the needle, case-insensitive substring, capped at
`FILE_ROW_CAP` = 100 rows (`app.py:90`).

- The index is `workspace_files` (`app.py:93`): workspace-relative paths, forward
  slashes, `.git` / `.venv` / `node_modules` / `__pycache__` pruned
  (`FILE_SKIP_DIRS`, `app.py:89`) plus the home's own folder (a `pb` run from `$HOME`
  must not index its own state), walked with a 5000-path cap, sorted.
- **Every fresh activation re-walks**, off the loop thread (`_index_files`, `app.py:520`,
  via `asyncio.to_thread`): the palette entering file mode is the refresh signal, so
  files created after launch — by tools, another editor, a build — appear on the next
  `@` open, with `(indexing…)` / the stale rows showing until the walk lands. A walk
  re-renders only while the palette is still open; a dismissed one never resurrects on
  a background refresh. Within one activation the rows are that snapshot (a file
  created mid-typing needs one reopen — Escape, then `@`).
- The trigger's cwd comparison rebuilds the index for a new folder (`self._file_cwd !=
  Path.cwd()`), so a `/cd` or a session switch never shows a wrong-folder index.

## Completion

Tab / Enter / click on a file row calls `_complete_file` (`app.py:545`): the replaced
span covers the token's text only — the `@` stays, so the completed mention is `@path`
(a cursor parked mid-token still replaces the whole thing, `_TAIL` at `app.py:88`) —
via `TextArea.replace`, with the cursor landed right after the path. The completion's
own `Changed` is swallowed (`_palette_skip`): the inserted `@path` matches the trigger
pattern, so unswallowed it would re-open the palette and the next Enter would complete
instead of send. Any real keystroke (editing the mention re-filters, a space ends the
token) refreshes normally. Enter on `(no match)` falls through to a normal send — Enter
never blocks sending.

The mention is tinted `bold cyan` in the editor by `PromptInput.get_line`
(`widgets.py:259`, `MENTION` at `widgets.py:17`) — TextArea's render-only styling hook,
so the session records plain text.

## History

With the palette closed, `history_move` (`app.py:561`) owns ↑ only from the editor's
first line and ↓ only from its last (multiline editing keeps its keys mid-text —
`PromptInput.action_palette_up/down` fall through to the cursor actions,
`widgets.py:274-280`). It recalls prior `user` entries, newest first; the unsent draft
is stashed on the way up and restored verbatim at the bottom; the cycle wraps (↑ past
the oldest → the draft); ↓ on the live draft is a plain cursor move; a sent or
Escape-cleared editor starts the browse over. Editing a recalled prompt then walking on
discards the edit — bash behavior, not zsh per-position drafts.

## Escape

`action_abort` (`app.py:1238`): first Escape stops a streaming response; with nothing
streaming, it dismisses the palette (both modes) without clearing the editor — a
half-typed prompt is data; a second Escape clears the draft.

## Key references

- `refresh_palette` / `_command_palette` / `_file_palette` — `src/pebble/app.py:455` / `470` / `488`
- `_index_files` (re-walk) / `_complete_file` (swallowed `Changed`) — `app.py:520` / `545`
- `palette_move` / `palette_complete` / `history_move` — `app.py:600` / `610` / `561`
- `workspace_files` / `_AT` — `app.py:93` / `87`
- `PromptInput` + bindings / `get_line` mention tint — `src/pebble/widgets.py:238` / `259`

Pinning tests: `test_palette_arrows_and_tab_complete`,
`test_palette_tab_places_cursor_at_end_for_arguments`,
`test_palette_enter_runs_highlighted_and_completes_arg_commands`,
`test_palette_click_selects_without_stealing_focus`,
`test_palette_auto_sizes_and_escapes_markup_across_viewports`, `test_at_token_lists_workspace_files`,
`test_at_token_filters_completes_in_place`, `test_at_rewalks_on_each_open_so_new_files_appear`,
`test_file_index_follows_cd_and_tool_writes`, `test_escape_dismisses_the_palette_and_keeps_the_draft`,
`test_prompt_history_up_down_and_draft_restore`, `test_prompt_history_only_from_edge_lines`,
`test_workspace_files_skips_junk_sorts_and_caps` (all in `tests/test_app.py`).
