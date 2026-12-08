# Migration Plan: 15-Episode Baseline → NAF-Aligned 10-Episode Series

Full audit with file and line evidence: [audit/PHASE0_AUDIT.md](audit/PHASE0_AUDIT.md).

## Build Phase Status

| Phase | Description | Status |
|-------|-------------|--------|
| 0 | Repository audit and migration proposal | COMPLETE |
| 1 | Architecture, NAF alignment, threat model, roadmap, AGENTS.md | COMPLETE |
| 2 | Episode 01 implementation (offline + model) | COMPLETE |
| 2-fix | Review corrections: request classification, evidence semantics, expanded evals, portability, CI, lab acceptance checklist | COMPLETE (pending architectural review) |
| 2-lab | Episode 01 live-lab gate ([LIVE_LAB_ACCEPTANCE.md](LIVE_LAB_ACCEPTANCE.md)) | **NOT STARTED**: needs a Linux lab host (see [LAB_SETUP.md](LAB_SETUP.md)) and a cEOS image |
| 3 | Validation and review | COMPLETE for offline + model; lab items pending |
| — | Tag `ep01`, merge, push | **ON HOLD** until architectural review and live-lab validation |

## Preservation

| Ref | Points at | Where |
|---|---|---|
| `legacy/15-episode-roadmap` (branch) | `588c791` | local only |
| `pre-naf-refactor` (annotated tag) | `588c791` | local only |
| `refactor/naf-alignment` (branch) | working branch | local only |

Nothing has been pushed. Merging and pushing need explicit authorization.

## Decisions

All approved in architectural review, 2026-12-06.

| # | Decision |
|---|---|
| 1 | Python 3.11 minimum; **3.12 recommended development baseline** (validated: clean install incl. `lab` extra and offline tests pass on 3.12, macOS arm64) |
| 2 | Four-node Arista cEOS spine-leaf Containerlab topology |
| 3 | Collector: pyATS (Unicon transport; EOS JSON + Pydantic, no Genie) |
| 4 | Intent: OpsMill Infrahub (Ep03) |
| 5 | Executor: Nornir (Ep09) |
| 6 | Observability: SQLite (initial) |
| 7 | Model provider: Ollama (initial), behind a provider-independent interface |
| 8 | Ten-episode curriculum |
| 9 | Episode 09 first controlled write: interface-description reconciliation against Infrahub |
| 10 | Model's Ep01 role: classify the request and propose one typed read; code decides |
| 11 | `avi-naf-workshop` stays a separate project; AVI copies its logic. **Don't initialize or modify that repository.** |
| 12 | Episode docs: README, WALKTHROUGH, EVALUATION; episode folders are docs-only; one git tag per episode |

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

| Capability | Implemented | Tested (offline) | Verified (real dependency) | Planned / Blocked |
|---|---|---|---|---|
| Typed config, inventory, contracts | ✅ | ✅ | — | |
| Request classification + deterministic screen + grounding | ✅ | ✅ | ✅ real models, 2026-12-06 (see EVALUATION.md) | Sophisticated intent verification: Ep06 |
| Read-only policy (only allow-gate) | ✅ | ✅ | ✅ 0 unauthorized collections across all real-model runs | |
| Planner + Ollama provider | ✅ | ✅ (scripted) | ✅ `llama3.2:3b`, `qwen2.5:14b`, Ollama 0.40.16 | |
| Redaction | ✅ | ✅ | ✅ live: 0 password occurrences in evidence DB or Unicon logs, 2026-12-08 | Unicon session logs: private dir (0700/0600), manual retention |
| Fixture collector | ✅ | ✅ | n/a | |
| pyATS/Unicon EOS collector | ✅ | ✅ (fake device) | ✅ cEOS-lab 4.32.0F, 2026-12-08 (lab suite 7/7) | |
| EOS JSON normalizers | ✅ | ✅ synthetic + captured fixtures | ✅ 8 captured cEOS responses, 2026-12-08; no shape differences | |
| Evidence store (append-only semantics, outcome, failure handling) | ✅ | ✅ | ✅ live runs incl. unreachable and wrong-password, 2026-12-08 | Hash chain / HMAC / WORM: future |
| CLI | ✅ | ✅ | ✅ manual runs, fixture backend + real model | |
| Containerlab topology + configs + `avi-readonly` role | ✅ | ✅ static (`test_lab_configs.py`, models observed EOS matching) | ✅ Containerlab 0.75.0 + cEOS 4.32.0F, OrbStack arm64 VM, 2026-12-08; device denies config | x86 Linux / remote host: not run |
| Install, Python 3.11 / 3.12 (+lab extra) / 3.13 / 3.14 | ✅ | ✅ | ✅ macOS arm64, clean installs, 2026-12-06; Linux arm64 (Debian 13, Py 3.13.5, lab extra), 2026-12-08 | Linux x86: CI (not yet run) |
| GitHub Actions CI | ✅ written | YAML parses | ❌ **never run** (branch not pushed); `actionlint` not run | Runs on first push |

## Live-lab gate (to unblock Ep01)

**Superseded by [LIVE_LAB_ACCEPTANCE.md](LIVE_LAB_ACCEPTANCE.md)** (13 steps, with pass criteria). The short version is kept below for history.


1. Start Docker; install Containerlab.
2. Download cEOS-lab (an arm64 image for Apple Silicon. **Its availability isn't verified yet.**) and `docker import` it.
3. `containerlab deploy -t lab/containerlab/avi.clab.yml`.
4. `AVI_LAB=1 pytest -m lab`.
5. Capture real JSON for `show ip bgp summary | json` and `show version | json` on all 4 nodes; replace the synthetic fixtures (`_provenance: captured`); re-run offline tests. **Expect normalizer fixes**: the fixtures were written from the documented shape, not captured output.
6. Confirm `aaa authorization commands all default local` + the custom `avi-readonly` role really denies `configure` for `avi-ro`, and that Unicon's `eos` plugin works with `init_config_commands=[]`.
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

Possible future evidence enhancements (deliberately **not** in Ep01): hash chains, keyed (HMAC) hashes, external immutable/WORM storage.

## Open risks

- **cEOS on Apple Silicon** (unverified). If no usable arm64 image exists, Mac viewers need an x86 Linux host or VM.
- **Infrahub resource footprint** alongside cEOS and Ollama (Ep03), not yet measured.
- **ARM64 cEOS-lab is officially unconfirmed.** Apple Silicon users run the x86-64 image under Rosetta inside an arm64 Linux VM (documented by Containerlab as working, with a performance penalty), or use an x86 or remote Linux host. See [LAB_SETUP.md](LAB_SETUP.md).
- **Device-side role behaviour** is verified only statically until step 7 of the acceptance checklist.

## Next session: hand-off

Start with the live-lab gate above. If the gate passes with fixture changes, update `tests/unit/test_normalize_eos.py` expectations from the captured output, never the other way round. Then begin Ep02 (evidence contract, multi-device collection, partial failures) per [SERIES_ROADMAP.md](SERIES_ROADMAP.md).
