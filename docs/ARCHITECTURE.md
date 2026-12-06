# AVI-v2 Architecture

AVI is a **modular monolith**: one Python package, `avi_core`, with explicit boundaries that follow the six functional blocks of the [NAF Framework](https://reference.networkautomation.forum/Framework/Framework/). The blocks are functional, not deployable units. NAF itself says "all the blocks MAY be implemented by one or more components as needed." Nothing here requires separate services today.

See [NAF_ALIGNMENT.md](NAF_ALIGNMENT.md) for the block-by-block mapping and [DESIGN_PRINCIPLES.md](DESIGN_PRINCIPLES.md) for the rules these boundaries enforce.

## The core rule

> **The model is not the application.**

The language model proposes. The application decides, executes, records, and verifies. Every security property lives in code that the model can't modify, bypass, or see the secrets of.

## Data flow (Episode 01)

```text
 Operator
    │  "what is the BGP state on leaf1?"
    ▼
┌─────────────────────────── Presentation (CLI) ───────────────────────────┐
│ avi ask "..."            avi observe --device leaf1 --tool bgp_summary   │
└──────────┬───────────────────────────────────────┬───────────────────────┘
           │                                       │ (no model on this path)
           ▼                                       │
┌──────── Orchestration ────────┐                  │
│ Planner                       │                  │
│  prompt = tool catalog +      │                  │
│           device NAMES only   │                  │
│  ModelProvider (Ollama/Fake)  │                  │
│  → ToolProposal  (UNTRUSTED)  │                  │
└──────────┬────────────────────┘                  │
           ▼                                       ▼
┌──────────────────────── Security: ReadOnlyPolicy ────────────────────────┐
│ schema-valid?  tool in allowlist?  device in inventory?  → AuthorizedCall │
│ anything else → PolicyDecision(allowed=False, reason=...)   (fail closed) │
└──────────┬───────────────────────────────────────────────────────────────┘
           ▼
┌──────────────────────── Collector (pyATS / Unicon) ──────────────────────┐
│ fixed tool→command map · credentials from env · no config mode · timeout │
│ device JSON → Pydantic normalizer → BgpSummary / DeviceFacts             │
└──────────┬───────────────────────────────────────────────────────────────┘
           ▼
┌──────────────────────── Evidence (SQLite) ───────────────────────────────┐
│ observations (network state)  ·  audit events (proposal, decision, error) │
│ shared run_id · sha256 per payload · append-only triggers                 │
└──────────────────────────────────────────────────────────────────────────┘
```

## Trust levels of data

| Data | Trust | Handling |
|---|---|---|
| Operator request text | Untrusted input | Passed to the model as data; never interpreted by code as an instruction |
| Model output | **Untrusted** | Parsed into `ToolProposal` (strict schema, `extra="forbid"`), then authorized by policy |
| `AuthorizedToolCall` | Trusted | Created only by `ReadOnlyPolicy.evaluate()`. Python can't make a constructor private, so `tests/unit/test_architecture.py` fails if production code anywhere else constructs one. |
| Device output | Untrusted data | Parsed as JSON and validated by Pydantic; never given to the model as instructions |
| Inventory | Trusted config | Committed for the lab; device credentials are **not** in it |
| Credentials | Secret | Loaded from env into `SecretStr`; reach only the Collector |

## Module map

Modules appear in the episode that needs them. Rows marked *planned* **do not exist yet**, by design.

| Module | NAF block | Introduced | Responsibility |
|---|---|---|---|
| `avi_core/config.py` | — | Ep01 | Typed settings from env / `.env` |
| `avi_core/inventory.py` | Intent (stand-in) | Ep01 | Static device inventory; **replaced by Infrahub in Ep03** |
| `avi_core/contracts/` | cross-cutting | Ep01 | Pydantic contracts: tools, BGP state, observations |
| `avi_core/security/` | cross-cutting | Ep01 | Read-only policy: tool and device authorization |
| `avi_core/evidence/` | Observability (basic) | Ep01 | Append-only SQLite evidence + audit records |
| `avi_core/collector/` | Collector | Ep01 | `Collector` protocol, fixture backend, pyATS backend |
| `avi_core/orchestration/models/` | Orchestration | Ep01 | `ModelProvider` protocol, Ollama + scripted providers |
| `avi_core/orchestration/planner.py` | Orchestration | Ep01 | Request → `ToolProposal` |
| `avi_core/orchestration/workflow.py` | Orchestration | Ep01 | The fixed Ep01 observe workflow |
| `avi_core/presentation/cli.py` | Presentation | Ep01 | `avi` CLI |
| `avi_core/observability/` | Observability | *planned Ep02–03* | Snapshots, history, drift detection, events |
| `avi_core/intent/infrahub/` | Intent | *planned Ep03* | Infrahub adapter + fixture backend |
| `avi_core/orchestration/context/` | Orchestration | *planned Ep04* | Context selection, freshness, budgets |
| `avi_core/orchestration/harness/` | Orchestration | *planned Ep05* | Tool registry, limits, investigation state |
| `avi_core/orchestration/loops/`, `verification/` | Orchestration | *planned Ep06* | Hypotheses, bounded loops, claim verification |
| `avi_core/integrations/mcp/` | cross-cutting | *planned Ep07* | Governed MCP server |
| `avi_core/governance/` | Orchestration | *planned Ep08* | Change plans, risk, approval binding |
| `avi_core/executor/nornir/` | Executor | *planned Ep09* | Scoped, approved, reversible execution |

## Boundary decisions

1. **Drift detection belongs to Observability**, not Orchestration. NAF puts "discrepancies between the actual state … and the intended state" in Observability. Orchestration consumes the resulting events (Ep03, Ep10).
2. **Orchestration never touches devices.** It calls the `Collector` protocol (read) and, from Ep09, the `Executor` protocol (write). NAF: Orchestration "doesn't directly interact with the network infrastructure."
3. **Executor input is derived from intent**, not authored by the model. NAF: Executor input "SHOULD come from the intended state." The Ep09 change will reconcile one attribute to Infrahub intent. The model may select and justify; code derives the change. (Adopted default; see [MIGRATION_PLAN.md](MIGRATION_PLAN.md).)
4. **Evidence and audit are separate tables in one store.** Network observations (operational state) and audit events (model proposals, policy decisions, errors) answer different questions. They share a `run_id` so they correlate. Ep02 moves observations into the Observability block with snapshots and history.
5. **The model never sees device addresses or credentials.** The planner prompt contains tool names and descriptions and inventory *names* only.
6. **Two collector backends, one contract.** `FixtureCollector` serves recorded device JSON for tests; `PyatsCollector` talks to the lab. Both return the same contracts, so the tests exercise the same normalizers the lab uses.

## Why pyATS without Genie

Genie ships parsers for Cisco IOS-XE/XR/NX-OS, Junos and SR OS. **It has no Arista EOS parsers** (checked against Genie 26.10). Unicon *does* have an `eos` connection plugin. AVI therefore uses pyATS/Unicon as the connection layer, asks EOS for native JSON (`show ... | json`), and validates that JSON with its own Pydantic models. This keeps the lab on a freely obtainable image and makes the "stop parsing raw CLI" lesson concrete. The `Collector` protocol keeps the backend swappable (gNMI, SuzieQ, Scrapli).

## Runtime

Local Python ≥3.11. No services beyond the lab containers and Ollama. No message broker, vector DB, or orchestration framework until an episode demonstrates a concrete need.
