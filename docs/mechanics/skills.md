# Mechanics — Skills

Skills let you package reusable domain workflows, checklists, or scripts as folders under `~/.pebble/skills/`, following Anthropic's `SKILL.md` convention. Pebble makes skills lightweight in two ways: the model sees only a compact index in the system prompt so it can read a skill on demand, or you can pull a skill directly into a prompt with `/skill:<name>`.

## Folder layout and `SKILL.md` format

Each skill lives in its own subdirectory inside `~/.pebble/skills/` (created automatically on first launch):

```
~/.pebble/skills/
└── code-review/
    ├── SKILL.md           ◀── required: --- frontmatter + instructions
    ├── scripts/           ◀── optional helpers referenced by SKILL.md
    ├── references/        ◀── optional docs the model can read
    └── assets/            ◀── optional templates or data files
```

Here is a complete example `SKILL.md`:

```markdown
---
name: "Code Review"
description: Thorough diff review focusing on correctness,
  edge cases, and missing tests
---

# Code Review Checklist

1. Run `git diff` to inspect all staged and unstaged changes.
2. Check error handling and boundary conditions...
```

### Discovery and parsing rules

- **Startup-only scan:** Pebble reads `~/.pebble/skills/*/SKILL.md` once during startup (`on_mount`). If you add or edit a skill mid-session, restart Pebble to pick up the changes.
- **Folder naming:** The **directory name** (for example, `code-review`) drives the `/skill:code-review` command name and must match `[\w-]+` (letters, digits, underscores, or hyphens—no spaces).
- **Frontmatter parser:** Pebble parses `---`-delimited `key: value` headers, strips matching single or double quotes, and joins indented continuation lines (so multi-line descriptions collapse cleanly). It is a minimal header parser rather than full YAML.
- **Resilient skipping:** Folders without a `SKILL.md`, folder names with spaces or special characters, or unreadable/non-UTF-8 files are quietly skipped so a broken skill never blocks startup.

## Progressive disclosure via the system prompt

When skills are loaded, Pebble adds a short index section to the system prompt listing **only** each skill's title, description, and absolute file path:

```text
Skills available — when a task matches one, load it by reading its SKILL.md and follow its instructions:
- Code Review: Thorough diff review focusing on correctness, edge cases, and missing tests (/home/alice/.pebble/skills/code-review/SKILL.md)
```

- **Why paths only?** Full skill manuals and helper scripts would bloat every single turn even when unused. Instead, the model decides when a task matches a description and uses the `read` tool on demand—and keeps reading into `scripts/` or `references/` as `SKILL.md` instructs.
- **Why absolute paths?** Resolved absolute paths continue working even if you run `/cd` to move into another project directory mid-session.
- **Zero overhead when empty:** If no skills exist in `~/.pebble/skills/`, Pebble omits the skills section entirely.

## Invoking `/skill:<name>` explicitly

Every loaded skill registers a `/skill:<folder>` entry in the `/` command palette alongside its description. You can reference a skill in three ways:

| Form | Example | What happens |
|---|---|---|
| **Command with arguments** | `/skill:code-review check auth.py` | Appends `check auth.py` as your user prompt, loads `code-review`, and starts one response |
| **Bare command** | `/skill:code-review` | Loads `code-review` with no extra user text and starts one response |
| **Mid-text token** | `Please /skill:code-review this PR` | Appends the full prompt as your user turn, loads every unique `/skill:<name>` token found in it, and starts one response |

When you invoke a skill:
1. If you provided prompt text, Pebble echoes it as a `UserMessage` and appends a `user` entry first.
2. Each named skill appends a `skill` entry at the session leaf and echoes as a collapsed card (`skill:<name>  (0.0s)`), expandable with `Ctrl+O`.
3. Pebble then triggers **one** agent response with the newly appended context.

If you name an unknown skill (such as `/skill:missing`), Pebble shows a `"no skill: missing"` error toast and appends nothing for that token—avoiding an empty turn if there was no accompanying prompt text.

## How skills live in the session record

Inside `session_context()`, `skill` entries map to `role: "user"` messages prefixed with `[skill: <name>]`:

```json
{"role": "user", "content": "[skill: code-review]\n---\nname: ..."}
```

They map to the `user` role rather than the `tool` role because OpenAI-compatible APIs reject `tool` messages that do not follow a matching assistant `tool_call`. On session restart, `skill` entries stay in the file and remain part of the model's context, though Pebble does not clutter the replayed visual transcript with past skill cards.

## Related pages

- [Palette & Input](palette-and-input.md) — how `/skill:` entries appear and filter in the command palette
- [Sessions](sessions.md) — how `skill` entries participate in context assembly and replay
- [Design Decisions](../decisions.md) — why skills load only at startup and use a minimal frontmatter parser
