"""Smoke tests driven through Textual's Pilot: the mock conversation works end to end."""

from pebble.app import PebbleApp
from pebble.mock_agent import script_for
from pebble.widgets import StatusBar, UserMessage
from textual.widgets import Markdown, TextArea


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
