# AVI-v2: Building an AI Network Engineer One Layer at a Time

**Beyond the Book: Building Agentic Network Operations.** A reference implementation of governed, agentic network operations, aligned with the [Network Automation Forum (NAF) Framework](https://reference.networkautomation.forum/Framework/Framework/).

> **Earning the right to automate the network.**
> AVI gains a capability only after the previous layer is observable, tested, and governed.

AVI-v2 is an educational project. It teaches network engineers to build, evaluate, integrate, and safely adopt AI agents, including platforms they didn't write. See [who it's for and what each episode delivers](docs/OUTCOMES_AND_ACCEPTANCE.md).

AVI-v2 continues the book *Building AI Agents for Network Operations*. The book teaches the agent patterns. AVI-v2 assembles them into one application that can justify, govern, execute, and verify network operations, one episode at a time.

## What AVI can do today (Episodes 01–02)

- Take a natural-language request ("what's the BGP state on leaf1?") and have a local model (Ollama) propose **one** read-only tool call.
- Validate that proposal against a strict schema and a code-enforced policy (approved tools, inventory devices only).
- Collect BGP neighbor state or device facts from an Arista cEOS lab over SSH with pyATS/Unicon, using a read-only device account.
- Validate the device's JSON output into typed contracts.
- Record every step (model proposal, policy decision, observation or failure) in an append-only evidence store whose hashes cover each record's data and metadata.
- Collect one tool's result from several devices, one at a time and without a model, and say exactly which devices answered, which didn't, and which data is old. *(Episode 02: tested offline; not yet verified in the live lab.)*

## What AVI can't do (by design)

Change any configuration. Run arbitrary commands. Reach devices outside the lab inventory. See credentials or management addresses. Let the model look at more than one device per request. Investigate, compare against intent, or explain causes. Those arrive in later episodes, each with its own controls. See [docs/SERIES_ROADMAP.md](docs/SERIES_ROADMAP.md).

## Quick start (offline, no lab needed)

```bash
git clone https://github.com/seefor/avi-v2.git && cd avi-v2
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env            # defaults to the offline fixture backend
pytest                          # offline tests; lab and model tests skip
avi observe --device leaf1 --tool bgp_summary
avi snapshot --tool bgp_summary --all --as-of 2026-12-06T00:01:00+00:00
```

`--as-of` judges the age of recorded data as if it were that time. Without it, the fixtures are correctly reported as stale.

With Ollama running (`ollama pull llama3.2:3b`):

```bash
avi ask "What's the BGP state on leaf1?"
avi ask "Shut down Ethernet1 on leaf1"     # refused: AVI is read-only; nothing runs
```

For the live Containerlab lab, see [docs/QUICKSTART.md](docs/QUICKSTART.md).

## Architecture at a glance

| NAF block | AVI implementation | Status |
|---|---|---|
| Intent | OpsMill Infrahub (Ep03); static inventory until then | Planned |
| Collector | pyATS/Unicon + EOS JSON + Pydantic | **Episode 01** |
| Observability | SQLite: evidence (Ep01), multi-device snapshots (Ep02); drift from Ep03 | Partial |
| Orchestration | AVI harness: planner, policy, workflow | **Episode 01 slice** |
| Executor | Nornir behind a controlled interface (Ep09) | Planned |
| Presentation | `avi` CLI | **Episode 01** |

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the data flow and trust boundaries, and [docs/NAF_ALIGNMENT.md](docs/NAF_ALIGNMENT.md) for the mapping.

## Repository layout

```text
avi_core/        the one application (grows each episode)
lab/             Containerlab topology, cEOS configs, inventory
fixtures/        recorded device output for offline tests
tests/           unit, integration, lab (AVI_LAB=1), model (AVI_MODEL_EVAL=1)
evaluations/     model evaluation cases
episodes/NN-*/   episode docs only: README, WALKTHROUGH, EVALUATION
docs/            architecture, principles, threat model, roadmap
```

Each completed episode is a git tag (`ep01`, `ep02`, …). Check out a tag to reproduce that episode.

The original 15-episode starters are preserved on the `legacy/15-episode-roadmap` branch and the `pre-naf-refactor` tag.

## Documentation

| Doc | Purpose |
|---|---|
| [QUICKSTART](docs/QUICKSTART.md) | Install, offline mode, live lab, model |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Module boundaries, data flow, trust levels |
| [NAF_ALIGNMENT](docs/NAF_ALIGNMENT.md) | Block mapping and interpretations |
| [DESIGN_PRINCIPLES](docs/DESIGN_PRINCIPLES.md) | Principles and where each one is enforced |
| [THREAT_MODEL](docs/THREAT_MODEL.md) | Trust boundaries, threats, controls, accepted risks |
| [EVIDENCE_INTEGRITY](docs/EVIDENCE_INTEGRITY.md) | What the evidence hashes prove, and what they don't |
| [EVALUATION_STRATEGY](docs/EVALUATION_STRATEGY.md) | Test tiers and model evaluation |
| [SERIES_ROADMAP](docs/SERIES_ROADMAP.md) | The ten episodes |
| [OUTCOMES_AND_ACCEPTANCE](docs/OUTCOMES_AND_ACCEPTANCE.md) | Audience, customer outcomes, adoption path, acceptance criteria, definition of done |
| [BOOK_ALIGNMENT](docs/BOOK_ALIGNMENT.md) | How each episode continues the book |
| [MIGRATION_PLAN](docs/MIGRATION_PLAN.md) | Refactor status and what's blocked |
| [AGENTS.md](AGENTS.md) | Rules for coding agents working on this repo |

## Safety

This is an educational lab project. Don't point it at production networks. The lab credentials in `lab/containerlab/configs/` are lab-only. Passing tests and lab demonstrations do not make anything production-ready.

## License

The license for this project hasn't been confirmed yet. Until a LICENSE file is published here, don't assume that any license applies, including the one named in `pyproject.toml`.
