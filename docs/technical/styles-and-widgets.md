# Technical — Styles and Widgets

Pebble's visual presentation splits cleanly between `src/pebble/styles.tcss` (theme colors, spacing, borders, and layout constraints) and `src/pebble/widgets.py` (custom transcript, editor, and telemetry widgets).

## Visual palette and thinking indicators

Pebble uses a dark Pi-inspired color scheme anchored on `#0e1116` (`Screen`) and `#151a21` (panels, status bar, code outputs, and modal overlays), with `#2a303b` borders and three semantic accent colors: `#9ecbff` (blue), `#d29a3a` (amber), and `#f26d6d` (red).

The prompt editor (`#prompt`) visually reflects the active thinking level via its tall border:

| Effort tier | Applied CSS class | Border color | Mapped thinking levels |
|---|---|---|---|
| Off / Low / Unset | `think-0` (base style) | `#4a4e58` (neutral gray) | `None`, `False` (`off`), `"none"`, `"low"` |
| Medium | `think-1` | `#d29a3a` (amber) | `"medium"` |
| High / Custom | `think-2` | `#ff6b4a` (coral) | `True` (`on`), `"high"`, and any other non-empty level |

## Load-bearing Textual CSS patterns

Several rules in `src/pebble/styles.tcss` exist specifically to prevent subtle Textual layout bugs:

### 1. Explicit child widths inside `Horizontal` containers
In Textual, an unsized child inside a `Horizontal` container expands to consume the full width and pushes sibling widgets off-screen:
- **`#working`:** `.diamond` sets `width: 1`, and `.dim-italic` sets `width: auto` with `margin-left: 1`.
- **`#status`:** `.stats` uses `width: 1fr` to fill remaining space on the left, while `.ctx` and `.cwd` use `width: auto` so the context gauge and working directory stay pinned to the right.

### 2. Full-width docked wrapper for right alignment (`#jump-dock`)
Textual's `dock` layout ignores `align` on a leaf widget, anchoring docked leaves to `x = 0`. To right-align the **Jump to Bottom** button at the bottom of `#transcript`, `#jump` sits inside `#jump-dock` (`dock: bottom; width: 1fr; height: auto; align: right bottom`), which spans the full width and right-aligns its child.

### 3. Exact modal height budget (`#menu`)
Modal pickers (`/models`, `/sessions`) hold a 2-row tall border, 2 rows of vertical padding, a 1-row label with 1-row bottom margin (2 rows), a 3-row bordered search `Input` with 1-row bottom margin (4 rows), and an 8-row `OptionList` (`height: 8`), totaling **18 rows**. Setting `#menu { max-height: 18; }` guarantees the `OptionList`'s layout height matches its painted region—preventing overflow that previously caused `scroll_to_highlight()` to lag one row short of the visible window.

### 4. `height: auto` for `CompactionCard` (`.compaction`)
Because Textual's `Vertical` container defaults to `height: 1fr`, a card built on `Vertical` collapses to a single clipped row once `#transcript` overflows and begins scrolling. `CompactionCard` subclasses `VerticalGroup` and sets `.compaction { height: auto; margin: 1 0; }` (and resets inner `Markdown` margins to `0`) so the header and full brief always size naturally.

### 5. Top-docked notifications (`ToastRack`) and auto-sized `#palette`
- `ToastRack` is re-docked to `dock: top; align: right top;` so clipboard and status notifications appear in the top-right corner rather than covering the prompt editor at the bottom.
- `#palette` uses `height: auto; max-height: 50%;` so short command or `@` lists hug the editor without wasting half the screen, while long lists scroll cleanly.

## Custom widget catalog (`src/pebble/widgets.py`)

### Safety and text helpers
- **`plain(text)`:** Escapes every `[` as `\[` so arbitrary text—file paths, session labels, diffs, error strings, spinner phrases—can never accidentally open a Textual markup tag (even when truncated mid-bracket, where Rich's `escape()` misses unclosed pairs).
- **`diff_markup(diff)`:** Runs every line of a unified diff through `plain()`, then tints `---`/`+++`/`@@` headers gray (`#8b93a1`), `+` additions green (`#7ee787`), and `-` deletions red (`#f26d6d`).

### Transcript widgets
- **`Transcript` (`VerticalScroll`):** Holds the conversation feed and `#jump-dock`. Overrides `watch_scroll_y` to recompute `follow` from `is_vertical_scroll_end` on every scroll event and toggle `#jump-dock` visibility; `jump_to_end()` scrolls immediately and re-enables following.
- **`Banner`:** Displays the `Pebble v<__version__> — Agent-067` header and startup hint.
- **`UserMessage`:** Renders echoed prompts with a bold cyan `❯` prefix and `plain()`-escaped text.
- **`ThinkingBlock` (`Collapsible`):** Starts collapsed (toggled globally with `Ctrl+T`, expanded while actively streaming). Stores a direct reference to its inner `Static` body because `query_one(Static)` on a `Collapsible` matches `CollapsibleTitle` first.
- **`ToolCall` (`Collapsible`):** Starts collapsed (toggled globally with `Ctrl+O`). Formats its title with `plain(tool)`, arguments truncated to 60 characters (`57 + "…"`), and `(X.Xs)` duration; displays `plain(output)` plus optional `diff_markup(diff)`. Holds a direct reference to its body widget.
- **`CompactionCard` (`VerticalGroup`):** Renders the harness header (`⧗ compacted N turns — X tok in → Y tok out`) above a `Markdown` brief.

### Dock and footer widgets
- **`WorkingLine` (`Horizontal`):** Cycles `FRAMES = "◇◈◆◈"` every 120ms while visible (skipping updates when hidden), displaying `plain()`-escaped spinner phrases or live `<tool> · <detail>` labels.
- **`context_bar(used, limit)` & `StatusBar` (`Horizontal`):** Builds the 10-block context gauge (`500_000` fallback `CONTEXT_LIMIT`, `—` before first request, blue `< 50%`, amber `< 80%`, red `≥ 80%`) and formats the left telemetry cells, context gauge, and right-aligned working directory.
- **`PromptInput` (`TextArea`):** Intercepts `Enter` (submit), `Shift+Enter` (newline), priority `↑`/`↓`/`Tab` (routed to palette → history → normal cursor), and priority `Shift+Tab` (intentional no-op so `Screen`'s `focus_previous` never steals focus). Overrides `get_line()` to tint `@[\w./-]+` mentions in `bold cyan` for display only, leaving stored text plain.
