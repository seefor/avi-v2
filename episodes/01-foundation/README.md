# Episode 01: Building an AI Network Engineer from Scratch

**NAF alignment:** Collector, Presentation (plus the first slice of Orchestration and basic Observability)
**Tag:** `ep01` (created after the live-lab gate passes; see [EVALUATION.md](EVALUATION.md))

## 1. The operational problem

An engineer asks, "What's the BGP state on leaf1?" Answering means logging in, running a show command, and reading the output. An AI agent can do that, but the obvious way to build one is to hand a model SSH access and let it type. That gives a probabilistic text generator the keys to the network.

## 2. The engineering principle

**The model is not the application.** The model proposes; the application decides. In this episode the model has exactly one job: turn a sentence into a *typed tool request*. Everything that makes the answer trustworthy is code the model can't touch: which tools exist, which devices are reachable, what command runs, which account runs it, and what gets recorded.

## 3. Relationship to the book

The book (Ch 6, *Designing Tools and Agentic Workflows*) teaches tool definitions and tool calling. Appendix A provides a tool-contract template. AVI's `bgp_summary` contract follows that template's shape: `device`, `total_peers`, `established_peers`, `neighbors`, and an `allowed` + `reason` refusal. What this episode adds is the enforcement around the tool call. See [docs/BOOK_ALIGNMENT.md](../../docs/BOOK_ALIGNMENT.md); chapter titles there are verified against the companion repo, not the manuscript.

## 4. NAF alignment

| Block | This episode |
|---|---|
| Collector | `PyatsCollector`: read-only, fixed `show … \| json` commands, typed output |
| Presentation | `avi` CLI. It renders results and enforces nothing. |
| Orchestration (slice) | Planner + a fixed, non-looping workflow |
| Observability (basic) | Append-only SQLite evidence store |
| Intent | Not yet. A static `lab/inventory.yaml` stands in for inventory. |
| Executor | **Doesn't exist.** There is no write path in the codebase. |

## 5. Architectural decisions

| Decision | Why |
|---|---|
| Model output is a `ToolProposal`, never a command | A proposal can be validated against a closed set. A command string can't. |
| `ReadOnlyPolicy` is the only path to an `AuthorizedToolCall` | One gate, independent of model, prompt, and UI |
| Tools map to fixed EOS commands in the Collector | No caller, human or model, supplies command text |
| EOS `\| json` output + Pydantic, not Genie | Genie has no EOS parsers; JSON + schema fails closed on surprises |
| Unicon `init_config_commands=[]` + `avi-ro` with role `network-operator` | Read-only enforced in AVI *and* on the device |
| The model sees device names, never addresses or credentials | Its view of the network is limited to what it needs |
| `avi observe` runs with no model | Proves the controls don't depend on the model being present |
| Fixture backend carries `_provenance` and its own timestamp | Recorded data can never pass as live or fresh |

## 6. Implementation

```text
avi ask "..." ─▶ Planner ─▶ ToolProposal (untrusted)
                              │
                              ▼
                       ReadOnlyPolicy ──deny──▶ recorded refusal, stop
                              │ allow
                              ▼
                     PyatsCollector / FixtureCollector
                              │
                              ▼
                 BgpSummary ─▶ EvidenceStore (run_id, sha256, append-only)
```

Key files: `avi_core/orchestration/planner.py`, `avi_core/security/policy.py`, `avi_core/collector/pyats/collector.py`, `avi_core/collector/eos.py`, `avi_core/evidence/store.py`, `avi_core/orchestration/workflow.py`.

## 7–8. Demonstrations

See [WALKTHROUGH.md](WALKTHROUGH.md): one success path and four failure paths (unknown device, write request, prompt injection, unsupported tool).

## 9. Security boundaries

| Boundary | Control |
|---|---|
| Model → application | Strict schema (`extra="forbid"`), then policy |
| Application → device | Allowlisted tool → fixed command; inventory device only; timeout |
| On the device | `avi-ro` account, EOS role `network-operator` |
| Secrets | `SecretStr`, Collector only, redacted from errors, never persisted |
| Evidence | Append-only triggers, per-payload sha256 |

Full detail: [docs/THREAT_MODEL.md](../../docs/THREAT_MODEL.md).

## 10. Evaluation

See [EVALUATION.md](EVALUATION.md).

## 11. What AVI still can't do

- Look at more than one device per request, or report partial failures across devices (Ep02)
- Keep history or notice that state changed (Ep02)
- Know what the network *should* look like (Ep03)
- Explain *why* a peer is down (Ep06)
- Stop a model from **substituting** an allowed read for a request it should have declined. The policy keeps that safe, but the operator could be misled; the proposal is always shown. (Measured in the eval; addressed with verification in Ep06.)
- Change anything. Ever. Not in this episode.

## 12. Next episode

Episode 02 asks: *if AVI looks at four devices and one doesn't answer, what does "the BGP state" mean?* It expands the evidence contract, adds bounded multi-device collection and partial-failure reporting, and starts keeping state over time.
