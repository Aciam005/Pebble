"""Custom widgets: the pieces of the Pi-style transcript and editor."""

from __future__ import annotations

import re

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, VerticalGroup, VerticalScroll
from textual.widgets import Button, Collapsible, Markdown, Static, TextArea

from . import __version__

THINKING_LEVELS = ("none", "medium", "high")  # generic fallback when a model's levels are unknown

MENTION = re.compile(r"(?<!\S)@[\w./-]+")  # an @mention run — tinted in the editor
MENTION_STYLE = "bold cyan"


def plain(text: str) -> str:
    """Arbitrary text made inert for Textual markup: every bracket escaped.
    Textual treats ANY unescaped '[' as a tag start — rich's escape() only
    neutralizes complete '[tag]' pairs, and a pair truncated mid-way (a
    '[System.Environment]' cut by the 57-char title limit) once swallowed the
    '[dim]' of a ToolCall title and orphaned its '[/]' -> MarkupError."""
    return text.replace("[", "\\[")


class Transcript(VerticalScroll):
    """The scrolling transcript. It follows new content while `follow` holds;
    any scroll that lands short of the end stops the following and shows the
    Jump to Bottom button — `jump_to_end` lands back at the end and follows."""

    def __init__(self) -> None:
        super().__init__(id="transcript")
        self.follow = True
        # direct references, held from construction: the scroll watcher can run
        # before on_mount, and query_one would be needless anyway
        self._jump = Button("Jump to Bottom", id="jump")
        # dock placement ignores `align` — a docked leaf always lands at x=0.
        # The button rides a full-width docked wrapper whose align right-places
        # it, the same trick Textual's toast rack uses for top-right toasts.
        self._dock = Container(self._jump, id="jump-dock")

    def compose(self) -> ComposeResult:
        yield self._dock  # styles.tcss docks it bottom, display: none

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)  # the scrollbar position must follow
        # position-based: wheel, scrollbar drag, keys — every path lands here,
        # and a programmatic scroll is indistinguishable (how tests drive it)
        self.follow = self.is_vertical_scroll_end
        self._dock.display = not self.follow

    def jump_to_end(self) -> None:
        """The bottom of the transcript, following again — the button's
        press action and the reset a fresh session starts from."""
        self.scroll_end(animate=False)  # deferred past the next refresh, to
        # the true bottom (scroll_end computes max_scroll_y after layout)
        self.follow = True
        self._dock.display = False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button is self._jump:
            self.jump_to_end()


class Banner(Static):
    """Startup header, Pi-style: version and hint."""

    def __init__(self) -> None:
        super().__init__(
            f"[b]Pebble[/] [dim]v{__version__} — Agent-067[/]\n"
            "[dim]type a prompt, or / for commands — enter to send[/]",
            classes="banner",
        )


class UserMessage(Static):
    """A echoed user prompt."""

    def __init__(self, text: str) -> None:
        super().__init__(f"[b cyan]❯[/] {plain(text)}", classes="user")


class WorkingLine(Horizontal):
    """The '◆ Cogitating…' bar above the editor, shown while the model works."""

    FRAMES = "◇◈◆◈"  # a diamond, filling and emptying

    def __init__(self, id: str | None = None) -> None:
        # direct references: query_one(Static) is ambiguous when a container
        # holds several — hold the child you update
        self._frame = 0
        self._diamond = Static(self.FRAMES[0], classes="diamond")
        self._label = Static("", classes="dim-italic")
        super().__init__(self._diamond, self._label, id=id)

    def on_mount(self) -> None:
        self.set_interval(0.12, self._spin)

    def _spin(self) -> None:
        if not self.display:
            return  # idle: the interval ticks, nothing re-renders
        self._frame = (self._frame + 1) % len(self.FRAMES)
        self._diamond.update(self.FRAMES[self._frame])

    def set_label(self, text: str) -> None:
        self._label.update(plain(text))  # the file is user-editable — brackets stay inert


class ThinkingBlock(Collapsible):
    """A reasoning block, hidden by default (Ctrl+T toggles all)."""

    def __init__(self, text: str = "") -> None:
        # direct reference: query_one(Static) is ambiguous here, CollapsibleTitle
        # is also a Static (and wins the query) — the reasoning ended up in the title
        self._body = Static(plain(text), classes="dim-italic")
        super().__init__(self._body, title="thinking", collapsed=True, classes="thinking")
        self._text = text

    def append(self, text: str) -> None:
        self._text += text
        self._body.update(plain(self._text))


def diff_markup(diff: str) -> str:
    """A unified diff tinted for the ToolCall body: + green, - red, @@/file
    headers gray. Every line goes through plain() first — brackets in code
    must never reach the markup parser raw."""
    tinted = []
    for line in diff.splitlines():
        text = plain(line)
        if line.startswith(("---", "+++", "@@")):
            tinted.append(f"[#8b93a1]{text}[/]")
        elif line.startswith("+"):
            tinted.append(f"[#7ee787]{text}[/]")
        elif line.startswith("-"):
            tinted.append(f"[#f26d6d]{text}[/]")
        else:
            tinted.append(text)
    return "\n".join(tinted)


class ToolCall(Collapsible):
    """A tool call with its output, collapsed by default (Ctrl+O toggles all).
    edit/write also carry the applied unified diff — tinted, UI-only."""

    def __init__(
        self, tool: str, args: str, output: str, seconds: float, diff: str | None = None
    ) -> None:
        shown = args if len(args) <= 60 else args[:57] + "…"
        body = plain(output) + ("\n" + diff_markup(diff) if diff else "")
        # direct reference: query_one(Static) is ambiguous here, CollapsibleTitle
        # is also a Static (and wins the query) — hold the body you assert on
        self._body = Static(body, classes="tool-output")
        super().__init__(
            self._body,
            title=f"{plain(tool)}  {plain(shown)}  [dim]({seconds:.1f}s)[/]",
            collapsed=True,
            classes="tool",
        )


class CompactionCard(VerticalGroup):
    """/compact's result: a harness header — compacted turns, tokens in and
    out, never the model's words — above the brief rendered like any reply.
    VerticalGroup (height: auto) keeps the card from collapsing to 1 row
    and clipping _body once #transcript overflows."""

    def __init__(self, header: str, summary: str) -> None:
        # direct references: query_one(Static) is ambiguous when a container
        # holds several — hold the child you assert on
        self._head = Static(header, classes="compact-head")
        self._body = Markdown(summary)
        super().__init__(self._head, self._body, classes="compaction")


CONTEXT_LIMIT = 500_000  # the fallback peg — a model's discovered limit (model_prefs) wins


def context_bar(used: int | None, limit: int = CONTEXT_LIMIT) -> str:
    """The footer's context gauge: the last request's tokens against the
    model's limit (the 500k peg when the provider exposes none) — blue under
    half, amber under 80%, red past it, so the bar itself says when to /new.
    None = no request served yet."""
    if used is None:
        return "ctx [░░░░░░░░░░] [dim]—[/]"
    cells = round(min(used, limit) / limit * 10)
    color = (
        "#f26d6d" if used >= limit * 0.8
        else "#d29a3a" if used >= limit * 0.5
        else "#9ecbff"
    )
    count = f"{used // 1000}k" if used >= 1000 else str(used)
    cap = f"{limit // 1000}k" if limit >= 1000 else str(limit)
    return f"ctx [{color}]{'█' * cells}[/][dim]{'░' * (10 - cells)}[/] {count}/{cap}"


class StatusBar(Horizontal):
    """Footer: session, model, usage on the left — the context gauge and
    the working directory pinned to the right corner."""

    def compose(self) -> ComposeResult:
        yield Static(classes="stats")
        yield Static(classes="ctx")
        yield Static(classes="cwd")

    def render_stats(
        self,
        cwd: str,
        session: str,
        model: str,
        thinking: str,
        tokens_in: int,
        tokens_out: int,
        tok_s: float | None,
        ctx_tokens: int | None,
        cost_usd: float | None = None,
        ctx_limit: int = CONTEXT_LIMIT,
    ) -> None:
        speed = "—" if tok_s is None else f"{tok_s:.1f}"
        cost = "—" if cost_usd is None else f"${cost_usd:,.2f}"
        self.last_stats = (
            # the session cell carries arbitrary text (a /name label, a first
            # prompt) — plain() keeps its brackets from eating the markup
            f"[b]{plain(session)}[/]  [dim]•[/]  "
            f"{plain(model)}  [dim]•[/]  ↑[b]{tokens_in:,}[/] ↓[b]{tokens_out:,}[/] tok"
            f"  [dim]•[/]  [b]{speed}[/] tok/s  [dim]•[/]  {cost}  [dim]•[/]  "
            f"thinking: [b]{thinking}[/]"
        )
        self.query_one(".stats", Static).update(self.last_stats)
        self.query_one(".ctx", Static).update(context_bar(ctx_tokens, ctx_limit))
        self.query_one(".cwd", Static).update(f"[dim]{plain(cwd)}[/]")


class PromptInput(TextArea):
    """Pi-style editor: Enter sends, Shift+Enter inserts a newline. Up/Down/Tab
    belong to the command palette while it's open; with it closed, ↑/↓ at the
    first/last line browse prompt history; every other key is the editor's.
    @mentions render tinted — the @ and its path, styled by the render path
    only (the session records the plain text)."""

    BINDINGS = [
        Binding("enter", "submit", "Send", priority=True, show=False),
        Binding("shift+enter", "newline", "New line", priority=True, show=False),
        Binding("up", "palette_up", show=False, priority=True),
        Binding("down", "palette_down", show=False, priority=True),
        Binding("tab", "palette_tab", show=False, priority=True),
        # a dead binding, not decoration: Textual's Screen binds shift+tab to
        # focus_previous — without this the editor would lose focus to the transcript
        Binding("shift+tab", "noop", show=False, priority=True),
    ]

    def action_noop(self) -> None:
        pass

    def get_line(self, line_index: int) -> Text:
        """The render path's line, @mentions tinted — TextArea's documented
        styling hook (stylize the returned Text, a fresh copy each call).
        Styles never reach the session: only .plain is recorded."""
        line = super().get_line(line_index)
        for m in MENTION.finditer(line.plain):
            line.stylize(MENTION_STYLE, m.start(), m.end())
        return line

    async def action_submit(self) -> None:
        await self.app.submit_prompt()

    def action_newline(self) -> None:
        self.insert("\n")

    def action_palette_up(self) -> None:
        if not self.app.palette_move(-1) and not self.app.history_move(-1):
            self.action_cursor_up()

    def action_palette_down(self) -> None:
        if not self.app.palette_move(1) and not self.app.history_move(1):
            self.action_cursor_down()

    def action_palette_tab(self) -> None:
        self.app.palette_complete()
