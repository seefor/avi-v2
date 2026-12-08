# Design Principles

Each principle names where it is enforced. A principle that is only written down, with no enforcement point, is an aspiration. The **Enforced by** column is the test of whether it's real.

| # | Principle | Meaning | Enforced by (Ep01) |
|---|---|---|---|
| 1 | **Modular monolith first** | One package, explicit module boundaries; separate services only on demonstrated need | `avi_core/` layout; [ARCHITECTURE.md](ARCHITECTURE.md) |
| 2 | **The model is not the application** | The model proposes. Code authorizes, executes, records, verifies. | `orchestration/planner.py` returns an untrusted `ToolProposal`; only `security/policy.py` creates an `AuthorizedToolCall` (`test_architecture.py`) |
| 2b | **Classification is advice, not authorization** | Model or screen can make AVI refuse or ask; only policy can allow | `workflow.py`: non-`read_only` classes stop the run; `read_only` still passes grounding + policy |
| 2c | **Never substitute** | A change request never gets a read as its answer; an unclear request gets a question, not a guess | `screening.py` (`screen_request`, `check_grounding`) |
| 3 | **Evidence before conclusions** | Every operational claim traces to an evidence ID with a collection timestamp and source | `contracts/observation.py` requires `evidence_id`, `collected_at`, `source`; `evidence/store.py` stores a payload hash |
| 4 | **Deterministic first, agentic where justified** | Use an LLM only where interpretation is needed | Ep01's only model task is mapping free text to a tool request. `avi observe` runs the same path with no model at all. |
| 5 | **Least privilege** | Separate read, write, device access, and execution identity | Collector-only package in Ep01; fixed tool→command map; lab account `avi-ro` with custom role `avi-readonly` permitting only the two Ep01 commands (`test_lab_configs.py`); Unicon `init_config_commands=[]` |
| 6 | **Progressive trust** | Capabilities arrive episode by episode, with tests | [SERIES_ROADMAP.md](SERIES_ROADMAP.md); `AGENTS.md` forbids early capabilities |
| 7 | **MCP is an integration protocol** | MCP doesn't replace authorization | Ep07: the MCP server calls the same `security/` policy |
| 8 | **Provider independence** | No provider types leak past `orchestration/models/` | `ModelProvider` protocol; `ScriptedModelProvider` proves a second implementation |
| 9 | **Fail closed** | Malformed, unauthorized, missing, or stale → stop | Schema errors, unknown tools/devices, a missing collection timestamp, collector timeouts, and evidence-store failures all end the run with a refusal or error, never a partial result presented as success. Unrecorded results are withheld. |
| 10 | **Untrusted data stays data** | Device output and retrieved documents are never instructions | Device JSON is parsed and validated, never interpolated into prompts in Ep01. Retrieved documents are delimited and labelled (Ep04). |
| 11 | **No fabricated freshness** | Missing timestamps are errors, not "now" | `Observation.collected_at` is required; normalizers never default it. (Fixes legacy Ep03 `observed_at` defaulting.) |
| 12 | **Absence is not evidence** | A missing observation produces `unknown`, never `drift` or `healthy` | Ep03 comparator (semantics carried over from `avi-naf-workshop`) |

## Series rules carried forward from the 15-episode baseline

These still apply unchanged:

1. Read-only first.
2. The model never receives device credentials.
3. The model doesn't directly execute arbitrary commands.
4. Every tool invocation leaves evidence.
5. Structured output is validated before downstream use.
6. Observed state and intended state remain separate concepts.
7. Retrieved documents keep their source identity.
8. Agent loops have hard iteration, time, and duplicate-call limits.
9. Final claims point back to evidence.
10. MCP makes tools reusable, not automatically safe.
11. Risky actions require explicit human approval.
12. Approval doesn't replace authorization or change planning.
13. Controlled execution requires prechecks and **independent** postchecks.
14. Failed validation stops the workflow.
15. The first write action remains narrow, reversible, and lab-only.
