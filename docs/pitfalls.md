# What not — invariants and the bugs they prevent

`AGENTS.md` at the repo root is the authoritative invariant list ("Invariants — read
before changing anything"). This page is the scar tissue: each rule quoted verbatim,
the failure it caused, and the test that pins it. If you're about to change code, read
this first — then read `AGENTS.md` itself, which wins wherever this page drifts.

## Markup: arbitrary text goes through `plain()`

> "Textual parses ANY unescaped `[` as a tag start — rich's `escape()` only neutralizes
> complete `[tag]` pairs, and a `[System.Environment]` cut in half by the `ToolCall`
> title's 57-char limit once swallowed the title's `[dim]` and orphaned its `[/]`
> (`MarkupError` killed the response worker mid-stream)."

Rule: every arbitrary string passes through `plain()` (`src/pebble/widgets.py:21`,
escapes every bracket) before any markup string — footer cells, palette rows, tool
titles, diff lines, error rows, notifications.
Pinned by `test_plain_escapes_every_bracket_for_textual_markup` and
`test_toolcall_title_survives_a_truncated_bracket_pair` (`tests/test_app.py:1181`, `:1148`).

## Workers: never `is_mounted` as a stop signal

> "the flag lags the mount, so a worker's first tick can read a just-opened modal as
> already gone — this hung `/models` live while every headless test passed. Use an
> explicit dismissal flag; `test_gather_survives_the_mount_race` is the regression test."

`ModelsModal` uses `self._dismissed` (`src/pebble/screens.py:113`).

## `Collapsible` children: hold direct references

> "`CollapsibleTitle` is itself a `Static` subclass and first in the DOM, so
> `query_one(Static)` returned it — reasoning streamed into the title and was wiped on
> collapse, leaving every block's body empty. Hold a direct reference to any widget you
> update (`ThinkingBlock._body`); `test_prompt_streams_reasoning_reply_and_usage`
> asserts the rendered body, not just the attribute."

Same pattern in `ToolCall`, `WorkingLine`, `CompactionCard`, `Transcript`
(`src/pebble/widgets.py`).

## Bindings dispatch to `action_<name>` methods

> "a binding dispatches to the method named `action_<name>` — a plain method of the same
> name silently never runs."

And **Shift+Tab stays deliberately dead**: Textual's `Screen` binds it to
`focus_previous`, so deleting the old cycle binding alone would hand the key to that
default and pull focus off the editor into the transcript. The no-op binding on
`PromptInput` (`src/pebble/widgets.py:251-256`) exists to swallow it.
Pinned by `test_shift_tab_is_a_noop_after_a_model_pick` (`tests/test_app.py:774`).

## Modal Escape: the app-level `escape` binding stays non-priority

> "the app-level `escape` binding must stay **non-priority** — app priority bindings run
> before screen bindings and would swallow the modals' Escape-to-close."

`PebbleApp.BINDINGS` keeps `escape` non-priority (`src/pebble/app.py:145-152`); the
modal screens bind their own Escape (`src/pebble/screens.py`).

## A modal menu must fit its own children

> "`#menu`'s `max-height` covers its real content — border 2 + padding 2 + label+margin
> 2 + the **3-row** bordered search `Input` (+margin) 4 + the 8-row list = 18. At 16 the
> menu clamped: the list's layout budget shrank while its painted region spilled over the
> menu's padding and border, so the scroll-follow window counted rows the user couldn't
> cleanly see — the highlight looked one row short of the window."

`max-height: 18` in `src/pebble/styles.tcss:122`. When a picker's window math
misbehaves, measure the painted regions first — CSS overflow beats compositor theories.
Pinned by `test_the_modal_fits_its_own_list` (`tests/test_app.py:686`).

## The palette owns ↑/↓/Tab while it is open

> "they are priority bindings on `PromptInput`; the palette visible → move its highlight
> (wrapping) / complete the editor with the selected command and put the cursor at the
> end (`_set_prompt`, so arguments append instead of prepending; `load_text` fires
> `Changed`, so the palette re-renders around the exact match); `Enter` executes the
> highlighted suggestion (or pre-fills `"/cd "` when `/cd` is selected from a prefix,
> keeping bare `"/cd"` + `Enter` as the usage check), clicking a row selects via
> `OptionSelected` without stealing focus (`can_focus = False`), `#palette` auto-sizes
> (`height: auto; max-height: 50%`), every row escapes command and description with
> `plain()`, and `(no match)` is disabled; palette closed → keys delegate to `TextArea`'s
> own cursor actions, so the editor never loses its keys."

Pinned by `test_palette_arrows_and_tab_complete`,
`test_palette_click_selects_without_stealing_focus` (`tests/test_app.py:2019`, `:2129`).
The same `can_focus = False` trick keeps a non-picking click in the `/models` /
`/sessions` lists from stealing the arrows from the search Input — pinned by
`test_a_click_that_picks_nothing_keeps_the_arrows_on_the_search` (`tests/test_app.py:656`).

## Verbatim deltas

> "stream chunks go into `Markdown.append` / `ThinkingBlock.append` exactly as the API
> sent them, never re-split — `Markdown.append` concatenates raw, so reshaping chunks is
> how words once glued together at seams ("reproduceit")."

> "streamed `delta.tool_calls` fragments concatenate raw (same rule as content deltas —
> reshaping is how words once glued at seams) and calls are emitted complete after the
> stream"

`src/pebble/chat.py:80-96`; pinned by
`test_stream_chat_accumulates_tool_call_fragments_per_index` and
`test_prompt_streams_reasoning_reply_and_usage` (`tests/test_app.py:3005`, `:86`).

## Tool diffs are for the human, not the model

> "`execute` returns `(result, diff)` and only the terse result reaches the session and
> the `tool` role — echoing a diff back would double the turn (a whole new file's
> content, again)."

> "It is never recorded in the session file: replayed cards rebuild from the recorded
> result text, so nothing would read it back."

`src/pebble/tools.py:197`; pinned by `test_toolcall_card_tints_the_diff`
(`tests/test_app.py:1162`).

## Escape kills the running command

> "`execute` takes the response's stop event and `_bash` polls it between 0.1 s
> `communicate(timeout=…)` calls, tree-killing the moment it's set — `taskkill /F /T` on
> win32, `killpg` against the child's own session on POSIX (hence `start_new_session` in
> the `Popen`). The cancelled worker discards the stopped result; the point is the
> subprocess dies in a tick, not 120 s later."

`src/pebble/tools.py:336`, `:351`; pinned by `test_bash_dies_when_the_stop_event_is_set`
(`tests/test_app.py:1029`).

## Never name a widget/screen method after a Textual internal

> "the compositor calls `Widget._render()` itself — a filter helper by that name on
> `ModelsModal` made every `/models` open die with `visual=None`, and the crash pointed
> at the wrong place (the render pipeline, not the helper)."

Hence `_refresh_options` (`src/pebble/screens.py:165`, same in `SessionsModal`).
Pinned by `test_models_search_filters_as_you_type` (`tests/test_app.py:2833`).

## Layout: `Horizontal` children need explicit widths; pin rendered regions

> "Textual's base widget fills the container, so the first child pushes the rest
> off-screen — the old `ThinkingLine`'s `LoadingIndicator` (`width: 100%`) silently hid
> its "thinking…" label, and the working bar's diamond did the same to its phrase while
> every stored-content assert stayed green. `#working .diamond` is `width: 1`, its label
> `width: auto` (`#status` pins its cells the same way); and pin the RENDERED region,
> never just the stored content — the working-bar test asserts the label sits beside the
> diamond, sized to its phrase."

`src/pebble/styles.tcss:50`, `:56`; pinned by
`test_working_bar_shows_a_phrase_and_hides_when_done` (`tests/test_app.py:226`).

## The working bar's hide-only-if-its-own-stop rule

> "`_respond`'s `finally` hides it **only when its stop event is still `self._stop`** —
> a replaced response's cancelled worker must not hide its successor's bar."

`_finish_worker` (`src/pebble/app.py:890`); pinned by
`test_tool_calls_execute_and_feed_back` and `test_footer_updates_between_agent_legs`
(`tests/test_app.py:1191`, `:1965`).

## More invariants live in `AGENTS.md`

Coercion-before-validation (rejection is feedback), compaction all-or-nothing and the
protocol-safe boundary, the context assembled per request, `/cd` moving the work and
the record, the last-model pick outliving the process, the transcript follow /
Jump-to-Bottom behavior, select-to-copy, the top-docked toast rack, and the version-bump
rule — all quoted with their rationales in `AGENTS.md` → "Invariants". Where this page
and `AGENTS.md` ever differ, `AGENTS.md` wins and this page gets fixed.
