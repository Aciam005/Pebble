# Decisions — the why behind deliberate choices and known limits

The "shortcut:" notes in `AGENTS.md`, promoted to a page: what was chosen, why, and
what it costs. These are trade-offs, not bugs — changing one should be a conscious
decision, and `AGENTS.md` remains the authoritative text.

## Append-only session file

One JSON line per entry, never rewritten (`Session.append`, `src/pebble/session.py:88`).
The `id`/`parentId` tree format already supports a future rewind/branching UI, but none
exists yet — no rewind/branching UI today. Deleting a session = deleting its file. A
torn line from a crash mid-write is skipped on load; the rest survives. Cost:
`usage_totals`/`title` scan the whole file (fine while there's no branching UI).

## Global home, local work

All state lives under one global `~/.pebble`; all work happens in the launch cwd.
`user_dir` defaults to `~/.pebble` and is a constructor argument so tests pass a tmp
folder (`PebbleApp.__init__`, `src/pebble/app.py:154`; `test_user_dir_defaults_to_the_global_home`).
The split is what makes one `pb` install serve every folder: launched anywhere, Pebble
resumes that folder's newest session, and `/sessions` still lists every folder's
history.

## Compaction is manual, never auto

The amber gauge (≥ 50% of the model's limit) suggests `/compact` once per session
(`_suggest_compact`, `src/pebble/app.py:346`); auto-compaction stays off because a
surprise summarize mid-task erodes trust. All-or-nothing append keeps the
pre-compaction path intact for a future rewind. See [mechanics/compaction.md](mechanics/compaction.md).

## Skills load at startup only

No hot reload — add a skill mid-session and restart to pick it up
(`load_skills` in `on_mount`, `app.py:190`). Cost: a restart. Benefit: the skill list is
stable for the whole session, and a broken folder never blocks a boot.

## No tool-loop iteration cap

A runaway model loops until Escape; there is no counter on tool-loop iterations.
If it ever burns tokens in practice, add one.

## `bash` edges

- The output cap counts **chars, not UTF-8 bytes** (`BASH_INLINE_BYTES`,
  `src/pebble/tools.py:309`).
- Spool files (the full output past the cap) are **never deleted by Pebble** — OS temp
  cleaning owns them (`_cap`, `tools.py:312`).
- POSIX children that `setsid` themselves escape the `killpg` — the shell itself
  always dies (`_kill_tree`, `tools.py:336`).
- The default command timeout is 120 s even though the schema promises none — a hung
  command would hang the agent loop (`_bash`, `tools.py:351`).

## Select-to-copy is OSC 52

Releasing a mouse drag-selection copies via OSC 52 and toasts; plain conhost ignores
the escape sequence (the internal clipboard is still set), and the editor keeps its
own native `TextArea` selection, which does not fire `TextSelected`
(`on_text_selected`, `src/pebble/app.py:1193`).

## Cost cell shows `—` when unpriced

A provider that exposes no per-token prices (Ollama) renders `—`, never a misleading
`$0.00` (`refresh_status`, `src/pebble/app.py:327`).

## The context gauge pegs at 500k only when the provider exposes nothing

`CONTEXT_LIMIT = 500_000` (`src/pebble/widgets.py:180`) is the fallback; the model's
discovered limit wins. Unknown before the first reply renders `—`, never a fake 0.

## Smaller known limits

- The skills frontmatter parser is not full YAML — folded scalars in wild skills would
  need PyYAML (`_frontmatter`, `src/pebble/skills.py:46`).
- An unset Ollama `num_ctx` leaves the runtime default (~4096) undiscoverable via the
  API, so the trained max stands in (`_show_context_length`,
  `src/pebble/connections.py:139`).
- The `@` palette's file index is a per-activation snapshot (5000-path cap); a file
  created mid-typing needs one reopen (`app.py:488`, `app.py:93`).
- Prompt history is bash-style, not zsh per-position drafts: editing a recalled prompt
  then walking on discards the edit (`history_move`, `app.py:561`).
- A corrupt `spinner_texts.json` is left alone; the defaults serve
  (`load_spinner_texts`, `src/pebble/connections.py:81`).
