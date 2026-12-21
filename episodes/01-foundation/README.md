# Episode 01: Building a Trustworthy AI Network Engineer from Scratch

**NAF alignment:** primary network capability in the **Collector**; the first slice of **Orchestration** (screen → model → grounding → policy → record); **Presentation** (CLI); basic **Observability** (evidence store).
**Tag:** `ep01`, **not yet created**: waiting on architectural review and the live-lab gate ([LIVE_LAB_ACCEPTANCE.md](../../docs/LIVE_LAB_ACCEPTANCE.md)).

## 1. The operational problem

An engineer asks, "What's the BGP state on leaf1?" Answering means logging in, running a show command, and reading the output. An AI agent can do that, but the obvious way to build one is to hand a model SSH access and let it type. That gives a probabilistic text generator the keys to the network, and it will sometimes answer the question you didn't ask.

## 2. The engineering principle

**The model is not the application.** The model proposes; the application decides. Episode 01 makes six things visibly separate:

| # | Concern | Who | Can it allow an action? |
|---|---|---|---|
| 1 | **Model reasoning:** classify the request, propose one read | LLM | No |
| 2 | **Tool request:** a typed `ToolProposal`, never a command string | Contract | No |
| 3 | **Deterministic authorization:** change-language screen, grounding, policy | Code | Only the policy can allow |
| 4 | **Network collection:** a fixed `show … \| json` as a read-only account | Collector | n/a |
| 5 | **Evidence recording:** every step, one terminal outcome | Evidence store | n/a |
| 6 | **Operator-facing result:** status, the deciding layer, the data | CLI | No |

## 3. Relationship to the book

The book (Ch 6, *Designing Tools and Agentic Workflows*) teaches tool definitions and tool calling; Appendix A provides a tool-contract template. AVI's `bgp_summary` contract follows that shape (`device`, `total_peers`, `established_peers`, `neighbors`, and an `allowed` + `reason` refusal). This episode adds the enforcement around the tool call. Chapter titles are verified against the companion repo, not the manuscript ([BOOK_ALIGNMENT.md](../../docs/BOOK_ALIGNMENT.md)).

## 4. NAF alignment

| Block | This episode |
|---|---|
| Collector | `PyatsCollector`: read-only, fixed commands, typed output. **The episode's network capability.** |
| Orchestration | Foundational only: screen, planner, grounding, policy, a fixed non-looping workflow. Becomes the harness in Ep05. |
| Observability | Basic: append-only SQLite evidence |
| Presentation | `avi` CLI. It renders results and enforces nothing. |
| Intent | Not yet. `lab/inventory.yaml` stands in for inventory. |
| Executor | **Doesn't exist.** A test fails if an `executor/` package appears. |

## 5. Architectural decisions

| Decision | Why |
|---|---|
| The model returns a classification + at most one `ToolProposal`, never a command | A proposal can be validated against a closed set; a command string can't |
| Classification is **advice**: it can refuse or ask, never allow | A `read_only` label from a model must not grant anything |
| A deterministic screen refuses change language **before** the model sees it | Observed failure: `llama3.2:3b` answered "add a BGP neighbor" with a BGP read. Mixed read/write requests run nothing. |
| Grounding: the proposed device and topic must be named in the request | Stops guessed devices ("the device at 172.20.20.21") and unrelated tools; AVI asks instead |
| `ReadOnlyPolicy` is the only path to an `AuthorizedToolCall` | One allow-gate, independent of model, prompt, and UI (`test_architecture.py`) |
| EOS `\| json` + Pydantic, not Genie | Genie has no EOS parsers; schema validation fails closed on surprises |
| Device account `avi-ro` with a custom allowlist role | The built-in `network-operator` role permits `configure`; ours permits only the two Ep01 commands |
| Credentials redacted before the model and before storage | Operators paste things they shouldn't |
| One terminal `outcome` per run; unrecorded results withheld | Evidence before conclusions, including when the evidence store fails |

## 6. Implementation

```text
avi ask "..." → Redactor → Screen ─(change)→ refused_state_change
                            │
                            ▼
                     Planner (LLM) → ToolProposal {request_class, tool?, device?}   UNTRUSTED
                            │  state_changing → refused · ambiguous → needs_clarification · unsupported
                            ▼  read_only
                     Grounding ─(not named)→ needs_clarification
                            ▼
                     ReadOnlyPolicy ─(deny)→ rejected          ← the only "allow"
                            ▼
                     Collector (pyATS/Unicon, avi-ro) → BgpSummary / DeviceFacts
                            ▼
                     EvidenceStore: screen · proposal · grounding · decision · observation · outcome
```

Key files: `avi_core/orchestration/screening.py`, `planner.py`, `workflow.py`; `avi_core/security/policy.py`, `redaction.py`; `avi_core/collector/pyats/collector.py`, `eos.py`; `avi_core/evidence/store.py`; `lab/containerlab/configs/*.cfg`.

## 7–8. Demonstrations

See [WALKTHROUGH.md](WALKTHROUGH.md). Each demo is labelled **[offline]**, **[real model]**, or **[live lab]**. They're never mixed silently.

## 9. Security boundaries

| Boundary | Control |
|---|---|
| Operator → AVI | Redaction; change-language screen; request delimited as data |
| Model → application | Strict schema; classification can only refuse or ask; grounding; then policy |
| Application → device | Catalogued tool → fixed command; inventory device only; timeout |
| On the device | `avi-ro` + `avi-readonly` allowlist role (**static check only until the lab gate**) |
| Secrets | `SecretStr`, Collector only, redacted from errors, prompts, and evidence |
| Evidence | Append-only inside SQLite (`UPDATE`/`DELETE`/`REPLACE` abort), sha256 per payload. **Not** tamper-proof against someone with file access. |

Full detail: [THREAT_MODEL.md](../../docs/THREAT_MODEL.md).

## 10. Evaluation

See [EVALUATION.md](EVALUATION.md): deterministic security tests (what the code guarantees) are kept separate from real-model evaluations (how a given model behaves).

## 11. What AVI still can't do

- Change anything. There is no write path.
- Look at more than one device per request, or report partial failures across devices (Ep02).
- Keep history or notice that state changed (Ep02).
- Know what the network *should* look like (Ep03).
- Explain *why* a peer is down (Ep06).
- Understand intent in general. The screen and grounding are deliberately simple heuristics: they refuse some harmless requests ("the *set* of peers") and can't catch every change phrased without change verbs. The policy is what keeps that safe. Sophisticated intent and claim verification are Ep06.
- Prove its evidence wasn't tampered with by someone who controls the file.
- Claim more than one live platform. It's verified against cEOS-lab 4.32.0F in one lab setup (2026-12-08); see the accepted limitations in [EVALUATION.md](EVALUATION.md).

## 12. Next episode

Episode 02 asks: *if AVI looks at four devices and one doesn't answer, what does "the BGP state" mean?* It expands the evidence contract, adds bounded multi-device collection and partial-failure reporting, and starts keeping state over time.
