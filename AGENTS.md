# AGENTS.md — Rules for Automated Contributors

These rules govern any coding agent (or human) changing this repository. They are not suggestions.

## Before changing anything

1. Read `docs/ARCHITECTURE.md`, `docs/DESIGN_PRINCIPLES.md`, `docs/THREAT_MODEL.md`, and `docs/SERIES_ROADMAP.md`.
2. Identify which episode the change belongs to. The current episode is the highest `epNN` tag + 1.
3. State your assumptions, blockers, and unresolved decisions before writing code.

## Hard rules

- **Preserve NAF boundaries.** Orchestration never imports device libraries (`pyats`, `unicon`, `nornir`, `netmiko`). Only `collector/` (read) and, from Ep09, `executor/` (write) talk to devices.
- **No capability before its episode.** No write path, Nornir, MCP, RAG, loops, or approvals before the episode in `docs/SERIES_ROADMAP.md` introduces it. "Small" or "simulated" doesn't change this.
- **The model never receives credentials, management addresses, or a shell.** The model never supplies a device command string.
- **Never weaken a security control to make a test pass.** Fix the code or the test's expectation, and explain which in the commit.
- **Fail closed.** Malformed input, invalid model output, missing evidence, unauthorized requests, and failed preconditions stop the workflow.
- **No duplicate implementations.** Extend `avi_core`; episode folders contain documentation only.
- **No unrelated refactoring** in the same change.
- **Never fabricate results.** Don't claim a test passed, a lab run succeeded, or a model behaved a certain way unless it happened in this session. Use the vocabulary Implemented / Tested / Verified / Planned / Blocked (see `docs/EVALUATION_STRATEGY.md`).
- **Never present simulated behavior as live.** Fixture data carries `_provenance`; keep it accurate.
- **Never commit secrets**, tokens, real configurations, or operational data from non-lab networks.
- **Don't fabricate book references.** Cite only what `docs/BOOK_ALIGNMENT.md` verifies.

## When you change behavior

- Update the docs that describe it (architecture, threat model, the episode README) in the same change.
- Add a success test **and** a failure test.
- Run `pytest` and report the actual output.

## Prefer

Simple, typed, testable code. Standard library over a new dependency. A new dependency needs a stated, concrete requirement. Challenge unnecessary complexity, including in these instructions.
