"""Pebble — a Pi-inspired coding agent TUI.

Real chat: /connect and /models manage OpenAI-compatible connections, and
prompts stream replies from POST {base}/chat/completions — reasoning live in
a thinking block, the answer in markdown, token usage in the footer. Tool
calls (read / write / edit / bash) execute for real and their results feed
back into the stream; sessions are append-only JSONL trees in ~/.pebble/sessions,
resumed on launch. Skills — folders in ~/.pebble/skills — become /skill:<name>
commands; a prompt naming one appends its SKILL.md to the conversation.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import threading
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Markdown, OptionList, Static, TextArea
from textual.widgets.option_list import Option

from .chat import reasoning_effort, stream_chat
from .connections import (
    PROFILES,
    ensure_user_dir,
    fetch_reasoning_levels,
    level_name,
    load_connections,
    load_last_model,
    load_model_caps,
    load_model_reasoning,
    load_spinner_texts,
    save_connection,
    save_last_model,
    save_model_caps,
    save_model_reasoning,
)
from .screens import (
    ConnectModal,
    ContextModal,
    ModelsModal,
    ProviderModal,
    ReasoningModal,
    SessionsModal,
)
from .session import Session, all_sessions, load_latest, path_entries, session_context
from .skills import SKILL_TOKEN, load_skills, skills_prompt
from .tools import SYSTEM_PROMPT, TOOLS, TOOLS_BY_NAME, coerce, execute, validate
from .widgets import (
    CONTEXT_LIMIT,
    THINKING_LEVELS,
    Banner,
    CompactionCard,
    PromptInput,
    StatusBar,
    ThinkingBlock,
    ToolCall,
    Transcript,
    UserMessage,
    WorkingLine,
    plain,
)

COMMANDS = {  # name -> help
    "/cd": "change working directory",
    "/connect": "add an API connection",
    "/context": "show what the model sees",
    "/compact": "summarize the session so far",
    "/models": "pick from all connections",
    "/sessions": "resume a past session",
    "/thinking": "pick thinking level",
    "/new": "start a fresh session",
    "/name": "name this session",
    "/help": "show keys",
}

_ARG_COMMANDS = frozenset({"/cd", "/name"})  # picking inserts "<cmd> " so the user types the arg

_AT = re.compile(r"(?<!\S)@([\w./-]*)$")  # an @token ending at the cursor (whitespace before the @)
_TAIL = re.compile(r"[\w./-]*")  # a token's continuation past the cursor
FILE_SKIP_DIRS = frozenset({".git", ".venv", "node_modules", "__pycache__"})
FILE_ROW_CAP = 100  # a palette is visual — nobody browses thousands of rows


def workspace_files(
    cwd: Path, cap: int = 5000, skip: frozenset[str] = FILE_SKIP_DIRS
) -> list[str]:
    """The @ palette's index: workspace-relative paths, forward slashes,
    junk folders pruned. shortcut: cap — huge trees truncate, not enumerate."""
    paths: list[str] = []
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in files:
            paths.append((Path(root) / name).relative_to(cwd).as_posix())
            if len(paths) >= cap:
                return sorted(paths)
    return sorted(paths)

COMPACT_PROMPT = (
    "You are compacting a coding agent session. Summarize the conversation "
    "into a state-of-the-work brief the same agent continues from in a fresh "
    "context. Cover: the task and its status, key decisions and why, files "
    "touched and what changed in each, open threads and next steps, and any "
    "constraints the user set. Keep file paths verbatim. Be terse and "
    "factual — no preamble."
)

_END = object()  # sentinel: stream_chat is exhausted


def _is_command_token(text: str) -> bool:
    """True when the whole editor text is a single bare '/command' token."""
    return text.startswith("/") and " " not in text and "\n" not in text


def _read_agents_md() -> str:
    """Project instructions from the working directory, re-read each turn."""
    agents = Path.cwd() / "AGENTS.md"
    return agents.read_text(encoding="utf-8") if agents.exists() else ""


async def _iter_stream(
    stream: Iterator[tuple[str, object]],
) -> AsyncIterator[tuple[str, object]]:
    """Drive a blocking stream_chat generator off the event-loop thread."""
    while True:
        event = await asyncio.to_thread(next, stream, _END)
        if event is _END:
            return
        yield event


class PebbleApp(App[None]):
    TITLE = "Pebble"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", priority=True),
        Binding("ctrl+o", "toggle_tools", "Tool output", priority=True),
        Binding("ctrl+t", "toggle_thinking", "Thinking", priority=True),
        # escape stays non-priority: app priority bindings run before screen
        # bindings, and the modal screens must win Escape to close
        Binding("escape", "abort", "Stop", show=False),
    ]

    def __init__(self, user_dir: Path | None = None) -> None:
        super().__init__()
        self.model: str | None = None  # None until a /models pick
        self.model_conn: dict | None = None  # connection the pick came from
        self.model_levels: dict | None = None  # its /api/show thinking metadata
        self.user_dir = user_dir or Path.home() / ".pebble"
        self.connections: list[dict] = []
        self._spinner_texts: list[str] = []  # loaded in on_mount (seeds ~/.pebble/spinner_texts.json)
        self.skills: list[dict] = []  # ~/.pebble/skills folders, loaded in on_mount — startup only
        self._commands = dict(COMMANDS)  # static + /skill:<name>, merged in on_mount
        self.session: Session | None = None  # created in on_mount (resume or fresh)
        self._reset_session_stats()
        self._worker = None
        self._stop: threading.Event | None = None
        self._palette_names: list[str] = []  # the palette's rows: commands, or file paths
        self._palette_mode = "command"  # what the open palette lists: "command" | "file"
        self._palette_span: tuple[int, int, int] | None = None  # the @token: (row, start, end)
        self._palette_skip = False  # swallow the completion's own Changed — the inserted @path is not a fresh token
        self._file_index: list[str] | None = None  # the @ palette's paths, walked lazily per cwd
        self._file_cwd: Path | None = None  # the cwd the index was walked from
        self._file_indexing = False  # one walk at a time
        self._hist_index: int | None = None  # prompt history: None = the live draft
        self._hist_draft = ""  # the unsent draft, stashed while browsing

    # -- layout ----------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Transcript():
            yield Banner()
        palette = OptionList(id="palette")
        palette.can_focus = False  # clicking selects an option without stealing editor focus
        yield palette
        yield WorkingLine(id="working")
        yield PromptInput(id="prompt")
        yield StatusBar(id="status")

    async def on_mount(self) -> None:
        ensure_user_dir(self.user_dir)
        self.connections = load_connections(self.user_dir)
        self.session = load_latest(self.user_dir, Path.cwd()) or Session.create(
            self.user_dir, Path.cwd()
        )
        self._spinner_texts = load_spinner_texts(self.user_dir)
        self.skills = load_skills(self.user_dir)
        self._commands = COMMANDS | {
            f"/skill:{s['name']}": s["description"] for s in self.skills
        }
        self.query_one("#palette", OptionList).display = False
        await self._resume_session(self.session)
        self.query_one("#prompt").focus()

    def _require_model(self) -> bool:
        """The guard every prompt-answering branch shares: a model pick is
        required before anything can be sent. False = already notified."""
        if self.model and self.model_conn:
            return True
        self.notify("no model — run /models first", severity="error")
        return False

    def _is_streaming(self) -> bool:
        """True while a response or compaction worker is actively running."""
        return self._worker is not None and not self._worker.is_finished

    def _reject_if_streaming(self) -> bool:
        """Refuse commands that would race an active response (/sessions,
        /compact). True = already notified and the caller must bail out."""
        if not self._is_streaming():
            return False
        self.notify("a response is streaming — escape to stop it first", severity="error")
        return True

    def _reset_session_stats(self) -> None:
        """Zero per-session footer counters and once-per-session flags —
        shared by __init__ and /new."""
        self.tokens_in = 0  # session totals since /new
        self.tokens_out = 0
        self.cost_usd = 0.0  # session spend since /new — priced models only
        self.tok_s: float | None = None  # last response's generation speed
        self.ctx_tokens: int | None = None  # last request's context size (footer bar)
        self._compact_toasted = False  # the amber-gauge suggestion fires once per session

    async def _reset_transcript(self) -> None:
        """An empty transcript: every widget out, the banner back — the shared
        start of /new and a session switch."""
        transcript = self.query_one("#transcript", Transcript)
        # the docked Jump to Bottom strip is infrastructure, not history
        for child in [c for c in transcript.children if c.id != "jump-dock"]:
            await child.remove()
        transcript.jump_to_end()  # a fresh session streams into view again
        await self.say(Banner())

    async def _resume_session(self, session: Session) -> None:
        """Show a session as current: the footer restores from its file, the
        model pick comes back, the root-to-leaf path replays — the shared
        tail of on_mount and a session switch."""
        self.session = session
        self.tokens_in, self.tokens_out, self.tok_s, self.cost_usd = session.usage_totals()
        self.ctx_tokens = session.last_prompt_tokens()
        self._compact_toasted = False  # the suggestion is once per session
        self._restore_model()
        await self._replay()
        if len(session.entries) > 1:  # more than the metadata line = resumed
            self.notify(f"resumed {session.name}")
        self.apply_thinking_level()  # ends in refresh_status — the footer follows

    def _restore_model(self) -> None:
        """The model back after a restart: the resumed session's pick, else
        the last one picked anywhere — both only while the connection exists."""
        pick = self.session.last_model() or load_last_model(self.user_dir)
        if pick is not None:
            self._apply_pick(pick)

    def _apply_pick(self, pick: dict) -> None:
        """Set the model from a remembered pick when its connection still
        exists; the thinking half of the couple is the per-model pref."""
        conn = next((c for c in self.connections if c["api_url"] == pick["connection"]), None)
        if conn is None:
            return
        if self.model != pick["model"]:
            self.model_levels = None
        self.model = pick["model"]
        self.model_conn = conn

    async def _replay(self) -> None:
        """Resume legibility: prompts, replies, compaction cards, and tool
        history re-appear as the widgets the live stream mounted — tool pairs
        join by callId into collapsed cards (result text; diffs are UI-only,
        never recorded, so a replayed card carries none). Reasoning and skill
        history stay in the file."""
        if self.session is None:
            return
        pending: dict[str, dict] = {}
        for entry in path_entries(self.session.entries, self.session.leaf):
            if entry["type"] == "user":
                await self.say(UserMessage(entry["content"]))
            elif entry["type"] == "assistant" and entry.get("content"):
                await self.say(Markdown(entry["content"]))
            elif entry["type"] == "tool_call":
                pending[entry["callId"]] = entry
            elif entry["type"] == "tool_result":
                call = pending.pop(entry.get("callId"), None)
                # an aborted call recorded no result and mounted no card live —
                # emitting on tool_result keeps its replay empty the same way
                if call is not None:
                    await self.say(ToolCall(call["name"], call["arguments"],
                                             entry["content"],
                                             entry.get("secs", 0.0)))
            elif entry["type"] == "compaction":
                await self.say(self._compact_card(entry))

    # -- transcript -------------------------------------------------------

    async def say(self, widget: Widget) -> None:
        """Mount a widget into the transcript, scrolling to the end only while
        the user still follows it."""
        transcript = self.query_one("#transcript", Transcript)
        await transcript.mount(widget)
        self._keep_bottom()

    def _keep_bottom(self) -> None:
        """Follow new content only while the user hasn't scrolled away."""
        transcript = self.query_one("#transcript", Transcript)
        if transcript.follow:
            transcript.scroll_end(animate=False)

    def model_caps(self) -> dict:
        """The current model's cached capabilities (context length, per-token
        prices), discovered at pick time and read from model_prefs at render
        time — no network round-trip."""
        if self.model and self.model_conn:
            return load_model_caps(self.user_dir, self.model_conn["api_url"], self.model)
        return {}

    def refresh_status(self) -> None:
        caps = self.model_caps()
        priced = "promptPrice" in caps or "completionPrice" in caps
        ctx_limit = caps.get("contextLength") or CONTEXT_LIMIT
        self.query_one("#status", StatusBar).render_stats(
            cwd=str(Path.cwd()),
            session=self.session.title if self.session else "—",
            model=self.model or "no model",
            thinking=self.thinking_display(),
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            tok_s=self.tok_s,
            ctx_tokens=self.ctx_tokens,
            ctx_limit=ctx_limit,
            # unknown prices show —, never a fake $0.00
            cost_usd=self.cost_usd if priced else None,
        )
        self._suggest_compact(ctx_limit)

    def _suggest_compact(self, limit: int) -> None:
        """The gauge's own amber state points at /compact — once per session;
        the bar stays the standing signal and a surprise auto-compaction
        would erode trust, so this only suggests the command."""
        if self._compact_toasted or not self.ctx_tokens or self.ctx_tokens < limit * 0.5:
            return
        self._compact_toasted = True
        self.notify("context past half — /compact summarizes the session so far")

    # -- input ------------------------------------------------------------

    def _set_prompt(self, text: str) -> None:
        """Replace the editor text and place the cursor at its end — TextArea.load_text
        resets the cursor to (0, 0), which made typing after Tab prepend."""
        editor = self.query_one("#prompt", PromptInput)
        editor.load_text(text)
        editor.cursor_location = (0, len(text))

    def _hide_palette(self) -> None:
        self.query_one("#palette", OptionList).display = False
        self._palette_names = []
        self._palette_mode = "command"
        self._palette_span = None

    def _palette_selected(self) -> str | None:
        """The currently highlighted palette command, or None when closed/unmatched."""
        palette = self.query_one("#palette", OptionList)
        if not (palette.display and self._palette_names):
            return None
        index = palette.highlighted if palette.highlighted is not None else 0
        if index >= len(self._palette_names):
            return None
        return self._palette_names[index]

    def _palette_row(self, name: str, pad: int) -> str:
        """Format one palette row: bold command + dim description, both through
        plain() so brackets in skill descriptions render verbatim."""
        desc = " ".join(self._commands[name].split())
        if not desc:
            return f"[b]{plain(name)}[/]"
        gap = " " * max(pad - len(name) + 2, 2)
        return f"[b]{plain(name)}[/]{gap}[dim]{plain(desc)}[/]"

    async def _activate_palette_command(self, cmd: str, *, from_exact: bool) -> None:
        """Execute a palette command (Enter or mouse click). Commands that
        require an argument (e.g. /cd) fill '<cmd> ' with the cursor at the end
        unless the user explicitly pressed Enter on the exact bare command."""
        self._hide_palette()  # synchronous: guards rapid double-click / double-Enter
        editor = self.query_one("#prompt", PromptInput)
        if cmd in _ARG_COMMANDS and not from_exact:
            self._set_prompt(f"{cmd} ")
            editor.focus()
            return
        editor.load_text("")
        editor.focus()
        await self.run_command(cmd)

    async def submit_prompt(self) -> None:
        editor = self.query_one("#prompt", PromptInput)
        raw = editor.text
        text = raw.strip()
        selected = self._palette_selected()
        if self._palette_mode == "file" and selected is not None:
            self._complete_file(selected)  # Enter completes the @token, never sends
            return
        if (
            selected is not None
            and _is_command_token(raw)
            and selected.lower().startswith(raw.lower())
        ):
            await self._activate_palette_command(
                selected, from_exact=(text.lower() == selected.lower())
            )
            return
        self._hide_palette()
        editor.load_text("")
        editor.focus()
        self._hist_index = None  # a sent prompt starts history over from the newest
        if not text:
            return
        if text.startswith("/"):
            await self.run_command(text)
            return
        if not self._require_model():
            return
        await self.say(UserMessage(text))
        names = list(dict.fromkeys(SKILL_TOKEN.findall(text)))
        if not names:
            self.start_response(text)
            return
        # the prompt names skills: the user's text first, then each skill's
        # content appended at the leaf, then one response
        self.session.append("user", content=text)
        await self._invoke_skills(names)
        self.start_response(None)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if self._palette_skip:  # the completion's own edit — not a user keystroke
            self._palette_skip = False
            return
        self.refresh_palette(event.text_area.text)

    def _show_palette(self, options: list[str | Option]) -> None:
        """Populate and show #palette — shared tail of command and file modes."""
        palette = self.query_one("#palette", OptionList)
        palette.clear_options().add_options(options)
        palette.highlighted = 0 if self._palette_names else None
        palette.display = True

    def refresh_palette(self, text: str) -> None:
        """The palette overlay: an '@token' ending at the cursor lists
        workspace files, a bare '/command' lists commands — anything else
        hides it."""
        editor = self.query_one("#prompt", PromptInput)
        row, col = editor.cursor_location
        line = editor.get_line(row).plain
        token = _AT.search(line[:col])
        if token is not None:
            self._file_palette(row, token.start(), col, token.group(1), line)
        elif _is_command_token(text):
            self._command_palette(text)
        else:
            self._hide_palette()

    def _command_palette(self, text: str) -> None:
        """Open the palette over a bare '/command' prefix."""
        self._palette_mode = "command"
        self._palette_span = None
        needle = text.lower()
        self._palette_names = [
            c for c in self._commands if c.lower().startswith(needle)
        ]
        if self._palette_names:
            max_pad = min(20, max(10, self.size.width // 3)) if self.size.width else 20
            pad = min(max(len(n) for n in self._palette_names), max_pad)
            options: list[str | Option] = [
                self._palette_row(n, pad) for n in self._palette_names
            ]
        else:
            options = [Option("[dim](no match)[/]", disabled=True)]
        self._show_palette(options)

    def _file_palette(
        self, row: int, start: int, col: int, needle: str, line: str
    ) -> None:
        """Open the palette over an @token: workspace files filtered by the
        needle (case-insensitive substring). The span covers @ plus the
        token's full extent, so a cursor parked mid-token still replaces the
        whole thing. A fresh activation (the palette entering file mode)
        re-walks the workspace — files created after launch land when the
        walk does, the old rows showing meanwhile. shortcut: while one
        activation stays open its rows are that snapshot — a file created
        mid-typing needs one reopen (Escape, then @) to show."""
        fresh = self._palette_mode != "file"
        self._palette_mode = "file"
        self._palette_span = (row, start, col + len(_TAIL.match(line[col:]).group(0)))
        if self._file_index is None or self._file_cwd != Path.cwd():
            # no index yet, or it belongs to another folder (a /cd, a switch)
            self._palette_names = []
            options: list[str | Option] = [Option("[dim](indexing…)[/]", disabled=True)]
        else:
            low = needle.lower()
            names = [p for p in self._file_index if low in p.lower()][:FILE_ROW_CAP]
            self._palette_names = names
            options = (
                [self._file_row(p) for p in names]
                if names
                else [Option("[dim](no match)[/]", disabled=True)]
            )
        if fresh and not self._file_indexing:
            self._file_indexing = True
            self.run_worker(self._index_files())
        self._show_palette(options)

    async def _index_files(self) -> None:
        """Worker: walk the workspace, off the loop thread — a fresh @
        activation re-walks; the palette swaps in the rows when the walk
        lands, and only while it is still open: a dismissed palette never
        resurrects on a background refresh."""
        cwd = Path.cwd()
        try:
            # the home is not the workspace — its folder never lists (a pb run
            # from $HOME with the default ~/.pebble would index its own state)
            skip = FILE_SKIP_DIRS | {self.user_dir.name}
            self._file_index = await asyncio.to_thread(workspace_files, cwd, 5000, skip)
            self._file_cwd = cwd
            if self.query_one("#palette", OptionList).display:
                self.refresh_palette(self.query_one("#prompt", PromptInput).text)
        except OSError:  # an unreadable tree lists nothing
            self._file_index = []
        finally:
            self._file_indexing = False

    def _file_row(self, path: str) -> str:
        """One @ row: dim directory, bold file — both through plain(), the
        markup rule holds for paths too."""
        head, _, name = path.rpartition("/")
        return f"[dim]{plain(head + '/') if head else ''}[/][b]{plain(name)}[/]"

    def _complete_file(self, path: str) -> None:
        """Replace the @token's text — the @ stays — with the picked path, a
        tinted mention, the cursor right after it. The completion's own
        Changed is swallowed: the inserted @path would read as a fresh token
        and re-open the palette (making the next Enter complete instead of
        send)."""
        editor = self.query_one("#prompt", PromptInput)
        span = self._palette_span
        self._hide_palette()  # synchronous: guards a rapid double-pick
        if span is None:
            return
        row, start, end = span
        self._palette_skip = True
        editor.replace(path, (row, start + 1), (row, end))  # fires one Changed
        editor.cursor_location = (row, start + 1 + len(path))

    def history_move(self, delta: int) -> bool:
        """↑/↓ with the palette closed: recall prior prompts shell-style —
        ↑ from the first line walks back, ↓ from the last walks forward,
        past the end restores the stashed draft verbatim. False = the key
        stays the editor's (a mid-multiline cursor, no history, or ↓ on
        the live draft). shortcut: editing a recalled prompt then walking
        on discards the edit — bash behavior, not zsh per-position drafts."""
        editor = self.query_one("#prompt", PromptInput)
        row = editor.cursor_location[0]
        last = len(editor.text.split("\n")) - 1
        if (delta < 0 and row != 0) or (delta > 0 and row != last):
            return False
        prompts = [e["content"] for e in self.session.entries if e["type"] == "user"]
        if not prompts:
            return False
        if self._hist_index is None:
            if delta > 0:
                return False  # ↓ on the live draft: a plain cursor move
            self._hist_draft = editor.text  # the unsent draft, restored at the bottom
            self._hist_index = len(prompts) - 1
        else:
            self._hist_index += delta
            if not 0 <= self._hist_index < len(prompts):
                self._hist_index = None  # past the end: the draft comes back
        text = self._hist_draft if self._hist_index is None else prompts[self._hist_index]
        editor.load_text(text)  # fires Changed → the palette recomputes around it
        lines = text.split("\n")
        editor.cursor_location = (len(lines) - 1, len(lines[-1]))
        return True

    def on_resize(self) -> None:
        palettes = self.query("#palette")
        if palettes and palettes.first(OptionList).display:
            palette = palettes.first(OptionList)
            prev = palette.highlighted
            self.refresh_palette(self.query_one("#prompt", PromptInput).text)
            if prev is not None and prev < len(self._palette_names):
                palette.highlighted = prev

    def palette_move(self, delta: int) -> bool:
        """Up/Down while the palette is open: move its highlight, wrapping.
        False = the palette is closed, the key stays the editor's."""
        palette = self.query_one("#palette", OptionList)
        if not (palette.display and self._palette_names):
            return False
        current = palette.highlighted if palette.highlighted is not None else 0
        palette.highlighted = (current + delta) % len(self._palette_names)
        return True

    def palette_complete(self) -> None:
        """TAB: file mode replaces the @token in place with the highlighted
        path; command mode completes the editor with the highlighted command
        and moves the cursor to its end so arguments append instead of
        prepending. Both fire Changed, so the palette re-renders around the
        result."""
        cmd = self._palette_selected()
        if cmd is None:
            return
        if self._palette_mode == "file":
            self._complete_file(cmd)
        else:
            self._set_prompt(cmd)

    async def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        if event.option_list.id != "palette":
            return
        if event.option_index >= len(self._palette_names):
            return
        if self._palette_mode == "file":
            self._complete_file(self._palette_names[event.option_index])
            return
        await self._activate_palette_command(
            self._palette_names[event.option_index], from_exact=False
        )

    async def run_command(self, text: str) -> None:
        name = text.split()[0]
        if name == "/connect":
            self.run_worker(self._connect_flow())
        elif name == "/context":
            self.push_screen(ContextModal(self._context_rows()))
        elif name == "/models":
            if not self.connections:
                self.notify("no connections yet — run /connect first", severity="error")
                return
            self.run_worker(self._models_flow())
        elif name == "/thinking":
            if not self._require_model():
                return
            self.run_worker(self._thinking_flow())
        elif name == "/sessions":
            if self._reject_if_streaming():
                return
            self.run_worker(self._sessions_flow())
        elif name == "/compact":
            self._start_compact()
            return
        elif name == "/new":
            await self._new_session()
            return
        elif name == "/cd":
            self._change_dir(text[len("/cd"):].strip())
            return
        elif name == "/name":
            self._name_session(text[len("/name"):].strip())
            return
        elif name.startswith("/skill:"):
            if not self._require_model():
                return
            await self._run_skill_command(text)
        elif name == "/help":
            self.notify(
                "enter send · shift+enter newline · ctrl+o tools · ctrl+t thinking "
                "· escape stop · ctrl+q quit"
            )
        else:
            self.notify(f"unknown command: {plain(name)}", severity="error")
        self.refresh_status()

    def _start_compact(self) -> None:
        if not self._require_model() or self._reject_if_streaming():
            return
        cut = self._compact_boundary()
        if cut is None:
            self.notify("nothing to compact yet", severity="error")
            return
        self._start_worker(self._compact_flow(cut), f"compact · {self.model}")

    async def _new_session(self) -> None:
        await self._reset_transcript()
        remembered = load_last_model(self.user_dir)
        if remembered is not None:
            self._apply_pick(remembered)
        self.session = Session.create(self.user_dir, Path.cwd())
        if self.model and self.model_conn:
            self.session.append(
                "model", model=self.model, connection=self.model_conn["api_url"]
            )
        self._reset_session_stats()
        self.apply_thinking_level()  # ends in refresh_status — the footer follows
        self.notify(f"new session {self.session.name}")

    def _change_dir(self, arg: str) -> None:
        if not arg:
            self.notify("usage: /cd <path>", severity="error")
            return
        path = Path(arg).expanduser().resolve()
        if not path.is_dir():
            self.notify(f"not a directory: {plain(arg)}", severity="error")
            return
        os.chdir(path)
        self.session.move(self.user_dir, path)
        self.session.append("cd", cwd=str(path))  # record-only: the folder is the truth
        self.notify(f"cwd → {plain(str(path))}")
        self.refresh_status()

    def _name_session(self, label: str) -> None:
        if not label:
            self.notify(f"name: {plain(self.session.title)}")
            return
        self.session.append("label", label=label)  # record-only: the context never sees it
        self.notify(f"name → {plain(label)}")
        self.refresh_status()

    async def _run_skill_command(self, text: str) -> None:
        """/skill:<name> [prompt]: the bare command loads the skill alone;
        with args the prompt lands first and the skill's content is
        appended after it — one response either way."""
        cmd = text.split()[0]
        name = cmd[len("/skill:"):]
        rest = text[len(cmd):].strip()
        if not name:
            self.notify("usage: /skill:<name> [prompt]", severity="error")
            return
        if rest:
            await self.say(UserMessage(rest))  # the prompt shows like any other
            self.session.append("user", content=rest)
        loaded = await self._invoke_skills([name])
        if not loaded and not rest:
            return  # an unknown skill with no prompt: nothing new to send
        self.start_response(None)

    async def _invoke_skills(self, names: list[str]) -> list[dict]:
        """Append each named skill's SKILL.md at the leaf and echo it as a
        collapsed row; an unknown name toasts and appends nothing."""
        loaded: list[dict] = []
        for name in names:
            skill = next((s for s in self.skills if s["name"] == name), None)
            if skill is None:
                self.notify(f"no skill: {plain(name)}", severity="error")
                continue
            self.session.append("skill", name=skill["name"], content=skill["content"])
            await self.say(ToolCall(f"skill:{skill['name']}", "", skill["content"], 0.0))
            loaded.append(skill)
        return loaded

    # -- connect / model menus ---------------------------------------------
    # Modal flows run as workers (push_screen_wait requires one) and refocus
    # #prompt on normal return — never in a finally block, because
    # CancelledError on app quit unwinds when the DOM may already be gone.

    async def _connect_flow(self) -> None:
        """Worker: provider menu → credentials form → save. Escape at any step aborts."""
        provider = await self.push_screen_wait(ProviderModal())
        creds = None if provider is None else await self.push_screen_wait(ConnectModal(provider))
        if creds is not None:
            self.connections = save_connection(self.user_dir, **creds)
            self.notify(f"connected: {plain(self.connections[-1]['name'])}")
        self.query_one("#prompt", PromptInput).focus()

    async def _models_flow(self) -> None:
        """Worker: pick one of the models gathered from every connection."""
        result = await self.push_screen_wait(ModelsModal(self.connections))
        if result is not None:
            model, conn, caps = result  # caps discovered in the gather, if any
            self.model = model
            self.model_conn = conn
            self.model_levels = None
            self.session.append("model", model=model, connection=conn["api_url"])
            save_last_model(self.user_dir, conn["api_url"], model)
            save_model_caps(self.user_dir, conn["api_url"], model, caps)
            self.notify(f"model → {plain(model)} ({plain(conn['name'])})")
            levels = await self._resolve_model_levels(model, conn)
            if levels and levels.get("values"):  # a context-only payload opens no menu
                await self._pick_reasoning_level(model, conn, levels)
            self.refresh_status()
        self.query_one("#prompt", PromptInput).focus()

    async def _resolve_model_levels(self, model: str, conn: dict) -> dict | None:
        """Cached /api/show metadata for (model, conn), fetched once when the
        profile supports /api/show; None when unsupported or unreachable. The
        context length rides along and lands in the caps cache either way."""
        if self.model_levels:
            return self.model_levels
        if not PROFILES.get(conn.get("profile", "custom"), {}).get("show"):
            return None
        try:
            levels = await asyncio.to_thread(fetch_reasoning_levels, conn, model)
        except (OSError, ValueError):  # unreachable / bad JSON — fetch_models' error set
            return None
        if levels:
            context = levels.get("contextLength")
            if context:
                save_model_caps(self.user_dir, conn["api_url"], model, {"contextLength": context})
            self.model_levels = levels  # a later /thinking skips the fetch
        return levels or None

    async def _pick_reasoning_level(
        self, model: str, conn: dict, levels: dict
    ) -> object | None:
        """Open the thinking-levels menu for (model, conn) and persist a pick
        per model; Escape returns None without saving."""
        current = load_model_reasoning(self.user_dir, conn["api_url"], model)
        pick = await self.push_screen_wait(ReasoningModal(model, levels, current))
        if pick is not None:
            save_model_reasoning(self.user_dir, conn["api_url"], model, pick)
            self.notify(f"thinking → {level_name(pick)} for {plain(model)}")
        return pick

    async def _thinking_flow(self) -> None:
        """Worker: /thinking — the same menu the /models pick shows. Levels are
        the model's /api/show metadata (cached from the pick, fetched when
        unknown and the profile has an endpoint), else the generic
        none/medium/high; Enter remembers the pick, Escape keeps the current."""
        model, conn = self.model, self.model_conn
        levels = await self._resolve_model_levels(model, conn) or {}
        menu = levels if levels.get("values") else {"values": THINKING_LEVELS}
        pick = await self._pick_reasoning_level(model, conn, menu)
        if pick is not None:
            self.session.append("thinking", level=pick)
            self.apply_thinking_level()
        self.query_one("#prompt", PromptInput).focus()

    async def _sessions_flow(self) -> None:
        """Worker: pick any past session — the current folder's group
        always leads the menu."""
        pick = await self.push_screen_wait(
            SessionsModal(all_sessions(self.user_dir), self.session)
        )
        if pick is not None:
            await self._switch_session(pick)
        self.query_one("#prompt", PromptInput).focus()

    async def _switch_session(self, session: Session) -> None:
        """Resume a picked session: a different folder moves the cwd — the
        current session is NOT relocated (its folder is where it belongs;
        /cd moves a session, a switch leaves it) — then the file resumes
        the way on_mount does."""
        if session.path == self.session.path:
            self.notify(f"already on {session.name}")
            return
        folder = Path(session.cwd)
        if folder != Path.cwd():
            if not folder.is_dir():
                self.notify(f"folder is gone: {plain(str(folder))}", severity="error")
                return
            os.chdir(folder)
        await self._reset_transcript()
        await self._resume_session(session)

    # -- chat loop ---------------------------------------------------------

    def start_response(self, prompt: str | None) -> None:
        """A prompt is appended as the turn's user entry; None = the leaf
        already holds the new input (a skill's content, with the user's
        text before it)."""
        if prompt is not None:
            self.session.append("user", content=prompt)
        self._start_worker(self._respond(), random.choice(self._spinner_texts))

    def _start_worker(self, coro, label: str) -> None:
        """One streaming worker on the response group: stop the previous
        stream, arm the fresh stop event, show the working bar with its
        label. Escape aborts whatever runs here; a replaced response owns
        the bar."""
        if self._stop is not None:
            self._stop.set()  # a replaced response stops reading its old stream
        self._stop = threading.Event()
        working = self.query_one("#working", WorkingLine)
        working.set_label(label)
        working.display = True
        self._worker = self.run_worker(coro, group="response", exclusive=True)

    async def _say_error(self, message: str) -> None:
        """Mount a visible error row in the transcript, markup-escaped."""
        await self.say(Static(f"✗ {plain(message)}", classes="error"))

    def _finish_worker(self, stop: threading.Event | None) -> None:
        """Hide the working bar only when this worker still owns it, then
        refresh the footer — shared teardown of _respond and _compact_flow."""
        if self._stop is stop:  # a replaced response owns the bar now
            self.query_one("#working").display = False
        self.refresh_status()

    def system_message(self) -> dict:
        """The system prompt plus the project's AGENTS.md, re-read each turn —
        the model may edit it mid-session — plus the skills index: only
        title, description and path, so the model decides to load one."""
        text = SYSTEM_PROMPT
        agents_text = _read_agents_md()
        if agents_text:
            text += "\n\n" + agents_text
        section = skills_prompt(self.skills)
        if section:
            text += "\n\n" + section
        return {"role": "system", "content": text}

    def _context_rows(self) -> list[str]:
        """The /context menu's rows: what the next request sends, by category —
        measured at execution time, because nothing is cached between turns."""
        agents_text = _read_agents_md()
        messages = self.session.build_context() if self.session else []
        roles = [m["role"] for m in messages]
        counts = [
            f"{roles.count(r)} {r}" for r in ("user", "assistant", "tool") if roles.count(r)
        ]
        session_chars = sum(
            len(m.get("content") or "")
            + sum(len(c["function"]["arguments"] or "") for c in m.get("tool_calls") or [])
            for m in messages
        )
        cats: list[tuple[str, str, int]] = [
            ("system prompt", "the base instructions", len(SYSTEM_PROMPT)),
            (
                "AGENTS.md",
                f"loaded · {len(agents_text.splitlines())} lines · re-read each turn"
                if agents_text
                else "not found in the working directory",
                len(agents_text),
            ),
        ]
        if self.skills:
            cats.append(
                (
                    "skills",
                    " · ".join(s["name"] for s in self.skills),
                    len(skills_prompt(self.skills)),
                )
            )
        cats.append(
            (
                "session",
                " · ".join([f"{len(roles)} message{'s' if len(roles) != 1 else ''}"] + counts),
                session_chars,
            )
        )
        cats.append(("tools", " · ".join(t["name"] for t in TOOLS), len(json.dumps(TOOLS))))
        total = sum(chars for _, _, chars in cats)
        rows: list[str] = []
        for name, note, chars in cats:
            rows.append(f"[b]{name}[/]  [dim]{note}[/]")
            if chars:
                blocks = round(chars / total * 24) if total else 0
                rows.append(
                    f"[#9ecbff]{'█' * blocks}[/]  [dim]{chars:,} chars · ~{chars // 4:,} tok[/]"
                )
        rows.append(f"[b]total[/]  [dim]{total:,} chars · ~{total // 4:,} tok[/]")
        return rows

    async def _respond(self) -> None:
        """Worker: the agent loop — assemble the context (system prompt +
        AGENTS.md + the session path), stream; tool calls are coerced,
        validated, executed, their results appended to the session and fed
        back, and the stream resumes — until a response without tool calls
        ends the turn."""
        conn, model = self.model_conn, self.model
        effort = reasoning_effort(conn, self.user_dir, model)
        system = self.system_message()
        stop = self._stop  # identity: only the current response may hide the bar
        thinking: ThinkingBlock | None = None
        reply: Markdown | None = None
        reply_text = ""
        usage: dict | None = None
        gen_start: float | None = None  # first content byte: tok/s measures generation
        try:
            while True:
                stream = stream_chat(
                    conn, model, [system] + self.session.build_context(),
                    effort, stop, TOOLS,
                )
                calls: list[dict] = []
                async for kind, value in _iter_stream(stream):
                    if kind == "reasoning":
                        if thinking is None:
                            thinking = ThinkingBlock()
                            thinking.collapsed = False  # show the reasoning live
                            await self.say(thinking)
                        thinking.append(value)
                    elif kind == "content":
                        if reply is None:
                            reply = Markdown("")
                            await self.say(reply)
                            gen_start = time.perf_counter()
                        reply_text += value
                        await reply.append(value)
                    elif kind == "tool_call":
                        calls.append(value)
                    elif kind == "usage":
                        usage = value
                    # keep the growing reply in view while the user follows it
                    self._keep_bottom()
                if thinking is not None:
                    thinking.collapsed = True
                    thinking = None
                self._record_usage(usage, gen_start)
                usage, gen_start = None, None
                self.refresh_status()  # the footer follows each leg, not only the loop's end
                if not calls:
                    break
                # a tool turn: record it, run every call, feed the results back
                self.session.append("assistant", content=reply_text)
                for call in calls:
                    self.session.append(
                        "tool_call", callId=call["id"], name=call["name"],
                        arguments=call["arguments"],
                    )
                for call in calls:
                    # live telemetry: while a call runs, the bar names it
                    self.query_one("#working", WorkingLine).set_label(
                        self._tool_label(call)
                    )
                    started = time.perf_counter()
                    output, diff = await asyncio.to_thread(self._run_tool, call)
                    elapsed = time.perf_counter() - started
                    # secs rides the record so a resumed card shows the real duration
                    self.session.append("tool_result", callId=call["id"],
                                        content=output, secs=round(elapsed, 1))
                    await self.say(
                        ToolCall(call["name"], call["arguments"], output, elapsed, diff)
                    )
                # this turn ended in tool calls — the next leg is a new turn,
                # so the working bar picks a fresh phrase for the resumed stream
                self.query_one("#working", WorkingLine).set_label(
                    random.choice(self._spinner_texts)
                )
                reply, reply_text = None, ""
        except (OSError, ValueError) as err:  # unreachable / bad JSON / HTTP error
            await self._say_error(str(err))
        finally:
            if reply_text:  # keep the turn (partial on abort) for the next request
                self.session.append("assistant", content=reply_text)
            self._finish_worker(stop)

    def _run_tool(self, call: dict) -> tuple[str, str | None]:
        """Coerce, validate, execute — a validation failure is feedback, not a
        crash: the terse error becomes the tool result and the model retries.
        Returns (result, diff): the diff only feeds the ToolCall card, and the
        stop event rides along so Escape kills a running bash command."""
        schema = TOOLS_BY_NAME.get(call["name"])
        if schema is None:
            return f"unknown tool: {call['name']}", None
        try:
            args = json.loads(call["arguments"] or "{}")
        except ValueError:
            return "arguments: invalid JSON", None
        if not isinstance(args, dict):
            return "arguments: expected object", None
        args = coerce(args, schema)
        errors = validate(args, schema)
        if errors:
            return "\n".join(errors), None
        return execute(call["name"], args, Path.cwd(), self._stop)

    def _tool_label(self, call: dict) -> str:
        """The working bar's live text while one call runs — 'bash · uv run
        pytest' — the command for bash, the path for the file tools."""
        try:
            args = json.loads(call["arguments"] or "{}")
        except ValueError:
            args = {}
        detail = str(args.get("command" if call["name"] == "bash" else "path") or "")
        shown = detail if len(detail) <= 48 else detail[:45] + "…"
        return f"{call['name']} · {shown}"

    def _leg_cost(self, usage: dict) -> float | None:
        """One leg's USD cost at the current model's cached per-token prices —
        None when the provider exposes none (Ollama): unknown is rendered —,
        never a fake $0.00."""
        caps = self.model_caps()
        p_in, p_out = caps.get("promptPrice"), caps.get("completionPrice")
        if p_in is None and p_out is None:
            return None
        return (usage.get("prompt_tokens") or 0) * (p_in or 0) + (
            usage.get("completion_tokens") or 0
        ) * (p_out or 0)

    def _record_usage(self, usage: dict | None, gen_start: float | None) -> None:
        if not usage:
            return
        self.tokens_in += usage.get("prompt_tokens") or 0
        self.tokens_out += usage.get("completion_tokens") or 0
        self.ctx_tokens = usage.get("prompt_tokens")
        tok_s = None
        if gen_start is not None and usage.get("completion_tokens"):
            elapsed = time.perf_counter() - gen_start
            if elapsed > 0:
                tok_s = usage["completion_tokens"] / elapsed
                self.tok_s = tok_s
        cost = self._leg_cost(usage)
        if cost is not None:
            self.cost_usd += cost
        self.session.append(  # the footer restores from these on resume
            "usage",
            promptTokens=usage.get("prompt_tokens"),
            completionTokens=usage.get("completion_tokens"),
            tokPerSec=None if tok_s is None else round(tok_s, 1),
            costUsd=None if cost is None else round(cost, 8),
        )

    # -- compaction ----------------------------------------------------------

    def _compact_boundary(self) -> int | None:
        """Index into the root-to-leaf path of the first KEPT entry: the last
        user entry (the current exchange stays verbatim), else the last
        assistant entry (a one-prompt marathon summarizes its tool loop,
        keeping the final reply). Both are protocol-safe slice starts —
        never mid tool_call/tool_result pair, which servers reject. None =
        nothing above the boundary worth summarizing."""
        path = path_entries(self.session.entries, self.session.leaf)
        for kind in ("user", "assistant"):
            cut = max((j for j, e in enumerate(path) if e["type"] == kind), default=None)
            if cut is not None and any(e["type"] in ("user", "assistant") for e in path[:cut]):
                return cut
        return None

    async def _compact_flow(self, cut: int) -> None:
        """Worker: /compact — one summarize request over everything below the
        boundary, then a compaction entry that becomes the context's new
        root. All-or-nothing: entries land only on a complete, non-empty
        brief — an abort or error leaves the session exactly as it was, and
        the pre-compaction path survives in the file for a future rewind."""
        conn, model = self.model_conn, self.model
        stop = self._stop  # identity: only the current response may hide the bar
        path = path_entries(self.session.entries, self.session.leaf)
        summarized = path[:cut]
        messages = (
            [{"role": "system", "content": COMPACT_PROMPT}]
            + session_context(summarized, summarized[-1]["id"])
            + [{"role": "user", "content": "Write the brief now."}]
        )
        summary = ""
        usage: dict | None = None
        gen_start: float | None = None
        started = time.perf_counter()
        try:
            stream = stream_chat(conn, model, messages, stop=stop)  # no tools, no thinking
            async for kind, value in _iter_stream(stream):
                if kind == "content":
                    if gen_start is None:
                        gen_start = time.perf_counter()
                    summary += value
                elif kind == "usage":
                    usage = value
            if not summary.strip():
                await self._say_error("empty summary — session left untouched")
                return
            self._record_usage(usage, gen_start)  # the summarize leg is real spend
            comp = self.session.append(
                "compaction",
                summary=summary,
                keptFrom=path[cut]["id"],
                turns=sum(1 for e in summarized if e["type"] == "user"),
                tok=(usage or {}).get("completion_tokens"),
                inTok=(usage or {}).get("prompt_tokens"),
                secs=round(time.perf_counter() - started, 1),
            )
            self.ctx_tokens = comp["tok"]  # the gauge reads the new root until the next leg
            await self.say(self._compact_card(comp))
            self.notify("compacted — the model continues from the brief")
        except (OSError, ValueError) as err:  # unreachable / bad JSON / HTTP error
            await self._say_error(str(err))
        finally:
            self._finish_worker(stop)

    def _compact_card(self, entry: dict) -> CompactionCard:
        """The transcript's marker — a harness header (compacted turns,
        tokens in → out) above the brief rendered like any normal reply;
        nothing to reveal, nothing to toggle."""
        def count(value: object) -> str:
            return "—" if value is None else f"{value:,}"

        turns = entry.get("turns") or 0
        label = (
            f"⧗ compacted {turns} turn{'' if turns == 1 else 's'} — "
            f"{count(entry.get('inTok'))} tok in → {count(entry.get('tok'))} tok out"
        )
        return CompactionCard(label, entry.get("summary") or "")

    # -- mouse selection -----------------------------------------------------

    def on_text_selected(self) -> None:
        """The screen posts this on every mouse-up; a real drag-selection
        copies and toasts, a plain click does nothing. shortcut: OSC 52 —
        plain conhost ignores it; the internal clipboard is still set."""
        text = self.screen.get_selected_text()
        if not text:
            return
        self.copy_to_clipboard(text)
        self.notify("Copied to Clipboard!", timeout=2)

    # -- thinking level -----------------------------------------------------

    def current_effort(self) -> object | None:
        """The thinking level the next request sends, as the UI names it — the
        remembered per-model pick, else the connection default. Booleans stay
        on/off here; the request mapping happens in chat.reasoning_effort."""
        if self.model is None or self.model_conn is None:
            return None
        pick = load_model_reasoning(self.user_dir, self.model_conn["api_url"], self.model)
        return self.model_conn.get("reasoning_effort") if pick is None else pick

    def thinking_display(self) -> str:
        effort = self.current_effort()
        return "—" if effort is None else level_name(effort)

    def effort_class(self, effort: object) -> int:
        """The editor border's three colors: off-ish, medium, everything hotter."""
        return {False: 0, "none": 0, "low": 0, "medium": 1}.get(effort, 2)

    def apply_thinking_level(self) -> None:
        effort = self.current_effort()
        index = 0 if effort is None else self.effort_class(effort)
        self.query_one("#prompt").set_classes(f"think-{index}")
        self.refresh_status()

    # -- bindings ----------------------------------------------------------

    def action_toggle_tools(self) -> None:
        for tool in self.query(ToolCall):
            tool.collapsed = not tool.collapsed

    def action_toggle_thinking(self) -> None:
        for block in self.query(ThinkingBlock):
            block.collapsed = not block.collapsed

    async def action_abort(self) -> None:
        if self._is_streaming():
            if self._stop is not None:
                self._stop.set()  # the reader thread exits at its next byte
            if self._worker is not None:
                self._worker.cancel()
            await self.say(Static("[i]⏹ stopped[/]", classes="aborted"))
            return
        if self.query_one("#palette", OptionList).display:
            self._hide_palette()  # dismiss the overlay, the draft survives
            return
        # nothing to stop, no palette: clear the editor
        editor = self.query_one("#prompt", PromptInput)
        editor.load_text("")
        self._hist_index = None  # a cleared editor starts history over


def main() -> None:
    PebbleApp().run()
