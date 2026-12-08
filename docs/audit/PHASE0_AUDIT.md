# Phase 0 — Repository Audit and Migration Proposal

**Date:** 2026-12-06 · **Branch:** `refactor/naf-alignment` · **Baseline:** `pre-naf-refactor` (tag on `588c791`)
**Status:** For architectural review. No implementation changes have been made.

Evidence labels used below: **[verified]** = checked in this session against the file, a command, or a primary source. **[inferred]** = my judgment, not proven. **[unverified]** = an assumption that still needs a check.

---

## 0. Preservation actions taken

| Action | Result |
|---|---|
| Working tree | Clean on `main`, no stashes, in sync with `origin/main` [verified] |
| Remote branches | `main`, `docs/avi-v2-teaching-system` (same tip as `main`, 0 unique commits) [verified] |
| Remote tags | None [verified] |
| Created `legacy/15-episode-roadmap` | Local branch at `588c791` |
| Created `pre-naf-refactor` | Annotated local tag at `588c791` |
| Created `refactor/naf-alignment` | Local working branch, checked out |
| Pushed anything | **No.** All three refs are local only. |

---

## 1. What exists today

### 1.1 Shape

| Metric | Value |
|---|---|
| Python | 747 lines across 15 standalone scripts [verified] |
| Markdown | 8,214 lines (about 11× the code) [verified] |
| `avi_core/` | `__init__.py` (3 lines) + README. No implementation. [verified] |
| Tests | **None.** `pytest` is in `requirements.txt`, but there are no test files. [verified] |
| Packaging | `requirements.txt` only, unpinned, no `pyproject.toml` [verified] |
| Lab | **None.** No Containerlab topology. Ep01 points at a Cisco DevNet sandbox IP (`10.10.20.66`, needs a VPN reservation). [verified] |
| LLM integration | **None.** No `.py` file calls Ollama or any model. [verified] |
| Shared code | None. No episode imports another or `avi_core`. [verified] |

The README says "The complete 15-episode foundation is now scaffolded". That is accurate only for the *docs*. In code, AVI is 15 disconnected demos, 14 of them on hard-coded dicts, and none of them involves a model.

### 1.2 Per-episode findings

| Ep | File | What it does | Defects (file:line) | Class |
|---|---|---|---|---|
| 01 | `episodes/01-tools/avi_pilot_01_tools.py` | Real pyATS connect + `execute()` of an allowlisted show command | Returns raw CLI (`:42-47`); testbed path is relative to the current directory (`:9,22`); the device is gated only by testbed membership (`:29`); no evidence record; the DevNet target isn't reproducible | **REFACTOR** → Collector |
| 02 | `02-evidence/avi_pilot_02_evidence.py` | Appends JSONL evidence | New `run_id` per event, so a run can't be correlated (`:19`); tool name hard-coded `"demo_status"` (`:40,45`); file in the current directory; no integrity | **REPLACE** (workshop `EvidenceStore` is better) |
| 03 | `03-state/avi_pilot_03_state.py` | Pydantic `InterfaceState` | Status fields are free `str`; `observed_at` defaults to *now* when missing (`:30`), which fabricates freshness and violates evidence-before-conclusions | **REFACTOR** → contracts |
| 04 | `04-structure/avi_pilot_04_structure.py` | `BGPSummary` with a cross-field validator | Good pattern. `ip: str` is unvalidated; there's no check that `total_peers == len(neighbors)` | **KEEP** pattern → contracts |
| 05 | `05-scale/avi_pilot_05_scale.py` | ThreadPool + rollup | `KeyError` on an unknown device (`:16`) and on an unknown status (`:31`); `future.result()` exceptions abort the whole batch (`:27`), the opposite of partial-failure handling | **REFACTOR** (Ep2) |
| 06 | `06-context/avi_pilot_06_context.py` | Filters by device, age, and sensitivity | Naive vs aware datetime raises `TypeError` (`:14-15`) | **REFACTOR** (Ep4) |
| 07 | `07-intent/avi_pilot_07_intent.py` | Intent vs observed compare | Default source `"netbox"` (`:18`) conflicts with the Infrahub decision; one scalar field only | **REPLACE** (workshop comparator) |
| 08 | `08-rag/avi_pilot_08_rag.py` + `knowledge/` | Keyword-overlap retrieval | Whole document text returned with no untrusted-content marking (`:29`); relative to the current directory | **ARCHIVE** code, keep the runbook (Ep4) |
| 09 | `09-harness/avi_pilot_09_harness.py` | Tool registry + block | Routing is `if "bgp" in request` (`:28`); there's no model in the "harness"; no argument validation | **REFACTOR** (Ep5) |
| 10 | `10-loops/avi_pilot_10_loops.py` | Bounded loop, duplicate detection | Scripted sequence, no hypotheses; the limits are sound | **KEEP** limits → Ep6 |
| 11 | `11-verification/avi_pilot_11_verification.py` | Claim verification | **Checks only that an evidence *kind* is present, not its value** (`:9-11`). The claim "interface reachability" is "supported" even if the interface evidence says `up`. This is a correctness flaw in the core teaching point. | **REPLACE** (workshop verifier checks values) |
| 12 | `12-mcp/mcp_server.py` | FastMCP with 2 tools | Returns hard-coded data; no authentication or authorization; device allowlist duplicated | **ARCHIVE** → Ep7 |
| 13 | `13-human-approval/avi_pilot_13_approval.py` | Approval record | `approve()` approves unconditionally (`:22`); approval is **not bound to a plan hash**, only target+action (`:37`); approver identity unverified | **REPLACE** (Ep8) |
| 14 | `14-change-planning/avi_pilot_14_change_plan.py` | `ChangePlan` model | `approval_ref` is required *inside* the plan (`:13`), which inverts the order (approval must bind to a finished plan); `proposed_commands: list[str]` is **free-form CLI** (`:14`), which the spec forbids | **REPLACE** (Ep8) |
| 15 | `15-controlled-action/avi_pilot_15_controlled_action.py` | Simulated write + rollback | Preflight ignores expiry, action, and plan identity (`:19-25`); **the postcheck reads back the dict it just wrote** (`:34`), so it isn't independent verification; module-global mutable state | **REPLACE** (Ep9); keep the simulator *idea* |

### 1.3 Documentation inconsistencies

- `docs/QUICKSTART.md:17-25` gives native Windows PowerShell setup. pyATS doesn't support native Windows (WSL only) [inferred from pyATS platform support; verify].
- Each episode has **two walkthroughs**, a long `docs/Walkthrough.md` (e.g. 746 lines for Ep01) and a short `docs/episode-NN-walkthrough.md` (30 lines). The README names only the short one.
- `README.md` "Relationship to the Book" is generic. It correctly names **no chapter numbers**, so nothing has been fabricated yet.
- `docs/SERIES_ARCHITECTURE.md` names NetBox as the intent source and has no NAF mapping.

### 1.4 Dependencies

`requirements.txt`: `pyats>=24.0 requests pydantic>=2.7 PyYAML pytest rich mcp>=1.0`. All are lower bounds only, and `mcp` and `rich` are installed for every episode.
- **pyATS 26.10 / Genie / Unicon install and import on Python 3.14, macOS arm64** [verified in a scratch venv]. Earlier Python versions and Linux x86 are not yet tested.

### 1.5 An asset outside this repo: `~/projects/avi-naf-workshop`

This matters more than anything in `avi-v2/episodes/`.

- 314 lines, already decomposed along NAF lines: `collector.py`, `intent.py`, `evidence.py` (SQLite), `comparator.py`, `agent.py` (bounded investigator), `policy.py`, `verifier.py`, `cli.py`.
- **6 unit tests pass offline** [verified]: drift, healthy, ambiguous (refuses an unsupported claim), duplicate stop, blocked tool, iteration limit.
- Three fixture scenarios (healthy/degraded/ambiguous), a 4-node spine/leaf intent seed (`infrahub/topology.json`), and an Infrahub GraphQL adapter skeleton that honestly marks `revision_verified=False`.
- The comparator gets one key semantic right: **missing observation → `unknown`, never `drift`**. The verifier checks values, not just presence.
- Weaknesses: untyped (`dataclass` models are unused), hard-coded to `leaf2/Ethernet3`, Mock'it emulation (Netmiko) instead of a real NOS, no model.
- ⚠️ **It is not under git** [verified]. That's one `rm -rf` from being lost. Recommend `git init` + commit there before anything else, whatever we decide here.

---

## 2. Classification summary

| Item | Class | Destination |
|---|---|---|
| Series identity, "earning the right", 15 series rules (`README.md:111-127`) | KEEP | README, DESIGN_PRINCIPLES |
| Episode teaching rhythm (`README.md:151-163`), `docs/VIDEO_PRODUCTION_TEMPLATE.md`, `docs/CONTENT_WORKFLOW.md` | KEEP | `docs/` |
| Long walkthroughs (`episodes/*/docs/Walkthrough.md`) | ARCHIVE | remain on `legacy/15-episode-roadmap`; mine for the new 10 episodes |
| Short walkthroughs, Teaching-Notes, Troubleshooting | ARCHIVE | same |
| Ep01 pyATS connect pattern | REFACTOR | `avi_core/collector/pyats/` |
| Ep03/04 Pydantic models | REFACTOR | `avi_core/contracts/` |
| Ep02, 07, 11 | REPLACE | workshop equivalents, typed |
| Ep05, 06, 09, 10 | REFACTOR later | their designated episode |
| Ep08 runbook markdown | KEEP (data) | `lab/scenarios/knowledge/` at Ep4 |
| Ep08 code, Ep12, 13, 14, 15 | ARCHIVE now, REPLACE in their episode | — |
| `avi-naf-workshop/avi/*` evidence, comparator, verifier, policy, fixtures | KEEP semantics, REFACTOR to typed | `avi_core/*` across Ep1–3 |
| Ep01 DevNet testbed | REPLACE | Containerlab lab |

Archiving means: the files leave `main`'s tree on the working branch, and stay reachable through the legacy branch and tag. Nothing is deleted from history.

---

## 3. What needs to change

1. **One package, not 15 scripts.** `avi_core/` becomes the application. `episodes/NN/` become **docs-only** folders. Per-episode reproducibility comes from **git tags** (`ep01`, `ep02`, …), not from code copies. That is the only way to satisfy both "one evolving application" and "each episode independently reproducible".
2. **A real, local, reproducible lab** replaces the DevNet sandbox.
3. **Tests from day one**, with recorded device output and mocked model responses so CI needs neither a lab nor Ollama.
4. **An actual model in the loop**, behind a provider interface, with narrow and validated responsibilities.
5. **`pyproject.toml`** with pinned extras (`[lab]`, `[mcp]`, `[dev]`) so Ep01 doesn't install MCP.
6. **Fix the semantic defects** listed above (presence-only verification, fabricated timestamps, approval not bound to the plan, postcheck that isn't independent) as the corresponding capability is rebuilt, not by patching archived code.

---

## 4. Weaknesses in the proposed specification

### W1. pyATS vs a free, reproducible lab NOS (the biggest decision)

[verified] Genie ships parsers for `iosxe, iosxr, nxos, junos, sros, …` and has **no parsers for Arista EOS, Nokia SR Linux, or FRR**. Unicon *does* have an `eos` connection plugin; it has none for SR Linux or FRR.

The images Genie parses well (Cisco IOL, XRd, Cat8000v) are **x86-only and need a Cisco account or license**. That breaks "don't assume proprietary images" and fails on Apple Silicon [inferred from vendor packaging; verify current XRd/IOL arm64 status].

So with any freely obtainable image, "pyATS Collector" means **Unicon as transport + the device's native JSON output + our own Pydantic normalizers**. Genie is unused.

That is fine, and arguably better for Ep02 ("stop feeding raw CLI"). It does raise the question of why pyATS over Scrapli or Netmiko. My answer is that it's acceptable: it keeps continuity with the existing Ep01, and the Collector interface makes it swappable. Be explicit in the docs that Genie parsing isn't used.

**Recommendation: Arista cEOS-lab.** It is free, but download needs an Arista account and the image can't be redistributed. Unicon has an `eos` plugin, `| json` gives structured output, Nornir support is mature (Netmiko/NAPALM/Scrapli), and the **book's companion repo already names Containerlab + cEOS** as its optional live lab [verified in book repo README].
[unverified] cEOS arm64 image availability and the minimum version for Apple Silicon.
The fallback is Nokia SR Linux: a public image, but no Unicon plugin, so we'd lose the pyATS story.

### W2. Episode 01 is overloaded

Containerlab, pyATS, Ollama, model abstraction, tool contracts, threat model, tests, and evidence recording is too much for one video and one session. More important: **what does the model *do* in Ep01?** "Deterministic first" argues that inspecting a BGP neighbor needs no LLM.

**Recommendation:** in Ep01 the model does exactly one thing. It translates a natural-language request into a typed `ToolRequest` (tool + device), which code validates against the allowlist before anything runs. It can also summarize the evidence afterward, labelled as a summary. The failure demos then show the point: an invalid device or an unsupported operation proposed by the model is rejected **by code**.

### W3. Infrahub cost on a workstation

Infrahub's Compose stack (graph DB, cache, message queue, task workers) running beside Containerlab and Ollama is a significant RAM load [unverified; measure it]. The workshop README already lists the Infrahub schema as **unvalidated**.

**Recommendation:** in Ep03 the Intent adapter ships with a tested fixture backend plus a live Infrahub backend that is gated and documented. Freeze the Infrahub version and record the Compose hash, as the workshop already planned.

### W4. NAF says the Executor's input comes from intent

[verified] NAF: Executor "task input SHOULD come from the intended state or be derived from it through data originating from the Observability component."

This shapes Ep08 and Ep09. The first change should be **"reconcile one attribute to Infrahub intent"** (for example, an interface description that differs from intent), not a plan the model writes. The model proposes *which* drift to reconcile and justifies it. The change content is derived from intent in code. That eliminates free-form commands by construction and is the strongest NAF-aligned answer to "the model never supplies device commands".

### W5. Drift detection belongs to Observability, not Orchestration

[verified] NAF puts the "discrepancies between actual state and intended state" events in Observability, and says Orchestration "doesn't directly interact with the network infrastructure". The spec's Ep03 should place the comparator in `avi_core/observability/`, with Orchestration consuming its events. This is a module-boundary decision to make now.

### W6. Episode 04 (Context + RAG) and Episode 07 (MCP + auth) are each two episodes

- **Ep04:** keep RAG minimal (lexical over a handful of runbooks, no vector DB). Spend the episode on untrusted-content handling and freshness.
- **Ep07:** MCP stdio has no authentication; HTTP-transport OAuth is a large topic. Recommend stdio + **in-process authorization (the same policy engine as the harness)** + audit, and document HTTP auth as future work. Otherwise Ep07 becomes an OAuth episode.

### W7. The documentation burden

The spec requires six docs per episode (60 files) on top of the existing 8k lines of markdown. A docs-to-code ratio of 11:1 is already the main maintenance risk.

**Recommendation:** for each episode, one `README.md` (problem, principle, NAF, decisions, security boundary, what AVI still can't do) + `WALKTHROUGH.md` (recording script and demo) + `EVALUATION.md`, with exercises folded into the README. If you want all six, I'll do it, but I advise against it.

### W8. Book alignment

[verified] The companion repo (`~/book/Building-AI-Agents-for-Network-Operations/README.md`) lists **Ch 1–9 + Appendix A** with titles. BOOK_ALIGNMENT.md can cite those titles, with the source marked as "companion repo README, not the manuscript". If you want the mapping checked against the manuscript itself, I need its location. I found `~/Downloads/Outline_AI Agents for Network Operations.docx`, but an outline isn't the final text.

---

## 5. Assumptions requiring verification

| # | Assumption | How to verify |
|---|---|---|
| A1 | cEOS-lab has a usable arm64 image | Arista download portal (you need to log in) |
| A2 | Containerlab runs on this Mac (Docker daemon is **currently not running**) | Start Docker/OrbStack; `containerlab version` (it's **not installed**) |
| A3 | Unicon `eos` plugin + `show ... \| json` works against cEOS | Ep01 spike |
| A4 | Infrahub RAM/CPU fits alongside the lab and Ollama | Measure in an Ep03 spike |
| A5 | A local Ollama model does reliable structured tool selection | Eval with recorded prompts. Installed: `llama3.2:3b`, `qwen2.5:14b`, `qwen3.6`, `gemma4`, `deepseek-r1:8b` [verified] |
| A6 | pyATS works on Linux x86 / Python 3.11–3.13 | CI matrix |
| A7 | Viewers on Windows use WSL2 | Doc decision |
| A8 | The approval-to-plan binding hash is stable across serialization | Canonical JSON + test (Ep08) |

---

## 6. What Episode 01 actually requires

**In scope (minimum):**
- `pyproject.toml` (Python ≥3.11, pinned extras), `.env.example`, `AGENTS.md`
- `lab/containerlab/avi.clab.yml`: **3 cEOS nodes**, triangle eBGP (redundant paths), startup configs committed
- `avi_core/config.py`: typed settings (pydantic-settings or plain Pydantic + env); credentials loaded from env, never passed to the model
- `avi_core/contracts/`: `ToolRequest`, `BgpNeighbor`, `BgpSummary`, `Observation` (with `evidence_id`, `collected_at`, `source`, `device`)
- `avi_core/collector/pyats/`: read-only; a **fixed map from tool name to command** (the model never sends a command string); device allowlist from inventory; timeout; per-device error → typed failure
- `avi_core/evidence/`: append-only SQLite with `run_id`, used from Ep01 (basic; Ep02 expands it)
- `avi_core/orchestration/models/`: a `ModelProvider` protocol + `OllamaProvider` + `FakeProvider` (scripted, for tests)
- `avi_core/presentation/cli.py`: `avi ask "..."`, `avi observe --device r1 --tool bgp_summary`
- `docs/THREAT_MODEL.md` (written **before** the code)
- Tests: contract validation, allowlist rejection, an unknown device, an unsupported tool, a model proposing an invalid request, a collector timeout (recorded fixtures), plus one `@pytest.mark.lab` live test
- `episodes/01-foundation/` docs

**Out of scope for Ep01:** Infrahub, Nornir, MCP, multi-device concurrency, RAG, loops, any write path. In particular **no Executor code at all**, not even simulated (the simulated Executor arrives in Ep08/09).

---

## 7. Proposed implementation sequence

| Phase | Scope | Session |
|---|---|---|
| **0** | This audit | done |
| **1a** | Archive the legacy episode folders on the working branch; root README; AGENTS.md; NAF_ALIGNMENT; DESIGN_PRINCIPLES | 1 |
| **1b** | ARCHITECTURE (module boundaries incl. W4/W5); THREAT_MODEL; EVALUATION_STRATEGY; SERIES_ROADMAP (10 eps); BOOK_ALIGNMENT; MIGRATION_PLAN (this doc, condensed) | same or next |
| **2a** | Lab spike: Containerlab + cEOS on this Mac, Unicon `eos` + JSON. **Go/no-go gate for W1.** | needs you: Arista login, Docker running |
| **2b** | Package skeleton, config, contracts, evidence store, collector + recorded fixtures, tests (offline-green first) | 1 |
| **2c** | Model provider + CLI + failure demos; live lab test | 1 |
| **2d** | Episode 01 docs; QUICKSTART; tag `ep01` (local) | 1 |
| **3** | Full test run, fresh-clone install check, implementation report with Implemented / Tested / Verified / Planned / Blocked | 1 |

Phase 2a is the only step I can't complete alone. It needs the cEOS image and a running Docker daemon.

---

## 8. Decisions (resolved 2026-12-06)

| # | Decision | Outcome | Source |
|---|---|---|---|
| 1 | Lab NOS | **Arista cEOS-lab** | Sif |
| 2 | Model's role in Ep01 | **Translate an operator request into a typed tool request that code validates.** No model-written summary in Ep01. | Sif |
| 3 | Workshop code | **Copy its logic into `avi_core`**; `avi-naf-workshop` stays a separate project | Sif |
| 4 | Episode doc set | **3 files**: README, WALKTHROUGH, EVALUATION | Sif |
| 5 | Episode folders | **Docs only**; a git tag per episode for reproducibility | Sif |
| 6 | Ep09 first write | Intent-derived interface-description reconcile | Adopted default; not explicitly confirmed |
| 7 | Python floor | 3.11 | Adopted default; not explicitly confirmed |
