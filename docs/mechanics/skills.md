# Mechanics — skills

Skills are Anthropic-style folders under `~/.pebble/skills/` — a `SKILL.md` with
frontmatter, plus optional `scripts/` / `references/` / `assets/` — loaded once at
startup in `src/pebble/skills.py`. Each becomes a `/skill:<folder>` command in the
palette, and the system prompt lists only title / description / path so the model can
load one itself by reading the file (progressive disclosure).

```
boot → load_skills scans ~/.pebble/skills/*/SKILL.md (broken folders skipped, never a boot crash)
system prompt → skills_prompt: title · description · path only
prompt names /skill:<name> (mid-text · command-with-args · bare)
→ user text appended first → each skill's content appended as a skill entry → one response
```

## On-disk format

`~/.pebble/skills/<folder>/SKILL.md`: a `---`-delimited frontmatter header with
`name` / `description` (`key: value` pairs, wrapped values joined, quoted values
unquoted — `_frontmatter`, `src/pebble/skills.py:46`; not a full YAML parser), and the
file body is the instructions. Optional `scripts/` `references/` `assets/` folders ride
along — the model reads into them with the plain `read` tool. The `skills/` folder
itself is created at startup (`ensure_user_dir`, `src/pebble/connections.py:46`), an
empty discoverable place to drop skills into.

## Loading

`load_skills` (`skills.py:19`) runs at boot only — no hot reload; add a skill mid-session
and restart to pick it up. The folder name drives the `/skill:` command and must match
`[\w-]+` (a space would break the palette and the token); a folder without a
`SKILL.md`, an unreadable or corrupt file is skipped — never a boot crash. Each skill is
data: `{name, title, description, path (absolute — survives /cd), content}`.

## Progressive disclosure

`skills_prompt` (`skills.py:70`) renders the system prompt's skills section as one line
per skill — `- title: description (path)` — nothing more. The model decides from those
and loads the `SKILL.md` itself when a task matches. With no skills the section is empty
and behavior is unchanged.

## Prompt forms

A prompt naming a skill — `SKILL_TOKEN` = `/skill:([\w-]+)`, `skills.py:16` — comes in
three forms, all handled the same way (`submit_prompt`, `src/pebble/app.py:403`, and
`_run_skill_command`, `app.py:727`):

- **mid-text** — `I want /skill:pancakes make pancakes`: the findall on the whole prompt
  catches it;
- **command with args** — `/skill:pancakes make pancakes`: the args echo like any prompt;
- **bare** — `/skill:pancakes` loads the skill alone.

In every case the user's text is appended first as a `user` entry, then each named
skill's full content is appended as a `skill` entry at the leaf (`_invoke_skills`,
`app.py:745`, echoed as a collapsed `ToolCall` row), then one response starts. An
unknown skill toasts `no skill: <name>` and appends nothing.

## Record semantics

`skill` entries map to user-role messages in `session_context`
(`src/pebble/session.py:186`) — a tool-role one would have no assistant `tool_call` to
answer, and servers reject that. They skip the resume replay (reasoning does too; only
tool history replays, from its own `tool_call`/`tool_result` entries) and never reach
the system prompt beyond the index line.

## Palette

Each skill merges into the command list as `/skill:<folder>` with its description as the
row help (`on_mount`, `app.py:190`), so it lists and completes like any other command.

## Key references

- `SKILL_TOKEN` — `src/pebble/skills.py:16`; `load_skills` — `skills.py:19`; `_frontmatter` — `skills.py:46`
- `skills_prompt` — `skills.py:70`
- `_invoke_skills` / `_run_skill_command` — `src/pebble/app.py:745` / `727`

Pinning tests: `test_load_skills_reads_the_frontmatter_and_skips_broken_folders`,
`test_skill_entries_map_to_user_messages`, `test_skills_list_in_the_system_prompt`,
`test_skill_tokens_load_and_stream`, `test_palette_lists_and_completes_skill_commands`
(all in `tests/test_app.py`).
