"""Smoke tests driven through Textual's Pilot: the conversation loop works end
to end. Chat streams come from a fake stream_chat — no model, no network."""

import json
import time

from pebble.app import PebbleApp
from pebble.connections import save_connection
from pebble.screens import ModelsModal, ProviderModal, ReasoningModal
from pebble.widgets import StatusBar, ThinkingBlock, UserMessage
from textual.widgets import Input, Markdown, OptionList, TextArea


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
        lambda conn, model, messages, effort=None, stop=None: iter(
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
        assert app.history == [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "Hello there."},
        ]
        assert app.tokens_in == 5
        assert app.tokens_out == 2
        assert app.tok_s is not None  # measured from the first content byte
        stats = app.query_one("#status", StatusBar).last_stats
        assert "↑[b]5[/]" in stats and "↓[b]2[/]" in stats


async def test_history_carries_the_previous_turn(tmp_path, monkeypatch):
    calls = []

    def fake(conn, model, messages, effort=None, stop=None):
        calls.append([dict(m) for m in messages])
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

        assert calls[0] == [{"role": "user", "content": "first"}]
        assert calls[1] == [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "reply 1"},
            {"role": "user", "content": "second"},
        ]
        assert app.tokens_in == 2  # session totals accumulate across responses


async def test_escape_stops_the_stream(tmp_path, monkeypatch):
    def slow(conn, model, messages, effort=None, stop=None):
        for i in range(50):
            time.sleep(0.02)
            yield ("content", f"piece{i} ")

    monkeypatch.setattr("pebble.app.stream_chat", slow)
    app = _connected_app(tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("stop me")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()

        assert len(app.query(".aborted")) == 1


async def test_prompt_without_a_model_is_rejected(tmp_path):
    app = PebbleApp(user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hello")
        await pilot.press("enter")
        await pilot.pause()

        assert len(app.query(UserMessage)) == 0  # not even echoed
        assert app.history == []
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
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["gpt-oss:20b", "qwen3:8b"])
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
        return ["never-listed"]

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
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["gpt-oss:20b"])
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


async def _open_ollama_models(pilot, app):
    """Shared setup: an Ollama connection is already saved; open /models and gather."""
    editor = app.query_one("#prompt", TextArea)
    editor.load_text("/models")
    await pilot.press("enter")  # opens the picker
    modal = app.screen
    await app.workers.wait_for_complete([modal.gather_worker])  # fetch (mocked) done
    return modal


async def test_ollama_pick_opens_the_thinking_menu_and_remembers_the_level(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["gpt-oss:20b"])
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
        assert prefs == {"https://ollama.com/v1|gpt-oss:20b": "medium"}


async def test_thinking_menu_escape_keeps_the_model_default(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["gpt-oss:20b"])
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


async def test_shift_tab_cycles_the_models_levels_and_saves(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["gpt-oss:20b"])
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

        await pilot.press("shift+tab")  # cycles the model's real levels: high → low
        prefs = json.loads((user_dir / "model_prefs.json").read_text(encoding="utf-8"))
        assert prefs == {"https://ollama.com/v1|gpt-oss:20b": "low"}


async def test_model_without_thinking_metadata_skips_the_menu(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["clef:27b"])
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
