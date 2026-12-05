"""Custom widgets: the pieces of the Pi-style transcript and editor."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Collapsible, Static, TextArea

THINKING_LEVELS = ("none", "medium", "high")  # generic fallback when a model's levels are unknown


def plain(text: str) -> str:
    """Arbitrary text made inert for Textual markup: every bracket escaped.
    Textual treats ANY unescaped '[' as a tag start — rich's escape() only
    neutralizes complete '[tag]' pairs, and a pair truncated mid-way (a
    '[System.Environment]' cut by the 57-char title limit) once swallowed the
    '[dim]' of a ToolCall title and orphaned its '[/]' -> MarkupError."""
    return text.replace("[", "\\[")


class Banner(Static):
    """Startup header, Pi-style: version and hint."""

    def __init__(self) -> None:
        super().__init__(
            "[b]Pebble[/] [dim]v0.1.0 — Agent-067[/]\n"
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


CONTEXT_LIMIT = 500_000  # shortcut: pegged for all models — per-model limits when providers expose them


def context_bar(used: int | None) -> str:
    """The footer's context gauge: the last request's tokens against the
    peg — blue under half, amber under 80%, red past it, so the bar
    itself says when to /new. None = no request served yet."""
    if used is None:
        return "ctx [░░░░░░░░░░] [dim]—[/]"
    cells = round(min(used, CONTEXT_LIMIT) / CONTEXT_LIMIT * 10)
    color = (
        "#f26d6d" if used >= CONTEXT_LIMIT * 0.8
        else "#d29a3a" if used >= CONTEXT_LIMIT * 0.5
        else "#9ecbff"
    )
    count = f"{used // 1000}k" if used >= 1000 else str(used)
    return f"ctx [{color}]{'█' * cells}[/][dim]{'░' * (10 - cells)}[/] {count}/500k"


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
    ) -> None:
        speed = "—" if tok_s is None else f"{tok_s:.1f}"
        self.last_stats = (  # shortcut: $0.00 until a provider exposes prices by API
            f"[b]{session}[/]  [dim]•[/]  "
            f"{plain(model)}  [dim]•[/]  ↑[b]{tokens_in:,}[/] ↓[b]{tokens_out:,}[/] tok"
            f"  [dim]•[/]  [b]{speed}[/] tok/s  [dim]•[/]  $0.00  [dim]•[/]  "
            f"thinking: [b]{thinking}[/]"
        )
        self.query_one(".stats", Static).update(self.last_stats)
        self.query_one(".ctx", Static).update(context_bar(ctx_tokens))
        self.query_one(".cwd", Static).update(f"[dim]{plain(cwd)}[/]")


class PromptInput(TextArea):
    """Pi-style editor: Enter sends, Shift+Enter inserts a newline. Up/Down/Tab
    belong to the command palette while it's open, to the editor otherwise."""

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

    async def action_submit(self) -> None:
        await self.app.submit_prompt()

    def action_newline(self) -> None:
        self.insert("\n")

    def action_palette_up(self) -> None:
        if not self.app.palette_move(-1):
            self.action_cursor_up()

    def action_palette_down(self) -> None:
        if not self.app.palette_move(1):
            self.action_cursor_down()

    def action_palette_tab(self) -> None:
        self.app.palette_complete()
