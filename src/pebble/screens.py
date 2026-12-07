"""Modal screens for /connect, /models and /sessions — overlays above the main UI."""

from __future__ import annotations

import asyncio
from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from .connections import PROFILES, fetch_models, level_name, model_caps
from .session import Session
from .widgets import PromptInput, plain

GATHER_TIMEOUT = 15  # seconds per connection; a hang must become a visible error row


def _move_highlight(options: OptionList, delta: int) -> None:
    """The shared ↑/↓ of the long pickers: one enabled row per press,
    wrapping around the ends — the wrap is deliberate. What used to look
    like a wrap bug was the follow-scroll (the menu didn't fit its own
    list, so the window fell one row short); with that fixed the window
    tracks the highlight wherever it lands. Every press also re-scrolls
    to the highlight, so the view can never drift off it."""
    if not options.option_count:
        return
    current = options.highlighted
    if current is None:  # no anchor: ↓ starts at the top, ↑ at the bottom
        current = -1 if delta > 0 else options.option_count
    step = 1 if delta > 0 else -1
    for hop in range(1, options.option_count + 1):
        candidate = (current + step * hop) % options.option_count
        if not options.get_option_at_index(candidate).disabled:
            options.highlighted = candidate
            break
    options.scroll_to_highlight()  # the watcher only scrolls on change — a no-op press syncs here


class ProviderModal(ModalScreen[str | None]):
    """/connect step 1: pick a provider profile. Enter picks, Escape closes."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("Connect a provider")
            yield OptionList(*[p["label"] for p in PROFILES.values()])

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(list(PROFILES)[event.option_index])

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConnectModal(ModalScreen[dict | None]):
    """/connect step 2: the API's base URL and key (e.g. http://localhost:11434/v1).
    A profile's URL — Ollama's cloud base — is prefilled but stays editable."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, profile: str = "custom") -> None:
        super().__init__()
        self.profile = profile

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("API URL — base, e.g. http://localhost:11434/v1")
            yield Input(PROFILES[self.profile].get("url", ""), id="url")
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
                "profile": self.profile,
            }
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class ModelsModal(ModalScreen[tuple | None]):
    """/models: gathers models from every connection; typing filters, arrows
    move, Enter picks, Escape closes."""

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        # the search Input is focused, so these only reach the screen unbound
        Binding("up", "cursor_up", show=False),
        Binding("down", "cursor_down", show=False),
    ]

    def __init__(self, connections: list[dict]) -> None:
        super().__init__()
        self.connections = connections
        self.rows: list[tuple[str, dict]] = []  # (model id, its connection), gathered
        self.shown: list[tuple[str, dict]] = []  # the rows the current filter leaves
        # (api_url, model) -> caps the gather discovered in data[] — they ride
        # the pick to the app, which caches them in model_prefs
        self.caps: dict[tuple[str, str], dict] = {}
        self._dismissed = False  # the gather worker's stop signal
        self._gathering = True
        self._errors: list[str] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("Models — from all connections")
            yield Input(placeholder="type to filter", id="search")
            models = OptionList("gathering…", id="models")
            # the palette's own trick: a click picks a row without stealing
            # focus — a focused list would take ↑/↓ for itself and Textual's
            # wrap-around cursor actions (and their follow-scroll) come back
            models.can_focus = False
            yield models

    def on_mount(self) -> None:
        self.query_one("#search", Input).focus()  # typing filters — no click needed
        self.gather_worker = self.run_worker(self._gather, exclusive=True)

    def on_input_changed(self, event: Input.Changed) -> None:
        self._refresh_options()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._pick()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        # mouse clicks still work: the option list maps 1:1 onto self.shown
        if event.option_index < len(self.shown):
            self._dismissed = True
            model, conn = self.shown[event.option_index]
            self.dismiss((model, conn, self.caps.get((conn["api_url"], model))))

    def action_cancel(self) -> None:
        self._dismissed = True
        self.dismiss(None)

    def action_cursor_up(self) -> None:
        _move_highlight(self.query_one("#models", OptionList), -1)

    def action_cursor_down(self) -> None:
        _move_highlight(self.query_one("#models", OptionList), 1)

    def _pick(self) -> None:
        """Enter: pick the highlighted row of the filtered list."""
        if not self.shown:
            return  # a placeholder row — nothing to pick
        highlighted = self.query_one("#models", OptionList).highlighted
        index = highlighted if highlighted is not None else 0
        self._dismissed = True
        model, conn = self.shown[index]
        self.dismiss((model, conn, self.caps.get((conn["api_url"], model))))

    def _refresh_options(self) -> None:
        """Rebuild the option list around the filter — the gather worker's
        landings come through here too. The highlighted row survives the
        rebuild whenever it is still in the list: a landing appends rows and
        must not yank a browsing user back to the top (a filter that drops
        the row resets to 0 on its own). (Named to not shadow Widget._render,
        which the compositor calls.)"""
        needle = self.query_one("#search", Input).value.strip().lower()
        option_list = self.query_one("#models", OptionList)
        current = option_list.highlighted
        was = self.shown[current] if current is not None and current < len(self.shown) else None
        self.shown = [(m, c) for m, c in self.rows if needle in m.lower()]
        options: list[str | Option] = [f"{m}  ·  {c['name']}" for m, c in self.shown]
        if not needle:
            # errors are diagnostics of gathering, not models — only unfiltered
            options += [Option(err, disabled=True) for err in self._errors]
        if not options:
            placeholder = (
                "gathering…" if self._gathering
                else "(no match)" if self.rows
                else "(no models)"
            )
            options = [Option(placeholder, disabled=True)]
        option_list.clear_options().add_options(options)
        # keep the user's row when it survived, else start at the top —
        # the highlighted watcher scrolls the window back to it either way
        if was is not None and was in self.shown:
            option_list.highlighted = self.shown.index(was)
        else:
            option_list.highlighted = 0  # clear_options() resets it; Enter needs a row

    async def _gather(self) -> None:
        """Every connection at once — a hung endpoint must not freeze the
        healthy ones' rows for its whole GATHER_TIMEOUT. Each completion
        refreshes the list, so results populate immediately."""

        async def fetch_one(conn: dict) -> tuple[dict, list[dict] | None, str | None]:
            try:
                models = await asyncio.wait_for(
                    asyncio.to_thread(fetch_models, conn), timeout=GATHER_TIMEOUT
                )
            except TimeoutError:
                return conn, None, f"✗ {conn['name']}: timed out after {GATHER_TIMEOUT}s"
            except (OSError, ValueError, KeyError) as err:  # unreachable / bad JSON / odd shape
                return conn, None, f"✗ {conn['name']}: {err}"
            return conn, models, None

        try:
            tasks = [asyncio.create_task(fetch_one(c)) for c in self.connections]
            for done in asyncio.as_completed(tasks):
                if self._dismissed:  # not is_mounted — that flag lags the mount and loses races
                    for task in tasks:
                        task.cancel()
                    return
                conn, models, err = await done
                if err:
                    self._errors.append(err)
                else:
                    for m in models or []:
                        self.rows.append((m["id"], conn))
                        caps = model_caps(m)
                        if caps:
                            self.caps[(conn["api_url"], m["id"])] = caps
                self._refresh_options()  # healthy endpoints populate immediately
            if self._dismissed:
                return
            # errors become disabled rows — a toast would vanish in seconds and leave
            # "(no models)" with no hint why
            self._gathering = False
            self._refresh_options()
        except Exception as err:  # never die silently — surface the reason in the menu
            if not self._dismissed and self.is_mounted:
                self._errors.append(f"✗ gather failed: {err}")
                self._gathering = False
                self._refresh_options()


class SessionsModal(ModalScreen[Session | None]):
    """/sessions: every working folder's sessions, the current folder's
    first. Typing filters by name (folders with no match hide), Enter
    resumes, Escape closes."""

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        # the search Input is focused, so these only reach the screen unbound
        Binding("up", "cursor_up", show=False),
        Binding("down", "cursor_down", show=False),
    ]

    def __init__(self, groups: list[tuple[str, list[Session]]], current: Session) -> None:
        super().__init__()
        self.current = current
        # the current folder's group always leads; its record names the
        # folder, so compare resolved paths, not exact strings
        here = Path.cwd().resolve()
        mine = next(((f, s) for f, s in groups if Path(f).resolve() == here), None)
        self.here = mine[0] if mine else None
        self.groups = ([mine] if mine else []) + [g for g in groups if g[0] != self.here]
        self.shown: list[tuple[str, object]] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("Sessions — enter resumes · esc closes")
            yield Input(placeholder="type to filter", id="search")
            sessions = OptionList(id="sessions")
            sessions.can_focus = False  # same rule as /models: clicks never steal the arrows
            yield sessions

    def on_mount(self) -> None:
        self.query_one("#search", Input).focus()  # typing filters — no click needed
        self._refresh_options()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._refresh_options()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._pick()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        # mouse clicks map 1:1 onto the rows; headings are disabled, so
        # only session rows can fire this
        row = self.shown[event.option_index] if event.option_index < len(self.shown) else None
        if row is not None and row[0] == "session":
            self.dismiss(row[1])

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_cursor_up(self) -> None:
        _move_highlight(self.query_one("#sessions", OptionList), -1)

    def action_cursor_down(self) -> None:
        _move_highlight(self.query_one("#sessions", OptionList), 1)

    def _pick(self) -> None:
        """Enter: resume the highlighted session — arrows skip the
        disabled folder headings, so the highlight never rests on one."""
        highlighted = self.query_one("#sessions", OptionList).highlighted
        if highlighted is not None and self.shown[highlighted][0] == "session":
            self.dismiss(self.shown[highlighted][1])

    def _row(self, session: Session) -> str:
        day = session.entries[-1]["ts"][:10]  # the last activity date
        mark = "  ·  current" if session.path == self.current.path else ""
        return f"{plain(session.title)}  ·  {day}  ·  {session.name}{mark}"

    def _refresh_options(self) -> None:
        """Rebuild the rows and the list around the filter. Folder
        headings are disabled rows (arrows skip them), the current one
        marked with ►. (Named to not shadow Widget._render.)"""
        needle = self.query_one("#search", Input).value.strip().lower()
        self.shown = []
        options: list[str | Option] = []
        for folder, sessions in self.groups:
            matching = [
                s for s in sessions
                if not needle or needle in f"{s.title} {s.name}".lower()
            ]
            if needle and not matching:
                continue  # a filter hides folders with no name match
            head = ("► " if folder == self.here else "") + plain(folder)
            self.shown.append(("folder", folder))
            options.append(Option(head, disabled=True))
            for s in matching:
                self.shown.append(("session", s))
                options.append(self._row(s))
        if not options:
            options = [Option("(no sessions)", disabled=True)]
        option_list = self.query_one("#sessions", OptionList)
        option_list.clear_options().add_options(options)
        # land on the first session, never a heading — a programmatic
        # highlight may rest on a disabled row, which Enter must not pick
        option_list.highlighted = next(
            (i for i, row in enumerate(self.shown) if row[0] == "session"), None
        )


def _level_option(value: object, default: object, current: object) -> str:
    text = level_name(value)
    if value == default:
        text += "  (model default)"
    if current is not None and value == current:
        text += "  · remembered"
    return text


class ReasoningModal(ModalScreen[object | None]):
    """A picked model's thinking levels, from its provider's API (/api/show).
    Enter picks one to remember, Escape keeps the model default."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, model: str, levels: dict, current: object = None) -> None:
        super().__init__()
        self.model = model
        self.levels = levels
        self.current = current  # the already-remembered pick, if any
        values = levels["values"]
        preferred = current if current in values else levels.get("default")
        self._highlight = values.index(preferred) if preferred in values else 0

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label(f"Thinking — {self.model}  ·  Esc keeps the model default")
            yield OptionList(
                *[
                    _level_option(v, self.levels.get("default"), self.current)
                    for v in self.levels["values"]
                ]
            )

    def on_mount(self) -> None:
        self.query_one(OptionList).highlighted = self._highlight

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.levels["values"][event.option_index])

    def action_cancel(self) -> None:
        self.dismiss(None)


class ContextModal(ModalScreen[None]):
    """/context: what the next request sends, by category — read-only."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, rows: list[str]) -> None:
        super().__init__()
        self.rows = rows

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Label("Context — what the next request sends")
            for row in self.rows:
                yield Static(row)

    def action_cancel(self) -> None:
        self.dismiss(None)
        self.app.query_one("#prompt", PromptInput).focus()
