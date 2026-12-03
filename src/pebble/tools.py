"""The agent's tools: schemas as data, coercion, validation, execution.

The schema is the single source of truth — coerce what's forgivable, reject
what isn't, and treat rejection as a message to the model rather than an
error for the user: a failed validation becomes the tool result the model
retries from, never a crash.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SYSTEM_PROMPT = """You are an expert coding assistant. You help users with coding tasks by reading files, executing commands, editing code, and writing new files.

Available tools:
- read: Read file contents
- bash: Execute bash commands
- edit: Make surgical edits to files
- write: Create or overwrite files

Guidelines:
- Use PowerShell for file operations like listing, searching, and finding files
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


def execute(name: str, args: dict, cwd: Path) -> str:
    """Run one validated tool call — the result text either way: an error is
    content the model reads and retries from, never an exception."""
    if name == "bash":
        return _bash(args["command"], args.get("timeout"), cwd)
    path = _resolve(args["path"], cwd)
    if name == "read":
        return _read(path, args.get("offset"), args.get("limit"))
    if name == "write":
        return _write(path, args["content"])
    if name == "edit":
        return _edit(path, args["edits"])
    return f"unknown tool: {name}"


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


def _write(path: Path, content: str) -> str:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as err:
        return f"path: {err.strerror or err}"
    lines = len(content.splitlines())
    return f"wrote {path} ({lines} line{'s' if lines != 1 else ''})"


def _edit(path: Path, edits: list) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return f"path: file not found: {path}"
    except (UnicodeDecodeError, OSError) as err:
        return f"path: {getattr(err, 'strerror', None) or err}"
    for i, one in enumerate(edits):
        old = one.get("oldText") or ""
        hits = text.count(old)
        if hits == 0:
            return f"edits[{i}].oldText: not found in {path}"
        if hits > 1:
            return f"edits[{i}].oldText: matches {hits} locations, must be unique"
        text = text.replace(old, one.get("newText", ""), 1)
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as err:
        return f"path: {err.strerror or err}"
    return f"edited {path} ({len(edits)} edit{'s' if len(edits) != 1 else ''})"


def _bash(command: str, timeout: object, cwd: Path) -> str:
    # shortcut: 120s default — the schema promises none, but a hung command
    # would hang the agent loop; raise the default if commands run longer
    seconds = int(timeout or 120)
    argv = (
        ["powershell", "-NoProfile", "-Command", command]
        if sys.platform == "win32"
        else ["/bin/sh", "-c", command]
    )
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return f"timed out after {seconds}s"
    except OSError as err:
        return f"bash: {err.strerror or err}"
    out = (proc.stdout or "") + (f"\n{proc.stderr}" if proc.stderr else "")
    if proc.returncode != 0:
        out += f"\nexit code {proc.returncode}"
    return out.strip() or "(no output)"
