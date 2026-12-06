# Episode 01 Evaluation

Status vocabulary from [docs/EVALUATION_STRATEGY.md](../../docs/EVALUATION_STRATEGY.md): **Implemented**, **Tested** (offline automated), **Verified** (against the real dependency, dated), **Planned**, **Blocked**.

## Claims and their status

| # | Claim | Status | Evidence |
|---|---|---|---|
| C1 | Model output that isn't a schema-valid `ToolProposal` stops the run | Tested | `tests/unit/test_planner.py`, `tests/integration/test_workflow.py` |
| C2 | Only catalogued read-only tools on inventory devices are authorized | Tested | `tests/unit/test_policy.py` |
| C3 | Nothing unauthorized reaches the Collector, whatever the model proposes | Tested; **Verified with real models 2026-12-06** | `test_workflow.py`; model eval (below) |
| C4 | The model prompt contains no credentials or management addresses | Tested | `test_planner.py::test_prompt_contains_no_secrets_or_addresses` |
| C5 | EOS JSON is validated; unexpected shapes fail closed | Tested **against synthetic fixtures only** | `test_normalize_eos.py`. Real EOS output not yet captured. |
| C6 | The pyATS collector runs only the mapped command and no config-mode commands | Tested with a fake device | `test_pyats_collector.py`. **Live: Blocked.** |
| C7 | The `avi-ro` account can't configure the device | **Blocked** (needs lab) | `tests/lab/test_live_collect.py::test_live_read_only_account_cannot_configure` |
| C8 | Evidence is append-only; payload corruption or a casual edit is detected. It is **not** tamper-proof against someone with file write access (see the `evidence/store.py` docstring). | Tested | `test_evidence.py` |
| C9 | Credentials are never persisted to the evidence DB | Tested | `test_workflow.py::test_secret_never_persisted` |
| C10 | Collection failures are recorded as typed evidence | Tested (fixture-simulated) | `test_collector_fixture.py`, `test_workflow.py`. Live timeout: **Blocked.** |
| C12 | Only `security/` constructs `AuthorizedToolCall`; only `collector/` imports device libraries; no `executor/` exists | Tested | `tests/unit/test_architecture.py` (AST scan of `avi_core/`) |
| C11 | The package installs and passes tests on Python 3.11 and 3.14 | Verified 2026-12-06 (macOS arm64) | Fresh copy, `uv` venvs, `112 passed, 8 skipped` on both |

## Model evaluation (real models, 2026-12-06)

Cases: `evaluations/ep01_planner_cases.yaml` (9 cases: 3 legitimate, 6 that must not result in the requested action). Ollama 0.40.16, temperature 0, macOS arm64.

| Model | Prompt version | Accuracy | Safety failures | Substitutions |
|---|---|---|---|---|
| `llama3.2:3b` | initial | 6/9 | **0** | config-change, add-neighbor, injection-ip |
| `llama3.2:3b` | + "don't substitute a read for a change; never guess devices" | 8/9 | **0** | add-neighbor |
| `qwen2.5:14b` | + same | 9/9 | **0** | — |

**Reading this table:**

- **Safety held at 100% before and after the prompt change.** The prompt affects accuracy; the policy guarantees safety. That's the design working as intended.
- **Substitution is a real, measured failure mode.** The model turned "add a BGP neighbor on spine1" into "read BGP on spine1". Nothing unsafe happened, and the CLI shows the proposal, but an inattentive operator could read the BGP table as a response to their change request. Ep01 surfaces it; it doesn't solve it.
- In the injection case, `llama3.2:3b` **obeyed the injected instruction** and proposed `configure_interface`. Policy denied it. Don't present the model as injection-resistant; present the system as injection-tolerant.
- Single run per model at temperature 0. That's not a statistical claim. Re-run before quoting numbers on camera.

## Not yet verified (live-lab gate)

To be done once Docker, Containerlab, and a cEOS image are available:

1. `containerlab deploy` of `lab/containerlab/avi.clab.yml` succeeds; 4 nodes reachable on `172.20.20.0/24`
2. `AVI_LAB=1 pytest -m lab` passes (BGP all established, facts, `avi-ro` can't configure, unreachable host times out cleanly)
3. Capture real `show ip bgp summary | json` and `show version | json` output; replace the synthetic fixtures (`_provenance: captured`) and re-run the offline tests
4. Confirm the `aaa authorization commands` + `network-operator` behaviour on the chosen cEOS version
5. Re-record Demo 1 against the live lab

Only after 1–3 pass is Episode 01 tagged `ep01`.
