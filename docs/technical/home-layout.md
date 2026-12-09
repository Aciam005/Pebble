# Technical — the `~/.pebble` home

The global home: one install serves every folder because all state lives here.
`user_dir` defaults to `Path.home() / ".pebble"` and is a constructor argument of
`PebbleApp` (`src/pebble/app.py:154`) so tests pass a tmp folder — they never touch the
real home or the network (`test_user_dir_defaults_to_the_global_home`). Storage code:
`src/pebble/connections.py`.

## Tree

```
~/.pebble/
├── connections.json       — saved provider profiles
├── model_prefs.json       — per (connection, model): thinking pick + discovered caps
├── last_model.json        — the last /models pick
├── spinner_texts.json     — the working bar's phrases (seeded on first launch)
├── skills/                — one folder per skill (see ../mechanics/skills.md)
└── sessions/              — one JSONL file per session under --<cwd>--/ (see session-format.md)
```

Created at startup: the home and `skills/` (`ensure_user_dir`,
`src/pebble/connections.py:46`), and `spinner_texts.json` seeded with the defaults
(`load_spinner_texts`, `connections.py:81`). A missing or corrupt file anywhere here
falls back to defaults — never a boot crash.

## `connections.json`

A JSON list of connection dicts:
`{"api_url", "api_key", "name" (derived from the URL's netloc), "reasoning_effort", "profile"}`.
`save_connection` (`connections.py:60`) dedupes by `api_url` (re-adding a URL updates
it) and returns the full list. Connections saved before profiles existed keep working:
a missing `profile` key reads as `"custom"` (`app.py:797`,
`PROFILES.get(conn.get("profile", "custom"))`). Read by `load_connections`
(`connections.py:53`); stored at `connections_path` (`connections.py:42`).
Pinned by `test_connect_saves_connection_to_user_folder`,
`test_save_connection_dedupes_by_url_and_derives_the_name`.

## `model_prefs.json`

One **dict** entry per `"<api_url>|<model>"` key holding both halves of a model's prefs:
the thinking pick under `"thinking"` and discovered caps under `CAP_KEYS`
(`connections.py:111`) — `contextLength`, `promptPrice`, `completionPrice`.
`_pref_entry` (`connections.py:200`) migrates old scalar entries (a pre-caps thinking
pick) under `"thinking"`, so nothing is lost. Readers: `load_model_reasoning`
(`connections.py:209`), `load_model_caps` (`connections.py:225`); writers:
`save_model_reasoning` (`connections.py:214`), `save_model_caps` (`connections.py:235`)
— both merge, never overwrite the other half. The footer reads the caps at render time
(`PebbleApp.model_caps`, `src/pebble/app.py:319`) — no network round-trip.
Pinned by `test_model_prefs_and_last_model_round_trip`,
`test_model_caps_drive_the_gauge_cost_and_resume`.

## `last_model.json`

`{"connection": "<api_url>", "model": "<id>"}` — the last `/models` pick
(`save_last_model`, `connections.py:261`). Startup restores the resumed session's own
pick first, else the last-used one, and only while its connection still exists
(`_restore_model`, `src/pebble/app.py:259`); `/new` re-applies the remembered couple
(`_new_session`, `app.py:691`). The thinking half of the couple needs no extra storage —
it is the per-model pref `current_effort` reads (`app.py:1205`).
Pinned by `test_last_model_returns_on_startup_and_new`.

## `spinner_texts.json`

The working bar's phrases, seeded with `SPINNER_TEXTS` (`connections.py:22`) on first
launch; edit the file to customize. A missing, corrupt, or emptied file falls back to
the defaults (`load_spinner_texts`, `connections.py:81`).
Pinned by `test_load_spinner_texts_seeds_then_survives_every_broken_file`.

## `skills/` and `sessions/`

`skills/` — one folder per skill; loaded at startup only (see
[../mechanics/skills.md](../mechanics/skills.md)). `sessions/` — one JSONL file per
session under `--<cwd>--/` folders (see [session-format.md](session-format.md)).

## Key references

- `PROFILES` — `src/pebble/connections.py:31` · `ensure_user_dir` — `:46` · `save_connection` — `:60`
- `load_spinner_texts` / `SPINNER_TEXTS` — `connections.py:81` / `:22`
- `load/save_model_reasoning` — `connections.py:209` / `:214` · `load/save_model_caps` — `:225` / `:235`
- `load/save_last_model` — `connections.py:252` / `:261`
- `PebbleApp.__init__` (`user_dir`) — `src/pebble/app.py:154`
