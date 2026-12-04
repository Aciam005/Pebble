"""Skills: ~/.pebble/skills/<folder>/SKILL.md — Anthropic's skill standard.

A skill is a folder; SKILL.md's `---` frontmatter carries the metadata
(name, description) and the file itself is the instructions. The system
prompt lists only title / description / path, so the model decides and
loads one itself by reading the file (progressive disclosure via the plain
`read` tool); a prompt naming /skill:<name> — mid-text or as the command —
appends the file's content to the conversation instead.
"""

from __future__ import annotations

import re
from pathlib import Path

SKILL_TOKEN = re.compile(r"/skill:([\w-]+)")  # how a prompt names a skill


def load_skills(user_dir: Path) -> list[dict]:
    """Every ~/.pebble/skills/<folder>/SKILL.md, as data: the folder name drives
    the /skill: command, the frontmatter names and describes it. Folders
    without a SKILL.md, names a command can't carry, or unreadable files
    are skipped — never a boot crash."""
    skills: list[dict] = []
    for path in sorted((user_dir / "skills").glob("*/SKILL.md")):
        name = path.parent.name
        if not re.fullmatch(r"[\w-]+", name):
            continue  # a space in the name would break the palette and the token
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        meta = _frontmatter(text)
        skills.append(
            {
                "name": name,
                "title": meta.get("name") or name,
                "description": meta.get("description", ""),
                "path": str(path.resolve()),  # absolute: survives /cd
                "content": text,
            }
        )
    return skills


def _frontmatter(text: str) -> dict:
    """The `---`-delimited header's `key: value` pairs, wrapped values
    joined. shortcut: not a full YAML parser — folded scalars in wild
    skills need PyYAML then."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict[str, str] = {}
    key: str | None = None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = re.match(r"([\w-]+):\s*(.*)", line)
        if match:
            key = match.group(1)
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]  # quoted: "Pancakes" -> Pancakes
            meta[key] = value
        elif key and line.startswith((" ", "\t")) and line.strip():
            meta[key] += " " + line.strip()  # a wrapped value (long descriptions)
    return meta


def skills_prompt(skills: list[dict]) -> str:
    """The system prompt's skills section: only title, description and path —
    the model decides from those and loads the file itself. No skills: no
    section, no behavior change."""
    if not skills:
        return ""
    rows = "\n".join(f"- {s['title']}: {s['description']} ({s['path']})" for s in skills)
    return (
        "Skills available — when a task matches one, load it by reading its "
        f"SKILL.md and follow its instructions:\n{rows}"
    )
