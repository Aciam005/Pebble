"""Canned "agent" responses — pure theatre, nothing here touches a real API.

Each scripted turn is a list of steps:
    ("think", text)                          — reasoning, shown in a thinking block
    ("tool", tool, args, output, seconds)    — a collapsible tool-call block
    ("say", markdown)                        — the streamed assistant reply
"""

_SCRIPTS: list[list[tuple]] = [
    [
        ("think", "The user wants a project overview. I should look at the entry point and the repo state first."),
        ("tool", "read", "src/pebble/app.py",
         ' 1│"""Pebble — a Pi-inspired coding agent TUI mock."""\n'
         ' 2│\n'
         ' 3│from textual.app import App', 0.4),
        ("tool", "bash", "git status --short",
         " M pyproject.toml\n?? src/pebble/", 0.9),
        ("say", "Here's the lay of the land:\n\n"
                 "- `src/pebble/app.py` — the Textual app (mocked, no API)\n"
                 "- `styles.tcss` — all the visuals\n\n"
                 "I fake-read the files and fake-ran git. Nothing real happened."),
    ],
    [
        ("think", "A bug report with no repro. Classic. Let me grep for the shortcut and check the recent commits."),
        ("tool", "grep", "shortcut",
         "src/pebble/mock_agent.py:8: # shortcut: canned scripts, no real inference\n1 match", 0.5),
        ("tool", "bash", "git log --oneline -3",
         "a1b2c3d scaffold Pebble TUI\n9f8e7d6 init", 0.6),
        ("say", "I could not reproduce it, but I found one suspicious spot:\n\n"
                 "```python\nraise NotImplementedError(\"real API goes here\")\n```\n\n"
                 "Everything here is canned — a real model would take over from this point."),
    ],
    [
        ("think", "A general question. I'll acknowledge the demo and point at the bindings."),
        ("say", "This is **Pebble**, a visuals-only mock of a Pi-style coding agent.\n\n"
                 "| key | does |\n"
                 "|---|---|\n"
                 "| `Ctrl+O` | expand / collapse tool output |\n"
                 "| `Ctrl+T` | show / hide thinking |\n"
                 "| `Shift+Tab` | cycle thinking level (editor border) |\n"
                 "| `/` | command palette |\n\n"
                 "Everything you see is scripted — no model, no network."),
    ],
]


def script_for(turn: int) -> list[tuple]:
    """Pick a canned script for the Nth user message (round-robin)."""
    return _SCRIPTS[turn % len(_SCRIPTS)]


def chunk(text: str, words_per_chunk: int = 4) -> list[str]:
    """Split markdown into small chunks so the mock reply 'streams'.

    Every piece but the last carries a trailing space: Markdown.append
    concatenates raw, so without it words glue together at chunk seams.
    """
    words = text.split(" ")
    pieces = [
        " ".join(words[i : i + words_per_chunk])
        for i in range(0, len(words), words_per_chunk)
    ]
    return [piece + " " for piece in pieces[:-1]] + pieces[-1:]
