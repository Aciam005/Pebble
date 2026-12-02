"""Smoke tests driven through Textual's Pilot: the mock conversation works end to end."""

import json
import time

from pebble.app import PebbleApp
from pebble.connections import save_connection
from pebble.mock_agent import script_for
from pebble.screens import ModelsModal, ProviderModal
from pebble.widgets import StatusBar, UserMessage
from textual.widgets import Input, Markdown, OptionList, TextArea


def _say_text(turn: int) -> str:
    """The markdown of the 'say' step in the canned script for a turn."""
    return next(step[1] for step in script_for(turn) if step[0] == "say")


async def test_prompt_streams_a_canned_reply():
    app = PebbleApp(chunk_delay=0)
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("hello pebble")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert len(app.query(UserMessage)) == 1  # prompt echoed
        assert len(app.query(Markdown)) == 1  # canned markdown reply
        assert app.tokens > 0  # footer counters ticked
        assert "pi-4o" in app.query_one("#status", StatusBar).last_stats
        # streamed chunks must reconstruct the script's text exactly —
        # no words glued together at chunk seams
        assert app.query_one(Markdown).source == _say_text(0)


def test_chunks_reconstruct_every_script_exactly():
    # regression: chunks must join back to the original text — no glued words
    from pebble.mock_agent import _SCRIPTS, chunk

    for script in _SCRIPTS:
        for step in script:
            if step[0] == "say":
                assert "".join(chunk(step[1])) == step[1]


async def test_escape_stops_the_mock_response():
    app = PebbleApp(chunk_delay=0.5)  # slow stream, so there is time to abort
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("stop me")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()

        assert len(app.query(".aborted")) == 1


async def test_connect_saves_connection_to_user_folder(tmp_path):
    app = PebbleApp(chunk_delay=0, user_dir=tmp_path / "user")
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
            }
        ]
        assert app.connections == saved


async def test_models_menu_gathers_and_picks_from_all_connections(tmp_path, monkeypatch):
    monkeypatch.setattr("pebble.screens.fetch_models", lambda conn: ["gpt-oss:20b", "qwen3:8b"])
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(chunk_delay=0, user_dir=user_dir)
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
    app = PebbleApp(chunk_delay=0, user_dir=user_dir)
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

        assert app.model == "pi-4o"  # nothing was picked


async def test_models_menu_shows_a_timeout_error_row(tmp_path, monkeypatch):
    def slow(conn):
        time.sleep(0.3)
        return ["never-listed"]

    monkeypatch.setattr("pebble.screens.fetch_models", slow)
    monkeypatch.setattr("pebble.screens.GATHER_TIMEOUT", 0.1)
    user_dir = tmp_path / "user"
    user_dir.mkdir()
    save_connection(user_dir, "http://localhost:11434/v1", "")
    app = PebbleApp(chunk_delay=0, user_dir=user_dir)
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
    app = PebbleApp(chunk_delay=0, user_dir=user_dir)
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


async def test_connect_escape_closes_menu_without_saving(tmp_path):
    app = PebbleApp(chunk_delay=0, user_dir=tmp_path / "user")
    async with app.run_test() as pilot:
        editor = app.query_one("#prompt", TextArea)
        editor.load_text("/connect")
        await pilot.press("enter")
        await pilot.press("escape")  # close the provider menu
        await app.workers.wait_for_complete()

        assert not isinstance(app.screen, ProviderModal)
        assert not (tmp_path / "user" / "connections.json").exists()
