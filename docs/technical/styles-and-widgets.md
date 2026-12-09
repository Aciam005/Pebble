# Technical — styles and widgets

All visuals in `src/pebble/styles.tcss` (180 lines); the widgets in
`src/pebble/widgets.py` (283 lines). High-level behavior of each widget lives in the
matching `../mechanics/` page.

## `styles.tcss` tour

- **Palette**: dark background `#0e1116` (`Screen`), panels `#151a21`, borders
  `#2a303b`, accents `#9ecbff` (blue), `#d29a3a` (amber), `#f26d6d` (red).
- **Editor border = thinking level**: `#prompt` border `#4a4e58`, plus `.think-1`
  amber / `.think-2` hot (`styles.tcss:140-152`; classes set by `apply_thinking_level`,
  `src/pebble/app.py:1222`).
- **Working bar**: `#working` one row, hidden by default; `#working .diamond`
  `width: 1` (line 50) and its label `width: auto` (line 56) — children of a
  `Horizontal` need explicit widths or the base widget fills the container and pushes
  the sibling off-screen.
- **Toast rack docks top**: Textual's default docks bottom over the editor; one rule
  re-docks it — `ToastRack { dock: top; align: right top; … }` (lines 175-179), so
  every notification lands top-right.
- **`#jump-dock`**: the Jump to Bottom button rides a full-width docked wrapper
  (`dock: bottom; align: right bottom; width: 1fr`, lines 16-21) because dock
  placement ignores `align` on a leaf — a docked leaf always lands at x=0.
- **`#menu` `max-height: 18`** (line 122): border 2 + padding 2 + label+margin 2 +
  the 3-row bordered search `Input` (+margin) 4 + the 8-row list (`#menu OptionList
  { height: 8 }`) = 18. At 16 the clamped list painted over the menu's border and the
  scroll-follow window fell one row short of the visible rows.
- **`#palette`**: `height: auto; max-height: 50%` (lines 105-106), `can_focus = False`,
  rows escaped via `plain()`, `(no match)` disabled.
- **`.compaction`**: `height: auto` (line 93) — `Vertical`'s default `1fr` collapses to
  one row in a full `#transcript` and clips the Markdown brief.

## Widget inventory (`src/pebble/widgets.py`)

| widget | line | role | invariant |
|---|---|---|---|
| `plain()` | 21 | markup escape — every bracket escaped | arbitrary text always passes through it first |
| `Transcript` | 30 | the scrolling feed | `follow` recomputed from scroll position on every scroll (`watch_scroll_y`, `:49`); Jump to Bottom docked bottom-right; `jump_to_end` (`:56`) resumes following; `_reset_transcript` filters the `#jump-dock` out when clearing |
| `Banner` | 69 | startup header | renders `__version__` from `src/pebble/__init__.py:3` |
| `UserMessage` | 80 | echoed prompt | text through `plain()` |
| `WorkingLine` | 87 | the `◆ phrase` bar | one persistent widget owned by the current response; holds `_diamond`/`_label` directly; interval ticks but skips re-rendering while hidden |
| `ThinkingBlock` | 113 | reasoning, collapsed by default | holds `_body` directly — `query_one(Static)` inside a `Collapsible` matches the title first (see [../pitfalls.md](../pitfalls.md)); Ctrl+T toggles all |
| `diff_markup` | 128 | tints a unified diff | `+` green / `−` red / `@@`+headers gray, every line through `plain()` |
| `ToolCall` | 146 | a tool call + output card, collapsed | Ctrl+O toggles all; title is the tool + args truncated at 57 chars + `(Xs)`; edit/write diffs tinted via `diff_markup`, UI-only |
| `CompactionCard` | 166 | `/compact`'s marker | `VerticalGroup`, `height: auto`; harness header above a `Markdown` brief |
| `CONTEXT_LIMIT` / `context_bar` | 180 / 183 | the footer gauge | 500k peg only when the provider exposes no limit; blue < 50% / amber < 80% / red past; `—` when no request served yet |
| `StatusBar` | 201 | the footer | `render_stats` (`:210`); stats left, gauge + cwd right; session cell through `plain()`; cost `—` when unpriced |
| `PromptInput` | 238 | the editor (`TextArea`) | priority bindings own ↑/↓/Tab while the palette is open; Shift+Tab is a deliberate no-op; `get_line` (`:259`) tints `@` mentions `bold cyan` (`MENTION`, `:17`) — render-only, the session records plain text |
| `THINKING_LEVELS` | 15 | `("none", "medium", "high")` | generic fallback when a model's levels are unknown |

## Rules that bite

- Children of a `Horizontal` need explicit widths (the base widget fills the
  container) — see the working bar and `#status .ctx`/`.cwd` (`width: auto`, lines
  164-168).
- Dock placement ignores `align` on a leaf — use a full-width docked wrapper
  (`#jump-dock`).
- Pin the **rendered region**, never just the stored content, when a layout is at
  stake.
- Never name a widget/screen method after a Textual internal (`_render`) — the
  compositor calls it (see [../pitfalls.md](../pitfalls.md)).

Pinning tests: `test_working_bar_shows_a_phrase_and_hides_when_done`,
`test_transcript_follows_and_jump_button`, `test_banner_shows_the_package_version`,
`test_toolcall_card_tints_the_diff`, `test_toolcall_title_survives_a_truncated_bracket_pair`,
`test_plain_escapes_every_bracket_for_textual_markup`, `test_palette_auto_sizes_and_escapes_markup_across_viewports`,
`test_the_modal_fits_its_own_list`, `test_toasts_land_top_right`,
`test_context_bar_fills_and_warns_by_load` (all in `tests/test_app.py`).
