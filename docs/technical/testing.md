# Technical — Testing

Pebble's test suite in `tests/test_app.py` runs completely offline with no live LLM calls, no network sockets, and no writes to your real `~/.pebble/` directory. Run the entire suite with:

```bash
uv run pytest
```

## Headless test architecture

Integration tests drive the real `PebbleApp` inside Textual's headless `Pilot` (`await app.run_test()`), passing a pytest `tmp_path` as `user_dir` so connections, sessions, preferences, and skills stay isolated per test:

```python
async def test_example_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pebble.app.stream_chat",
        lambda conn, model, messages, effort=None, stop=None, tools=None: iter([
            ("reasoning", "Thinking..."),
            ("content", "Done."),
            ("usage", {"prompt_tokens": 10, "completion_tokens": 4}),
        ]),
    )
    app = PebbleApp(user_dir=tmp_path / "user")
    app.model = "demo-model"
    app.model_conn = {"api_url": "https://example.test/v1", "api_key": "", "name": "example.test", "reasoning_effort": "high", "profile": "custom"}

    async with app.run_test() as pilot:
        app.query_one("#prompt", TextArea).load_text("hello")
        await pilot.press("enter")
        await app.workers.wait_for_complete()

        assert app.query_one(Markdown).source == "Done."
```

## How each boundary is faked

Instead of mocking internal UI methods, tests replace only the outermost I/O boundaries:

| Subsystem under test | Boundary faked | What tests verify |
|---|---|---|
| **Agent loop, replay, compaction, skills, footer** | `pebble.app.stream_chat` | Streamed reasoning/Markdown reconstruction, per-leg footer updates, tool execution & validation feedback, compaction boundary & restore, skill token handling, session replay |
| **Provider pickers (`/models`, `/thinking`)** | `fetch_models` / `fetch_reasoning_levels` | Parallel connection gathering, error rows, highlight preservation across late landings, arrow wrapping + scroll follow, click focus retention, capability caching |
| **SSE protocol (`src/pebble/chat.py`)** | `urllib.request.urlopen` | Raw SSE line parsing (`reasoning` & `reasoning_content`, `[DONE]`, keepalives, trailing `usage`), verbatim `tool_calls` fragment assembly, stop-event abort, HTTP headers & payloads |
| **Tools, sessions, skills, storage, widgets** | `tmp_path` filesystem & `monkeypatch.chdir` | Argument coercion/validation, `bash` capping/spools & stop-event kills, platform-matched `SYSTEM_PROMPT`, JSONL tree context walks, `SKILL.md` loading, `plain()` escaping, `context_bar` thresholds |

## Important Textual testing traps

### 1. Timed fake streams starve `Pilot` CPU-idle waits
`pilot.press()` and `pilot.pause()` wait for Textual's message queue to become idle. A fake stream yielding chunks in a tight timed cadence (such as every 20 ms) can starve that idle check until the stream finishes, causing an `Escape` abort test to miss the active stream.

**Pattern:** To test interrupting an active stream, hold the fake stream generator open on a `threading.Event` (and wait until the worker starts reading) before pressing `Escape`, rather than racing `sleep()` timings.

### 2. Toast notifications require `notifications=True`
Headless `app.run_test()` does not mount a `ToastRack` unless explicitly opted in via `app.run_test(notifications=True)`. Note also that `Toast` is imported in tests from Textual's private `textual.widgets._toast` path (worth double-checking on major Textual upgrades).

### 3. Assert on rendered output and coordinates, not just attributes
Textual layout bugs (such as unsized `Horizontal` siblings getting pushed off-screen, `CompactionCard` collapsing to 1 row, or `#menu` overflowing its border) leave widget text attributes intact while breaking the visible screen. Layout tests therefore inspect `.region` coordinates, widths, and rendered `get_line()` styles directly.

### 4. Restore working directory in directory-changing tests
Tests that trigger `/cd` or cross-folder `/sessions` switches call `os.chdir()` inside the process; always pair them with pytest's `monkeypatch.chdir(tmp_path)` so earlier tests never pollute `Path.cwd()` for subsequent tests.

## Checklist for adding a new test

1. **Choose the nearest I/O boundary:** Monkeypatch `stream_chat`, provider fetches, `urlopen`, or pass `tmp_path` for disk state—avoid patching internal app helpers.
2. **Drive through `Pilot`:** Use `pilot.press()`, `pilot.click()`, `scroll_to()`, and `await app.workers.wait_for_complete()` just as a real user interacts with the app.
3. **Verify user-visible effects:** Assert on mounted widget content, rendered regions/styles, or persisted session/config JSONL files.
4. **Name clearly:** Follow the suite convention `test_<behavior>_<what_it_pins>`.
