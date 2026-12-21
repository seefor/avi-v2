# AVI-v2 Architecture

AVI is a **modular monolith**: one Python package, `avi_core`, with explicit boundaries that follow the six functional blocks of the [NAF Framework](https://reference.networkautomation.forum/Framework/Framework/). The blocks are functional, not deployable units. NAF itself says "all the blocks MAY be implemented by one or more components as needed." Nothing here requires separate services today.

See [NAF_ALIGNMENT.md](NAF_ALIGNMENT.md) for the block-by-block mapping and [DESIGN_PRINCIPLES.md](DESIGN_PRINCIPLES.md) for the rules these boundaries enforce.

## The core rule

> **The model is not the application.**

The language model proposes. The application decides, executes, records, and verifies. Every security property lives in code that the model can't modify, bypass, or see the secrets of.

## Data flow (Episode 01)

Six distinct things happen, and the episode keeps them visibly separate:

| # | Concern | Who does it | Can it allow an action? |
|---|---|---|---|
| 1 | **Model reasoning:** classify the request, propose one tool call | The LLM (planner) | No |
| 2 | **Tool request:** the typed `ToolProposal` | Data contract | No |
| 3 | **Deterministic authorization:** screen, grounding, policy | Code | Only the policy can allow; screen and grounding can only refuse or ask |
| 4 | **Network collection:** fixed `show … \| json` over SSH | Collector | n/a |
| 5 | **Evidence recording:** every step, one terminal outcome | Evidence store | n/a |
| 6 | **Operator-facing result:** status, which layer decided, data | CLI | No (renders only) |

```text
 Operator: "what is the BGP state on leaf1?"
    │
    ▼
 Presentation (CLI) ──── avi observe --device leaf1 --tool bgp_summary ─────────┐
    │ avi ask "..."                                    (no model on this path)  │
    ▼                                                                           │
 Request screen (code, ORIGINAL text) ── change language? → refused_state_change │
    │   model never consulted; mixed read/write runs nothing; non-ASCII letters    │
    │   → unsupported (homoglyphs can't hide a verb)                               │
    ▼                                                                           │
 Redactor ── masks credentials; only the redacted text is stored or sent        │
    ▼                                                                           │
 Planner (LLM) ── prompt: tool catalog + device NAMES only                      │
    │  → ToolProposal {request_class, tool?, device?, reason?}   UNTRUSTED       │
    │  state_changing → refused · ambiguous → needs_clarification ·             │
    │  unsupported → unsupported                                                │
    ▼  read_only                                                                │
 Grounding (code) ── exactly one device + the tool's topic named; no OSPF/SSH/ │
    │                 interfaces/...; uncatalogued tools left to policy          │
    │                 no → needs_clarification (never guess)                    │
    ▼                                                                           ▼
 ReadOnlyPolicy (code) ── catalogued read-only tool? inventory device? ── THE ONLY "ALLOW"
    │  deny → rejected
    ▼  AuthorizedToolCall
 Collector (pyATS/Unicon) ── fixed tool→command map · env credentials ·
    │                        no config mode · avi-ro account (device-side allowlist role)
    ▼
 Evidence (SQLite) ── request_screen · model_proposal · grounding_check ·
                      policy_decision · observation | error · outcome
```

`RunResult.decided_by` names the layer that ended the run (`request_screen`, `model`, `grounding`, `policy`, `collector`, `planner`, `evidence_store`).

**Classification is advice, not authorization.** The model's `request_class` and the deterministic screen can only make AVI *refuse or ask*. A `read_only` label grants nothing: the request still has to pass grounding and the policy. Sophisticated intent and claim verification are Episode 06.

**Episode 01 is a Collector episode with foundational Orchestration.** Its network capability belongs to the NAF Collector block. The screen → planner → grounding → policy → record sequence is the first, deliberately minimal slice of Orchestration; Episode 05 turns it into the harness.

## Data flow (Episode 02): multi-device snapshots

`avi snapshot` is a separate, deterministic path. It has no planner, and `avi ask` still reads one device per request.

```text
 avi snapshot --tool bgp_summary --all | --devices a,b
    │
    ▼
 Limit (code) ── more than AVI_MAX_DEVICES_PER_RUN? → rejected
    ▼
 ReadOnlyPolicy, once per device ── ANY deny → rejected, zero collection
    ▼
 collection_scope ── the authorized devices, recorded before the first connection
    ▼
 Collector, one device at a time ── each result or failure is recorded before the next device
    ▼
 outcome + manifest (evidence IDs and hashes)
    ▼
 Observability: load_snapshot ── verify records · reconcile scope = decisions = records = manifest ·
    │                            compute age · last known
    ▼
 NetworkSnapshot ── complete | partial | failed | interrupted | invalid
```

The result shown after collection is **read back from storage** through `load_snapshot`, the same function `avi show-snapshot` uses. So AVI can't show anything its evidence doesn't support.

Three properties are kept separate:

| Property | Values | Meaning |
|---|---|---|
| Device outcome | `ok`, `unreachable`, `timeout`, `auth`, `malformed`, `unexpected`, `integrity_invalid`, `missing` | What happened when AVI asked |
| Freshness | `fresh`, `stale`, `invalid_time` | How old valid data is, computed when read |
| Snapshot status | see above | Whether every authorized device is accounted for |

None of them says the *network* is healthy. A device can be `ok` and `fresh` with every BGP peer down.

## Trust levels of data

| Data | Trust | Handling |
|---|---|---|
| Operator request text | Untrusted input | Redacted, screened for change language, then passed to the model as delimited data; never interpreted by code as an instruction |
| Model output | **Untrusted** | Parsed into `ToolProposal` (strict schema, `extra="forbid"`), grounded against the request text, then authorized by policy |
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
| `avi_core/security/` | cross-cutting | Ep01 | Read-only policy (the only authorization gate); credential redaction |
| `avi_core/evidence/` | Observability (basic) | Ep01 | Append-only SQLite evidence + audit records; versioned integrity (Ep02) |
| `avi_core/collector/` | Collector | Ep01 | `Collector` protocol, fixture backend, pyATS backend, capture/sanitize |
| `avi_core/orchestration/models/` | Orchestration | Ep01 | `ModelProvider` protocol, Ollama + scripted providers |
| `avi_core/orchestration/planner.py` | Orchestration | Ep01 | Request → classified `ToolProposal` (versioned prompt) |
| `avi_core/orchestration/screening.py` | Orchestration | Ep01 | Deterministic change-language screen and grounding check |
| `avi_core/orchestration/workflow.py` | Orchestration | Ep01 | The fixed Ep01 observe workflow |
| `avi_core/presentation/cli.py` | Presentation | Ep01 | `avi` CLI |
| `avi_core/wiring.py` | — | Ep01 | Composition root shared by the CLI, eval harness, and future front ends |
| `avi_core/orchestration/snapshot.py` | Orchestration | Ep02 | Sequential multi-device collection; no model |
| `avi_core/observability/state.py` | Observability | Ep02 | Rebuild snapshots from verified evidence: reconciliation, freshness, last known |
| `avi_core/observability/` (drift, events) | Observability | *planned Ep03, Ep10* | Drift detection, events |
| `avi_core/intent/infrahub/` | Intent | *planned Ep03* | Infrahub adapter + fixture backend |
| `avi_core/orchestration/context/` | Orchestration | *planned Ep04* | Context selection, freshness, budgets |
| `avi_core/orchestration/harness/` | Orchestration | *planned Ep05* | Tool registry, limits, investigation state |
| `avi_core/orchestration/loops/`, `verification/` | Orchestration | *planned Ep06* | Hypotheses, bounded loops, claim verification |
| `avi_core/integrations/mcp/` | cross-cutting | *planned Ep07* | Governed MCP server |
| `avi_core/governance/` | Orchestration | *planned Ep08* | Change plans, risk, approval binding |
| `avi_core/executor/nornir/` | Executor | *planned Ep09* | Scoped, approved, reversible execution |

## Evidence semantics (precisely)

| Requirement | How it's met |
|---|---|
| Unique identifiers | `run-*`, `aud-*`, `evd-*` (UUID-derived); primary keys; reuse of an ID or rowid is refused |
| Request/run correlation | Every record carries `run_id`; the run row holds the (redacted) request |
| Timestamps | `started_at`, `recorded_at` on everything; `collected_at` on observations (live: the AVI host's clock when the device's output arrived; fixtures: the time stored in the file) |
| Requested tool and target, authorization decision | `policy_decision` audit event (`requested_tool`, `requested_device`, `allowed`, `reason`) |
| Collection status and error information | `observations.status` (`ok` / `error`), `error_kind`, redacted message |
| Terminal outcome | Exactly one `outcome` audit event per run, last, with `status` and, for `ask` and `observe`, `decided_by` (including `unexpected_error` runs). A collected snapshot's outcome holds its manifest instead. An interrupted run has none, and is reported as `interrupted`. |
| Redaction | Configured secrets and `password:`/`token=`-style assignments masked before storage and before the model |

**"Append-only" means:** inside SQLite, `UPDATE`, `DELETE`, upserts, and an `INSERT` reusing an existing ID or rowid (which closes both `INSERT OR REPLACE` paths) all abort, for any connection. Each record's sha256, which covers its payload and its columns, is re-checked on read ([EVIDENCE_INTEGRITY.md](EVIDENCE_INTEGRITY.md)). It does **not** mean immutable or tamper-proof: anyone with write access to the file can drop triggers or tables, recompute hashes, or delete the file. Hash chains, keyed hashes, and external immutable storage are possible future enhancements, not current features.

**If the store fails:** AVI stops. If the run can't be opened, nothing runs. If the authorization decision can't be recorded, nothing is collected. If an observation can't be recorded, the collected data is **withheld**, and the result says evidence wasn't persisted. AVI never claims an operation was recorded when it wasn't.

## Boundary decisions

1. **Drift detection belongs to Observability**, not Orchestration. NAF puts "discrepancies between the actual state … and the intended state" in Observability. Orchestration consumes the resulting events (Ep03, Ep10).
2. **Orchestration never touches devices.** It calls the `Collector` protocol (read) and, from Ep09, the `Executor` protocol (write). NAF: Orchestration "doesn't directly interact with the network infrastructure."
3. **Executor input is derived from intent**, not authored by the model. NAF: Executor input "SHOULD come from the intended state." The Ep09 change will reconcile one attribute to Infrahub intent. The model may select and justify; code derives the change. (Adopted default; see [MIGRATION_PLAN.md](MIGRATION_PLAN.md).)
4. **Evidence and audit are separate tables in one store.** Network observations (operational state) and audit events (model proposals, policy decisions, errors) answer different questions. They share a `run_id` so they correlate. Ep02 adds snapshots in `observability/`, which reads verified evidence but never the database directly.
5. **The model never sees device addresses or credentials.** The planner prompt contains tool names and descriptions and inventory *names* only.
6. **Two collector backends, one contract.** `FixtureCollector` serves recorded device JSON for tests; `PyatsCollector` talks to the lab. Both return the same contracts, so the tests exercise the same normalizers the lab uses.

## Why pyATS without Genie

Genie ships parsers for Cisco IOS-XE/XR/NX-OS, Junos and SR OS. **It has no Arista EOS parsers** (checked against Genie 26.10). Unicon *does* have an `eos` connection plugin. AVI therefore uses pyATS/Unicon as the connection layer, asks EOS for native JSON (`show ... | json`), and validates that JSON with its own Pydantic models. This keeps the lab on a freely obtainable image and makes the "stop parsing raw CLI" lesson concrete. The `Collector` protocol keeps the backend swappable (gNMI, SuzieQ, Scrapli).

## Runtime

Local Python ≥3.11. No services beyond the lab containers and Ollama. No message broker, vector DB, or orchestration framework until an episode demonstrates a concrete need.
