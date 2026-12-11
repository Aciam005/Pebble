# Engineering Pitfalls

Building a responsive TUI on [Textual](https://github.com/Textualize/textual) while streaming SSE chunks and running OS subprocesses comes with non-obvious traps. Several subtle bugs in Pebble's past looked harmless in code review or even passed fast unit tests, only to break during live terminal sessions.

This guide explains what breaks, why it happens, and the rules Pebble follows to prevent each issue. For the compact rule checklist, see [AGENTS.md](../AGENTS.md).

## 1. Unescaped `[` brackets in Textual markup

**What goes wrong:** Passing filenames, tool outputs, session titles, or error messages straight into a Textual widget string can crash the response worker mid-stream with a `MarkupError`, or silently corrupt styled text.

**Why it happens:** Textual parses *any* unescaped `[` as the start of a markup tag. Rich's built-in `escape()` only neutralizes complete `[tag]` pairs—if a string like `[System.Environment]` is truncated to `[System.Env` by a 57-character tool title limit, Rich leaves the opening `[` unescaped. When interpolated into `"[dim]...[/]"`, that orphan `[` swallows `[dim]` and leaves `[/]` unmatched.

**How Pebble avoids it:** Every piece of arbitrary text—user prompts, spinner phrases, tool titles, diff lines, palette rows, session titles, and error strings—passes through `plain()` (which escapes every `[` as `\[`) before entering any markup string.

## 2. Using `is_mounted` as a worker stop signal

**What goes wrong:** A modal's background worker exits immediately on its first tick during live interactive use, leaving `/models` stuck on `"gathering…"` even though headless tests pass.

**Why it happens:** Textual starts a modal's `on_mount` worker before the screen's `is_mounted` flag finishes flipping in all live scheduling timings. Checking `if not self.is_mounted: return` inside the gather loop can falsely read a brand-new modal as already closed.

**How Pebble avoids it:** Modals track an explicit `self._dismissed` boolean initialized to `False` and set to `True` in cancel and selection paths, rather than polling `is_mounted` to decide whether to abort.

## 3. Querying `Static` inside a `Collapsible`

**What goes wrong:** Streaming reasoning updates appear briefly in the header of a thinking block and then disappear as soon as the block collapses, leaving an empty body.

**Why it happens:** Textual's `Collapsible` renders its header with `CollapsibleTitle`, which is itself a `Static` subclass and comes *first* in DOM order. Calling `query_one(Static)` inside a `Collapsible` returns the title bar rather than the content widget inside it.

**How Pebble avoids it:** Composite widgets (`ThinkingBlock`, `ToolCall`, `WorkingLine`, `CompactionCard`, `Transcript`) store direct Python references to the child widgets they update instead of re-querying by generic widget type.

## 4. Naming helpers after Textual internals

**What goes wrong:** Opening `/models` crashes inside Textual's compositor with a cryptic error like `visual=None` pointing at the rendering pipeline rather than your code.

**Why it happens:** Textual's `Widget` and `Screen` classes reserve private method names such as `_render()` for the rendering pipeline. Defining a helper with the same name silently overrides Textual's internal hook.

**How Pebble avoids it:** Modal list rebuilders use collision-free names (such as `_refresh_options`) and never shadow Textual lifecycle or rendering methods.

## 5. Missing `action_` prefixes and accidental `Shift+Tab` focus hops

**What goes wrong:** A key binding is declared in `BINDINGS`, yet pressing the key silently does nothing—or pressing `Shift+Tab` unexpectedly jumps keyboard focus out of the prompt editor into the transcript.

**Why it happens:** Textual dispatches a `Binding("key", "foo", ...)` to `action_foo()`, not `foo()`. Separately, Textual's base `Screen` binds `Shift+Tab` to `focus_previous` by default; removing an old `Shift+Tab` feature binding without replacing it hands the key back to the screen.

**How Pebble avoids it:** Every binding maps to an `action_*` method, and the prompt editor explicitly keeps `Shift+Tab` bound as a priority no-op so focus remains locked on the input box.

## 6. App-level `Escape` stealing modal dismissal

**What goes wrong:** Pressing `Escape` inside `/models`, `/connect`, `/sessions`, or `/context` aborts a background stream or clears the prompt behind the dialog instead of closing the modal.

**Why it happens:** In Textual, `priority=True` bindings on the `App` execute *before* bindings on the active `ModalScreen`.

**How Pebble avoids it:** Global shortcuts like `Ctrl+Q`, `Ctrl+O`, and `Ctrl+T` are marked `priority=True`, while `Escape` on `PebbleApp` deliberately stays **non-priority** so open modal screens always catch `Escape` first.

## 7. Modal height budgets and CSS overflow

**What goes wrong:** In `/models` or `/sessions`, arrowing down a long list causes the highlight to lag one row short of the visible window, or wrapping around the bottom fails to scroll cleanly.

**Why it happens:** If a modal container's `max-height` is smaller than the actual height of its children (border + padding + label + 3-row bordered search `Input` + 8-row `OptionList`), Textual shrinks the list's layout budget while still painting rows over the modal's bottom border. The scroll-follow calculation then uses the wrong viewport height.

**How Pebble avoids it:** `#menu` sets `max-height: 18` to cover the exact sum of its children (2 border + 2 padding + 2 label + 4 bordered search input + 8 list rows = 18). Whenever scroll-follow behavior in a picker looks off, check the actual painted child heights before blaming Textual's compositor.

## 8. `Horizontal` layout traps and docked leaf alignment

**What goes wrong:** A child inside a `Horizontal` bar (like the working phrase next to the spinning diamond, or cells in the footer) is pushed invisibly off-screen even though its text attribute contains the right string. Or a docked button ignores `align: right bottom` and sticks to the left edge (`x = 0`).

**Why it happens:** Textual's default widget width fills its container, so an unsized first child in a `Horizontal` consumes 100% of the width and pushes siblings out of view. Similarly, Textual's `dock` layout ignores `align` on a leaf widget.

**How Pebble avoids it:**
- Every child of a `Horizontal` gets an explicit width (`width: 1` for the diamond, `width: auto` for its label and the footer's right-side cells, `width: 1fr` for the expanding left stats cell).
- Right-aligned docked elements (such as the **Jump to Bottom** button) sit inside a full-width docked wrapper container (`width: 1fr`, `align: right bottom`).
- UI layout tests verify rendered coordinates and widths, not just stored text.

## 9. Focus traps in palettes and pickers

**What goes wrong:** Clicking a folder heading in `/sessions`, clicking an error row in `/models`, or clicking an item in the `/` palette steals focus away from the text input, breaking type-to-filter and custom arrow-key wrapping.

**Why it happens:** Clicking a focusable `OptionList` shifts focus onto it, handing `↑`/`↓` to Textual's default `OptionList` bindings rather than the modal's or editor's custom arrow handlers.

**How Pebble avoids it:** Both the `#palette` overlay and the `OptionList` inside `/models` and `/sessions` set `can_focus = False`. Mouse clicks still select valid rows, while typing and arrow keys stay anchored on the prompt editor or modal search input.

## 10. Reshaping streamed deltas

**What goes wrong:** Words in streamed Markdown replies glue together at chunk boundaries (e.g., `"reproduceit"`), or JSON tool arguments become malformed.

**Why it happens:** Textual's `Markdown.append` concatenates chunks verbatim without inserting spaces. Stripping, trimming, or re-splitting incoming SSE tokens destroys spacing at chunk seams.

**How Pebble avoids it:** Every incoming `content`, `reasoning`, and `tool_calls[].function.arguments` delta is passed through raw and unmodified until the stream finishes.

## 11. Sending tool diffs to the model or session file

**What goes wrong:** Repeating a full unified diff back to the LLM on every `write` or `edit` wastes huge amounts of context tokens (often doubling the entire file content in the prompt).

**Why it happens:** `write` and `edit` produce diffs so humans can review changes in the transcript. Neither the model (which already sent the new content) nor the session context builder needs that diff.

**How Pebble avoids it:** Tool execution returns `(result, diff)`. Only the terse confirmation (`wrote path (N lines)`) goes into the session JSONL and the model's `tool` message, while the tinted diff lives purely in the live `ToolCall` widget.

## 12. Worker teardown hiding a newer response's working bar

**What goes wrong:** Sending a new prompt while a previous one is still winding down cancels the old worker—and the old worker's cleanup hides the working bar even though the new response just started.

**Why it happens:** An exclusive worker's `finally` block runs asynchronously as it unwinds, which can overlap with the startup of its replacement worker.

**How Pebble avoids it:** Each streaming worker holds a unique `threading.Event` token for its own `stop` signal. During teardown, a worker hides the working bar *only* if its `stop` event is still the app's active `self._stop`.

## 13. Hanging `bash` processes after `Escape`

**What goes wrong:** Pressing `Escape` cancels the Python worker, yet a long-running command like `sleep 60` or a test suite spawned via `sh -c` keeps running in the background for the full 120-second timeout.

**Why it happens:** Blocking on `proc.communicate()` ignores Python-side flags until the subprocess exits, and killing only the parent shell leaves grandchildren alive holding stdout/stderr open.

**How Pebble avoids it:** The tool executor passes the response's `stop` event into `bash`, which polls `proc.communicate(timeout=0.1)` in a loop. As soon as `stop` is set, Pebble immediately kills the entire process tree (`taskkill /F /T` on Windows, `killpg` on POSIX) so cancellation finishes within a tenth of a second.
