# Outcomes, Adoption Path, and Acceptance Criteria

[SERIES_ROADMAP.md](SERIES_ROADMAP.md) says what AVI gains in each episode. This page says who that's for, what they can do afterwards, and how we decide an episode is done. Episode 02 is **Implemented** and **Tested** offline, and not yet **Verified** live. Episodes 03–10 are **Planned**; their criteria are targets, not results.

## Mission and audience

AVI-v2 is an open-source, educational reference implementation of governed agentic network operations. It teaches network engineers to **build, evaluate, integrate, and safely adopt** AI agents, including agent platforms they didn't write.

| Audience | What they come for |
|---|---|
| Network engineers new to agents (primary) | A working example they can run on a laptop, offline, and read end to end |
| Network automation engineers | Patterns for contracts, evidence, policy, and controlled execution |
| Architects and security reviewers | Explicit trust boundaries and criteria they can apply to any agent platform |

Not for: anyone looking for a product to install on a production network.

## Outcomes and acceptance criteria

"Outcome" is what the learner can do in their own environment. Each criterion needs a deterministic offline test unless it says otherwise.

| Ep | Customer outcome | Acceptance criteria (in addition to the definition of done) |
|---|---|---|
| 01 | Give a model a menu of reads instead of SSH, and show which layer stopped each bad request | Unauthorized tools and devices never reach the Collector; every run has one recorded outcome; the device itself denies configuration (live) |
| 02 | Collect from several devices and say exactly what is known, unknown, and old | Every requested device is accounted for; one failure never hides or discards another device's result; a partial result is never labelled complete; age is calculated, never assumed; an edited device, source, or timestamp fails the integrity check; no model is involved |
| 03 | Compare observed state with intent without mistaking missing data for drift | Missing or stale observations give `unknown`, never `drift` or `healthy`; every finding cites an intent revision and an evidence ID; works offline on an intent fixture |
| 04 | Decide what a model is allowed to read, and why | Every context item has a source and an age; the budget is enforced; stale items are excluded or labelled; instructions inside retrieved text can't authorize anything |
| 05 | Put limits and authorization around an agent in one place | No tool runs outside the registry and policy; time and call limits stop a run with a recorded reason |
| 06 | Tell a supported conclusion from a plausible one | Loops always stop; duplicate calls are refused; a claim without supporting evidence is rejected; model results are reported as rates, apart from the deterministic tests |
| 07 | Share network tools with other agents without giving away authority | Unauthenticated and unauthorized clients are refused; MCP calls pass the same policy as the CLI; only read tools are exposed; every call is attributable to a client |
| 08 | Review and approve a specific change, not a conversation | Editing a plan, reusing an approval, or letting it expire invalidates the approval; plan content comes from intent; nothing can execute |
| 09 | Make one small, approved, reversible change and prove what happened | No valid approval, no write; targets outside the scope are refused; verification uses a separate collection; a failed check triggers rollback (live and simulated) |
| 10 | Run the governed loop from events, then evaluate another agent platform against the same criteria | Event floods and duplicates are bounded; spoofed events can't widen authority; the comparative exercise can be completed offline; the readiness assessment lists what is **not** proven |

## The path to enterprise adoption

Each stage earns the next. An organization can stop at any stage and still have something useful.

| Stage | Episodes | Question to answer before moving on |
|---|---|---|
| 1. Observe | 01–03 | Can we prove what the agent saw, how old it was, and what it didn't see? |
| 2. Reason | 04–06 | Can we trace each conclusion to evidence, and does the agent stop? |
| 3. Integrate | 07 | Can other agents use our tools without gaining authority? |
| 4. Govern change | 08–09 | Did a named person approve exactly this change, and did we verify it independently? |
| 5. Adopt | 10 | Does a platform we didn't build meet the same bar, and what gaps would we own? |

Finishing the series isn't production approval. Identity, high availability, scale, multi-vendor support, retention, and organizational change control stay with the adopter.

## Episode 10: NetClaw comparative adoption exercise

Episode 10 keeps its event-driven platform. The exercise extends it; it doesn't replace it.

[NetClaw](https://github.com/automateyournetwork/netclaw) is an open-source network agent that runs on a general agent runtime and reaches the network through skills and MCP servers. It makes a useful comparison because it starts from breadth of integrations, where AVI starts from narrow, code-enforced authority. The goal is to teach evaluation, not to pick a winner.

**Part A, comparison (required, offline).** Learners fill in one worksheet for both systems, pinned to a named NetClaw release: who authorizes a tool call; which controls are code and which are instructions to a model; credential exposure; evidence and audit; how change is approved and verified; how failure is reported. Every answer is marked *documented*, *read in code*, or *observed*, with a link. "Not established" is a valid answer.

**Part B, interoperability (optional, lab only).** NetClaw acts as an external MCP client of AVI's read-only Episode 07 server. AVI's policy, limits, and evidence must hold no matter what the client asks for. AVI's write path is never exposed to it.

Rules:

- NetClaw is **not a dependency**. `avi_core` never imports it, CI never needs it, and every Episode 10 criterion except Part B passes without it.
- **Status: Planned.** No interoperability has been tested, and none is claimed. Recheck NetClaw's documentation when Episode 10 starts, because it changes quickly.

## Deliverables per episode

| Deliverable | Where |
|---|---|
| Code, success tests, and failure tests | `avi_core/`, `tests/` |
| `README.md`, `WALKTHROUGH.md`, `EVALUATION.md` | `episodes/NN-*/` |
| Offline demo: one success, one deliberate failure, one evidence review | `WALKTHROUGH.md`, runnable from fixtures |
| Homework: 3–5 safe modifications within the episode's permissions | `WALKTHROUGH.md` |
| Video and article | [CONTENT_WORKFLOW.md](CONTENT_WORKFLOW.md), [VIDEO_PRODUCTION_TEMPLATE.md](VIDEO_PRODUCTION_TEMPLATE.md) |
| Git tag and release notes with tested versions and limitations | GitHub |

## Definition of done

**An episode is releasable (tag) when:**

1. Its acceptance criteria pass, each with a success test and a failure test, offline and in CI.
2. A clean clone completes the offline quick start with no lab, model, or account.
3. Anything that touches a device has a dated live-lab record. If not, it's labelled Tested, not Verified.
4. All evidence shown is labelled simulated, captured, or live.
5. Architecture, threat model, roadmap, and episode documents match the code, including what AVI still can't do.
6. No later episode's capability is present, and earlier episodes' tests still pass.
7. The owner has approved the release.

**An episode is published when,** in addition, its walkthrough commands were re-run from the tag, its video and article link to that tag, and any limitation shown on screen matches `EVALUATION.md`.
