"""Modal screens for /connect and /models — overlays above the main UI."""

from __future__ import annotations

import asyncio

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList
from textual.widgets.option_list import Option

from .connections import fetch_models

PROVIDERS = ["Custom (OpenAI-Compatible)"]  # Ollama / OpenAI / Gemini presets come later

GATHER_TIMEOUT = 15  # seconds per connection; a hang must become a visible error row


class ProviderModal(ModalScreen[str | None]):
    """/connect step 1: pick a provider. Enter picks, Escape closes."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("Connect a provider")
            yield OptionList(*PROVIDERS)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(str(event.option.prompt))

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConnectModal(ModalScreen[dict | None]):
    """/connect step 2: the API's base URL and key (e.g. http://localhost:11434/v1)."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("API URL — base, e.g. http://localhost:11434/v1")
            yield Input(id="url")
            yield Label("API key — leave empty for local servers")
            yield Input(id="key", password=True)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        url = self.query_one("#url", Input).value.strip()
        if not url.startswith(("http://", "https://")):
            self.app.notify("API URL must start with http:// or https://", severity="error")
            return
        self.dismiss(
            {
                "api_url": url.rstrip("/"),
                "api_key": self.query_one("#key", Input).value.strip(),
            }
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class ModelsModal(ModalScreen[tuple | None]):
    """/models: gathers models from every connection; Enter picks, Escape closes."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, connections: list[dict]) -> None:
        super().__init__()
        self.connections = connections
        self.rows: list[tuple[str, dict]] = []  # (model id, its connection), aligned with the options
        self._dismissed = False  # the gather worker's stop signal

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self.rows:  # ignore the placeholder rows
            self._dismissed = True
            self.dismiss(self.rows[event.option_index])

    def action_cancel(self) -> None:
        self._dismissed = True
        self.dismiss(None)

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("Models — from all connections")
            yield OptionList("gathering…", id="models")

    def on_mount(self) -> None:
        self.gather_worker = self.run_worker(self._gather, exclusive=True)

    async def _gather(self) -> None:
        errors: list[str] = []
        try:
            for conn in self.connections:
                if self._dismissed:  # not is_mounted — that flag lags the mount and loses races
                    return
                try:
                    models = await asyncio.wait_for(
                        asyncio.to_thread(fetch_models, conn), timeout=GATHER_TIMEOUT
                    )
                except TimeoutError:
                    errors.append(f"✗ {conn['name']}: timed out after {GATHER_TIMEOUT}s")
                    continue
                except (OSError, ValueError, KeyError) as err:  # unreachable / bad JSON / odd shape
                    errors.append(f"✗ {conn['name']}: {err}")
                    continue
                self.rows += [(m, conn) for m in models]
            if self._dismissed:
                return
            # errors become disabled rows — a toast would vanish in seconds and leave
            # "(no models)" with no hint why
            options: list[str | Option] = [f"{m}  ·  {conn['name']}" for m, conn in self.rows]
            options += [Option(err, disabled=True) for err in errors]
            if not options:
                options = [Option("(no models)", disabled=True)]
            option_list = self.query_one(OptionList)
            option_list.clear_options().add_options(options)
            option_list.highlighted = 0  # clear_options() resets it; Enter needs a highlighted row
        except Exception as err:  # never die silently — surface the reason in the menu
            if not self._dismissed and self.is_mounted:
                self.query_one(OptionList).add_options(
                    [Option(f"✗ gather failed: {err}", disabled=True)]
                )
