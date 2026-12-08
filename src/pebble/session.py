"""Sessions: one append-only JSONL file per session — a tree of entries.

Storage lives under ~/.pebble/sessions/--<mangled cwd>--/, one folder per working
directory, one file per session (deleting a session = deleting the file).
Every line is one entry: {"type", "id", "parentId", "ts", …}. The file is
the full record; buildContext() walks the current leaf back to the root and
that path — not the file — is what the model sees.

Entry types recorded now: session (metadata), user, assistant, tool_call,
tool_result, skill (a loaded skill's instructions — they DO reach the
context), compaction (a /compact brief — the context's new root), model /
thinking (switches, record-only), usage, cd (a /cd relocation, record-only),
label (a /name pick — the session's title, record-only).
Reserved for later phases: extension.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path


def sessions_dir(user_dir: Path, cwd: Path) -> Path:
    """One folder per working directory, mangled to a safe name."""
    return user_dir / "sessions" / f"--{re.sub(r'[^A-Za-z0-9]+', '--', str(cwd))}--"


class Session:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.tag = path.stem.split("_")[-1][:8]
        self.entries: list[dict] = []
        self.leaf: str | None = None
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue  # a torn line from a crash mid-write: keep the rest
                self.entries.append(entry)
                self.leaf = entry["id"]

    @property
    def name(self) -> str:
        return f"s-{self.tag}"

    @property
    def cwd(self) -> str | None:
        """The working directory this session belongs to, from the record —
        the newest cd entry, else the session's origin. The folder name on
        disk is mangled and lossy; only the record is the truth."""
        for entry in reversed(self.entries):
            if entry["type"] in ("session", "cd") and entry.get("cwd"):
                return entry["cwd"]
        return None

    @property
    def title(self) -> str:
        """A human name for the sessions menu: the newest /name label, else
        the first prompt on one line, else the s-tag. shortcut: scans the
        whole file, not the leaf path (like cwd/last_model) — revisit when a
        branching UI lands."""
        label = next(
            (
                e["label"] for e in reversed(self.entries)
                if e["type"] == "label" and e.get("label")
            ),
            None,
        )
        first = label or next((e["content"] for e in self.entries if e["type"] == "user"), None)
        first = " ".join((first or "").split())
        return f"{first[:48]}…" if len(first) > 48 else first or self.name

    @classmethod
    def create(cls, user_dir: Path, cwd: Path) -> "Session":
        folder = sessions_dir(user_dir, cwd)
        folder.mkdir(parents=True, exist_ok=True)
        session = cls(folder / f"{datetime.now():%Y%m%d-%H%M%S}_{uuid.uuid4().hex[:8]}.jsonl")
        session.append("session", cwd=str(cwd))
        return session

    def append(self, type: str, **fields: object) -> dict:
        """One JSON line at the current leaf; append-only, nothing is rewritten."""
        entry = {
            "type": type,
            "id": uuid.uuid4().hex[:12],
            "parentId": self.leaf,
            "ts": datetime.now(timezone.utc).isoformat(),
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")
        self.entries.append(entry)
        self.leaf = entry["id"]
        return entry

    def build_context(self) -> list[dict]:
        """The root-to-leaf path as OpenAI messages — the model's context."""
        return session_context(self.entries, self.leaf)

    def move(self, user_dir: Path, cwd: Path) -> None:
        """Relocate the file to another working directory's folder — a session
        follows the user across a /cd, so resume finds it there."""
        folder = sessions_dir(user_dir, cwd)
        new_path = folder / self.path.name
        if new_path == self.path:
            return
        folder.mkdir(parents=True, exist_ok=True)
        shutil.move(str(self.path), str(new_path))
        self.path = new_path

    def last_model(self) -> dict | None:
        """The most recent model pick recorded in this session, for resume."""
        picks = [e for e in self.entries if e["type"] == "model"]
        return picks[-1] if picks else None

    def usage_totals(self) -> tuple[int, int, float | None, float]:
        """Token totals, the last response's speed, and the session's priced
        spend, for the footer on resume. shortcut: sums the whole file — fine
        while the tree has no branching UI."""
        usage = [e for e in self.entries if e["type"] == "usage"]
        tokens_in = sum(e.get("promptTokens") or 0 for e in usage)
        tokens_out = sum(e.get("completionTokens") or 0 for e in usage)
        speeds = [e["tokPerSec"] for e in usage if e.get("tokPerSec")]
        cost = sum(e.get("costUsd") or 0 for e in usage)
        return tokens_in, tokens_out, speeds[-1] if speeds else None, cost

    def last_prompt_tokens(self) -> int | None:
        """The context size of the last request served — the API's own
        count, for the footer bar. Not a running total: the last request
        is the context. A compaction is the context's new root, so its
        summary size is the gauge until the next request measures the
        real thing (the summarize leg's own prompt tokens are the OLD
        context and must never pin the bar red)."""
        for entry in reversed(self.entries):
            if entry["type"] == "usage":
                return entry.get("promptTokens")
            if entry["type"] == "compaction":
                return entry.get("tok")
        return None


def load_latest(user_dir: Path, cwd: Path) -> Session | None:
    """The newest session file for this working directory, or None."""
    folder = sessions_dir(user_dir, cwd)
    if not folder.exists():
        return None
    files = sorted(folder.glob("*.jsonl"))
    return Session(files[-1]) if files else None


def all_sessions(user_dir: Path) -> list[tuple[str, list[Session]]]:
    """(recorded cwd, its sessions) for every working folder — grouped by
    the record each file carries, never the mangled folder names, which
    are lossy. Sessions newest first (filenames sort by creation time),
    folders by their newest session."""
    groups: dict[str, list[Session]] = {}
    for file in (user_dir / "sessions").glob("*/*.jsonl"):
        session = Session(file)
        if session.cwd is None:
            continue  # no metadata line: not a Pebble session
        groups.setdefault(session.cwd, []).append(session)
    for sessions in groups.values():
        sessions.sort(key=lambda s: s.path.name, reverse=True)
    return sorted(groups.items(), key=lambda kv: kv[1][0].path.name, reverse=True)


def path_entries(entries: list[dict], leaf: str | None) -> list[dict]:
    """The root-to-leaf entry path — the record's current branch."""
    by_id = {e["id"]: e for e in entries}
    path: list[dict] = []
    node = leaf
    while node is not None and node in by_id:
        path.append(by_id[node])
        node = by_id[node]["parentId"]
    path.reverse()
    return path


def session_context(entries: list[dict], leaf: str | None) -> list[dict]:
    """Walk leaf → root, reverse, map to OpenAI messages: tool_call entries
    group into the assistant message that made them, tool_result entries
    become role:'tool' replies, skill entries become user-role messages (a
    tool-role one would have no assistant tool_call to answer — servers
    reject that). The nearest compaction entry is the context's new root:
    its summary becomes one user message and everything above its keptFrom
    boundary stays in the file, not the context. Everything record-only
    stays in the file, not the context."""
    path = path_entries(entries, leaf)
    head: list[dict] = []
    for index in range(len(path) - 1, -1, -1):  # leaf → root: the nearest compaction wins
        entry = path[index]
        if entry["type"] == "compaction":
            head = [
                {
                    "role": "user",
                    "content": "[session compacted — brief of the conversation so far]\n"
                    + (entry.get("summary") or ""),
                }
            ]
            kept = entry.get("keptFrom")
            cut = next((j for j, e in enumerate(path) if e["id"] == kept), None)
            # a corrupt boundary degrades to keeping only post-compaction turns
            path = path[cut:] if cut is not None and cut < index else path[index + 1:]
            break
    messages: list[dict] = head
    assistant: dict | None = None
    for entry in path:
        kind = entry["type"]
        if kind == "user":
            messages.append({"role": "user", "content": entry["content"]})
            assistant = None
        elif kind == "skill":
            messages.append(
                {
                    "role": "user",
                    "content": f"[skill: {entry['name']}]\n{entry['content']}",
                }
            )
            assistant = None
        elif kind == "assistant":
            assistant = {"role": "assistant", "content": entry.get("content") or None}
            messages.append(assistant)
        elif kind == "tool_call" and assistant is not None:
            assistant.setdefault("tool_calls", []).append(
                {
                    "id": entry["callId"],
                    "type": "function",
                    "function": {"name": entry["name"], "arguments": entry["arguments"]},
                }
            )
        elif kind == "tool_result":
            messages.append(
                {"role": "tool", "tool_call_id": entry["callId"], "content": entry["content"]}
            )
            assistant = None
    return messages
