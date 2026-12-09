# Pebble docs

Contributor documentation for Pebble, the Pi-inspired coding agent TUI built on
[Textual](https://github.com/Textualize/textual). Three tiers:

| tier | pages | audience |
|---|---|---|
| Overview | [overview.md](overview.md) | anyone new to the codebase |
| Mechanics | `mechanics/` — how each subsystem works, high level | users who want to understand behavior |
| What not | [pitfalls.md](pitfalls.md), [decisions.md](decisions.md) | contributors about to change code |
| Technical | `technical/` — deep reference: files, formats, storage, tests | contributors implementing |

## Reading order

- New to Pebble → [overview.md](overview.md), then the `mechanics/` page for the area
  you're touching.
- About to edit code → [pitfalls.md](pitfalls.md) first (the invariants are load-bearing),
  then the relevant `technical/` page.
- Adding a feature → [technical/testing.md](technical/testing.md) for how to pin it.

## Conventions

- Code references are `path:line` so pages age visibly with the code; the function or
  class name is the stable handle when lines drift.
- Mechanics pages open with a one-paragraph summary, then a flow line (`A → B → C`).
- `AGENTS.md` at the repo root is the **source of truth** for invariants and commands.
  These docs explain, quote, and link to it; where they ever disagree, `AGENTS.md` wins
  and the doc gets fixed.
- Every feature/fix pass that bumps `__version__` also sweeps `docs/` for stale references.
- The docs plan lives in [TO-DO.md](../TO-DO.md).

## Index

- [overview.md](overview.md) — the data flow, the module map, global home vs cwd
- mechanics: [agent-loop](mechanics/agent-loop.md) · [sessions](mechanics/sessions.md) ·
  [compaction](mechanics/compaction.md) · [tools](mechanics/tools.md) ·
  [streaming](mechanics/streaming.md) · [palette-and-input](mechanics/palette-and-input.md) ·
  [skills](mechanics/skills.md) · [footer-telemetry](mechanics/footer-telemetry.md)
- [pitfalls.md](pitfalls.md) · [decisions.md](decisions.md)
- technical: [architecture](technical/architecture.md) · [session-format](technical/session-format.md) ·
  [home-layout](technical/home-layout.md) · [providers-and-caps](technical/providers-and-caps.md) ·
  [testing](technical/testing.md) · [styles-and-widgets](technical/styles-and-widgets.md)
