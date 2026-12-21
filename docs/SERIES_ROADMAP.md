# Series Roadmap — Beyond the Book: Building Agentic Network Operations

**AVI-v2: Building an AI Network Engineer One Layer at a Time.** Guiding principle: *earning the right to automate the network.*

Ten core episodes. Each one adds a capability *and* the controls that make it safe, and ends with an honest list of what AVI still can't do. Each completed episode is a git tag (`ep01` … `ep10`) on one evolving codebase. Customer outcomes, acceptance criteria, and the definition of done are in [OUTCOMES_AND_ACCEPTANCE.md](OUTCOMES_AND_ACCEPTANCE.md).

| # | Title | NAF blocks | AVI gains | Controls added | AVI still can't |
|---|---|---|---|---|---|
| 01 | Building a Trustworthy AI Network Engineer from Scratch | Collector, Presentation | Turn a request into a validated read-only tool call; observe BGP on a lab device | Tool/device allowlist, schema-validated model output, read-only device role, basic append-only evidence, threat model, tests | See more than one device per request; know what *should* be true; investigate |
| 02 | Stop Feeding Raw CLI Output to AI Agents | Collector, Observability | Validated multi-device observations with IDs and timestamps; persisted state | Evidence contract, metadata integrity, sequential collection with device and time limits (concurrency only if verified in the lab), partial-failure reporting, stale detection | Compare against intent |
| 03 | Intent vs. Operational State | Intent, Collector, Observability | Read intended topology and BGP from Infrahub; detect drift | Deterministic comparator in Observability; `unknown ≠ drift`; intent revision tracking | Explain *why* drift happened |
| 04 | Beyond Prompt Engineering: Context Engineering | Orchestration | Relevant, fresh, cited context: runbooks, topology, history | Context budgets, freshness rules, untrusted-content delimiting | Run multi-step investigations |
| 05 | Building an AI Agent Harness | Orchestration | One controlled application: tool registry, policy, limits, investigation state | Central authorization, runtime/tool-call limits, error handling | Form and test hypotheses |
| 06 | Teaching an AI Agent to Investigate and Verify | Orchestration, Collector, Observability | Bounded hypothesis → evidence → verification loops | Duplicate-call prevention, progress detection, claim verification, stop conditions, model evals | Serve other tools or agents |
| 07 | Building MCP Servers You Can Actually Trust | Cross-cutting | Selected read capabilities over MCP | AuthN/AuthZ in the server, least-privilege tool exposure, audit, injection resistance | Propose changes |
| 08 | Before Your AI Agent Touches the Network | Orchestration, Presentation, Intent | Structured, risk-classified, intent-derived change plans | Deterministic plan validation, approval bound to the plan hash and expiry; changing the plan invalidates the approval | Execute anything |
| 09 | I Finally Let My AI Agent Change the Network | Executor, Collector, Orchestration | **First write:** reconcile one interface description to intent on a designated lab target via Nornir | Authorization + approval verification, preflight, config snapshot, **independent** post-change collection, rollback, escalation | Act without approval; touch routing policy |
| 10 | Building an Event-Driven Agentic NetOps Platform | All six | Drift events trigger investigations; incident reports; a comparative adoption exercise with NetClaw (optional to run, never a dependency) | End-to-end governance, production-readiness assessment | Claim production readiness from lab results |

## Mapping from the legacy 15-episode roadmap

| Legacy episode(s) | New episode |
|---|---|
| 01 Tools | 01 |
| 02 Evidence, 03 State, 04 Structure, 05 Scale | 02 (02 basics start in 01) |
| 07 Intent | 03 |
| 06 Context, 08 RAG | 04 |
| 09 Harness | 05 |
| 10 Loops, 11 Verification | 06 |
| 12 MCP | 07 |
| 13 Human Approval, 14 Change Planning | 08 |
| 15 Controlled Action | 09 |
| — (new) | 10 |

The legacy walkthroughs remain on `legacy/15-episode-roadmap` and are source material for the new episodes' recording scripts.

## Lab evolution

The same 4-node Arista cEOS spine/leaf lab (`lab/containerlab/`) serves every episode. Failure scenarios are added in the episode that needs them:

| Episode | Scenario added |
|---|---|
| 01 | Healthy baseline; invalid device; unsupported operation |
| 02 | Unreachable device; partial collection failure |
| 03 | Intent says a peer exists that's not configured; stale intent |
| 06 | Interface admin-down breaks a BGP adjacency; conflicting evidence |
| 09 | Failed post-change validation → rollback |
