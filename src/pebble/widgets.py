"""Custom widgets: the pieces of the Pi-style transcript and editor."""

from __future__ import annotations

from rich.markup import escape

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Collapsible, LoadingIndicator, Static, TextArea

THINKING_LEVELS = ("none", "medium", "high")  # generic cycle when a model's levels are unknown


class Banner(Static):
    """Startup header, Pi-style: version, loaded resources, hint."""

    def __init__(self) -> None:
        super().__init__(
            "[b]Pebble[/] [dim]v0.1.0 — Agent-067[/]\n"
            "[dim]╭ loaded: AGENTS.md, 3 skills, 1 extension[/]\n"
            "[dim]╰ type a prompt, or / for commands — enter to send[/]",
            classes="banner",
        )


class UserMessage(Static):
    """A echoed user prompt."""

    def __init__(self, text: str) -> None:
        super().__init__(f"[b cyan]❯[/] {escape(text)}", classes="user")


class ThinkingLine(Horizontal):
    """'thinking…' spinner row shown while the model works."""

    def __init__(self) -> None:
        super().__init__(
            LoadingIndicator(),
            Static("[i]thinking…[/]", classes="dim-italic"),
            classes="spinner",
        )


class ThinkingBlock(Collapsible):
    """A reasoning block, hidden by default (Ctrl+T toggles all)."""

    def __init__(self, text: str = "") -> None:
        # direct reference: query_one(Static) is ambiguous here, CollapsibleTitle
        # is also a Static (and wins the query) — the reasoning ended up in the title
        self._body = Static(escape(text), classes="dim-italic")
        super().__init__(self._body, title="thinking", collapsed=True, classes="thinking")
        self._text = text

    def append(self, text: str) -> None:
        self._text += text
        self._body.update(escape(self._text))


class ToolCall(Collapsible):
    """A tool call with its output, collapsed by default (Ctrl+O toggles all)."""

    def __init__(self, tool: str, args: str, output: str, seconds: float) -> None:
        shown = args if len(args) <= 60 else args[:57] + "…"
        super().__init__(
            Static(escape(output), classes="tool-output"),
            title=f"{escape(tool)}  {escape(shown)}  [dim]({seconds:.1f}s)[/]",
            collapsed=True,
            classes="tool",
        )


class StatusBar(Horizontal):
    """Footer: session, model, usage on the left — the working directory
    pinned to the right corner."""

    def compose(self) -> ComposeResult:
        yield Static(classes="stats")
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
    ) -> None:
        speed = "—" if tok_s is None else f"{tok_s:.1f}"
        self.last_stats = (  # shortcut: $0.00 until a provider exposes prices by API
            f"[b]{session}[/]  [dim]•[/]  "
            f"{escape(model)}  [dim]•[/]  ↑[b]{tokens_in:,}[/] ↓[b]{tokens_out:,}[/] tok"
            f"  [dim]•[/]  [b]{speed}[/] tok/s  [dim]•[/]  $0.00  [dim]•[/]  "
            f"thinking: [b]{thinking}[/]"
        )
        self.query_one(".stats", Static).update(self.last_stats)
        self.query_one(".cwd", Static).update(f"[dim]{escape(cwd)}[/]")


class PromptInput(TextArea):
    """Pi-style editor: Enter sends, Shift+Enter inserts a newline. Up/Down/Tab
    belong to the command palette while it's open, to the editor otherwise."""

    BINDINGS = [
        Binding("enter", "submit", "Send", priority=True, show=False),
        Binding("shift+enter", "newline", "New line", priority=True, show=False),
        Binding("up", "palette_up", show=False, priority=True),
        Binding("down", "palette_down", show=False, priority=True),
        Binding("tab", "palette_tab", show=False, priority=True),
    ]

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
