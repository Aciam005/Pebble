# Pebble Documentation

Welcome to the documentation for **Pebble** — a Pi-inspired coding agent terminal UI built with [Textual](https://github.com/Textualize/textual).

These pages explain how Pebble behaves, how its subsystems fit together, and why it is built the way it is. Rather than acting as a line-by-line code index, the docs are organized around mental models, user-visible behavior, design trade-offs, and practical contributor guides.

## Documentation tiers

| Section | Purpose | Best for |
|---|---|---|
| [Overview](overview.md) | Big-picture tour of the UI, turn lifecycle, and project structure | Anyone new to Pebble |
| [Mechanics](mechanics/agent-loop.md) | Deep explanations of how each feature and subsystem behaves | Users and contributors wanting to understand how things work |
| [Decisions](decisions.md) & [Pitfalls](pitfalls.md) | Deliberate trade-offs, known limits, and load-bearing UI/runtime invariants | Contributors before editing code |
| [Technical Guides](technical/architecture.md) | Threading, storage formats, JSON schemas, provider protocols, CSS patterns, and testing | Contributors implementing changes |

## Suggested reading paths

- **New to Pebble?** Start with the [Overview](overview.md) to see how a prompt turns into tool calls, replies, and persisted session history, then browse the [Mechanics](#mechanics) pages for whichever feature you care about.
- **Curious why Pebble works a certain way?** Read [Design Decisions](decisions.md) for conscious trade-offs (such as manual compaction and startup-only skills) and [Engineering Pitfalls](pitfalls.md) for the subtle Textual and streaming bugs Pebble actively guards against.
- **About to contribute code?** Read [Engineering Pitfalls](pitfalls.md) first, check the relevant [Technical Guide](#technical-guides) for schemas or architecture details, and review [Testing](technical/testing.md) for how to write offline headless tests.

> [!NOTE]
> The repository root's [AGENTS.md](../AGENTS.md) remains the authoritative checklist of invariants and project commands. These docs explain the reasoning and concepts behind those rules; if a page here ever disagrees with `AGENTS.md`, `AGENTS.md` wins.

## Index

### Foundations

- [Overview](overview.md) — UI layout, end-to-end turn flow, global home vs. working directory, and module map
- [Design Decisions](decisions.md) — deliberate choices, scope boundaries, and known trade-offs
- [Engineering Pitfalls](pitfalls.md) — subtle terminal, Textual, and streaming hazards and how Pebble avoids them

### Mechanics

- [Agent Loop](mechanics/agent-loop.md) — multi-leg prompt → stream → tool execution → reply cycle, aborts, and error handling
- [Sessions](mechanics/sessions.md) — append-only tree records, context reconstruction, history replay, `/cd`, `/sessions`, and `/name`
- [Compaction](mechanics/compaction.md) — manual summarization via `/compact`, safe cut boundaries, and continuing from a brief
- [Tools](mechanics/tools.md) — `read`, `write`, `edit`, and `bash`, argument coercion/validation, UI diffs, output capping, and cancellation
- [Streaming](mechanics/streaming.md) — SSE parsing, verbatim delta rendering, reasoning effort, timeouts, and transcript auto-follow
- [Palette & Input](mechanics/palette-and-input.md) — `/` commands, `@` workspace file mentions, prompt history navigation, and layered `Escape`
- [Skills](mechanics/skills.md) — `SKILL.md` discovery, progressive disclosure via the system prompt, and `/skill:<name>` invocation
- [Footer Telemetry](mechanics/footer-telemetry.md) — status bar cells, live per-leg updates, cost calculation, and the context gauge

### Technical Guides

- [Architecture](technical/architecture.md) — concurrency model, widget hierarchy, module boundaries, and a task-oriented code map
- [Session Format](technical/session-format.md) — directory mangling, JSONL entry schemas, worked context-assembly example, and derived reads
- [Home Layout](technical/home-layout.md) — everything stored under `~/.pebble/`, config schemas, legacy migrations, and test isolation
- [Providers & Capabilities](technical/providers-and-caps.md) — data-driven provider profiles, parallel `/models` gathering, capability caching, and Ollama `/api/show`
- [Styles & Widgets](technical/styles-and-widgets.md) — dark theme tokens, load-bearing Textual CSS rules, and custom widget roles
- [Testing](technical/testing.md) — offline headless `Pilot` suite, boundary faking patterns, timing traps, and adding new tests
