"""Custom widgets: the pieces of the Pi-style transcript and editor."""

from __future__ import annotations

from rich.markup import escape

from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Collapsible, LoadingIndicator, Static, TextArea

THINKING_LEVELS = ("off", "medium", "high")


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
    """'thinking…' spinner row shown while the mock agent works."""

    def __init__(self) -> None:
        super().__init__(
            LoadingIndicator(),
            Static("[i]thinking…[/]", classes="dim-italic"),
            classes="spinner",
        )


class ThinkingBlock(Collapsible):
    """A reasoning block, hidden by default (Ctrl+T toggles all)."""

    def __init__(self, text: str) -> None:
        super().__init__(
            Static(escape(text), classes="dim-italic"),
            title="thinking",
            collapsed=True,
            classes="thinking",
        )


class ToolCall(Collapsible):
    """A tool call with its output, collapsed by default (Ctrl+O toggles all)."""

    def __init__(self, tool: str, args: str, output: str, seconds: float) -> None:
        super().__init__(
            Static(escape(output), classes="tool-output"),
            title=f"{escape(tool)}  {escape(args)}  [dim]({seconds:.1f}s)[/]",
            collapsed=True,
            classes="tool",
        )


class StatusBar(Static):
    """Footer: folder, session, model, context, usage, cost — Pi-style."""

    def render_stats(
        self,
        cwd: str,
        session: str,
        model: str,
        thinking: str,
        ctx_pct: int,
        tokens: int,
        cost: float,
    ) -> None:
        self.last_stats = (
            f"[dim]{escape(cwd)}[/]  [dim]•[/]  [b]{session}[/]  [dim]•[/]  "
            f"{escape(model)}  [dim]•[/]  ctx [b]{ctx_pct}%[/]  [dim]•[/]  "
            f"{tokens:,} tok  [dim]•[/]  ${cost:.4f}  [dim]•[/]  "
            f"thinking: [b]{thinking}[/]"
        )
        self.update(self.last_stats)


class PromptInput(TextArea):
    """Pi-style editor: Enter sends, Shift+Enter inserts a newline."""

    BINDINGS = [
        Binding("enter", "submit", "Send", priority=True, show=False),
        Binding("shift+enter", "newline", "New line", priority=True, show=False),
    ]

    async def action_submit(self) -> None:
        await self.app.submit_prompt()

    def action_newline(self) -> None:
        self.insert("\n")
