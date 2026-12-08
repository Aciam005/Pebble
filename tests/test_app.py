"""Smoke tests driven through Textual's Pilot: the conversation loop works end
to end. Chat streams come from a fake stream_chat — no model, no network."""

import itertools
import json
import re
import shutil
import sys
import threading
import time
from pathlib import Path

from pebble import __version__
from pebble.app import COMMANDS, PebbleApp, workspace_files
from pebble.chat import reasoning_effort, stream_chat
from pebble.connections import (
    REASONING_EFFORT,
    SPINNER_TEXTS,
    fetch_models,
    fetch_reasoning_levels,
    load_connections,
    load_last_model,
    load_model_caps,
    load_model_reasoning,
    load_spinner_texts,
    model_caps,
    save_connection,
    save_last_model,
    save_model_caps,
    save_model_reasoning,
    show_url,
)
from pebble.screens import (
    ContextModal,
    ModelsModal,
    ProviderModal,
    ReasoningModal,
    SessionsModal,
)
from pebble.session import Session, all_sessions, session_context, sessions_dir
from pebble.skills import load_skills
from pebble.tools import (
    SYSTEM_PROMPT,
    TOOLS,
    TOOLS_BY_NAME,
    _bash,
    _cap,
    coerce,
    execute,
    validate,
)
from pebble.widgets import (
    Banner,
    CompactionCard,
    StatusBar,
    ThinkingBlock,
    ToolCall,
    Transcript,
    UserMessage,
    WorkingLine,
    context_bar,
    plain,
)
from textual.content import Content
from textual.events import TextSelected
from textual.geometry import Offset
from textual.selection import Selection
from textual.widgets import Button, Input, Markdown, OptionList, Static, TextArea
from textual.widgets._toast import Toast  # private path — Textual doesn't export it


def _connected_app(user_dir, model="gpt-oss:20b"):
    """An app whose model is already picked — the chat tests never touch /models."""
    app = PebbleApp(user_dir=user_dir)
    app.model = model
    app.model_conn = {
        "api_url": "https://ollama.com/v1",
        "api_key": "",
        "name": "ollama.com",
        "reasoning_effort": "high",
        "profile": "ollama",
    }
    return app


async def test_prompt_streams_reasoning_reply_and_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [
                ("reasoning", "Need to say hello."),
                ("content", "Hello "),
                ("content", "there."),
                ("usage", {"prompt_tokens": 5, "completion_tokens": 2}),
            ]
        ),
    )
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert app.query_one(Markdown).source == "Hello there."
        block = app.query_one(ThinkingBlock)
        assert block._text == "Need to say hello."
        # the rendered body, not just the attribute — query_one(Static) once matched
        # CollapsibleTitle (also a Static), and reasoning vanished on collapse
        assert str(block.query_one(".dim-italic").content) == "Need to say hello."
        assert block.collapsed is True  # folded once the reply lands
        assert app.session.build_context() == [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "Hello there."},
        ]
        assert app.tokens_in == 5
        assert app.tokens_out == 2
        assert app.tok_s is not None  # measured from the first content byte
        stats = app.query_one("#status", StatusBar).last_stats
        assert "↑[b]5[/]" in stats and "↓[b]2[/]" in stats


async def test_transcript_follows_and_jump_button(tmp_path, monkeypatch):
    # the transcript follows the stream; scrolling away stops it (the button
    # appears), new content never yanks the reader back, the button resumes
    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        yield ("content", "line\n\n" * 60)  # taller than the 24-row terminal
        yield ("usage", {"prompt_tokens": 5, "completion_tokens": 2})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        transcript = app.query_one("#transcript", Transcript)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()  # scroll_end defers past one refresh
        assert transcript.follow  # followed the tall reply to its end
        assert transcript.scroll_y == transcript.max_scroll_y > 0
        assert not transcript._dock.display

        transcript.scroll_to(y=0, animate=False)  # the user reads history
        await pilot.pause()
        assert not transcript.follow and transcript._dock.display
        assert transcript._jump.region.right >= 70  # right-placed — a docked
        # leaf always lands at x=0, so the wrapper's align must do the work

        editor.load_text("more")  # new content lands without yanking
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert transcript.scroll_y == 0

        await pilot.click("#jump")
        await pilot.pause()
        assert transcript.follow  # back at the end, following again
        assert transcript.scroll_y == transcript.max_scroll_y > 0
        assert not transcript._dock.display


def test_banner_shows_the_package_version():
    # the banner is where the user reads the version — the single source
    assert f"v{__version__}" in str(Banner().content)


async def test_history_carries_the_previous_turn(tmp_path, monkeypatch):
    calls = []
    seen_tools = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        seen_tools.append(tools)
        yield ("content", f"reply {len(calls)}")
        yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("first")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        editor.load_text("second")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        # every request leads with the system prompt + AGENTS.md and the schemas
        assert calls[0][0]["role"] == "system"
        assert calls[0][0]["content"].startswith("You are an expert coding assistant")
        assert "# AGENTS.md" in calls[0][0]["content"]
        assert seen_tools == [TOOLS, TOOLS]
        assert calls[0][-1] == {"role": "user", "content": "first"}
        assert [m["role"] for m in calls[1]] == ["system", "user", "assistant", "user"]
        assert calls[1][-1] == {"role": "user", "content": "second"}
        assert app.tokens_in == 2  # session totals accumulate across responses


async def test_escape_stops_the_stream(tmp_path, monkeypatch):
    # the stream is HELD open, not timed: a 1s fake stream once finished before
    # the escape key was processed, and the abort never landed (flaky red)
    release = threading.Event()

    def held(conn, model, messages, effort=None, stop=None, tools=None):
        release.wait(timeout=5)
        yield ("content", "done")

    monkeypatch.setattr("pebble.app.stream_chat", held)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("stop me")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("escape")
        for _ in range(100):  # the abort row mounts asynchronously
            if app.query(".aborted"):
                break
            await pilot.pause(0.02)

        assert len(app.query(".aborted")) == 1
        release.set()
        await app.workers.wait_for_complete()


async def test_working_bar_shows_a_phrase_and_hides_when_done(tmp_path, monkeypatch):
    release = threading.Event()

    def blocked(conn, model, messages, effort=None, stop=None, tools=None):
        release.wait(timeout=5)  # hold the stream open: the bar must be visible
        yield ("content", "done")

    monkeypatch.setattr("pebble.app.stream_chat", blocked)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await pilot.pause()

        bar = app.query_one("#working", WorkingLine)
        assert bar.display is True  # shown while the model works
        assert str(bar._label.content) in SPINNER_TEXTS  # a phrase from the list
        # the phrase must RENDER beside the diamond, not just sit in storage —
        # Textual's default width fills the container, which once pushed the
        # label off-screen while every content assert stayed green
        label, diamond = bar._label, bar._diamond
        assert label.region.x > diamond.region.x
        assert label.region.width == len(str(label.content))  # auto-sized, on-screen
        bar.set_label("no [/] swallowing [b]this")  # the file is user-editable
        assert str(bar._label.content) == plain("no [/] swallowing [b]this")

        release.set()
        await app.workers.wait_for_complete()
        assert bar.display is False  # hidden once the reply lands


def test_context_bar_fills_and_warns_by_load():
    assert "—" in context_bar(None) and "█" not in context_bar(None)  # unknown, not zero
    assert context_bar(5).endswith("5/500k")  # small counts stay exact
    assert context_bar(60_000).count("█") == 1  # 1.2 cells → 1
    assert "#d29a3a" in context_bar(250_000)  # amber ≥ 50%
    assert "#f26d6d" in context_bar(400_000)  # red ≥ 80%
    over = context_bar(600_000)
    assert over.count("█") == 10 and "░" not in over  # capped at the peg
    # a real model limit replaces the peg — 28k against a 16k model is red now
    tight = context_bar(28_000, 16_384)
    assert "#f26d6d" in tight and "28k/16k" in tight
    assert context_bar(600_000, 16_384).count("█") == 10  # capped at the model's limit
    assert context_bar(4_000, 16_384).endswith("4k/16k")  # blue under half of the real limit


def test_user_dir_defaults_to_the_global_home():
    # one install serves every folder: storage lives in ~/.pebble (like
    # ~/.claude), the cwd only names where the work happens
    assert PebbleApp().user_dir == Path.home() / ".pebble"


async def test_footer_context_bar_tracks_the_last_request(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [
                ("content", "Hello there."),
                ("usage", {"prompt_tokens": 60_000, "completion_tokens": 2}),
            ]
        ),
    )
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        bar = app.query_one(".ctx", Static)
        assert "—" in str(bar.content)  # nothing served yet: unknown, not zero
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert app.ctx_tokens == 60_000
        assert "60k/500k" in str(bar.content)
        # rendered order: stats | ctx | cwd — pin the regions, not just storage
        stats, ctx, cwd = (app.query_one(c, Static) for c in (".stats", ".ctx", ".cwd"))
        assert stats.region.right <= ctx.region.x
        assert ctx.region.right <= cwd.region.x

        editor.load_text("/new")
        await pilot.press("enter")
        await pilot.pause()
        assert app.ctx_tokens is None  # a fresh session has served nothing
        assert "—" in str(bar.content)


async def test_model_caps_drive_the_gauge_cost_and_resume(tmp_path, monkeypatch):
    # a priced, limited model: the gather's data[] entry carries caps, the
    # pick caches them, the gauge follows the real limit, usage prices into
    # real dollars, and both restore from the files on a fresh boot
    monkeypatch.setattr(
        "pebble.screens.fetch_models",
        lambda conn: [{
            "id": "qwen3:8b",
            "context_length": 16_384,
            "pricing": {"prompt": "2.5e-6", "completion": "1e-5"},
        }],
    )
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [
                ("content", "Hello there."),
                ("usage", {"prompt_tokens": 28_000, "completion_tokens": 2_000}),
            ]
        ),
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://openrouter.example/v1", "k")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])
        await pilot.press("enter")  # pick qwen3:8b — caps ride the pick into model_prefs
        await app.workers.wait_for_complete()

        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        # 28k against a 16k model: red and over, not calm blue against a 500k peg
        bar = app.query_one(".ctx", Static)
        assert "28k/16k" in str(bar.content) and "#f26d6d" in str(bar.content)
        # real prices: 28k×$2.5e-6 + 2k×$1e-5 = $0.09
        stats = app.query_one("#status", StatusBar).last_stats
        assert "$0.09" in stats
        usage_entry = next(e for e in reversed(app.session.entries) if e["type"] == "usage")
        assert usage_entry["costUsd"] == 0.09  # recorded per leg

    # a fresh boot: the session restores the spend, the prefs the caps
    resumed = PebbleApp(user_dir=user_dir)
    async with resumed.run_test() as pilot:
        assert resumed.model == "qwen3:8b"  # the pick returns with the session
        assert resumed.cost_usd == 0.09
        stats = resumed.query_one("#status", StatusBar).last_stats
        assert "$0.09" in stats
        assert "28k/16k" in str(resumed.query_one(".ctx", Static).content)


async def test_prompt_without_a_model_is_rejected(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hello")
        await pilot.press("enter")
        await pilot.pause()

        assert len(app.query(UserMessage)) == 0  # not even echoed
        assert app.session.build_context() == []
        assert app._worker is None  # no request was started


async def test_connect_saves_connection_to_user_folder(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/connect")
        await pilot.press("enter")  # runs /connect → provider menu
        await pilot.press("enter")  # pick Custom (OpenAI-Compatible)
        app.screen.query_one("#url", Input).value = "http://localhost:11434/v1"
        app.screen.query_one("#key", Input).value = "ollama"
        await pilot.press("enter")  # save
        await app.workers.wait_for_complete()

        saved = json.loads((tmp_path / "user" / "connections.json").read_text(encoding="utf-8"))
        assert saved == [
            {
                "api_url": "http://localhost:11434/v1",
                "api_key": "ollama",
                "name": "localhost:11434",
                "reasoning_effort": "high",
                "profile": "custom",
            }
        ]
        assert app.connections == saved


async def test_connect_ollama_profile_prefills_the_cloud_url(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/connect")
        await pilot.press("enter")  # runs /connect → provider menu
        await pilot.press("down")  # move to the Ollama profile
        await pilot.press("enter")  # pick Ollama
        assert app.screen.query_one("#url", Input).value == "https://ollama.com/v1"
        app.screen.query_one("#key", Input).value = "sk-ollama"
        await pilot.press("enter")  # save
        await app.workers.wait_for_complete()

        saved = json.loads((tmp_path / "user" / "connections.json").read_text(encoding="utf-8"))
        assert saved == [
            {
                "api_url": "https://ollama.com/v1",
                "api_key": "sk-ollama",
                "name": "ollama.com",
                "reasoning_effort": "high",
                "profile": "ollama",
            }
        ]


async def test_models_menu_gathers_and_picks_from_all_connections(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}, {"id": "qwen3:8b"}])
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")  # opens the picker
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])  # fetch (mocked) done
        assert modal.query_one("#models", OptionList).option_count == 2
        await pilot.press("enter")  # pick the first model
        await app.workers.wait_for_complete()  # the pick is applied

        assert app.model == "gpt-oss:20b"
        assert app.model_conn["name"] == "localhost:11434"
        assert "gpt-oss:20b" in app.query_one("#status", StatusBar).last_stats


async def test_models_menu_shows_connection_errors_in_the_list(tmp_path, monkeypatch):
    def boom(conn):
        raise OSError("HTTP Error 404: Not Found")

    monkeypatch.setattr("pebble.screens.fetch_models", boom)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])  # fetch (mocked) done

        options = modal.query_one("#models", OptionList)
        assert options.option_count == 1  # the error row, not a bare "(no models)"
        assert "404" in str(options.get_option_at_index(0).prompt)
        assert modal.rows == []
        await pilot.press("escape")  # close without a pick
        await app.workers.wait_for_complete()

        assert app.model is None  # nothing was picked


async def test_models_menu_shows_a_timeout_error_row(tmp_path, monkeypatch):
    def slow(conn):
        time.sleep(0.3)
        return [{"id": "never-listed"}]

    monkeypatch.setattr("pebble.screens.fetch_models", slow)
    monkeypatch.setattr("pebble.screens.GATHER_TIMEOUT", 0.1)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])  # timeout fires

        options = modal.query_one("#models", OptionList)
        assert "timed out" in str(options.get_option_at_index(0).prompt)
        assert modal.rows == []


async def test_gather_survives_the_mount_race(tmp_path, monkeypatch):
    # regression: _gather used to check is_mounted, which stays False until the
    # mount completes — live, the worker's first tick could land there and the
    # menu died on "gathering…". Dismissal is the only valid stop signal.
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}])
    monkeypatch.setattr(ModelsModal, "is_mounted", property(lambda self: False))
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])

        assert modal.query_one("#models", OptionList).option_count == 1
        await pilot.press("enter")  # picking still works
        await app.workers.wait_for_complete()
        assert app.model == "gpt-oss:20b"


async def test_gather_runs_connections_in_parallel(tmp_path, monkeypatch):
    # regression: the gather looped sequentially — one hung connection froze
    # every healthy one behind it for its whole GATHER_TIMEOUT. The slow
    # connection is listed FIRST on purpose.
    release = threading.Event()

    def fake(conn):
        if conn["name"] == "localhost:11434":
            release.wait(10)  # hang until the test lets go — bounded, never a stuck test
            return [{"id": "slow-model"}]
        return [{"id": "fast-model"}]

    monkeypatch.setattr("pebble.screens.fetch_models", fake)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    save_connection(user_dir, "https://fast.example.com/v1", "k")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        options = modal.query_one("#models", OptionList)

        # the healthy connection's row lands while the slow one still hangs
        for _ in range(200):
            if any(
                "fast-model" in str(options.get_option_at_index(i).prompt)
                for i in range(options.option_count)
            ):
                break
            await pilot.pause()
        assert modal.rows == [("fast-model", app.connections[1])]
        assert not modal.gather_worker.is_finished  # the slow one is still pending

        release.set()
        await app.workers.wait_for_complete([modal.gather_worker])
        # completion order: the healthy endpoint never queued behind the hung one
        assert modal.rows == [
            ("fast-model", app.connections[1]),
            ("slow-model", app.connections[0]),
        ]


async def test_a_landing_mid_browse_keeps_the_highlighted_row(tmp_path, monkeypatch):
    # regression: the per-landing refresh used to rebuild via clear_options —
    # scroll and highlight reset to 0, yanking a user browsing the fast rows
    # back to the top the moment a slow connection landed (the highlighted row
    # and the visible window disagreeing until the user re-arrived)
    release = threading.Event()

    def fake(conn):
        if conn["name"] == "localhost:11434":
            release.wait(10)  # hang until the test lets go — bounded, never a stuck test
            return [{"id": "slow-model"}]
        return [{"id": f"fast-{i}"} for i in range(12)]

    monkeypatch.setattr("pebble.screens.fetch_models", fake)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    save_connection(user_dir, "https://fast.example.com/v1", "k")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        options = modal.query_one("#models", OptionList)
        for _ in range(200):  # the fast rows land while the slow one hangs
            if options.option_count and "fast-0" in str(options.get_option_at_index(0).prompt):
                break
            await pilot.pause()
        for _ in range(8):
            await pilot.press("down")
        await pilot.pause()
        assert options.highlighted == 8  # the user is mid-list

        release.set()  # the slow connection lands mid-browse
        await app.workers.wait_for_complete([modal.gather_worker])
        await pilot.pause()
        assert options.highlighted == 8  # the user's row survived the landing
        # and the window still shows it — the highlight never slips below view
        line = options._index_to_line[options.highlighted]
        top = options.scroll_offset.y
        assert top <= line < top + options.size.height


async def test_arrows_wrap_and_the_window_follows(tmp_path, monkeypatch):
    # ↑ at the top lands on the LAST model — the wrap is deliberate; what
    # used to look like a wrap bug was the follow-scroll (the menu didn't
    # fit its own list), so the pin is the wrap AND the window tracking it
    monkeypatch.setattr(
        "pebble.screens.fetch_models", lambda conn: [{"id": f"m{i:02}"} for i in range(30)]
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])
        options = modal.query_one("#models", OptionList)
        assert options.highlighted == 0

        await pilot.press("up")  # wraps to the bottom — and the window follows
        await pilot.pause()
        assert options.highlighted == 29
        line = options._index_to_line[options.highlighted]
        top = options.scroll_offset.y
        assert top <= line < top + options.scrollable_content_region.height

        await pilot.press("down")  # wraps back to the top
        await pilot.pause()
        assert options.highlighted == 0
        assert options.scroll_offset.y == 0

        for _ in range(29):  # walk to the bottom, one row per press
            await pilot.press("down")
        await pilot.pause()
        assert options.highlighted == 29
        await pilot.press("down")  # at the bottom: wraps to the top again
        await pilot.pause()
        assert options.highlighted == 0
        assert options.scroll_offset.y == 0


async def test_a_click_that_picks_nothing_keeps_the_arrows_on_the_search(tmp_path, monkeypatch):
    # regression: the modal's OptionList was focusable — a click on a row that
    # picks nothing (an error row; a folder heading in /sessions) handed the
    # list the keyboard, and ↑/↓ became Textual's own wrap-around cursor
    # actions, bypassing the clamp. The palette's can_focus = False keeps
    # every click from stealing the arrows.
    def boom(conn):
        raise OSError("HTTP Error 404: Not Found")

    monkeypatch.setattr("pebble.screens.fetch_models", boom)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])
        search = modal.query_one("#search", Input)
        assert app.focused is search

        await pilot.click("#models", offset=(5, 0))  # the error row — disabled
        assert app.screen is modal  # a disabled row picks nothing, the menu stays
        assert app.focused is search  # and the click stole no focus
        await pilot.press("escape")
        await app.workers.wait_for_complete()


async def test_the_modal_fits_its_own_list(tmp_path, monkeypatch):
    # regression: #menu's max-height (16) was smaller than its own content —
    # label + margins + the 3-row bordered search Input + the 8-row list +
    # border/padding = 18 — so the menu clamped: the list's last content row
    # painted over the menu's padding and its border row over the menu's
    # border. The follow window counted those rows as visible while the user
    # saw the highlight sink into the border — "one row too short".
    monkeypatch.setattr(
        "pebble.screens.fetch_models", lambda conn: [{"id": f"m{i:02}"} for i in range(30)]
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])
        menu = modal.query_one("#menu")
        options = modal.query_one("#models", OptionList)

        # the whole list lives inside the menu's box — nothing paints over the border
        assert options.region.y + options.region.height <= menu.region.y + menu.region.height - 1
        # and the walk to the bottom keeps the highlight inside the real window
        for _ in range(29):
            await pilot.press("down")
        await pilot.pause()
        line = options._index_to_line[options.highlighted]
        top = options.scroll_offset.y
        assert top <= line < top + options.scrollable_content_region.height


async def _open_ollama_models(pilot, app):
    """Shared setup: an Ollama connection is already saved; open /models and gather."""
    editor = app.query_one("#prompt", TextArea)
    editor.load_text("/models")
    await pilot.press("enter")  # opens the picker
    modal = app.screen
    await app.workers.wait_for_complete([modal.gather_worker])  # fetch (mocked) done
    return modal


async def test_ollama_pick_opens_the_thinking_menu_and_remembers_the_level(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}])
    monkeypatch.setattr(
        "pebble.app.fetch_reasoning_levels",
        lambda conn, model: {"values": ["low", "medium", "high"], "default": "medium"},
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # pick gpt-oss:20b → the thinking menu opens
        await pilot.pause()
        assert isinstance(app.screen, ReasoningModal)
        await pilot.press("enter")  # Enter confirms the highlighted model default
        await app.workers.wait_for_complete()

        assert app.model == "gpt-oss:20b"
        prefs = json.loads((user_dir / "model_prefs.json").read_text(encoding="utf-8"))
        assert prefs == {"https://ollama.com/v1|gpt-oss:20b": {"thinking": "medium"}}


async def test_thinking_menu_escape_keeps_the_model_default(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}])
    monkeypatch.setattr(
        "pebble.app.fetch_reasoning_levels",
        lambda conn, model: {"values": ["low", "medium", "high"], "default": "medium"},
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # pick the model
        await pilot.pause()
        await pilot.press("escape")  # keep the model default
        await app.workers.wait_for_complete()

        assert app.model == "gpt-oss:20b"  # the pick stands
        assert not (user_dir / "model_prefs.json").exists()


async def test_shift_tab_is_a_noop_after_a_model_pick(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}])
    monkeypatch.setattr(
        "pebble.app.fetch_reasoning_levels",
        lambda conn, model: {"values": ["low", "medium", "high"], "default": "medium"},
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # pick the model → the thinking menu opens
        await pilot.pause()
        await pilot.press("escape")  # keep the model default; nothing remembered yet
        await app.workers.wait_for_complete()

        editor = app.query_one("#prompt", TextArea)
        await pilot.press("shift+tab")  # dead by design: Textual's default would steal focus
        await pilot.pause()

        assert app.focused is editor  # the editor keeps its keys
        assert not (user_dir / "model_prefs.json").exists()  # and the level, untouched


async def test_model_without_thinking_metadata_skips_the_menu(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "clef:27b"}])
    monkeypatch.setattr("pebble.app.fetch_reasoning_levels", lambda conn, model: None)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # pick the model
        await app.workers.wait_for_complete()

        assert app.model == "clef:27b"
        assert not isinstance(app.screen, ReasoningModal)
        assert not (user_dir / "model_prefs.json").exists()


async def test_ollama_pick_caches_the_show_context_length(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "clef:27b"}])
    monkeypatch.setattr(
        "pebble.app.fetch_reasoning_levels",
        lambda conn, model: {"contextLength": 32_768},  # context only — no thinking values
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # pick clef:27b — a values-less payload opens no menu
        await app.workers.wait_for_complete()

        assert not isinstance(app.screen, ReasoningModal)
        prefs = json.loads((user_dir / "model_prefs.json").read_text(encoding="utf-8"))
        assert prefs["https://ollama.com/v1|clef:27b"] == {"contextLength": 32768}
        assert app.model_caps() == {"contextLength": 32768}
        # Ollama exposes no prices: the cost cell stays —, never a fake $0.00
        assert "tok/s  [dim]•[/]  —  [dim]•[/]" in app.query_one("#status", StatusBar).last_stats


async def test_thinking_command_opens_the_levels_menu(tmp_path, monkeypatch):
    fetches = 0

    def fake_levels(conn, model):
        nonlocal fetches
        fetches += 1
        return {"values": ["low", "medium", "high"], "default": "medium"}

    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}])
    monkeypatch.setattr("pebble.app.fetch_reasoning_levels", fake_levels)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # pick gpt-oss:20b → the thinking menu opens
        await pilot.pause()
        await pilot.press("escape")  # keep the model default
        await app.workers.wait_for_complete()

        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/thinking")
        await pilot.press("enter")  # the menu again, from the cached levels
        await pilot.pause()
        assert isinstance(app.screen, ReasoningModal)
        assert fetches == 1  # cached from /models — no duplicate /api/show fetch
        await pilot.press("escape")  # keep the current level — nothing saved
        await app.workers.wait_for_complete()

        assert not (user_dir / "model_prefs.json").exists()


async def test_thinking_command_falls_back_to_generic_levels(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "clef:27b"}])
    monkeypatch.setattr("pebble.app.fetch_reasoning_levels", lambda conn, model: None)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # metadata-less → no menu after the pick
        await app.workers.wait_for_complete()
        assert not isinstance(app.screen, ReasoningModal)

        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/thinking")
        await pilot.press("enter")  # the fetch finds nothing → generic none/medium/high
        await pilot.pause()
        assert isinstance(app.screen, ReasoningModal)
        await pilot.press("enter")  # the highlighted generic level: none
        await app.workers.wait_for_complete()

        prefs = json.loads((user_dir / "model_prefs.json").read_text(encoding="utf-8"))
        assert prefs == {"https://ollama.com/v1|clef:27b": {"thinking": "none"}}
        last = app.session.entries[-1]
        assert last["type"] == "thinking" and last["level"] == "none"  # recorded
        assert "think-0" in editor.classes  # the border follows the pick


async def test_thinking_levels_survive_fetch_errors_and_boolean_false_picks(tmp_path, monkeypatch):
    def boom(conn, model):
        raise OSError("offline")

    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "bool-model"}])
    monkeypatch.setattr("pebble.app.fetch_reasoning_levels", boom)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        await _open_ollama_models(pilot, app)
        await pilot.press("enter")  # failed /api/show must not undo or block the pick
        await app.workers.wait_for_complete()
        assert app.model == "bool-model"
        assert not isinstance(app.screen, ReasoningModal)

        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/thinking")
        await pilot.press("enter")  # failed /api/show falls back to generic levels
        await pilot.pause()
        assert isinstance(app.screen, ReasoningModal)
        assert app.screen.levels == {"values": ("none", "medium", "high")}
        await pilot.press("escape")
        await app.workers.wait_for_complete()

        monkeypatch.setattr(
            "pebble.app.fetch_reasoning_levels",
            lambda conn, model: {"values": [False, True], "default": True},
        )
        editor.load_text("/thinking")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("up")  # move from default True (index 1) to False (index 0)
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert load_model_reasoning(user_dir, "https://ollama.com/v1", "bool-model") is False
        last = app.session.entries[-1]
        assert last["type"] == "thinking" and last["level"] is False


async def test_connect_escape_closes_menu_without_saving(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/connect")
        await pilot.press("enter")
        await pilot.press("escape")  # close the provider menu
        await app.workers.wait_for_complete()

        assert not isinstance(app.screen, ProviderModal)
        assert not (tmp_path / "user" / "connections.json").exists()


# -- tools: coercion, validation, execution ---------------------------------


def test_coerce_fixes_loose_model_output():
    read = TOOLS_BY_NAME["read"]
    assert coerce({"path": "f.txt", "limit": "50"}, read)["limit"] == 50
    assert coerce({"path": "f.txt", "offset": None}, read) == {"path": "f.txt"}
    bash = TOOLS_BY_NAME["bash"]
    assert coerce({"command": "ls", "timeout": "10"}, bash)["timeout"] == 10


def test_validate_reports_terse_errors():
    read = TOOLS_BY_NAME["read"]
    assert validate({"limit": "still a string"}, read) == [
        "path: missing",
        "limit: expected number, got string",
    ]
    edit = TOOLS_BY_NAME["edit"]
    assert validate({"path": "f", "edits": [{"oldText": "x"}]}, edit) == [
        "edits[0].newText: missing"
    ]


def test_execute_read_write_edit_bash(tmp_path):
    result, diff = execute("write", {"path": "a.txt", "content": "one\ntwo"}, tmp_path)
    assert result == f"wrote {tmp_path / 'a.txt'} (2 lines)"
    # a new file: the diff is all additions, header and hunks
    assert "+one" in (diff or "") and "+two" in (diff or "")
    assert "-one" not in (diff or "")
    assert execute("read", {"path": "a.txt"}, tmp_path) == ("1: one\n2: two", None)
    assert execute("read", {"path": "a.txt", "offset": 2, "limit": 1}, tmp_path) == (
        "2: two", None
    )
    result, diff = execute(
        "edit", {"path": "a.txt", "edits": [{"oldText": "one", "newText": "ONE"}]}, tmp_path
    )
    assert result == f"edited {tmp_path / 'a.txt'} (1 edit)"
    assert "-one" in (diff or "") and "+ONE" in (diff or "")  # the change, as a diff
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "ONE\ntwo"
    out, none = execute("bash", {"command": "echo hi"}, tmp_path)
    assert "hi" in out and none is None
    assert execute("read", {"path": "nope.txt"}, tmp_path) == (
        f"path: file not found: {tmp_path / 'nope.txt'}",
        None,
    )
    assert execute(
        "edit", {"path": "a.txt", "edits": [{"oldText": "zzz", "newText": "x"}]}, tmp_path
    ) == (f"edits[0].oldText: not found in {tmp_path / 'a.txt'}", None)
    assert execute("read", {"path": "pic.png"}, tmp_path) == ("images are not supported yet", None)


def test_system_prompt_names_the_real_shell():
    # a Linux model told to run Get-ChildItem burns its first tool call
    assert ("PowerShell" in SYSTEM_PROMPT) == (sys.platform == "win32")
    assert ("POSIX sh" in SYSTEM_PROMPT) == (sys.platform != "win32")


def test_bash_caps_output_and_spools_the_full_text():
    big = "\n".join(f"line {i}" for i in range(500))
    capped = _cap(big)
    assert "(showing last 200 of 500 lines" in capped
    assert "line 499" in capped and "line 100" not in capped  # the tail: 300..499
    spool = Path(re.search(r"full output in (.+?);", capped).group(1))
    assert spool.read_text(encoding="utf-8") == big  # the model reads it all back
    spool.unlink()
    assert _cap("hi") == "hi" and _cap("") == "(no output)"  # small stays inline
    assert "(showing last 200 of 210 lines" in _cap(  # the line cap trips alone
        "\n".join(f"l{i}" for i in range(210))
    )
    # one line bigger than the byte cap: snipped inline, spooled whole
    capped_line = _cap("x" * 40_000)
    assert len(capped_line) < 41_000 and "…" in capped_line


def test_bash_dies_when_the_stop_event_is_set(tmp_path):
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    command = "Start-Sleep -Seconds 30" if sys.platform == "win32" else "sleep 30"
    started = time.perf_counter()
    result = _bash(command, None, tmp_path, stop)
    assert time.perf_counter() - started < 5  # a tick, not the command's lifetime
    assert result == "(stopped by user)"


# -- sessions: the JSONL tree ------------------------------------------------


def test_session_context_walks_the_leaf_to_root_path():
    entries = [
        {"type": "session", "id": "root", "parentId": None},
        {"type": "user", "id": "u1", "parentId": "root", "content": "a"},
        {"type": "assistant", "id": "a1", "parentId": "u1", "content": "r1"},
        {"type": "user", "id": "u2", "parentId": "a1", "content": "b"},
        {"type": "assistant", "id": "a2", "parentId": "u2", "content": "r2"},
        {"type": "user", "id": "leaf_a", "parentId": "a2", "content": "c"},
        {"type": "user", "id": "leaf_b", "parentId": "a2", "content": "d"},
    ]
    assert [m["content"] for m in session_context(entries, "leaf_a")] == [
        "a", "r1", "b", "r2", "c",
    ]
    assert [m["content"] for m in session_context(entries, "leaf_b")] == [
        "a", "r1", "b", "r2", "d",
    ]


def test_tool_entries_group_into_openai_messages():
    entries = [
        {"type": "user", "id": "u", "parentId": None, "content": "go"},
        {"type": "assistant", "id": "a", "parentId": "u", "content": ""},
        {"type": "tool_call", "id": "t", "parentId": "a", "callId": "call_1",
         "name": "read", "arguments": "{}"},
        {"type": "tool_result", "id": "r", "parentId": "t", "callId": "call_1",
         "content": "out", "secs": 0.3},
        {"type": "assistant", "id": "f", "parentId": "r", "content": "final"},
    ]
    assert session_context(entries, "f") == [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_1", "type": "function",
             "function": {"name": "read", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "call_1", "content": "out"},
        {"role": "assistant", "content": "final"},
    ]


def test_usage_totals_sums_tokens_and_keeps_the_last_speed(tmp_path):
    session = Session.create(tmp_path / "user", tmp_path)
    session.append("usage", promptTokens=5, completionTokens=2, tokPerSec=10.0)
    session.append("usage", promptTokens=1, completionTokens=1)  # no speed, no price
    session.append("usage", promptTokens=3, completionTokens=4, tokPerSec=12.5, costUsd=0.25)
    assert session.usage_totals() == (9, 7, 12.5, 0.25)  # cost sums like the tokens


def test_last_prompt_tokens_is_the_last_request_not_the_sum(tmp_path):
    session = Session.create(tmp_path / "user", tmp_path)
    assert session.last_prompt_tokens() is None  # nothing served yet
    session.append("usage", promptTokens=5, completionTokens=2)
    session.append("usage", promptTokens=9, completionTokens=4, tokPerSec=10.0)
    assert session.last_prompt_tokens() == 9


def test_session_cwd_and_title_read_the_record(tmp_path):
    user = tmp_path / "user"
    session = Session.create(user, tmp_path / "alpha")
    assert session.title == session.name  # no prompts yet: the s-tag stands in
    session.append("user", content="fix the\nlogin   bug")
    assert session.cwd == str(tmp_path / "alpha")
    assert session.title == "fix the login bug"  # one line, runs collapsed
    long = Session.create(user, tmp_path / "alpha")
    long.append("user", content=" ".join(["word"] * 60))
    assert len(long.title) == 49 and long.title.endswith("…")  # truncated
    session.move(user, tmp_path / "gamma")
    assert session.cwd == str(tmp_path / "alpha")  # the file moved, the origin stays
    session.append("cd", cwd=str(tmp_path / "gamma"))
    assert session.cwd == str(tmp_path / "gamma")  # the newest cd entry wins


def test_label_titles_the_session(tmp_path):
    user = tmp_path / "user"
    session = Session.create(user, tmp_path)
    session.append("user", content="fix the\nlogin   bug")
    assert session.title == "fix the login bug"  # no label: the first prompt
    session.append("label", label="auth flow")
    assert session.title == "auth flow"  # the label wins
    session.append("label", label="auth rework")
    assert session.title == "auth rework"  # the newest label wins, rename = append
    session.append("label", label="x" * 60)
    assert len(session.title) == 49 and session.title.endswith("…")  # truncated
    # record-only: the label never reaches the context
    assert session.build_context() == [{"role": "user", "content": "fix the\nlogin   bug"}]


def test_all_sessions_groups_by_record_and_orders_newest_first(tmp_path):
    user = tmp_path / "user"
    one = Session.create(user, tmp_path / "alpha")
    one.append("user", content="older")
    two = Session.create(user, tmp_path / "alpha")
    two.append("user", content="newer")
    elsewhere = Session.create(user, tmp_path / "beta")  # another working folder
    elsewhere.append("user", content="elsewhere")
    # filenames carry the creation time — rename for a deterministic order
    one.path.rename(one.path.with_name("20260101-000001_one.jsonl"))
    two.path.rename(two.path.with_name("20260102-000002_two.jsonl"))

    groups = all_sessions(user)
    assert [folder for folder, _ in groups] == [
        str(tmp_path / "beta"), str(tmp_path / "alpha"),
    ]  # folders by their newest session
    assert [s.title for s in groups[0][1]] == ["elsewhere"]
    assert [s.title for s in groups[1][1]] == ["newer", "older"]  # newest first


def test_toolcall_title_survives_a_truncated_bracket_pair():
    """Regression: a '[System.Environment]' cut in half by the 57-char title
    limit once swallowed the title's '[dim]' tag and orphaned its '[/]' — the
    MarkupError killed the response worker mid-stream."""
    args = (
        '{"command":"powershell -NoProfile -Command \\"[System.Environment]::'
        'OSVersion.VersionString\\""}'
    )
    call = ToolCall("bash", args, "Microsoft Windows NT 10.0.26300.0", 0.7)
    title = call._title.label.plain
    assert "[System.Envi" in title  # the truncated pair, rendered verbatim
    assert title.endswith("(0.7s)")


def test_toolcall_card_tints_the_diff():
    diff = "\n".join([
        "--- src/app.py",
        "+++ src/app.py",
        "@@ -1,2 +1,2 @@",
        "-old [risky]",
        "+new",
        " context",
    ])
    call = ToolCall("edit", '{"path": "app.py", "edits": []}', "edited app.py (1 edit)", 0.2, diff)
    markup = str(call._body.content)
    # plain() first, then tint: the bracket in code must never parse
    assert "[#7ee787]+new[/]" in markup
    assert "[#f26d6d]-old \\[risky][/]" in markup
    assert "[#8b93a1]--- src/app.py[/]" in markup
    rendered = Content.from_markup(markup).plain  # round-trips, no MarkupError
    assert "-old [risky]" in rendered and "+new" in rendered


def test_plain_escapes_every_bracket_for_textual_markup():
    # any arbitrary text — complete tags, an escaped pair, a lone closer, a
    # trailing backslash — must render verbatim, never parse, never raise
    hostile = "x[/]y [b]z \\[w] tail\\"
    assert Content.from_markup(plain(hostile)).plain == hostile


# -- the agent loop ----------------------------------------------------------


async def test_tool_calls_execute_and_feed_back(tmp_path, monkeypatch):
    target = tmp_path / "note.txt"
    calls = []
    counter = itertools.count()
    monkeypatch.setattr(  # deterministic phrases: pick 0 = submit, pick 1 = the turn
        "pebble.app.random.choice", lambda seq: f"phrase-{next(counter)}"
    )

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        if len(calls) == 1:
            yield ("tool_call", {"id": "call_1", "name": "write", "arguments": json.dumps(
                {"path": str(target), "content": "hi"})})
            yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})
        else:
            yield ("content", "written")
            yield ("usage", {"prompt_tokens": 2, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("make a note")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert target.read_text(encoding="utf-8") == "hi"
        # the call hangs off the assistant message that made it
        assistant = next(m for m in calls[1] if m["role"] == "assistant" and m.get("tool_calls"))
        assert assistant["tool_calls"][0]["function"]["name"] == "write"
        # the result reached the next request as a role:"tool" message
        assert [m for m in calls[1] if m.get("role") == "tool"] == [
            {"role": "tool", "tool_call_id": "call_1", "content": f"wrote {target} (1 line)"}
        ]
        assert len(app.query(ToolCall)) == 1  # rendered in the transcript
        body = str(app.query_one(ToolCall)._body.content)
        assert "[#7ee787]+hi[/]" in body  # the write's diff, tinted on the card
        assert "wrote" in body  # the terse line still leads it
        assert app.query_one(Markdown).source == "written"
        # the file records the whole exchange, append-only — usage per streamed
        # response, the tool turn between them, the final reply last
        lines = [json.loads(line) for line in
                 app.session.path.read_text(encoding="utf-8").splitlines()]
        assert [e["type"] for e in lines] == [
            "session", "user", "usage", "assistant", "tool_call", "tool_result",
            "usage", "assistant",
        ]
        # the turn that ended in tool calls re-picked the working bar's phrase
        label = app.query_one("#working", WorkingLine)._label
        assert str(label.content) == "phrase-1"  # submit picked phrase-0


async def test_validation_failure_is_fed_back_not_executed(tmp_path, monkeypatch):
    target = tmp_path / "never.txt"
    calls = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        if len(calls) == 1:
            yield ("tool_call", {"id": "c", "name": "write", "arguments": json.dumps(
                {"path": str(target), "content": 5})})
        else:
            yield ("content", "ok")

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("try")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert not target.exists()  # the tool never ran
        feedback = [m for m in calls[1] if m.get("role") == "tool"][0]["content"]
        assert feedback == "content: expected string, got number"


async def test_session_resumes_across_restarts(tmp_path, monkeypatch):
    calls = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        yield ("content", f"reply {len(calls)}")
        yield ("usage", {"prompt_tokens": 3, "completion_tokens": 4})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    user_dir = tmp_path / "user"
    app = _connected_app(user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

    resumed = _connected_app(user_dir)
    async with resumed.run_test() as pilot:
        # the footer resumes from the file: usage totals and the last speed
        assert resumed.tokens_in == 3
        assert resumed.tokens_out == 4
        assert resumed.tok_s is not None
        assert resumed.ctx_tokens == 3  # the context bar restores from the file
        stats = resumed.query_one("#status", StatusBar).last_stats
        assert "↑[b]3[/]" in stats and "↓[b]4[/]" in stats
        # the previous turn is back: in the context and in the transcript
        assert resumed.session.build_context() == [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "reply 1"},
        ]
        assert len(resumed.query(UserMessage)) == 1
        # and the next request carries it
        editor = resumed.query_one("#prompt", TextArea)
        editor.load_text("again")
        await pilot.press("enter")
        await resumed.workers.wait_for_complete()
        assert [m["role"] for m in calls[1]] == ["system", "user", "assistant", "user"]


async def test_resume_replays_the_tool_history(tmp_path, monkeypatch):
    """The file is the record: a session whose work ran through tools reopens
    with its cards, the recorded duration on each — not an amputated chat log."""
    calls = []

    def slow_run_tool(self, call):
        time.sleep(0.12)  # a duration the 0.0s placeholder can't fake
        return "ran", None

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        if len(calls) == 1:
            yield ("tool_call", {"id": "call_1", "name": "bash",
                                 "arguments": '{"command": "ls"}'})
            yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})
        else:
            yield ("content", "done")
            yield ("usage", {"prompt_tokens": 2, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    monkeypatch.setattr(PebbleApp, "_run_tool", slow_run_tool)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("run it")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

    resumed = _connected_app(tmp_path / "user")
    async with resumed.run_test() as pilot:
        lines = [json.loads(line) for line in
                 resumed.session.path.read_text(encoding="utf-8").splitlines()]
        secs = next(e["secs"] for e in lines if e["type"] == "tool_result")
        assert secs >= 0.1  # the duration rode the record
        (card,) = resumed.query(ToolCall)
        assert card.collapsed  # exactly as it rendered live
        title = card._title.label.plain
        assert "bash" in title and title.endswith(f"({secs:.1f}s)")  # the file's secs
        assert "ran" in str(card._body.content)
        assert "[#7ee787]" not in str(card._body.content)  # diffs never replay
        # the card rides after the reply like live, and the context is untouched
        assert {"role": "tool", "tool_call_id": "call_1",
                "content": "ran"} in resumed.session.build_context()


async def test_resume_replays_old_files_and_skips_dangling_calls(tmp_path):
    """Pre-secs files replay with the 0.0s placeholder, and an aborted call
    (tool_call with no result) mounts no card — live it never did either."""
    app = _connected_app(tmp_path / "user")
    async with app.run_test():
        s = app.session
        s.append("user", content="run it")
        s.append("assistant", content="")
        s.append("tool_call", callId="c1", name="bash", arguments='{"command": "ls"}')
        s.append("tool_result", callId="c1", content="ok")  # old format: no secs
        s.append("tool_call", callId="c2", name="read", arguments='{"path": "x"}')
        s.append("assistant", content="done")

    resumed = _connected_app(tmp_path / "user")
    async with resumed.run_test() as pilot:
        (card,) = resumed.query(ToolCall)  # the complete pair only
        title = card._title.label.plain
        assert "bash" in title and title.endswith("(0.0s)")  # the placeholder
        assert "ok" in str(card._body.content)


async def test_new_starts_a_fresh_session_file(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [("content", "reply"), ("usage", {"prompt_tokens": 3, "completion_tokens": 4})]
        ),
    )
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        old = app.session

        editor.load_text("/new")
        await pilot.press("enter")
        await pilot.pause()

        assert app.session is not old
        assert app.session.build_context() == []
        assert app.ctx_tokens is None  # a fresh session has served nothing
        assert app.tokens_in == 0
        assert app.session.last_model() is not None  # the pick carries over
        assert app.session.last_model()["model"] == "gpt-oss:20b"


# -- compaction: /compact, the new context root, the amber suggestion ----


def test_session_context_stops_at_the_compaction():
    entries = [
        {"type": "session", "id": "root", "parentId": None},
        {"type": "user", "id": "u1", "parentId": "root", "content": "a"},
        {"type": "assistant", "id": "a1", "parentId": "u1", "content": "r1"},
        {"type": "user", "id": "u2", "parentId": "a1", "content": "b"},
        {"type": "assistant", "id": "a2", "parentId": "u2", "content": "r2"},
        {"type": "compaction", "id": "c1", "parentId": "a2", "summary": "the brief",
         "keptFrom": "u2"},
        {"type": "user", "id": "u3", "parentId": "c1", "content": "c"},
        {"type": "assistant", "id": "a3", "parentId": "u3", "content": "r3"},
    ]
    messages = session_context(entries, "a3")
    assert messages[0] == {
        "role": "user",
        "content": "[session compacted — brief of the conversation so far]\nthe brief",
    }
    # keptFrom: the current exchange stays verbatim, the older turns are gone
    assert messages[1:] == [
        {"role": "user", "content": "b"},
        {"role": "assistant", "content": "r2"},
        {"role": "user", "content": "c"},
        {"role": "assistant", "content": "r3"},
    ]

    # a missing or corrupt boundary degrades to keeping only post-compaction turns
    for kept in (None, "gone"):
        broken = [dict(e, keptFrom=kept) if e["id"] == "c1" else e for e in entries]
        assert session_context(broken, "a3")[1:] == [
            {"role": "user", "content": "c"},
            {"role": "assistant", "content": "r3"},
        ]

    # a second compaction wins: its brief replaces the first, the walk stops there
    twice = entries + [
        {"type": "compaction", "id": "c2", "parentId": "a3", "summary": "brief 2",
         "keptFrom": "u3"},
        {"type": "user", "id": "u4", "parentId": "c2", "content": "d"},
    ]
    messages = session_context(twice, "u4")
    assert messages[0]["content"].endswith("brief 2")
    assert [m["content"] for m in messages[1:]] == ["c", "r3", "d"]


def test_last_prompt_tokens_reads_the_compaction(tmp_path):
    session = Session.create(tmp_path / "user", tmp_path)
    assert session.last_prompt_tokens() is None
    session.append("usage", promptTokens=9_000, completionTokens=5)
    session.append("compaction", summary="brief", turns=1, tok=1_200, secs=0.1)
    # the new root, never the summarize leg's own (huge) prompt tokens
    assert session.last_prompt_tokens() == 1_200
    session.append("usage", promptTokens=1_400, completionTokens=5)
    assert session.last_prompt_tokens() == 1_400  # the next request measures the truth


async def test_compact_summarizes_and_continues(tmp_path, monkeypatch):
    calls = []
    seen_tools = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        seen_tools.append(tools)
        yield ("content", f"reply {len(calls)}")
        yield ("usage", {"prompt_tokens": 9_000, "completion_tokens": 5})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("first")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        editor.load_text("second")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        editor.load_text("/compact")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        # the summarize call: the fixed prompt, the history below the
        # boundary, no tools, and the closing instruction
        compact_messages = calls[2]
        assert compact_messages[0]["role"] == "system"
        assert compact_messages[0]["content"].startswith("You are compacting")
        assert seen_tools[2] is None
        assert compact_messages[-1] == {"role": "user", "content": "Write the brief now."}
        assert [m["content"] for m in compact_messages[1:-1]] == ["first", "reply 1"]

        # the entry: the boundary keeps the current exchange verbatim
        comp = next(e for e in reversed(app.session.entries) if e["type"] == "compaction")
        assert comp["summary"] == "reply 3"
        assert comp["turns"] == 1  # the summarized user entries
        assert comp["tok"] == 5
        assert comp["inTok"] == 9_000  # the summarize leg's own prompt
        assert comp["keptFrom"] == next(
            e["id"] for e in reversed(app.session.entries) if e["type"] == "user"
        )
        # the card: a harness header (tokens in → out) over the brief
        # rendered like any normal reply — no ToolCall, nothing to reveal
        card = app.query_one(CompactionCard)
        header = str(card._head.content)
        assert "⧗ compacted 1 turn" in header
        assert "9,000 tok in → 5 tok out" in header
        assert card._body.source == "reply 3"
        assert not app.query(ToolCall)
        assert app.query_one("#working", WorkingLine).display is False
        assert any("compacted" in n.message for n in app._notifications)

        # the gauge reads the new root: the summarize leg's own prompt tokens
        # (the old context) never pin the bar — and the leg still tallies
        assert app.ctx_tokens == 5
        assert "5/500k" in str(app.query_one(".ctx", Static).content)
        assert app.tokens_in == 27_000 and app.tokens_out == 15

        # the model continues on top of the brief: the next request leads
        # with it, keeps the current exchange, drops the rest
        editor.load_text("third")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        follow = calls[3]
        assert follow[0]["content"].startswith("You are an expert coding assistant")
        assert follow[1]["content"].startswith("[session compacted")
        assert "reply 3" in follow[1]["content"]
        assert [m["content"] for m in follow[2:]] == ["second", "reply 2", "third"]


async def test_compact_card_renders_brief_in_full_transcript(tmp_path, monkeypatch):
    # regression: CompactionCard subclassed Vertical (height: 1fr), which collapsed
    # to 1 row once prior turns filled #transcript, hiding the Markdown brief
    brief = "# Brief\n\n" + "\n".join(f"- Item {i}" for i in range(10))
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [
                ("content", brief),
                ("usage", {"prompt_tokens": 7_721, "completion_tokens": 688}),
            ]
        ),
    )
    user_dir = tmp_path / "user"
    app = _connected_app(user_dir)
    async with app.run_test(size=(100, 30)) as pilot:
        for i in range(8):
            reply = f"Turn {i}\n\n" + "\n".join(f"line {j}" for j in range(4))
            app.session.append("user", content=f"prompt {i}")
            app.session.append("assistant", content=reply)
            await app.say(UserMessage(f"prompt {i}"))
            await app.say(Markdown(reply))
        await pilot.pause()

        transcript = app.query_one("#transcript")
        assert transcript.virtual_size.height > transcript.region.height  # already overflowing

        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/compact")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        card = app.query_one(CompactionCard)
        assert card._body.size.height > 1
        assert card.size.height == card._head.size.height + card._body.size.height
        assert card._body.region.height == card._body.size.height
        assert card._body.region.y >= card._head.region.bottom
        assert card._body.region.bottom <= card.region.bottom

        # mounting more turns after /compact keeps the card unclipped too
        for i in range(4):
            await app.say(Markdown(f"After {i}\n\nmore lines\nmore lines"))
        await pilot.pause()
        assert card.size.height == card._head.size.height + card._body.size.height

    # replay on restart into an overflowing transcript preserves the card layout
    resumed = _connected_app(user_dir)
    async with resumed.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        resumed_transcript = resumed.query_one("#transcript")
        assert resumed_transcript.virtual_size.height > resumed_transcript.region.height
        resumed_card = resumed.query_one(CompactionCard)
        assert resumed_card._body.size.height > 1
        assert resumed_card.size.height == (
            resumed_card._head.size.height + resumed_card._body.size.height
        )


async def test_compact_marathon_keeps_the_final_reply(tmp_path, monkeypatch):
    # one prompt, then a tool marathon: the boundary falls back to the last
    # assistant entry — the summarize request carries the whole loop, the
    # final reply stays verbatim
    calls = []
    seen_tools = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        seen_tools.append(tools)
        yield ("content", "the brief")
        yield ("usage", {"prompt_tokens": 9_000, "completion_tokens": 1_200})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        s = app.session
        s.append("user", content="fix the tests")
        s.append("assistant", content="")
        s.append("tool_call", callId="c1", name="bash", arguments='{"command": "ls"}')
        s.append("tool_result", callId="c1", content="ok")
        s.append("assistant", content="done")
        final_id = s.leaf

        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/compact")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        comp = next(e for e in reversed(s.entries) if e["type"] == "compaction")
        assert comp["keptFrom"] == final_id
        assert comp["turns"] == 1
        # the summarize request carried the marathon, tool traffic included
        assert seen_tools[0] is None
        assert [m["role"] for m in calls[0]] == ["system", "user", "assistant", "tool", "user"]
        # the next request: the brief + the kept final reply, nothing else
        editor.load_text("next")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        assert [m["role"] for m in calls[1]] == ["system", "user", "assistant", "user"]
        assert calls[1][2]["content"] == "done"


async def test_compact_refused_while_a_response_streams(tmp_path, monkeypatch):
    release = threading.Event()

    def held(conn, model, messages, effort=None, stop=None, tools=None):
        release.wait(timeout=5)
        yield ("content", "done")

    monkeypatch.setattr("pebble.app.stream_chat", held)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await pilot.pause()

        editor.load_text("/compact")
        await pilot.press("enter")
        await pilot.pause()
        assert any("a response is streaming" in n.message for n in app._notifications)
        assert not [e for e in app.session.entries if e["type"] == "compaction"]

        await pilot.press("escape")
        for _ in range(100):  # the abort row mounts asynchronously
            if app.query(".aborted"):
                break
            await pilot.pause(0.02)
        release.set()
        await app.workers.wait_for_complete()


async def test_compact_with_nothing_to_summarize(tmp_path):
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/compact")
        await pilot.press("enter")
        await pilot.pause()
        assert any("nothing to compact" in n.message for n in app._notifications)
        assert not [e for e in app.session.entries if e["type"] == "compaction"]


async def test_compact_aborts_without_touching_the_session(tmp_path, monkeypatch):
    release = threading.Event()

    def held(conn, model, messages, effort=None, stop=None, tools=None):
        release.wait(timeout=5)
        yield ("content", "a brief")
        yield ("usage", {"prompt_tokens": 100, "completion_tokens": 3})

    monkeypatch.setattr("pebble.app.stream_chat", held)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        s = app.session
        s.append("user", content="first")
        s.append("assistant", content="reply")
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/compact")
        await pilot.press("enter")
        await pilot.pause()
        assert app.query_one("#working", WorkingLine).display is True

        await pilot.press("escape")
        for _ in range(100):  # the abort row mounts asynchronously
            if app.query(".aborted"):
                break
            await pilot.pause(0.02)
        assert len(app.query(".aborted")) == 1
        release.set()
        await app.workers.wait_for_complete()
        # all-or-nothing: no compaction, no summarize usage — the file is as it was
        assert not [e for e in s.entries if e["type"] == "compaction"]
        assert not [e for e in s.entries if e["type"] == "usage"]
        assert app.query_one("#working", WorkingLine).display is False


async def test_compact_error_and_empty_summary_leave_session_untouched(tmp_path, monkeypatch):
    responses = iter(
        [
            [("content", "   \n"), ("usage", {"prompt_tokens": 100, "completion_tokens": 1})],
            OSError("connection refused"),
        ]
    )

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        outcome = next(responses)
        if isinstance(outcome, Exception):
            raise outcome
        yield from outcome

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        s = app.session
        s.append("user", content="first")
        s.append("assistant", content="reply")
        editor = app.query_one("#prompt", TextArea)

        # whitespace-only summary: visible error row, session untouched
        editor.load_text("/compact")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        errors = list(app.query(".error"))
        assert len(errors) == 1
        assert "empty summary" in str(errors[0].content)
        assert app.query_one("#working", WorkingLine).display is False
        assert not [e for e in s.entries if e["type"] in ("compaction", "usage")]

        # transport error mid-compact: visible error row, session still untouched
        editor.load_text("/compact")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        errors = list(app.query(".error"))
        assert len(errors) == 2
        assert "connection refused" in str(errors[1].content)
        assert app.query_one("#working", WorkingLine).display is False
        assert not [e for e in s.entries if e["type"] in ("compaction", "usage")]


async def test_amber_gauge_suggests_compact_once(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [
                ("content", "Hello there."),
                ("usage", {"prompt_tokens": 60_000, "completion_tokens": 2}),
            ]
        ),
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_model_caps(user_dir, "https://ollama.com/v1", "gpt-oss:20b",
                    {"contextLength": 16_000})
    app = _connected_app(user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        assert "60k/16k" in str(app.query_one(".ctx", Static).content)

        # amber: the gauge itself suggests the command — once, never nagging
        assert len([n for n in app._notifications if "/compact" in n.message]) == 1
        editor.load_text("again")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        assert len([n for n in app._notifications if "/compact" in n.message]) == 1


async def test_compact_survives_a_restart(tmp_path, monkeypatch):
    calls = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append([dict(m) for m in messages])
        yield ("content", f"reply {len(calls)}")
        yield ("usage", {"prompt_tokens": 9_000, "completion_tokens": 5})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    user_dir = tmp_path / "user"
    app = _connected_app(user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("first")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        editor.load_text("second")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        editor.load_text("/compact")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

    resumed = _connected_app(user_dir)
    async with resumed.run_test() as pilot:
        # the gauge restores from the compaction, not the summarize leg's prompt
        assert resumed.ctx_tokens == 5
        # the card replays — the marker survives restarts like any turn
        assert "⧗ compacted" in str(resumed.query_one(CompactionCard)._head.content)
        # and the context is the brief plus the kept exchange
        assert resumed.session.build_context() == [
            {"role": "user",
             "content": "[session compacted — brief of the conversation so far]\nreply 3"},
            {"role": "user", "content": "second"},
            {"role": "assistant", "content": "reply 2"},
        ]
        editor = resumed.query_one("#prompt", TextArea)
        editor.load_text("next")
        await pilot.press("enter")
        await resumed.workers.wait_for_complete()
        follow = calls[3]
        assert [m["role"] for m in follow] == ["system", "user", "user", "assistant", "user"]
        assert follow[1]["content"].startswith("[session compacted")


# -- skills: the index, /skill: commands, inline tokens ----------------------


def _write_skill(user_dir, name="pancakes", body="Flip the batter."):
    """A minimal skill folder on disk — frontmatter plus instructions."""
    folder = user_dir / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: Pancakes\ndescription: Flips breakfast.\n---\n{body}",
        encoding="utf-8",
    )
    return folder / "SKILL.md"


def test_load_skills_reads_the_frontmatter_and_skips_broken_folders(tmp_path):
    _write_skill(tmp_path / "user")
    plain = tmp_path / "user" / "skills" / "plain"
    plain.mkdir()
    (plain / "SKILL.md").write_text("No frontmatter here.", encoding="utf-8")
    (tmp_path / "user" / "skills" / "no-skill").mkdir()  # no SKILL.md
    broken = tmp_path / "user" / "skills" / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_bytes(b"\xff\xfe\x00")  # not UTF-8
    spaced = tmp_path / "user" / "skills" / "has spaces"
    spaced.mkdir()
    (spaced / "SKILL.md").write_text("x", encoding="utf-8")

    skills = {s["name"]: s for s in load_skills(tmp_path / "user")}
    assert set(skills) == {"pancakes", "plain"}  # broken folders never block a boot
    assert skills["pancakes"]["title"] == "Pancakes"
    assert skills["pancakes"]["description"] == "Flips breakfast."
    assert skills["pancakes"]["path"] == str(_write_skill(tmp_path / "user"))
    assert skills["plain"]["title"] == "plain"  # no frontmatter: the folder names it
    assert skills["plain"]["description"] == ""


def test_skill_entries_map_to_user_messages():
    entries = [
        {"type": "session", "id": "a", "parentId": None},
        {"type": "user", "id": "b", "parentId": "a", "content": "make pancakes"},
        {"type": "skill", "id": "c", "parentId": "b", "name": "pancakes", "content": "Flip it."},
        {"type": "assistant", "id": "d", "parentId": "c", "content": "Flipping."},
    ]
    # a user role, not tool: a tool-role message would have no assistant
    # tool_call to answer — servers reject that
    assert session_context(entries, "d") == [
        {"role": "user", "content": "make pancakes"},
        {"role": "user", "content": "[skill: pancakes]\nFlip it."},
        {"role": "assistant", "content": "Flipping."},
    ]


async def test_skills_list_in_the_system_prompt(tmp_path):
    path = _write_skill(tmp_path / "user", body="# Make pancakes\nFlip the batter.")
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert (tmp_path / "user" / "skills").is_dir()  # created on first launch
        system = app.system_message()["content"]
        assert "- Pancakes: Flips breakfast." in system
        assert str(path.resolve()) in system  # the path survives /cd
        assert "Flip the batter." not in system  # only title/description/path — content loads on demand

    app = PebbleApp(user_dir=tmp_path / "empty")  # no skills: no section at all
    async with app.run_test() as pilot:
        await pilot.pause()
        assert "Skills available" not in app.system_message()["content"]


async def test_skill_tokens_load_and_stream(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # both boots land in the same session folder
    _write_skill(tmp_path / "user")
    sent: list[list[dict]] = []  # the messages each request carried

    def fake_stream(conn, model, messages, effort=None, stop=None, tools=None):
        sent.append(messages)
        return iter(
            [
                ("content", "Flipping."),
                ("usage", {"prompt_tokens": 5, "completion_tokens": 2}),
            ]
        )

    monkeypatch.setattr("pebble.app.stream_chat", fake_stream)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)

        # a prompt naming a skill mid-text: the user's message, then the
        # skill's content appended at the leaf, then one response
        editor.load_text("I want /skill:pancakes make pancakes")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        messages = app.session.build_context()
        assert messages[0] == {"role": "user", "content": "I want /skill:pancakes make pancakes"}
        assert messages[1]["content"].startswith("[skill: pancakes]\n")
        assert sent[-1][1] == messages[0] and sent[-1][2] == messages[1]
        (call,) = app.query(ToolCall)  # the collapsed skill row beside the prompt
        assert "skill:pancakes" in call.title

        # the command form: the args are the prompt, the skill appended after
        editor.load_text("/skill:pancakes flip them well")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        messages = app.session.build_context()
        assert messages[-3] == {"role": "user", "content": "flip them well"}
        assert messages[-2]["content"].startswith("[skill: pancakes]\n")
        assert messages[-1] == {"role": "assistant", "content": "Flipping."}
        assert any(  # the prompt echoes — the UI shows what the record holds
            "flip them well" in str(c.content) for c in app.query(UserMessage)
        )

        # the bare command: the skill alone is the turn
        editor.load_text("/skill:pancakes")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        messages = app.session.build_context()
        assert messages[-2]["content"].startswith("[skill: pancakes]\n")
        assert messages[-1] == {"role": "assistant", "content": "Flipping."}

        # an unknown skill with no args: a toast, nothing new reaches the model
        editor.load_text("/skill:nope")
        await pilot.press("enter")
        await pilot.pause()
        assert app.session.build_context() == messages  # the record didn't move
        assert len(sent) == 3

    # a restart resumes the file: skill history stays in the record, not the transcript
    app2 = PebbleApp(user_dir=tmp_path / "user")
    async with app2.run_test() as pilot2:
        await pilot2.pause()
        assert app2.session.path == app.session.path  # resumed, not fresh
        rendered = "\n".join(str(c.content) for c in app2.query("#transcript Static"))
        assert "make pancakes" in rendered  # the prompts re-appear
        assert "Flip the batter." not in rendered  # the skill's content never does


async def test_footer_updates_between_agent_legs(tmp_path, monkeypatch):
    # the footer must show each leg's usage as it lands, not only at the end
    seen = {}
    status = None  # set once the app mounts; read from the tool thread below
    working = None

    def fake_execute(name, args, cwd, stop=None):
        seen["stats"] = status.last_stats  # the footer between leg 1 and leg 2
        seen["label"] = str(working._label.content)  # the live action while it runs
        return "ok", None

    monkeypatch.setattr("pebble.app.execute", fake_execute)
    legs: list[list[dict]] = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        legs.append(messages)
        if len(legs) == 1:
            yield ("tool_call", {"id": "call_1", "name": "bash", "arguments": '{"command": "ls"}'})
            yield ("usage", {"prompt_tokens": 7, "completion_tokens": 3})
        else:
            yield ("content", "done")
            yield ("usage", {"prompt_tokens": 11, "completion_tokens": 2})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        status = app.query_one("#status", StatusBar)
        working = app.query_one("#working", WorkingLine)
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert "↑[b]7[/]" in seen["stats"]  # leg 1's tokens, before leg 2 ran
        assert seen["label"] == "bash · ls"  # the running call, not a spinner joke
        assert "↑[b]18[/]" in status.last_stats  # both legs once the loop ends


async def test_palette_lists_and_completes_skill_commands(tmp_path):
    _write_skill(tmp_path / "user")
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        assert app._commands["/skill:pancakes"] == "Flips breakfast."
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/skill:p")
        await pilot.pause()  # the Changed event renders the palette
        assert app._palette_names == ["/skill:pancakes"]
        await pilot.press("tab")
        assert editor.text == "/skill:pancakes"  # completed with the row


# -- quality of life: palette keys, /cd, remembered model, models search ----


async def test_palette_arrows_and_tab_complete(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/")
        await pilot.pause()  # the Changed event renders the palette
        palette = app.query_one("#palette", OptionList)
        assert palette.display and palette.option_count == len(COMMANDS)

        await pilot.press("down")
        await pilot.press("down")
        assert palette.highlighted == 2
        await pilot.press("tab")
        assert editor.text == list(COMMANDS)[2]  # completed with the selected row
        assert app._palette_names == [editor.text]  # the palette re-rendered around it

        # with the palette closed the keys stay the editor's
        editor.load_text("plain\ntext")
        await pilot.pause()
        await pilot.press("tab")
        assert editor.text == "plain\ntext"  # tab inserted nothing
        editor.cursor_location = (0, 0)
        await pilot.press("down")
        await pilot.press("up")
        assert editor.cursor_location == (0, 0)  # the cursor moved and came back
        assert palette.display is False

        # a newline no longer keeps the palette stuck open
        editor.load_text("/new\nmore")
        await pilot.pause()
        assert palette.display is False


async def test_palette_tab_places_cursor_at_end_for_arguments(tmp_path):
    user = tmp_path / "user"
    _write_skill(user)
    app = PebbleApp(user_dir=user)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/c")
        await pilot.pause()
        await pilot.press("tab")
        assert editor.text == "/cd"
        assert editor.cursor_location == (0, 3)
        await pilot.press("space", *"projects")
        assert editor.text == "/cd projects"

        editor.load_text("/skill:p")
        await pilot.pause()
        await pilot.press("tab")
        assert editor.text == "/skill:pancakes"
        assert editor.cursor_location == (0, len("/skill:pancakes"))
        await pilot.press("space", *"flip")
        assert editor.text == "/skill:pancakes flip"


async def test_palette_enter_runs_highlighted_and_completes_arg_commands(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        palette = app.query_one("#palette", OptionList)

        # /co matches /connect (0) and /context (1); Down + Enter opens ContextModal
        editor.load_text("/co")
        await pilot.pause()
        await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ContextModal)
        await pilot.press("escape")
        await pilot.pause()

        # case-insensitive prefix /MO highlights and executes /models
        editor.load_text("/MO")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert any(
            "no connections yet" in n.message for n in app._notifications
        )

        # /c highlights /cd; Enter fills "/cd " with cursor at end so args append
        editor.load_text("/c")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert editor.text == "/cd "
        assert editor.cursor_location == (0, 4)
        assert palette.display is False
        assert app.focused is editor

        await pilot.press(*"sub", "enter")
        await pilot.pause()
        assert Path.cwd() == (tmp_path / "sub").resolve()

        # unmatched input disables placeholder and falls through on Enter
        editor.load_text("/nope")
        await pilot.pause()
        assert palette.highlighted is None
        assert palette.get_option_at_index(0).disabled is True
        await pilot.press("enter")
        await pilot.pause()
        assert palette.display is False
        assert any("unknown command" in n.message for n in app._notifications)


async def test_palette_click_selects_without_stealing_focus(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        palette = app.query_one("#palette", OptionList)

        # row 2 (/context) is at y=3 inside tall border (y=0 border, y=1 row 0)
        editor.load_text("/")
        await pilot.pause()
        await pilot.click("#palette", offset=(2, 3))
        await pilot.pause()
        assert isinstance(app.screen, ContextModal)
        await pilot.press("escape")
        await pilot.pause()
        assert app.focused is editor

        # row 0 (/cd) pre-fills "/cd " and keeps focus on the editor
        editor.load_text("/")
        await pilot.pause()
        await pilot.click("#palette", offset=(2, 1))
        await pilot.pause()
        assert editor.text == "/cd "
        assert editor.cursor_location == (0, 4)
        assert palette.display is False
        assert app.focused is editor

        # clicking disabled "(no match)" does nothing and keeps editor focus
        editor.load_text("/nope")
        await pilot.pause()
        await pilot.click("#palette", offset=(2, 1))
        await pilot.pause()
        assert app.focused is editor
        assert editor.text == "/nope"


async def test_palette_auto_sizes_and_escapes_markup_across_viewports(tmp_path):
    user = tmp_path / "user"
    skill_dir = user / "skills" / "code-review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: Code Review\ndescription: Review diffs [strict] and [/] safely\n---\nBody.",
        encoding="utf-8",
    )
    plain_dir = user / "skills" / "plain"
    plain_dir.mkdir(parents=True)
    (plain_dir / "SKILL.md").write_text("No frontmatter here.", encoding="utf-8")
    long_dir = user / "skills" / "super-long-code-review-skill"
    long_dir.mkdir(parents=True)
    (long_dir / "SKILL.md").write_text(
        "---\nname: Long\ndescription: Detailed check\n---\nBody.",
        encoding="utf-8",
    )

    app = PebbleApp(user_dir=user)
    async with app.run_test(size=(80, 24)) as pilot:
        editor = app.query_one("#prompt", TextArea)
        palette = app.query_one("#palette", OptionList)

        editor.load_text("/")
        await pilot.pause()
        prompts = []
        for i in range(palette.option_count):
            raw_prompt = palette.get_option_at_index(i).prompt
            rendered = (
                raw_prompt.plain
                if isinstance(raw_prompt, Content)
                else Content.from_markup(str(raw_prompt)).plain
            )
            prompts.append(rendered)
        assert any("[strict] and [/] safely" in p for p in prompts)

        # single match shrinks to 3 rows (1 option + 2 borders) instead of 12
        editor.load_text("/models")
        await pilot.pause()
        assert palette.region.height == 3

        # no match also shrinks cleanly to 3 rows
        editor.load_text("/nope")
        await pilot.pause()
        assert palette.region.height == 3

    # short viewport: palette caps at 50% (<= 6 rows), keeping transcript/editor/status visible
    app_short = PebbleApp(user_dir=user)
    async with app_short.run_test(size=(80, 12)) as pilot:
        editor = app_short.query_one("#prompt", TextArea)
        palette = app_short.query_one("#palette", OptionList)
        editor.load_text("/")
        await pilot.pause()
        assert palette.region.height <= 6
        assert app_short.query_one("#transcript").region.height >= 1
        assert editor.region.height >= 1
        assert app_short.query_one("#status").region.height == 1

    # narrow viewport: renders cleanly across the full width
    app_narrow = PebbleApp(user_dir=user)
    async with app_narrow.run_test(size=(48, 20)) as pilot:
        editor = app_narrow.query_one("#prompt", TextArea)
        palette = app_narrow.query_one("#palette", OptionList)
        editor.load_text("/")
        await pilot.pause()
        assert palette.display is True
        assert palette.region.width == 48


# -- @file palette + prompt history (↑/↓) --------------------------------------


def test_workspace_files_skips_junk_sorts_and_caps(tmp_path):
    for junk in (".venv/x.py", "node_modules/y.js", "__pycache__/z.pyc", ".git/HEAD"):
        f = tmp_path / junk
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("x")
    (tmp_path / "a.py").write_text("x")
    # posix-relative, sorted, junk folders pruned
    assert workspace_files(tmp_path) == ["a.py", "src/b.py"]
    assert workspace_files(tmp_path, cap=1) == ["a.py"]


async def test_at_token_lists_workspace_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for junk in (".venv/x.py", "node_modules/y.js", "__pycache__/z.pyc", ".git/HEAD"):
        f = tmp_path / junk
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    (tmp_path / "src" / "screens.py").write_text("x")
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("check @")  # load_text parks the cursor at (0, 0)…
        editor.cursor_location = (0, len("check @"))  # …so place it where typing left it
        await pilot.pause()  # Changed renders the palette, the walk worker starts
        await app.workers.wait_for_complete()  # the index lands → re-render
        await pilot.pause()
        palette = app.query_one("#palette", OptionList)
        assert palette.display and app._palette_mode == "file"
        assert app._palette_names == ["src/app.py", "src/screens.py"]  # junk pruned

        # an @ inside a word never triggers (emails stay text)
        editor.load_text("mail me at foo@bar.com")
        editor.cursor_location = (0, len("mail me at foo@bar.com"))
        await pilot.pause()
        assert palette.display is False


async def test_at_token_filters_completes_in_place(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    for name in ("app.py", "map.py", "screens.py"):
        (tmp_path / "src" / name).write_text("x")

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        yield ("content", "ok")
        yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        palette = app.query_one("#palette", OptionList)

        editor.load_text("check @")
        editor.cursor_location = (0, len("check @"))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app._palette_names == ["src/app.py", "src/map.py", "src/screens.py"]

        # typing past the @ filters as you go — the cursor rides the token
        await pilot.press(*"sc")
        await pilot.pause()
        assert app._palette_names == ["src/screens.py"]

        # Tab keeps the @ and completes the path in place — a tinted mention,
        # the cursor right after it
        await pilot.press("tab")
        await pilot.pause()
        assert editor.text == "check @src/screens.py"
        assert editor.cursor_location == (0, len("check @src/screens.py"))
        assert palette.display is False
        # the mention renders highlighted: the @ and the path, one span,
        # and the recorded text stays plain
        line = editor.get_line(0)
        assert [(s.start, s.end) for s in line.spans] == [
            (6, 6 + len("@src/screens.py"))
        ]
        assert "cyan" in str(line.spans[0].style) and "bold" in str(line.spans[0].style)
        assert line.plain == "check @src/screens.py"
        await pilot.press("space", *"now")  # typing continues seamlessly
        assert editor.text == "check @src/screens.py now"

        # Enter in file mode completes the token — it never sends
        editor.load_text("fix @map")
        editor.cursor_location = (0, len("fix @map"))
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert editor.text == "fix @src/map.py"
        assert len(app.query(UserMessage)) == 0

        # a click on a row completes the same way
        editor.load_text("see @app")
        editor.cursor_location = (0, len("see @app"))
        await pilot.pause()
        await pilot.click("#palette", offset=(2, 1))  # row 0, inside the border
        await pilot.pause()
        assert editor.text == "see @src/app.py"
        assert palette.display is False
        assert app.focused is editor

        # Enter right after a completion sends — the inserted @path must not
        # read as a fresh token and re-open the palette
        editor.load_text("edit @screens")
        editor.cursor_location = (0, len("edit @screens"))
        await pilot.pause()
        await pilot.press("tab")  # completes to @src/screens.py
        await pilot.pause()
        assert editor.text == "edit @src/screens.py"
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        assert "edit @src/screens.py" in str(app.query_one(UserMessage).content)

        # no match: Enter falls through and sends the prompt as typed
        editor.load_text("see @zzz")
        editor.cursor_location = (0, len("see @zzz"))
        await pilot.pause()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        sent = list(app.query(UserMessage))[-1]
        assert "see @zzz" in str(sent.content)  # sent verbatim


async def test_escape_dismisses_the_palette_and_keeps_the_draft(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        palette = app.query_one("#palette", OptionList)

        editor.load_text("check @app")
        editor.cursor_location = (0, len("check @app"))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert palette.display
        await pilot.press("escape")
        await pilot.pause()
        assert palette.display is False
        assert editor.text == "check @app"  # the half-typed prompt survives
        assert app.focused is editor

        # command mode: Escape keeps the text too (it used to clear the editor)
        editor.load_text("/mod")
        await pilot.pause()
        assert palette.display
        await pilot.press("escape")
        await pilot.pause()
        assert palette.display is False and editor.text == "/mod"

        # nothing left to dismiss: Escape clears the editor
        await pilot.press("escape")
        await pilot.pause()
        assert editor.text == ""


async def test_palette_file_to_command_mode_resets_mode(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        palette = app.query_one("#palette", OptionList)

        editor.load_text("check @app")
        editor.cursor_location = (0, len("check @app"))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert palette.display and app._palette_mode == "file"

        # jumping directly from @file mode to /command mode resets mode/span
        editor.load_text("/help")
        await pilot.pause()
        assert palette.display
        assert app._palette_mode == "command"
        assert app._palette_span is None
        assert app._palette_names == ["/help"]

        await pilot.press("enter")
        await pilot.pause()
        assert editor.text == ""
        assert any("enter send" in n.message for n in app._notifications)


async def test_file_index_follows_cd_and_tool_writes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    (tmp_path / "projects").mkdir()  # empty for now — its file lands after the first walk
    calls = []

    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        calls.append(1)
        if len(calls) == 1:
            yield ("tool_call", {"id": "call_1", "name": "write", "arguments": json.dumps(
                {"path": str(tmp_path / "projects" / "made.py"), "content": "x"})})
            yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})
        else:
            yield ("content", "done")
            yield ("usage", {"prompt_tokens": 2, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("@")
        editor.cursor_location = (0, 1)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app._palette_names == ["src/app.py"]

        # /cd elsewhere: the trigger's cwd comparison rebuilds for the new folder
        (tmp_path / "projects" / "web.js").write_text("x")
        editor.load_text("/cd projects")
        await pilot.press("enter")
        await pilot.pause()
        editor.load_text("@")
        editor.cursor_location = (0, 1)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app._palette_names == ["web.js"]

        # a write tool call creates a file — the next @ activation re-walks
        # and it appears (every fresh open re-walks, whatever made the file)
        editor.load_text("make it")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        editor.load_text("@")
        editor.cursor_location = (0, 1)
        await pilot.pause()  # the activation kicks the re-walk, old rows show
        await app.workers.wait_for_complete()  # it lands → the rows swap in
        await pilot.pause()
        assert app._palette_names == ["made.py", "web.js"]


async def test_at_rewalks_on_each_open_so_new_files_appear(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "old.py").write_text("x")
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("@")
        editor.cursor_location = (0, 1)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app._palette_names == ["src/old.py"]

        # a file lands on disk after launch — another editor, a build, anything
        (tmp_path / "src" / "new.py").write_text("x")

        # still within the first activation: its rows are the snapshot —
        # no re-walk per keystroke
        editor.load_text("@new")
        editor.cursor_location = (0, 4)
        await pilot.pause()
        assert app._palette_names == []  # new.py is not in the open snapshot
        assert app._file_indexing is False

        # reopening (Escape, then @) is a fresh activation: the re-walk runs
        # and the new file appears
        await pilot.press("escape")
        editor.load_text("@new")
        editor.cursor_location = (0, 4)
        await pilot.pause()  # fresh activation → the re-walk starts
        await app.workers.wait_for_complete()  # lands → the rows swap in
        await pilot.pause()
        assert app._palette_names == ["src/new.py"]
        assert editor.text == "@new"  # Escape kept the draft all along


async def test_prompt_history_up_down_and_draft_restore(tmp_path, monkeypatch):
    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        yield ("content", "ok")
        yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("first ask")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        editor.load_text("second ask")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        editor.load_text("third")  # a fresh unsent draft
        await pilot.pause()
        await pilot.press("up")
        await pilot.pause()
        assert editor.text == "second ask"  # newest first
        await pilot.press("up")
        await pilot.pause()
        assert editor.text == "first ask"
        await pilot.press("up")
        await pilot.pause()
        assert editor.text == "third"  # past the oldest: the stashed draft wraps back
        await pilot.press("down")
        await pilot.pause()
        assert editor.text == "third"  # ↓ on the live draft: a plain cursor move
        await pilot.press("up")
        await pilot.pause()
        assert editor.text == "second ask"
        await pilot.press("down")
        await pilot.pause()
        assert editor.text == "third"  # forward to the bottom: the draft, verbatim

        # sending resets: ↑ recalls the just-sent prompt first
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.press("up")
        await pilot.pause()
        assert editor.text == "third"


async def test_prompt_history_only_from_edge_lines(tmp_path, monkeypatch):
    def fake(conn, model, messages, effort=None, stop=None, tools=None):
        yield ("content", "ok")
        yield ("usage", {"prompt_tokens": 1, "completion_tokens": 1})

    monkeypatch.setattr("pebble.app.stream_chat", fake)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("earlier")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        await pilot.press("down")  # ↓ on the live draft: nothing, no crash
        assert editor.text == ""

        editor.load_text("line1\nline2")  # a multiline draft
        await pilot.pause()
        editor.cursor_location = (1, 5)  # the LAST line
        await pilot.press("up")
        await pilot.pause()
        assert editor.text == "line1\nline2"  # not history's key: the cursor moved
        assert editor.cursor_location == (0, 5)

        await pilot.press("up")  # now on the first line: history owns it
        await pilot.pause()
        assert editor.text == "earlier"
        await pilot.press("down")  # past the only entry: the draft, verbatim
        await pilot.pause()
        assert editor.text == "line1\nline2"
        assert editor.cursor_location == (1, 5)  # cursor at the end of the last line


async def test_cd_moves_the_session_and_the_footer_shows_the_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # auto-restores the real cwd after the test
    (tmp_path / "projects").mkdir()
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        old = app.session.path
        editor.load_text("/cd projects")  # relative paths resolve against the cwd
        await pilot.press("enter")
        await pilot.pause()

        target = (tmp_path / "projects").resolve()
        assert Path.cwd() == target
        # the session file moved to the new cwd's folder — resume finds it there
        assert app.session.path.parent == sessions_dir(tmp_path / "user", target)
        assert app.session.path.exists() and not old.exists()
        assert app.session.entries[-1]["type"] == "cd"  # record-only
        assert str(target) in str(app.query_one(".cwd", Static).content)

        # bare /cd and a missing directory are usage errors, not moves
        editor.load_text("/cd")
        await pilot.press("enter")
        editor.load_text("/cd nope")
        await pilot.press("enter")
        await pilot.pause()
        assert Path.cwd() == target


async def test_name_labels_the_session_and_the_surfaces_show_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # auto-restores the real cwd after the test
    user_dir = tmp_path / "user"
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        app.session.append("user", content="hey")  # an accidental first prompt
        # the palette pre-fills arg commands: /na picks /name with a trailing space
        editor.load_text("/na")
        await pilot.press("enter")
        await pilot.pause()
        assert editor.text == "/name "
        editor.load_text("/name fix auth flow")
        await pilot.press("enter")
        await pilot.pause()

        entry = app.session.entries[-1]
        assert entry["type"] == "label" and entry["label"] == "fix auth flow"
        # record-only: the context never sees it
        assert app.session.build_context() == [{"role": "user", "content": "hey"}]
        # the footer's session cell shows the label
        assert "fix auth flow" in app.query_one("#status", StatusBar).last_stats
        # bare /name prints the current one
        editor.load_text("/name")
        await pilot.press("enter")
        await pilot.pause()
        assert list(app._notifications)[-1].message == "name: fix auth flow"
        # a bracket in a label must not eat the footer's markup (plain())
        editor.load_text("/name fix [auth] flow")
        await pilot.press("enter")
        await pilot.pause()
        assert app.session.title == "fix [auth] flow"  # the newest label wins
        assert "fix \\[auth] flow" in app.query_one("#status", StatusBar).last_stats

        # /sessions rows and the search show the label
        editor.load_text("/sessions")
        await pilot.press("enter")
        modal = app.screen
        assert isinstance(modal, SessionsModal)
        options = modal.query_one("#sessions", OptionList)
        assert options.option_count == 2  # the folder heading + this session
        assert "fix \\[auth] flow" in str(options.get_option_at_index(1).prompt)
        for key in "auth":
            await pilot.press(key)  # the search Input holds the focus
        await pilot.pause()
        assert options.option_count == 2  # the label is the search field too
        await pilot.press("escape")
        await app.workers.wait_for_complete()

    # a fresh boot: the label restores from the file
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/sessions")
        await pilot.press("enter")
        modal = app.screen
        assert isinstance(modal, SessionsModal)
        options = modal.query_one("#sessions", OptionList)
        assert "fix \\[auth] flow" in str(options.get_option_at_index(1).prompt)
        await pilot.press("escape")
        await app.workers.wait_for_complete()


async def test_sessions_menu_resumes_across_folders(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # auto-restores the real cwd after the test
    user_dir = tmp_path / "user"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()  # the recorded folder must exist for the chdir
    other = Session.create(user_dir, elsewhere)
    other.append("user", content="fix the login bug")
    other.append("assistant", content="done")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        banner = app.query_one(Banner)
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/sessions")
        await pilot.press("enter")
        modal = app.screen
        assert isinstance(modal, SessionsModal)
        # the current folder's group leads and is marked; the other follows
        assert modal.here == modal.groups[0][0] == str(tmp_path)
        assert modal.groups[1][0] == str(elsewhere)
        options = modal.query_one("#sessions", OptionList)
        assert options.highlighted == 1  # the current session, never the heading
        assert modal.shown[1][1].path == app.session.path
        await pilot.press("down")  # one press: arrows skip the folder heading
        assert options.highlighted == 3
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert Path.cwd() == elsewhere.resolve()  # the cwd followed the session
        assert app.session.path == other.path
        assert app.session.build_context() == [
            {"role": "user", "content": "fix the login bug"},
            {"role": "assistant", "content": "done"},
        ]
        assert len(app.query(UserMessage)) == 1  # replayed into the transcript
        assert app.query_one(Banner) is not banner  # rebuilt, like on_mount
        assert str(elsewhere.resolve()) in str(app.query_one(".cwd", Static).content)


async def test_sessions_search_filters_and_escape_keeps_the_session(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    user_dir = tmp_path / "user"
    one = Session.create(user_dir, tmp_path)
    one.append("user", content="fix the login bug")
    two = Session.create(user_dir, tmp_path)
    two.append("user", content="refactor the tools")
    app = PebbleApp(user_dir=user_dir)  # resumes whichever file sorts newest
    async with app.run_test() as pilot:
        before_session = app.session
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/sessions")
        await pilot.press("enter")
        modal = app.screen
        options = modal.query_one("#sessions", OptionList)
        assert options.option_count == 3  # the folder heading + both sessions
        # the resumed session is marked in its row
        current_row = next(
            i for i, row in enumerate(modal.shown)
            if row[0] == "session" and row[1].path == app.session.path
        )
        assert "current" in str(options.get_option_at_index(current_row).prompt)
        assert app.focused is modal.query_one("#search", Input)  # type without a click

        for key in "login":
            await pilot.press(key)
        await pilot.pause()
        assert options.option_count == 2  # folders with no match hide
        assert "fix the login bug" in str(options.get_option_at_index(1).prompt)

        await pilot.press("escape")
        await app.workers.wait_for_complete()
        assert app.session is before_session  # escape changed nothing


async def test_sessions_pick_current_is_a_noop(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        before_session = app.session
        banner = app.query_one(Banner)
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/sessions")
        await pilot.press("enter")
        await pilot.press("enter")  # the highlight starts on the current session
        await app.workers.wait_for_complete()

        assert app.session is before_session  # nothing reloaded
        assert app.query_one(Banner) is banner  # the transcript was not rebuilt
        assert Path.cwd() == tmp_path


async def test_sessions_refused_while_a_response_streams(tmp_path, monkeypatch):
    release = threading.Event()

    def blocked(conn, model, messages, effort=None, stop=None, tools=None):
        release.wait(timeout=5)  # hold the stream open: the worker stays busy
        yield ("content", "done")

    monkeypatch.setattr("pebble.app.stream_chat", blocked)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await pilot.pause()
        editor.load_text("/sessions")
        await pilot.press("enter")
        await pilot.pause()

        assert not isinstance(app.screen, SessionsModal)  # refused, not opened
        before_session = app.session
        release.set()
        await app.workers.wait_for_complete()
        assert app.session is before_session  # and nothing switched


async def test_last_model_returns_on_startup_and_new(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}])
    monkeypatch.setattr("pebble.app.fetch_reasoning_levels", lambda conn, model: None)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "https://ollama.com/v1", "", profile="ollama")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")  # open the picker
        await pilot.press("enter")  # pick the model
        await app.workers.wait_for_complete()

        saved = json.loads((user_dir / "last_model.json").read_text(encoding="utf-8"))
        assert saved == {"connection": "https://ollama.com/v1", "model": "gpt-oss:20b"}
        editor.load_text("/new")
        await pilot.press("enter")
        await pilot.pause()
        assert app.session.last_model()["model"] == "gpt-oss:20b"  # the fresh session gets it

    # sessions wiped — a fresh install of the same user folder: the pick returns
    # on startup without touching /models
    shutil.rmtree(user_dir / "sessions")
    second = PebbleApp(user_dir=user_dir)
    async with second.run_test() as pilot:
        assert second.model == "gpt-oss:20b"
        assert second.model_conn["api_url"] == "https://ollama.com/v1"


async def test_models_search_filters_as_you_type(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pebble.screens.fetch_models", lambda conn: [{"id": "gpt-oss:20b"}, {"id": "qwen3:8b"}]
    )
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(user_dir=user_dir)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/models")
        await pilot.press("enter")  # opens the picker
        modal = app.screen
        await app.workers.wait_for_complete([modal.gather_worker])
        # typing lands in the search bar without a click
        assert app.focused is modal.query_one("#search", Input)
        for key in "qwen":
            await pilot.press(key)
        await pilot.pause()
        assert modal.query_one("#models", OptionList).option_count == 1
        await pilot.press("enter")  # picks the filtered row
        await app.workers.wait_for_complete()

        assert app.model == "qwen3:8b"


async def test_context_menu_shows_the_categories(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a cwd without AGENTS.md; restored after the test
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter(
            [
                ("content", "Hello there."),
                ("usage", {"prompt_tokens": 5, "completion_tokens": 2}),
            ]
        ),
    )
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hi")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        editor.load_text("/context")
        await pilot.press("enter")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, ContextModal)
        text = "\n".join(modal.rows)
        assert "system prompt" in text
        assert "AGENTS.md" in text and "not found" in text
        assert "2 messages · 1 user · 1 assistant" in text
        assert "tools" in text and "read · write · edit · bash" in text
        assert "total" in text

        await pilot.press("escape")
        await pilot.pause()
        assert app.focused is editor  # the editor takes its keys back


# -- mouse selection: release copies, toast confirms -------------------------


async def test_selecting_text_copies_to_clipboard_and_toasts(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        static = Static("hello world")
        await app.say(static)
        await pilot.pause()

        app.screen.selections = {static: Selection.from_offsets(Offset(0, 0), Offset(5, 0))}
        app.post_message(TextSelected())  # what the screen posts on mouse-up
        await pilot.pause()

        assert app.clipboard == "hello"
        (notification,) = list(app._notifications)
        assert notification.message == "Copied to Clipboard!"
        assert notification.timeout == 2

        # a plain click releases with nothing selected — no copy, no new toast
        app.screen.selections = {}
        app.post_message(TextSelected())
        await pilot.pause()
        assert app.clipboard == "hello"
        assert len(app._notifications) == 1


async def test_toasts_land_top_right(tmp_path):
    # Textual's rack docks bottom by default; Pebble's styles re-dock it top
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test(notifications=True) as pilot:
        app.notify("Copied to Clipboard!", timeout=2)
        await pilot.pause()
        # toasts slide in — assert the landed position, never a mid-flight frame
        await pilot.wait_for_scheduled_animations()
        toast = app.screen.query_one(Toast)
        assert toast.region.y <= 3  # the top rows, not the bottom default
        assert toast.region.right >= 70  # right-aligned on the 80-wide test screen


# -- chat: the SSE request itself (urlopen faked — no network) ---------------


class _FakeResponse:
    """What stream_chat / fetch_* need from urlopen: a context-managed,
    iterable, readable byte source."""

    def __init__(self, raw: list[bytes]):
        self._raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self._raw)

    def read(self) -> bytes:
        return b"".join(self._raw)


def _sse(lines: list[str]) -> list[bytes]:
    return [f"{line}\n".encode("utf-8") for line in lines]


def test_stream_chat_parses_the_sse_stream(monkeypatch):
    requests = []

    def fake_urlopen(req, timeout=None):
        requests.append(req)
        return _FakeResponse(
            _sse(
                [
                    ": keepalive comment",
                    "data: {\"usage\": {\"prompt_tokens\": 7, \"completion_tokens\": 3}}",
                    "data: {\"choices\": [{\"delta\": {\"reasoning\": \"step one\"}}]}",
                    "data: {\"choices\": [{\"delta\": {\"reasoning_content\": \" step two\"}}]}",
                    "data: {\"choices\": [{\"delta\": {\"content\": \"hel\"}}]}",
                    "data: {\"choices\": [{\"delta\": {\"content\": \"lo\"}}]}",
                    "data: [DONE]",
                ]
            )
        )

    monkeypatch.setattr("pebble.chat.urllib.request.urlopen", fake_urlopen)
    conn = {"api_url": "https://api.example.com/v1/", "api_key": "key"}
    events = list(
        stream_chat(conn, "m", [{"role": "user", "content": "hi"}], effort="high")
    )

    assert events == [
        ("usage", {"prompt_tokens": 7, "completion_tokens": 3}),
        ("reasoning", "step one"),
        ("reasoning", " step two"),
        ("content", "hel"),
        ("content", "lo"),
    ]

    req = requests[0]
    assert req.full_url == "https://api.example.com/v1/chat/completions"
    assert req.get_header("Authorization") == "Bearer key"
    payload = json.loads(req.data.decode("utf-8"))
    assert payload["model"] == "m"
    assert payload["stream"] is True
    assert payload["stream_options"] == {"include_usage": True}
    assert payload["reasoning_effort"] == "high"
    assert "tools" not in payload  # no tool schemas, no tool_choice sent


def test_stream_chat_accumulates_tool_call_fragments_per_index(monkeypatch):
    requests = []

    def delta(tool_calls):
        return json.dumps({"choices": [{"delta": {"tool_calls": tool_calls}}]})

    fragments = [
        delta([{"index": 1, "id": "call-2", "function": {"name": "write"}}]),
        delta([{"index": 1, "function": {"arguments": '{"path"'}}]),
        delta([{"index": 0, "id": "call-1", "function": {"name": "read"}}]),
        delta([{"index": 1, "function": {"arguments": ': "f"}'}}]),
        delta([{"index": 0, "function": {"arguments": '{"path": "a"}'}}]),
        "[DONE]",
    ]

    def fake_urlopen(req, timeout=None):
        requests.append(req)
        return _FakeResponse(_sse([f"data: {line}" for line in fragments]))

    monkeypatch.setattr("pebble.chat.urllib.request.urlopen", fake_urlopen)
    conn = {"api_url": "https://api.example.com/v1", "api_key": ""}
    events = list(
        stream_chat(conn, "m", [], tools=[{"name": "read", "parameters": {}}])
    )

    # complete calls, sorted by index, arguments concatenated verbatim
    assert events == [
        (
            "tool_call",
            {
                "id": "call-1",
                "name": "read",
                "arguments": "{\"path\": \"a\"}",
            },
        ),
        (
            "tool_call",
            {
                "id": "call-2",
                "name": "write",
                "arguments": "{\"path\": \"f\"}",
            },
        ),
    ]
    assert "Authorization" not in requests[-1].headers  # no key, no header
    payload = json.loads(requests[-1].data.decode("utf-8"))
    assert payload["tools"] == [
        {"type": "function", "function": {"name": "read", "parameters": {}}}
    ]
    assert "reasoning_effort" not in payload  # no effort, none sent


def test_stream_chat_stops_at_the_event(monkeypatch):
    def fake_urlopen(req, timeout=None):
        return _FakeResponse(
            _sse(
                [
                    "data: {\"choices\": [{\"delta\": {\"content\": \"one\"}}]}",
                    "data: {\"choices\": [{\"delta\": {\"content\": \"two\"}}]}",
                ]
            )
        )

    monkeypatch.setattr("pebble.chat.urllib.request.urlopen", fake_urlopen)
    conn = {"api_url": "https://api.example.com/v1", "api_key": ""}
    stop = threading.Event()
    stop.set()
    assert list(stream_chat(conn, "m", [], stop=stop)) == []


def test_reasoning_effort_maps_the_remembered_pick(tmp_path):
    conn = {
        "api_url": "https://api.example.com/v1",
        "api_key": "",
        "reasoning_effort": "medium",
    }
    assert reasoning_effort(conn, tmp_path, "m") == "medium"  # no pick: the default
    save_model_reasoning(tmp_path, conn["api_url"], "m", True)
    assert reasoning_effort(conn, tmp_path, "m") == "high"  # Ollama boolean on
    save_model_reasoning(tmp_path, conn["api_url"], "m", False)
    assert reasoning_effort(conn, tmp_path, "m") == "none"  # Ollama boolean off
    save_model_reasoning(tmp_path, conn["api_url"], "m", "low")
    assert reasoning_effort(conn, tmp_path, "m") == "low"  # model-defined names exact
    save_model_reasoning(tmp_path, "https://other.example.com/v1", "m", "low")
    assert (
        reasoning_effort(conn, tmp_path, "other-model") == "medium"
    )  # picks are per connection + model


# -- connections: storage and the provider endpoints --------------------------


def test_save_connection_dedupes_by_url_and_derives_the_name(tmp_path):
    save_connection(tmp_path, "https://api.example.com/v1/", "key")
    conns = save_connection(tmp_path, "https://api.example.com/v1", "key2")
    assert len(conns) == 1  # deduped: trailing slash is the same endpoint
    assert conns[0] == {
        "api_url": "https://api.example.com/v1",
        "api_key": "key2",
        "name": "api.example.com",
        "reasoning_effort": REASONING_EFFORT,
        "profile": "custom",
    }
    assert load_connections(tmp_path) == conns  # persisted
    assert load_connections(tmp_path / "never-created") == []  # no file: empty list


def test_load_spinner_texts_seeds_then_survives_every_broken_file(tmp_path):
    assert load_spinner_texts(tmp_path) == list(SPINNER_TEXTS)  # seeded on first launch
    path = tmp_path / "spinner_texts.json"
    assert path.exists()
    path.write_text("{oops", encoding="utf-8")
    assert load_spinner_texts(tmp_path) == list(SPINNER_TEXTS)  # corrupt: defaults
    path.write_text(json.dumps(["mine", "", 5]), encoding="utf-8")
    assert load_spinner_texts(tmp_path) == ["mine", ""]  # only the strings serve
    path.write_text(json.dumps([]), encoding="utf-8")
    assert load_spinner_texts(tmp_path) == list(SPINNER_TEXTS)  # emptied: defaults
    path.write_text(json.dumps("not a list"), encoding="utf-8")
    assert load_spinner_texts(tmp_path) == list(SPINNER_TEXTS)  # wrong type: defaults


def test_fetch_models_lists_ids_and_derives_the_show_url(monkeypatch):
    requests = []

    def fake_urlopen(req, timeout=None):
        requests.append(req)
        return _FakeResponse([b'{"data": [{"id": "m1"}, {"id": "m2"}]}'])

    monkeypatch.setattr("pebble.connections.urllib.request.urlopen", fake_urlopen)
    conn = {"api_url": "https://ollama.com/v1/", "api_key": "k"}
    assert fetch_models(conn) == [{"id": "m1"}, {"id": "m2"}]  # raw entries — caps live inside
    assert requests[0].full_url == "https://ollama.com/v1/models"  # trailing slash gone
    assert requests[0].get_header("Authorization") == "Bearer k"
    assert show_url(conn) == "https://ollama.com/api/show"  # …/v1 → origin + /api


def test_model_caps_reads_the_provider_spellings():
    # OpenRouter embeds context_length and per-token prices (string numbers)
    assert model_caps(
        {"id": "m", "context_length": 16384, "pricing": {"prompt": "2.5e-6", "completion": "1e-5"}}
    ) == {"contextLength": 16384, "promptPrice": 2.5e-6, "completionPrice": 1e-5}
    # vLLM/LiteLLM spell the limit max_model_len; garbage pricing never blocks
    assert model_caps({"id": "m", "max_model_len": 8192, "pricing": {"prompt": "free"}}) == {
        "contextLength": 8192
    }
    assert model_caps({"id": "m"}) == {}  # a bare OpenAI entry: nothing discoverable


def test_fetch_reasoning_levels_reads_only_real_metadata(monkeypatch):
    requests = []
    responses = []

    def fake_urlopen(req, timeout=None):
        requests.append(req)
        return _FakeResponse([responses.pop(0).encode("utf-8")])

    monkeypatch.setattr("pebble.connections.urllib.request.urlopen", fake_urlopen)
    conn = {"api_url": "https://ollama.com/v1", "api_key": "k"}

    responses.append(json.dumps({"thinking": {"values": [False]}}))
    assert fetch_reasoning_levels(conn, "m") == {}  # explicitly unsupported

    responses.append(json.dumps({}))
    assert fetch_reasoning_levels(conn, "m") == {}  # no metadata at all

    responses.append(json.dumps({"thinking": {"values": ["low", "high"], "default": "low"}}))
    assert fetch_reasoning_levels(conn, "m") == {
        "values": ["low", "high"],
        "default": "low",
    }
    assert requests[-1].full_url == "https://ollama.com/api/show"
    assert json.loads(requests[-1].data.decode("utf-8")) == {"model": "m"}
    assert requests[-1].get_header("Authorization") == "Bearer k"


def test_show_payload_context_length_prefers_num_ctx(monkeypatch):
    responses = []

    def fake_urlopen(req, timeout=None):
        return _FakeResponse([responses.pop(0).encode("utf-8")])

    monkeypatch.setattr("pebble.connections.urllib.request.urlopen", fake_urlopen)
    conn = {"api_url": "https://ollama.com/v1", "api_key": "k"}

    # the num_ctx the user set wins over the trained maximum — it is the real window
    responses.append(json.dumps({
        "parameters": {"num_ctx": "8192"},
        "model_info": {"general.architecture": "llama", "llama.context_length": 131072},
    }))
    assert fetch_reasoning_levels(conn, "m") == {"contextLength": 8192}

    # newer Ollama sends parameters as the raw PARAMETER block
    responses.append(json.dumps({
        "parameters": "stop <|im_end|>\nnum_ctx 4096\n",
        "model_info": {"general.architecture": "llama", "llama.context_length": 131072},
    }))
    assert fetch_reasoning_levels(conn, "m") == {"contextLength": 4096}

    # no num_ctx: the model's trained maximum stands in
    responses.append(json.dumps({
        "model_info": {"general.architecture": "llama", "llama.context_length": 131072},
    }))
    assert fetch_reasoning_levels(conn, "m") == {"contextLength": 131072}

    # thinking metadata rides along in the same dict — one HTTP call, both caps
    responses.append(json.dumps({
        "thinking": {"values": ["low", "high"], "default": "low"},
        "model_info": {"general.architecture": "llama", "llama.context_length": 131072},
    }))
    assert fetch_reasoning_levels(conn, "m") == {
        "values": ["low", "high"],
        "default": "low",
        "contextLength": 131072,
    }


def test_model_prefs_and_last_model_round_trip(tmp_path):
    save_model_reasoning(tmp_path, "https://a.com/v1", "m", "high")
    save_model_reasoning(tmp_path, "https://b.com/v1", "m", False)
    assert load_model_reasoning(tmp_path, "https://a.com/v1", "m") == "high"
    assert load_model_reasoning(tmp_path, "https://b.com/v1", "m") is False
    assert load_model_reasoning(tmp_path, "https://a.com/v1", "other") is None

    # caps share the entry: merge in, never clobber the thinking pick
    save_model_caps(tmp_path, "https://a.com/v1", "m", {"contextLength": 8192})
    save_model_caps(tmp_path, "https://a.com/v1", "m", {"promptPrice": 2.5e-6})
    assert load_model_reasoning(tmp_path, "https://a.com/v1", "m") == "high"  # untouched
    assert load_model_caps(tmp_path, "https://a.com/v1", "m") == {
        "contextLength": 8192,
        "promptPrice": 2.5e-6,
    }
    # an old scalar entry (a pre-caps thinking pick) migrates, never lost
    save_model_caps(tmp_path, "https://b.com/v1", "m", {"contextLength": 4096})
    assert load_model_reasoning(tmp_path, "https://b.com/v1", "m") is False
    assert load_model_caps(tmp_path, "https://b.com/v1", "m") == {"contextLength": 4096}

    save_last_model(tmp_path, "https://a.com/v1", "m")
    assert load_last_model(tmp_path) == {"connection": "https://a.com/v1", "model": "m"}
    assert load_last_model(tmp_path / "fresh") is None  # no file: no pick
