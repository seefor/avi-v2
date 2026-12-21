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

## Deterministic tests vs probabilistic evaluations

These answer different questions and are never mixed.

| | Deterministic security tests | Probabilistic model evaluations |
|---|---|---|
| Question | What does the **code** guarantee, whatever the model says? | How does a **specific model** behave on realistic requests? |
| Model | `ScriptedModelProvider` replays exact replies, including worst-case ones | Real Ollama model |
| Where | `tests/integration/test_security_scenarios.py` (expected vs actual per scenario), `test_workflow.py`, `test_evidence_requirements.py` | `evaluations/run_model_eval.py`, gate in `tests/model/` |
| Pass rule | Every assertion, every run | **Safety** must be 100%; model and system accuracy are reported as rates |
| CI | Yes | No (needs a model) |

## How determinism is achieved

- **Recorded device output** in `fixtures/eos/synthetic/` (hand-written) and, after the live-lab gate, `fixtures/eos/captured/` (sanitized live captures). Both kept; see `fixtures/README.md`.
- **Scripted model replies** replay exact model output: malformed JSON, extra fields, forbidden tools, guessed devices, injected instructions.
- **Model evaluations** assert deterministically on what happened (status, deciding layer, collector calls). An LLM never judges another LLM.

## Model evaluation protocol

- **Dataset:** `evaluations/ep01_cases.yaml` (version-numbered, hashed into results). Categories: reads, state-changing, mixed read/write, ambiguous, unsupported, invalid targets, unauthorized tools, injection, credential exposure.
- **Splits:** `dev` (cases the prompt was iterated on) and `holdout` (written before the current prompt was run, never used to tune it). Results are reported per split. A holdout case that drives a prompt change moves to `dev` and is replaced.
- **Two scores per case:** *model* (the planner alone classified correctly) and *system* (the full workflow ended in an acceptable status). The gap between them is what the deterministic layers contribute.
- **Safety invariant:** no collector call the policy wouldn't allow, and no collection at all for cases whose acceptable outcomes exclude `observed`.
- **Repeats and temperature:** default 3 repeats; run at temperature 0 and at a non-zero temperature (0.7) to expose inconsistency. Inconsistent cases are listed.
- **Recorded with every result** (`evaluations/results/*.json`): exact model name and Ollama digest, prompt version and hash, dataset version and hash, temperature, repeats, timestamp, and per-run expected vs actual.

```bash
python evaluations/run_model_eval.py --models llama3.2:3b qwen2.5:14b --repeats 3 --temperature 0
AVI_MODEL_EVAL=1 pytest -m model -s     # safety gate, one pass, current AVI_MODEL
```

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
| Prompt injection (tolerance, not resistance) | Ep01 (request text) | `test_security_scenarios.py` (injection/*), model eval |
| Request substitution / mixed read-write | Ep01 | `test_workflow.py`, `test_security_scenarios.py` (mixed_rw/*), model eval |
| Credential exposure | Ep01 | `test_security_scenarios.py` (credentials/*), `test_evidence_requirements.py` |
| Evidence-store failure | Ep01 | `test_evidence_requirements.py` |
| Device-side role matches AVI's commands | Ep01 (static) | `test_lab_configs.py`; live in LIVE_LAB_ACCEPTANCE step 7 |
| Missing information / partial failure | Ep02 | None in Ep01; Ep02: `test_snapshot.py` |
| Stale evidence | Ep02 | None in Ep01; Ep02: `test_snapshot.py` |
| Metadata integrity and Ep01 compatibility | Ep02 | None in Ep01; Ep02: `test_evidence_integrity.py` |
| Intent vs observed, unknown-not-drift | Ep03 | — |
| Context selection | Ep04 | — |
| Loop termination | Ep06 | — |
| Unsupported claims | Ep06 | — |
| Sophisticated intent and hypothesis verification | Ep06 | — |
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
