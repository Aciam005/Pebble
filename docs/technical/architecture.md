# Technical — architecture

File-by-file reference for `src/pebble/`. Line numbers are against the current checkout; if a
reference has drifted, the function name is the stable handle — `grep -n "def <name>" <file>`.

Layout of the app at runtime (`PebbleApp.compose`, `app.py:180`): a `Transcript` (banner inside)
→ `#palette` (OptionList overlay) → `#working` (WorkingLine) → `#prompt` (PromptInput) →
`#status` (StatusBar).

## `src/pebble/__init__.py` (3 lines)

`__version__ = "0.1.16"` (`__init__.py:3`) — the single version source: the banner renders it
(`widgets.py:69`), `pyproject.toml` reads it via `[tool.hatch.version]`. Bump the last digit on
every feature/fix pass.

## `src/pebble/app.py` (1,256 lines) — `PebbleApp`

Module-level: `COMMANDS` (the `/` palette's static rows, `app.py:72`), `_ARG_COMMANDS`,
`_AT` / `_TAIL` (the @token trigger, `app.py:87-88`), `FILE_SKIP_DIRS` / `FILE_ROW_CAP`
(`app.py:89-90`), `workspace_files` (the @ index walk, `app.py:93`), `COMPACT_PROMPT`
(`app.py:107`), `_iter_stream` (drives the blocking generator off the loop thread,
`app.py:130`).

- **State & lifecycle** — `__init__(user_dir=None)` (`app.py:154`; `user_dir` defaults to
  `~/.pebble`, constructor-injected for tests), `on_mount` (`app.py:190`: ensure home, load
  connections/skills/spinner texts, resume-or-create the session, merge `/skill:` commands),
  `_reset_session_stats` (`app.py:225`-area), `_reset_transcript` (`app.py:235`),
  `_resume_session` (`app.py:245`), `_restore_model` / `_apply_pick`, `_replay` (`app.py:277`).
- **Transcript** — `say` (`app.py:306`) mounts a widget and scrolls only while `follow` holds;
  `_keep_bottom` (`app.py:313`).
- **Status footer** — `model_caps` (`app.py:319`), `refresh_status` (`app.py:327`),
  `_suggest_compact` (`app.py:346`).
- **Input & palette** — `submit_prompt` (`app.py:403`), `run_command` (`app.py:638`),
  `on_text_area_changed` (`app.py:442`), `refresh_palette` (`app.py:455`), `_command_palette`,
  `_file_palette` (`app.py:488`), `_index_files` (`app.py:520`), `_complete_file`
  (`app.py:545`), `history_move` (`app.py:561`), `palette_move` (`app.py:600`),
  `palette_complete` (`app.py:610`), `on_option_list_option_selected`, `_set_prompt`.
- **Commands** — `_connect_flow` (`app.py:764`), `_models_flow` (`app.py:773`),
  `_resolve_model_levels` (`app.py:791`), `_pick_reasoning_level` (`app.py:810`),
  `_thinking_flow` (`app.py:822`), `_sessions_flow` (`app.py:836`), `_switch_session`
  (`app.py:846`), `_start_compact` (`app.py:682`), `_new_session` (`app.py:691`),
  `_change_dir` (`app.py:705`), `_name_session` (`app.py:719`), `_run_skill_command`
  (`app.py:727`), `_invoke_skills` (`app.py:745`), `_context_rows` (`app.py:910`).
  Modal flows run as workers because `push_screen_wait` only works inside one; they refocus
  `#prompt` on normal return, never in `finally` (a `CancelledError` on quit unwinds when the
  DOM may be gone).
- **The agent loop** — `start_response` (`app.py:865`), `_start_worker` (`app.py:873`),
  `_respond` (`app.py:962`), `_run_tool` (`app.py:1046`), `_tool_label` (`app.py:1066`),
  `_leg_cost`, `_record_usage` (`app.py:1089`), `_say_error` (`app.py:886`),
  `_finish_worker` (`app.py:890`).
- **Compaction** — `_compact_boundary` (`app.py:1114`), `_compact_flow` (`app.py:1128`),
  `_compact_card` (`app.py:1177`).
- **Misc** — `on_text_selected` (select-to-copy, `app.py:1193`), `current_effort` /
  `thinking_display` / `effort_class` / `apply_thinking_level` (`app.py:1214-1227`),
  bindings `action_toggle_tools` / `action_toggle_thinking` / `action_abort`
  (`app.py:1230-1250`), `main()` (`app.py:1255`).

## `src/pebble/screens.py` (403 lines) — modal screens

`GATHER_TIMEOUT` (15 s per connection, `screens.py:19`), `_move_highlight` — the shared
wrapping ↑/↓ with follow-scroll, used by both long pickers (`screens.py:22`).
`ProviderModal` (`:43`) → `ConnectModal` (`:60`) → `ModelsModal` (`:94`, with
`_refresh_options` `:165` and the parallel `_gather` `:196`) → `SessionsModal` (`:242`,
`_refresh_options` `:311`) → `ReasoningModal` (`:351`) → `ContextModal` (`:386`).
All pickers: type-first search `Input` focused on mount, list `can_focus = False` so clicks
never steal the arrows, Escape dismisses.

## `src/pebble/widgets.py` (283 lines) — the transcript's pieces

`plain()` (`:21`) — the markup escape every arbitrary string passes through.
`Transcript` (`:30`, `watch_scroll_y` `:49`, `jump_to_end` `:56`) — follow + Jump to Bottom.
`Banner` (`:69`), `UserMessage` (`:80`), `WorkingLine` (`:87`, `_spin` `:103`, `set_label`
`:109`), `ThinkingBlock` (`:113`, `append` `:123`), `diff_markup` (`:128`), `ToolCall` (`:146`),
`CompactionCard` (`:166`), `CONTEXT_LIMIT` = 500k fallback peg (`:180`), `context_bar` (`:183`),
`StatusBar` (`:201`, `render_stats` `:210`), `PromptInput` (`:238`, `get_line` mention tint
`:259`, `action_submit` `:268`, palette/history key routing `:274-283`), `THINKING_LEVELS`
(`:15`), `MENTION` (`:17`).

## `src/pebble/tools.py` (391 lines) — the agent's tools

`SYSTEM_PROMPT` (`:32`, shell guidance from the same `sys.platform` branch `bash` uses),
`TOOLS` schemas (`:49`), `TOOLS_BY_NAME` (`:111`), `coerce` (`:116`), `validate` (`:142`),
`execute` (`:197`, returns `(result, diff)`), `_read` (`:222`), `_write` (`:268`), `_edit`
(`:282`), `BASH_INLINE_LINES`/`BASH_INLINE_BYTES` (200 lines / 32 KB), `_cap` (`:312`, spool to
temp file), `_kill_tree` (`:336`), `_bash` (`:351`, stop-event kill via 0.1 s `communicate`
polls).

## `src/pebble/session.py` (243 lines) — the session record

`sessions_dir` (`:27`, `--<mangled cwd>--` folders), `Session` (`:32`: `__init__` `:33` reads
the file and tolerates torn lines, `name`/`cwd`/`title` `:50-78`, `create` `:81`, `append`
`:88`, `build_context` `:103`, `move` `:107`, `last_model` `:118`, `usage_totals` `:123`,
`last_prompt_tokens` `:134`), module functions `load_latest` (`:149`), `all_sessions` (`:158`),
`path_entries` (`:174`), `session_context` (`:186`, the leaf→root → OpenAI-messages walk with
the compaction-as-new-root rule).

## `src/pebble/connections.py` (265 lines) — providers & storage

`SPINNER_TEXTS` defaults (`:22`), `PROFILES` (`:31` — data, not classes; `url` prefills the
connect form, `show` gates `/api/show`), `ensure_user_dir` (`:46`), `save_connection` (`:60`,
dedupe by URL), `load_spinner_texts` (`:81`, defaults survive any broken file), `fetch_models`
(`:100`, raw `data[]`), `model_caps` (`:114`), `show_url` (`:132`), `fetch_reasoning_levels`
(`:160`, one `/api/show` call for thinking levels + context), prefs: `load/save_model_reasoning`
(`:209/:214`), `load/save_model_caps` (`:225/:235`) — one dict entry per `api_url|model` in
`model_prefs.json`, old scalars migrate; `load/save_last_model` (`:252/:261`).

## `src/pebble/chat.py` (97 lines) — the request

`STREAM_TIMEOUT` = 300 s between bytes (`:19`), `reasoning_effort` (`:22`, remembered pick →
connection default, Ollama booleans mapped), `stream_chat` (`:32`): payload rules
(`Authorization` only with a key; `tools`/`reasoning_effort` only when sent), both reasoning
spellings, usage / `[DONE]` / keepalives, tool-call fragments accumulated per index with
arguments concatenated verbatim, complete calls emitted after the stream, `stop` checked
between bytes.

## `src/pebble/skills.py` (80 lines) — skills

`SKILL_TOKEN` (`:16`), `load_skills` (`:19`, skip rules), `_frontmatter` (`:46`, minimal YAML),
`skills_prompt` (`:70`, the title/description/path index).

## `src/pebble/styles.tcss` (180 lines)

All visuals: see [styles-and-widgets.md](styles-and-widgets.md). The two numbers that matter
when a layout misbehaves: `#menu` `max-height: 18` (border 2 + padding 2 + label 2 + 3-row
bordered Input 4 + 8-row list) and `#working .diamond { width: 1 }` / `.dim-italic { width:
auto }` (children of a `Horizontal` need explicit widths).

## `tests/test_app.py` (3,243 lines, 106 tests)

Headless `Pilot` tests; see [testing.md](testing.md). Boundaries are monkeypatched
(`pebble.app.stream_chat`, `fetch_models`, `fetch_reasoning_levels`) or faked at `urlopen` for
the SSE layer; `user_dir` is a tmp folder. Run with `uv run pytest`.

## `pyproject.toml` (33 lines)

uv project; `dependencies = ["textual>=3.0"]`, dev group `pytest` + `pytest-asyncio`
(`asyncio_mode = "auto"`); `[project.scripts]` maps both `pebble` and `pb` to
`pebble.app:main`; version is dynamic, read from `src/pebble/__init__.py` by hatchling.
