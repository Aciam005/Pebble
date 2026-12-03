"""Pebble — a Pi-inspired coding agent TUI.

Visuals only: every "response" is canned theatre from mock_agent.py.
The exceptions are /connect and /models, which are real: they store API
connections in user/ and fetch model lists from OpenAI-compatible endpoints.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widget import Widget
from textual.widgets import Markdown, OptionList, Static, TextArea

from .connections import (
    PROFILES,
    ensure_user_dir,
    fetch_reasoning_levels,
    level_name,
    load_connections,
    load_model_reasoning,
    save_connection,
    save_model_reasoning,
)
from .mock_agent import chunk, script_for
from .screens import ConnectModal, ModelsModal, ProviderModal, ReasoningModal
from .widgets import (
    THINKING_LEVELS,
    Banner,
    PromptInput,
    StatusBar,
    ThinkingBlock,
    ThinkingLine,
    ToolCall,
    UserMessage,
)

MODELS = ["pi-4o", "pebble-mini", "agent-067-large"]
COMMANDS = {  # name -> help; /connect and /models are real, the rest are visual no-ops
    "/connect": "add an API connection",
    "/model": "cycle mock models",
    "/models": "pick from all connections",
    "/thinking": "cycle thinking level",
    "/new": "clear the session",
    "/compact": "shrink context",
    "/copy": "copy last reply",
    "/export": "export session",
    "/help": "show keys",
}


class PebbleApp(App[None]):
    TITLE = "Pebble"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", priority=True),
        Binding("ctrl+o", "toggle_tools", "Tool output", priority=True),
        Binding("ctrl+t", "toggle_thinking", "Thinking", priority=True),
        Binding("shift+tab", "cycle_thinking", "Thinking level", priority=True),
        # escape stays non-priority: app priority bindings run before screen
        # bindings, and the modal screens must win Escape to close
        Binding("escape", "abort", "Stop", show=False),
    ]

    def __init__(self, chunk_delay: float = 0.04, user_dir: Path | None = None) -> None:
        super().__init__()
        self.chunk_delay = chunk_delay  # 0 in tests: no real-time sleeps
        self.session_no = 67
        self.model = MODELS[0]
        self.model_conn: dict | None = None  # connection the /models pick came from
        self.user_dir = user_dir or Path.cwd() / "user"
        self.connections: list[dict] = []
        self.tokens = 0
        self.thinking_level = 0
        self.turn = 0
        self._worker = None

    @property
    def session(self) -> str:
        return f"s-{self.session_no:03d}"

    @property
    def cost(self) -> float:
        return self.tokens * 3e-6  # pretend $3 / 1M tokens

    # -- layout ----------------------------------------------------------

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="transcript"):
            yield Banner()
        yield OptionList(id="palette")
        yield PromptInput(id="prompt")
        yield StatusBar(id="status")

    def on_mount(self) -> None:
        ensure_user_dir(self.user_dir)
        self.connections = load_connections(self.user_dir)
        self.query_one("#palette", OptionList).display = False
        self.apply_thinking_level()
        self.query_one("#prompt").focus()

    # -- transcript -------------------------------------------------------

    async def say(self, widget: Widget) -> None:
        """Mount a widget into the transcript and keep it scrolled to the end."""
        transcript = self.query_one("#transcript", VerticalScroll)
        await transcript.mount(widget)
        transcript.scroll_end(animate=False)

    def refresh_status(self) -> None:
        self.query_one("#status", StatusBar).render_stats(
            cwd=Path.cwd().name,
            session=self.session,
            model=self.model,
            thinking=THINKING_LEVELS[self.thinking_level],
            ctx_pct=min(99, round(self.tokens / 320)),  # pretend 32k context
            tokens=self.tokens,
            cost=self.cost,
        )

    # -- input ------------------------------------------------------------

    async def submit_prompt(self) -> None:
        editor = self.query_one("#prompt", PromptInput)
        text = editor.text.strip()
        editor.load_text("")
        editor.focus()
        if not text:
            return
        if text.startswith("/"):
            await self.run_command(text)
            return
        await self.say(UserMessage(text))
        self.start_response()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        self.refresh_palette(event.text_area.text)

    def refresh_palette(self, text: str) -> None:
        """Show the command palette while the editor holds a bare '/command'."""
        palette = self.query_one("#palette", OptionList)
        if text.startswith("/") and " " not in text:
            names = [c for c in COMMANDS if c.startswith(text)]
            options = [f"{name:<10} {COMMANDS[name]}" for name in names]
            options += ["(no match)"] if not names else []
            palette.clear_options().add_options(options)
            palette.display = True
        else:
            palette.display = False

    async def run_command(self, text: str) -> None:
        name = text.split()[0]
        if name == "/model":
            try:  # a /models pick is not in the mock list — cycle from the top
                index = (MODELS.index(self.model) + 1) % len(MODELS)
            except ValueError:
                index = 0
            self.model = MODELS[index]
            self.model_conn = None
            self.notify(f"model → {self.model} (mock)")
        elif name == "/connect":
            self.run_worker(self._connect_flow())
        elif name == "/models":
            if not self.connections:
                self.notify("no connections yet — run /connect first", severity="error")
                return
            self.run_worker(self._models_flow())
        elif name == "/thinking":
            self.cycle_thinking()
        elif name == "/new":
            transcript = self.query_one("#transcript", VerticalScroll)
            for child in list(transcript.children):
                await child.remove()
            await self.say(Banner())
            self.session_no += 1
            self.tokens = 0
            self.turn = 0
            self.notify(f"new session {self.session} (mock)")
        elif name == "/help":
            self.notify(
                "enter send · shift+enter newline · ctrl+o tools · ctrl+t thinking "
                "· shift+tab level · escape stop · ctrl+q quit"
            )
        elif name in COMMANDS:
            self.notify(f"{name}: done (mock)")
        else:
            self.notify(f"unknown command: {name}", severity="error")
        self.refresh_status()

    # -- connect / model menus ---------------------------------------------

    async def _connect_flow(self) -> None:
        """Worker: provider menu → credentials form → save. Escape at any step aborts."""
        try:
            provider = await self.push_screen_wait(ProviderModal())
            creds = None if provider is None else await self.push_screen_wait(ConnectModal(provider))
        except asyncio.CancelledError:
            raise  # app is quitting: the DOM may already be gone — nothing to refocus
        if creds is not None:
            self.connections = save_connection(self.user_dir, **creds)
            self.notify(f"connected: {self.connections[-1]['name']}")
        self.query_one("#prompt", PromptInput).focus()

    async def _models_flow(self) -> None:
        """Worker: pick one of the models gathered from every connection."""
        try:
            result = await self.push_screen_wait(ModelsModal(self.connections))
        except asyncio.CancelledError:
            raise  # app is quitting: the DOM may already be gone — nothing to refocus
        if result is not None:
            model, conn = result
            self.model = model
            self.model_conn = conn
            self.notify(f"model → {model} ({conn['name']})")
            if PROFILES.get(conn.get("profile", "custom"), {}).get("show"):
                await self._reasoning_flow(model, conn)
            self.refresh_status()
        self.query_one("#prompt", PromptInput).focus()

    async def _reasoning_flow(self, model: str, conn: dict) -> None:
        """Ask the profile's API which thinking levels this model supports, let the
        user pick one, remember it per model. No metadata or a failed fetch: the
        model pick stands, no menu."""
        try:
            levels = await asyncio.to_thread(fetch_reasoning_levels, conn, model)
        except (OSError, ValueError):  # unreachable / bad JSON — fetch_models' error set
            return
        if not levels:
            return
        current = load_model_reasoning(self.user_dir, conn["api_url"], model)
        try:
            pick = await self.push_screen_wait(ReasoningModal(model, levels, current))
        except asyncio.CancelledError:
            raise  # app is quitting: the DOM may already be gone — nothing to refocus
        if pick is not None:
            save_model_reasoning(self.user_dir, conn["api_url"], model, pick)
            self.notify(f"thinking → {level_name(pick)} for {model}")

    # -- mock agent loop ---------------------------------------------------

    def start_response(self) -> None:
        self._worker = self.run_worker(
            self._respond(), group="response", exclusive=True
        )

    async def _respond(self) -> None:
        steps = script_for(self.turn)
        self.turn += 1
        spinner = ThinkingLine()
        try:
            await self.say(spinner)
            for step in steps:
                if step[0] == "think":
                    block = ThinkingBlock(step[1])
                    block.collapsed = False  # show the reasoning live
                    await self.say(block)
                    self.tokens += 40 + len(step[1]) // 4
                    await asyncio.sleep(0.5 if self.chunk_delay else 0)
                    block.collapsed = True
                elif step[0] == "tool":
                    _, tool, args, output, seconds = step
                    await self.say(ToolCall(tool, args, output, seconds))
                    self.tokens += 200 + len(output)
                    await asyncio.sleep(seconds if self.chunk_delay else 0)
                else:  # "say"
                    reply = Markdown("")
                    await self.say(reply)
                    for piece in chunk(step[1]):
                        await reply.append(piece)
                        self.tokens += len(piece.split())
                        self.refresh_status()
                        await asyncio.sleep(self.chunk_delay)
                self.refresh_status()
        finally:
            # call_after_refresh: safe to run even when the worker is cancelled
            self.call_after_refresh(self._remove_widget, spinner)

    async def _remove_widget(self, widget: Widget) -> None:
        if widget.is_mounted:
            await widget.remove()

    # -- bindings ----------------------------------------------------------

    def action_toggle_tools(self) -> None:
        for tool in self.query(ToolCall):
            tool.collapsed = not tool.collapsed

    def action_toggle_thinking(self) -> None:
        for block in self.query(ThinkingBlock):
            block.collapsed = not block.collapsed

    def cycle_thinking(self) -> None:
        self.thinking_level = (self.thinking_level + 1) % len(THINKING_LEVELS)
        self.apply_thinking_level()
        self.notify(f"thinking: {THINKING_LEVELS[self.thinking_level]}")

    def apply_thinking_level(self) -> None:
        self.query_one("#prompt").set_classes(f"think-{self.thinking_level}")
        self.refresh_status()

    async def action_abort(self) -> None:
        worker = self._worker
        if worker is not None and not worker.is_finished:
            worker.cancel()
            await self.say(Static("[i]⏹ stopped[/]", classes="aborted"))
        else:
            # nothing to stop: clear the editor / close the palette
            self.query_one("#prompt", PromptInput).load_text("")


def main() -> None:
    PebbleApp().run()
