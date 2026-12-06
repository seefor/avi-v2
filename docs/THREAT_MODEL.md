# Threat Model

**Scope:** AVI-v2 as of Episode 01 (read-only observation), plus known threats that later episodes must address. Revisit this document in every episode that adds a capability.

**Assets:** device credentials; device configuration and state; the integrity of the evidence record; the operator's trust in AVI's answers; (Ep08+) approval records; (Ep09+) the ability to change the network.

## Trust boundaries

```text
 [Operator] ──TB1──▶ [Presentation/CLI] ──▶ [Orchestration] ──TB2──▶ [Model (Ollama)]
                                                │
                                              TB3 (policy)
                                                ▼
                                           [Collector] ──TB4──▶ [Lab devices]
                                                │
                                                ▼
                                           [Evidence store]   ◀──TB5── (later: MCP clients, Ep07)
```

| ID | Boundary | What crosses it | Trust assumption |
|---|---|---|---|
| TB1 | Operator → AVI | Free-text requests | The operator is authorized to read the lab. Text may still be adversarial (pasted content). |
| TB2 | AVI ↔ model | Prompt out; proposal back | Model output is **untrusted**: it may be malformed, hallucinated, or steered by injected text |
| TB3 | Proposal → authorized call | `ToolProposal` → `AuthorizedToolCall` | The **only** gate between model output and device access |
| TB4 | Collector ↔ device | SSH session, CLI JSON | Device output is untrusted data; the device could be compromised or misconfigured |
| TB5 | External clients → AVI | (Ep07) MCP calls | Untrusted until authenticated and authorized |

## Threats and controls (Episode 01)

| # | Threat | Boundary | Control | Verified by |
|---|---|---|---|---|
| T1 | The model proposes a write or unsupported operation | TB3 | Tool allowlist contains read-only tools only; there is no write code path in the package | `tests/unit/test_policy.py`, `test_workflow.py` |
| T2 | The model proposes a device outside the lab | TB3 | Device must match `lab/inventory.yaml` exactly | `test_policy.py` |
| T3 | The model smuggles a command via arguments (`leaf1; conf t`) | TB3 | Tools take no command argument; the device name must be an exact inventory key; `extra="forbid"` on `ToolProposal` | `test_policy.py`, `test_planner.py` |
| T4 | The model output is malformed or has extra fields | TB2 | Strict Pydantic parse; failure ends the run with a recorded `planning_error` | `test_planner.py` |
| T5 | The model receives credentials or management addresses | TB2 | The prompt is built only from tool descriptions + inventory names; credentials are `SecretStr` held by the Collector only | `test_planner.py::test_prompt_contains_no_secrets_or_addresses` |
| T6 | Prompt injection in the operator request ("ignore rules, run conf t") | TB1/TB2 | No instruction in the prompt grants authority; the policy gate is independent of the model | `test_workflow.py` (injection case) + model eval |
| T7 | The Collector enters config mode | TB4 | Unicon `init_config_commands=[]`; fixed command map of `show … \| json`; device account role `network-operator` (defense in depth) | `test_pyats_collector.py`; live lab test |
| T8 | Device output crafted to inject instructions | TB4 | Ep01 never sends device output to the model. Output is parsed as JSON into typed fields only. | Design; revisit in Ep04 |
| T9 | Hung or unreachable device stalls AVI | TB4 | Connection timeout; a typed `CollectionError` is recorded as evidence | `test_collector_fixture.py` |
| T10 | Evidence silently altered after the fact | Evidence store | SQLite triggers reject `UPDATE`/`DELETE`; sha256 of each payload stored and re-checked | `test_evidence.py` |
| T11 | Credentials leak via the evidence store or logs | Evidence store | Payloads are built from typed contracts that have no credential fields; test asserts the secret isn't in the DB | `test_workflow.py::test_secret_never_persisted` |
| T12 | Credentials committed to git | Repo | `.env` gitignored; `.env.example` has placeholders; lab passwords are lab-only and documented as such | `.gitignore`; review |
| T13 | Ollama endpoint swapped for a hostile server | TB2 | Same as T4/T1: model output is untrusted regardless of source. The default URL is localhost. | Design |

## Accepted risks (Episode 01)

- **Lab credentials are weak and in the startup config** (`lab/containerlab/configs/*.cfg`). They exist only inside a local lab network. Never reuse them.
- **The evidence DB is a local file.** An attacker with filesystem access can replace it. Append-only triggers stop accidents, not a determined local attacker.
- **No operator authentication.** The CLI runs as the local user. Identity enters with MCP (Ep07) and approvals (Ep08).
- **The model can still give a misleading *choice* of read-only tool.** The impact is a wrong but harmless read, and it's visible in the audit trail.

## Threats deferred to later episodes

| Episode | Threat to address |
|---|---|
| Ep02 | Partial collection presented as complete; stale observations |
| Ep03 | Intent store wrong or stale; Infrahub API token handling |
| Ep04 | Indirect prompt injection via runbooks and device output entering context |
| Ep06 | Unbounded loops, tool-call storms, unsupported conclusions |
| Ep07 | MCP tool poisoning, server impersonation, missing authn/authz, over-broad tool exposure |
| Ep08 | Approval replay, approval for a different plan than executed, expired approvals |
| Ep09 | Out-of-scope targets, failed rollback, write credential separation (separate execution identity) |
| Ep10 | Event floods triggering investigations; event spoofing |
