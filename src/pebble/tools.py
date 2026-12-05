"""The agent's tools: schemas as data, coercion, validation, execution.

The schema is the single source of truth — coerce what's forgivable, reject
what isn't, and treat rejection as a message to the model rather than an
error for the user: a failed validation becomes the tool result the model
retries from, never a crash.
"""

from __future__ import annotations

import difflib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

if sys.platform == "win32":
    _SHELL_NOTE = (
        "- The bash tool runs PowerShell: use Get-ChildItem, Select-String and "
        "Get-Content for listing, searching and reading files"
    )
else:
    _SHELL_NOTE = (
        "- The bash tool runs POSIX sh: use ls, grep, find and cat for listing, "
        "searching and reading files"
    )

SYSTEM_PROMPT = f"""You are an expert coding assistant. You help users with coding tasks by reading files, executing commands, editing code, and writing new files.

Available tools:
- read: Read file contents
- bash: Execute bash commands
- edit: Make surgical edits to files
- write: Create or overwrite files

Guidelines:
{_SHELL_NOTE}
- Use read to examine files before editing
- Use edit for precise changes (old text must match exactly)
- Use write only for new files or complete rewrites
- When summarizing your actions, output plain text directly - do NOT use cat or bash to display what you did
- Be concise in your responses
- Show file paths clearly when working with files"""

TOOLS = [
    {
        "name": "read",
        "description": "Read the contents of a file. Supports text files and images (jpg, png, gif, webp). Images are sent as attachments. For text files, defaults to first 2000 lines. Use offset/limit for large files.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the file to read (relative or absolute)"},
                "offset": {"type": "number", "description": "Line number to start reading from (1-indexed)"},
                "limit": {"type": "number", "description": "Maximum number of lines to read"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write",
        "description": "Write content to a file. Creates the file if it doesn't exist, overwrites if it does. Automatically creates parent directories.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the file to write to (relative or absolute)"},
                "content": {"type": "string", "description": "Content to write to the file"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit",
        "description": "Edit a single file using exact text replacement. Every edits[].oldText must match a unique, non-overlapping region of the original file. If two changes affect the same block or nearby lines, merge them into one edit instead of emitting overlapping edits.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the file to edit (relative or absolute)"},
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "oldText": {"type": "string", "description": "Exact text for one targeted replacement. Must be unique in the original file and must not overlap with any other edits[].oldText in the same call."},
                            "newText": {"type": "string", "description": "New text to replace the old text with"},
                        },
                        "required": ["oldText", "newText"],
                    },
                },
            },
            "required": ["path", "edits"],
        },
    },
    {
        "name": "bash",
        "description": "Execute a bash command in the current working directory. Returns stdout and stderr. Optionally provide a timeout in seconds.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Bash command to execute"},
                "timeout": {"type": "number", "description": "Timeout in seconds (optional, no default timeout)"},
            },
            "required": ["command"],
        },
    },
]

TOOLS_BY_NAME = {tool["name"]: tool for tool in TOOLS}

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def coerce(args: dict, schema: dict) -> dict:
    """Loosely typed model output, made strict before validation: numeric
    strings become numbers, 'true'/'false' become booleans, a lone value
    becomes a one-item array, null in an optional property is dropped."""
    props = schema["parameters"].get("properties", {})
    out = {}
    for key, value in args.items():
        if value is None:
            continue  # a required key lost to null reports as missing below
        want = props.get(key, {}).get("type")
        if want == "number" and isinstance(value, str):
            try:
                value = int(value)
            except ValueError:
                try:
                    value = float(value)
                except ValueError:
                    pass
        elif want == "boolean" and value in ("true", "false"):
            value = value == "true"
        elif want == "array" and not isinstance(value, list):
            value = [value]
        out[key] = value
    return out


def validate(args: dict, schema: dict) -> list[str]:
    """Terse, model-readable errors ('path: missing'). Empty list = valid."""
    return _validate_object(args, schema["parameters"])


def _validate_object(obj: object, spec: dict) -> list[str]:
    if not isinstance(obj, dict):
        return [f"expected object, got {_type_name(obj)}"]
    errors = []
    for name in spec.get("required", []):
        if obj.get(name) is None:
            errors.append(f"{name}: missing")
    for key, value in obj.items():
        prop = spec.get("properties", {}).get(key)
        if prop is None:
            continue  # unknown keys pass — rejecting them buys nothing
        want = prop.get("type")
        if want == "object":
            errors += [f"{key}.{e}" for e in _validate_object(value, prop)]
        elif want == "array":
            if not isinstance(value, list):
                errors.append(f"{key}: expected array, got {_type_name(value)}")
            else:
                for i, item in enumerate(value):
                    errors += [
                        f"{key}[{i}].{e}" for e in _validate_object(item, prop.get("items", {}))
                    ]
        elif not _has_type(value, want):
            errors.append(f"{key}: expected {want}, got {_type_name(value)}")
    return errors


def _has_type(value: object, want: str) -> bool:
    if want == "string":
        return isinstance(value, str)
    if want == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if want == "boolean":
        return isinstance(value, bool)
    if want == "object":
        return isinstance(value, dict)
    return True  # unknown type names: don't reject on our account


def _type_name(value: object) -> str:
    return {
        bool: "boolean",
        int: "number",
        float: "number",
        str: "string",
        dict: "object",
        list: "array",
    }.get(type(value), type(value).__name__)


def execute(
    name: str, args: dict, cwd: Path, stop: threading.Event | None = None
) -> tuple[str, str | None]:
    """Run one validated tool call — (result text, unified diff or None) either
    way: an error is content the model reads and retries from, never an
    exception. The diff is a UI artifact for the ToolCall card; only the terse
    message reaches the model and the session. `stop` is the response's abort
    event — bash polls it and dies the moment Escape sets it."""
    if name == "bash":
        return _bash(args["command"], args.get("timeout"), cwd, stop), None
    path = _resolve(args["path"], cwd)
    if name == "read":
        return _read(path, args.get("offset"), args.get("limit")), None
    if name == "write":
        return _write(path, args["content"])
    if name == "edit":
        return _edit(path, args["edits"])
    return f"unknown tool: {name}", None


def _resolve(path: str, cwd: Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else cwd / p


def _read(path: Path, offset: object, limit: object) -> str:
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return "images are not supported yet"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return f"path: file not found: {path}"
    except UnicodeDecodeError:
        return f"path: not a UTF-8 text file: {path}"
    except OSError as err:
        return f"path: {err.strerror or err}"
    lines = text.splitlines()
    start = max(int(offset or 1), 1)
    shown = lines[start - 1 : start - 1 + int(limit or 2000)]
    body = "\n".join(f"{n}: {line}" for n, line in enumerate(shown, start))
    more = len(lines) - (start - 1 + len(shown))
    if more > 0:
        body += f"\n({more} more lines)"
    return body


def _read_or_empty(path: Path) -> str:
    """Pre-write file content, or '' when new / unreadable — the diff's old side."""
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


def _unified(path: Path, old: str, new: str) -> str | None:
    """The unified diff a ToolCall card reveals on Ctrl+O — None when the
    content didn't change."""
    return (
        "\n".join(
            difflib.unified_diff(
                old.splitlines(),
                new.splitlines(),
                fromfile=str(path),
                tofile=str(path),
                lineterm="",
            )
        )
        or None
    )


def _write(path: Path, content: str) -> tuple[str, str | None]:
    old = _read_or_empty(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as err:
        return f"path: {err.strerror or err}", None
    lines = len(content.splitlines())
    return (
        f"wrote {path} ({lines} line{'s' if lines != 1 else ''})",
        _unified(path, old, content),
    )


def _edit(path: Path, edits: list) -> tuple[str, str | None]:
    try:
        original = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return f"path: file not found: {path}", None
    except (UnicodeDecodeError, OSError) as err:
        return f"path: {getattr(err, 'strerror', None) or err}", None
    text = original
    for i, one in enumerate(edits):
        old = one.get("oldText") or ""
        hits = text.count(old)
        if hits == 0:
            return f"edits[{i}].oldText: not found in {path}", None
        if hits > 1:
            return f"edits[{i}].oldText: matches {hits} locations, must be unique", None
        text = text.replace(old, one.get("newText", ""), 1)
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as err:
        return f"path: {err.strerror or err}", None
    return (
        f"edited {path} ({len(edits)} edit{'s' if len(edits) != 1 else ''})",
        _unified(path, original, text),
    )


BASH_INLINE_LINES = 200  # the inline tail — failures land at the end of output
BASH_INLINE_BYTES = 32_768  # the byte backstop — one huge line can carry megabytes


def _cap(out: str) -> str:
    """A bounded tool result: short output verbatim; anything bigger keeps only
    the last lines inline and spools the full text to a temp file — the note
    tells the model to read it back with offset/limit, so one verbose command
    must not eat the context window."""
    lines = out.splitlines()
    if len(lines) <= BASH_INLINE_LINES and len(out) <= BASH_INLINE_BYTES:
        return out.strip() or "(no output)"
    # shortcut: spools are never deleted by Pebble — OS temp cleaning owns them
    with tempfile.NamedTemporaryFile(
        "w", prefix="pebble-bash-", suffix=".log", delete=False, encoding="utf-8"
    ) as file:
        file.write(out)
        spool = file.name
    tail = lines[-BASH_INLINE_LINES:]
    text = "\n".join(tail)
    if len(text) > BASH_INLINE_BYTES:
        text = "…" + text[-BASH_INLINE_BYTES:]
    return (
        f"(showing last {len(tail)} of {len(lines)} lines — full output in {spool}; "
        f"read it with the read tool's offset/limit)\n{text}"
    )


def _kill_tree(proc: subprocess.Popen) -> None:
    """The shell AND its children — 'powershell -Command \"uv run pytest\"'
    must not leave pytest holding the terminal. shortcut: POSIX children that
    setsid themselves escape killpg — the shell itself always dies."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _bash(
    command: str, timeout: object, cwd: Path, stop: threading.Event | None = None
) -> str:
    # shortcut: 120s default — the schema promises none, but a hung command
    # would hang the agent loop; raise the default if commands run longer
    seconds = int(timeout or 120)
    argv = (
        ["powershell", "-NoProfile", "-Command", command]
        if sys.platform == "win32"
        else ["/bin/sh", "-c", command]
    )
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            # own process group → killpg reaps the whole tree, like taskkill /T
            **({"start_new_session": True} if sys.platform != "win32" else {}),
        )
    except OSError as err:
        return f"bash: {err.strerror or err}"
    deadline = time.monotonic() + seconds
    while True:
        try:
            out, err = proc.communicate(timeout=0.1)
            break
        except subprocess.TimeoutExpired:
            if stop is not None and stop.is_set():
                _kill_tree(proc)
                proc.communicate()  # reap and drain — the result is discarded anyway
                return "(stopped by user)"
            if time.monotonic() > deadline:
                _kill_tree(proc)
                proc.communicate()
                return f"timed out after {seconds}s"
    out = (out or "") + (f"\n{err}" if err else "")
    if proc.returncode != 0:
        out += f"\nexit code {proc.returncode}"
    return _cap(out)
