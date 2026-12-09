# Technical — providers, connections, and discovered caps

Profiles are data; caps are discovered once, cached forever, read at render time.
Implementation: `src/pebble/connections.py`; the flows in `src/pebble/app.py`
(`_connect_flow`, `_models_flow`, `_resolve_model_levels`, `_thinking_flow`) and
`src/pebble/screens.py` (`ProviderModal`, `ConnectModal`, `ModelsModal`, `ReasoningModal`).

## `PROFILES` — adding a provider is one entry

`PROFILES` (`src/pebble/connections.py:31`) maps a profile key to its flags; no
per-provider classes or branches anywhere:

- `label` — the `/connect` provider menu row (`ProviderModal`, `screens.py:43`);
- `url` — prefills the credentials form (`ConnectModal`, `screens.py:60`), stays
  editable;
- `show` — gates the per-model `/api/show` thinking menu
  (`_resolve_model_levels`, `src/pebble/app.py:791`).

`custom` has neither; `ollama` prefills `https://ollama.com/v1` and sets `show: True`.
A new provider (Opencode GO, …) is a new entry. Connections saved before profiles keep
working — a missing `profile` key reads as `custom` (`app.py:797`).

## The `/models` gather — every connection in parallel

`ModelsModal._gather` (`src/pebble/screens.py:196`) creates one task per connection and
consumes `asyncio.as_completed`, each fetch wrapped in `asyncio.wait_for(...,
timeout=GATHER_TIMEOUT)` (`GATHER_TIMEOUT` = 15 s, `screens.py:19`). Rows land in
completion order via `_refresh_options` (`screens.py:165`) — a hung endpoint never
freezes the healthy ones; its failure becomes a disabled `✗` error row (shown only
unfiltered). A filter typed mid-gather re-applies to every landing.

`_refresh_options` remembers the highlighted `(model, conn)` before the rebuild and
restores it when it survives — a landing only appends rows and must not yank a browsing
user back to the top (`clear_options()` zeroes scroll and highlight); only a rebuild
that drops the row (a filter) starts at the top.

`fetch_models` (`connections.py:100`) is `GET {base}/models` returning the raw `data[]`
entries — `Authorization` only when a key exists. Blocking; always run in a worker.

## Arrow behavior — `_move_highlight`, shared with `/sessions`

`_move_highlight` (`screens.py:22`): one enabled row per press, wrapping around the ends
(deliberate — the old "wrap flings me to the bottom" complaint was really the
follow-scroll dying on a menu that didn't fit its own list), and every press re-scrolls
to the highlight (`scroll_to_highlight`), so the view can never drift off it. The search
`Input` is focused on mount (typing filters immediately, no click); ↑/↓ are screen
bindings routed to the list; Enter on the Input picks the highlighted row
(`ModelsModal._pick`, `screens.py:155`). The list is `can_focus = False` — a click that
picks nothing (an error row, a folder heading) never steals the arrows from the search.

## Caps extraction — `model_caps`

`model_caps` (`connections.py:114`) reads a `/models` `data[]` entry wherever the
provider put them: `context_length` / `max_model_len` → `contextLength` (positive int
only); `pricing.prompt` / `pricing.completion` → `promptPrice` / `completionPrice`
(numeric only). A bare `{"id": …}` entry yields `{}` — unknown stays unknown.
`CAP_KEYS` (`connections.py:111`) is the shared key list.

## Ollama `/api/show` — one call, thinking + context

`fetch_reasoning_levels` (`connections.py:160`) posts `{"model": …}` to
`{origin}/api/show` (`show_url`, `connections.py:132` — derived from the OpenAI-compat
base, works for ollama.com and localhost alike) and returns only real metadata:
`{"values", "default"}` when `thinking.values` is present and not `[false]`, plus
`contextLength` from `_show_context_length` (`connections.py:139`) — the `num_ctx` the
user set (dict `parameters` or the raw `PARAMETER` string), else the trained max
(`model_info["<arch>.context_length"]`). A context-only payload (`{}`, no `values`)
opens no thinking menu but still caches its limit. A failed, empty, or `values:
[false]` show must never block or undo a model pick — the model stays selected, no menu
(`test_model_without_thinking_metadata_skips_the_menu`).

## Caching — at pick time, forever

Everything merges into the model's `model_prefs.json` entry (one dict per
`"<api_url>|<model>"`, shared with the thinking pick — see
[home-layout.md](home-layout.md)): the gather's `data[]` caps ride the pick to the app
and are saved in `_models_flow` (`src/pebble/app.py:773`, `save_model_caps` at
`connections.py:235`); the show payload's context lands in `_resolve_model_levels`
(`app.py:791`). `refresh_status` (`app.py:327`) reads the cache each render — no
network round-trip; a stale cache only refreshes on the next pick. The thinking-level
menu (`ReasoningModal`, `screens.py:351`; `/thinking` reuses it, `_thinking_flow` at
`app.py:822`, generic `THINKING_LEVELS` = none/medium/high from
`src/pebble/widgets.py:15` when the model exposes none) remembers a pick per model
(`save_model_reasoning`, `connections.py:214`), recorded as a record-only `thinking`
entry in the session.

## Key references

- `PROFILES` — `src/pebble/connections.py:31` · `fetch_models` — `:100` · `model_caps` — `:114`
- `show_url` / `_show_context_length` / `fetch_reasoning_levels` — `connections.py:132` / `:139` / `:160`
- `GATHER_TIMEOUT` / `_move_highlight` — `src/pebble/screens.py:19` / `:22`
- `ModelsModal` (`_gather`, `_refresh_options`) — `screens.py:94` / `:196` / `:165`
- `_models_flow` / `_resolve_model_levels` / `_thinking_flow` — `src/pebble/app.py:773` / `791` / `822`

Pinning tests: `test_gather_runs_connections_in_parallel`,
`test_gather_survives_the_mount_race`, `test_a_landing_mid_browse_keeps_the_highlighted_row`,
`test_arrows_wrap_and_the_window_follows`, `test_a_click_that_picks_nothing_keeps_the_arrows_on_the_search`,
`test_models_search_filters_as_you_type`, `test_the_modal_fits_its_own_list`,
`test_ollama_pick_opens_the_thinking_menu_and_remembers_the_level`,
`test_model_without_thinking_metadata_skips_the_menu`,
`test_ollama_pick_caches_the_show_context_length`, `test_thinking_command_falls_back_to_generic_levels`,
`test_fetch_models_lists_ids_and_derives_the_show_url`, `test_model_caps_reads_the_provider_spellings`,
`test_fetch_reasoning_levels_reads_only_real_metadata`, `test_show_payload_context_length_prefers_num_ctx`
(all in `tests/test_app.py`).
