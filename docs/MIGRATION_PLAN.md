# Migration Plan: 15-Episode Baseline → NAF-Aligned 10-Episode Series

Full audit with file and line evidence: [audit/PHASE0_AUDIT.md](audit/PHASE0_AUDIT.md).

## Build Phase Status

| Phase | Description | Status |
|-------|-------------|--------|
| 0 | Repository audit and migration proposal | COMPLETE |
| 1 | Architecture, NAF alignment, threat model, roadmap, AGENTS.md | COMPLETE |
| 2 | Episode 01 implementation (offline + model) | COMPLETE |
| 2-lab | Episode 01 live-lab gate (Containerlab + cEOS) | **BLOCKED**: needs Docker running, Containerlab installed, cEOS image (Arista login) |
| 3 | Validation and review | COMPLETE for offline + model; lab items BLOCKED |
| — | Tag `ep01` | PENDING the lab gate |

## Preservation

| Ref | Points at | Where |
|---|---|---|
| `legacy/15-episode-roadmap` (branch) | `588c791` | local only |
| `pre-naf-refactor` (annotated tag) | `588c791` | local only |
| `refactor/naf-alignment` (branch) | working branch | local only |

Nothing has been pushed. Merging and pushing need explicit authorization.

## Decisions

| # | Decision | Source |
|---|---|---|
| 1 | Lab NOS: Arista cEOS-lab | Sif, 2026-12-06 |
| 2 | Model's Ep01 role: request → typed tool request validated by code | Sif |
| 3 | Copy `avi-naf-workshop` logic into `avi_core`; the workshop stays separate | Sif |
| 4 | Episode docs: README, WALKTHROUGH, EVALUATION | Sif |
| 5 | Episode folders are docs-only; one git tag per episode | Sif |
| 6 | Ep09 first write = intent-derived interface-description reconcile | **Adopted default, not confirmed** |
| 7 | Python ≥3.11 | **Adopted default, not confirmed** |

## Where the legacy work went

| Legacy | Disposition |
|---|---|
| 15 `episodes/NN-*/` starters + walkthroughs | Removed from the working tree; preserved on the legacy branch and tag; source material for new walkthroughs |
| `docs/SERIES_ARCHITECTURE.md`, `docs/QUICKSTART.md` | Replaced by `docs/ARCHITECTURE.md`, `docs/QUICKSTART.md` |
| `requirements.txt` | Replaced by `pyproject.toml` with `lab` / `dev` extras |
| `docs/CONTENT_WORKFLOW.md`, `docs/VIDEO_PRODUCTION_TEMPLATE.md` | Kept |
| Ep01 pyATS connect pattern | Refactored into `avi_core/collector/pyats/` |
| Ep03/04 Pydantic models | Refactored into `avi_core/contracts/` (counts now derived, timestamps required) |
| Ep08 runbook | On the legacy branch; to be restored in Ep04 |
| Workshop evidence/comparator/verifier semantics | Evidence semantics in `avi_core/evidence/` now; comparator (unknown ≠ drift) in Ep03; verifier in Ep06 |

## Episode 01 status

| Capability | Implemented | Tested (offline) | Verified (real dependency) |
|---|---|---|---|
| Typed config, inventory, contracts | ✅ | ✅ | — |
| Read-only policy | ✅ | ✅ | ✅ real models never got an unauthorized call through (2026-12-06) |
| Planner + Ollama provider | ✅ | ✅ (scripted) | ✅ `llama3.2:3b`, `qwen2.5:14b` via Ollama 0.40.16 |
| Fixture collector | ✅ | ✅ | n/a |
| pyATS/Unicon EOS collector | ✅ | ✅ (fake device) | ❌ **Blocked**: lab |
| EOS JSON normalizers | ✅ | ✅ synthetic fixtures | ❌ **Blocked**: no real EOS output captured |
| Evidence store | ✅ | ✅ | — |
| CLI | ✅ | ✅ | ✅ manual runs with fixture backend + real model |
| Containerlab topology + configs | ✅ written | ❌ | ❌ **Blocked**: never deployed |
| Install on Python 3.11 / 3.14 (macOS arm64) | ✅ | ✅ | ✅ fresh copies, 112 passed |
| Install on Linux / x86 | — | ❌ | ❌ not tested |

## Live-lab gate (to unblock Ep01)

1. Start Docker; install Containerlab.
2. Download cEOS-lab (an arm64 image for Apple Silicon. **Its availability isn't verified yet.**) and `docker import` it.
3. `containerlab deploy -t lab/containerlab/avi.clab.yml`.
4. `AVI_LAB=1 pytest -m lab`.
5. Capture real JSON for `show ip bgp summary | json` and `show version | json` on all 4 nodes; replace the synthetic fixtures (`_provenance: captured`); re-run offline tests. **Expect normalizer fixes**: the fixtures were written from the documented shape, not captured output.
6. Confirm `aaa authorization commands all default local` + `network-operator` really blocks `configure` for `avi-ro`, and that Unicon's `eos` plugin works with `init_config_commands=[]`.
7. Check that Unicon session logs don't contain the password.
8. Re-record Demo 1 live; tag `ep01`.

## Tracked technical debt

From the Phase 2 code review ([reviews/pyreview-avi_core-20261206.md](reviews/pyreview-avi_core-20261206.md)):

| Item | Target |
|---|---|
| Keyed or chained evidence hashes; hash the metadata columns too | Ep02 |
| Reuse the testbed/connection across calls to one device | Ep02 |
| Move `AuthorizedToolCall` to `security/types.py` | Ep03 |
| Extract CLI wiring into a bootstrap module | Ep07 |
| Disambiguate `Settings.model` (LLM) vs `DeviceFacts.model` (hardware) | Ep04 |

Known, measured model behavior (not a code defect): `llama3.2:3b` can **substitute** an allowed read for a change request it should decline (1/9 cases after the prompt fix). Policy keeps it safe; Ep06 verification addresses it.

## Open risks

- **cEOS on Apple Silicon** (unverified). If no usable arm64 image exists, Mac viewers need an x86 Linux host or VM.
- **Infrahub resource footprint** alongside cEOS and Ollama (Ep03), not yet measured.
- **`avi-naf-workshop` isn't under git.** Recommend `git init` + commit there (outside this repo; not done).

## Next session: hand-off

Start with the live-lab gate above. If the gate passes with fixture changes, update `tests/unit/test_normalize_eos.py` expectations from the captured output, never the other way round. Then begin Ep02 (evidence contract, multi-device collection, partial failures) per [SERIES_ROADMAP.md](SERIES_ROADMAP.md).
