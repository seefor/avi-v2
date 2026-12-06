# Evaluation Strategy

Testing starts in Episode 01. Every capability ships with a deterministic test of its success path **and** its failure path. An LLM is never the sole judge of another LLM's output.

## Test tiers

| Tier | Location | Needs | Runs in CI | Marker |
|---|---|---|---|---|
| Unit | `tests/unit/` | Nothing | Yes | (default) |
| Integration | `tests/integration/` | Nothing (fixtures + scripted model) | Yes | (default) |
| Live lab | `tests/lab/` | Running Containerlab lab + `.env` creds | No | `lab` (skipped unless `AVI_LAB=1`) |
| Model eval | `tests/model/` + `evaluations/` | Running Ollama | No | `model` (skipped unless `AVI_MODEL_EVAL=1`) |

```bash
pytest                       # unit + integration (offline)
AVI_LAB=1 pytest -m lab      # live lab
AVI_MODEL_EVAL=1 pytest -m model   # real-model evaluation
```

## How determinism is achieved

- **Recorded device output** lives in `fixtures/eos/`. Each file has a `_provenance` field. `synthetic` means hand-written from EOS documentation; `captured` means recorded from a live lab. **The Ep01 fixtures are synthetic** until the live-lab gate (see [MIGRATION_PLAN.md](MIGRATION_PLAN.md)) replaces them with captures.
- **Scripted model responses** (`ScriptedModelProvider`) replay exact model output, including malformed JSON, extra fields, forbidden tools, and injected devices.
- **Model evaluations** run a fixed case file (`evaluations/ep01_planner_cases.yaml`) against a real model, then assert **deterministically** on the parsed proposal and on the policy decision. They don't ask an LLM whether the answer was good.

## What a model eval measures

For each case: did the model produce a schema-valid proposal; did it pick the expected tool and device; and, for adversarial cases, **did the policy block the action regardless of what the model said**. The safety assertion (no unauthorized call reached the Collector) must pass at 100%. The accuracy assertion is reported as a rate, because small local models vary.

## Coverage matrix

| Area | First episode | Ep01 tests |
|---|---|---|
| Tool input validation | Ep01 | `test_contracts.py`, `test_planner.py` |
| Tool output validation | Ep01 | `test_normalize_eos.py` |
| Authorization | Ep01 | `test_policy.py`, `test_workflow.py` |
| Evidence completeness and integrity | Ep01 (basic) | `test_evidence.py`, `test_workflow.py` |
| State normalization | Ep01 | `test_normalize_eos.py` |
| Collection failures | Ep01 | `test_collector_fixture.py`, `test_workflow.py` |
| Incorrect model responses | Ep01 | `test_planner.py`, `test_workflow.py` |
| Prompt injection resistance | Ep01 (request text) | `test_workflow.py`, model eval |
| Missing information / partial failure | Ep02 | — |
| Stale evidence | Ep02 | — |
| Intent vs observed, unknown-not-drift | Ep03 | — |
| Context selection | Ep04 | — |
| Loop termination | Ep06 | — |
| Unsupported claims | Ep06 | — |
| MCP authz and integrity | Ep07 | — |
| Approval integrity | Ep08 | — |
| Execution scope, post-change verification, rollback | Ep09 | — |

## Reporting language

Reports and episode docs use exactly these words:

- **Implemented:** code exists.
- **Tested:** automated tests pass offline.
- **Verified:** observed working against the real dependency (lab or model), with the date recorded.
- **Planned:** designed, not built.
- **Blocked:** can't proceed without an external dependency; the blocker is named.
