# Episode 02 Evaluation

Status vocabulary ([docs/EVALUATION_STRATEGY.md](../../docs/EVALUATION_STRATEGY.md)): **Implemented**, **Tested** (offline, automated), **Verified** (against the real dependency, dated), **Planned**, **Blocked**.

Everything here is **Tested** with simulated devices. **Nothing multi-device is Verified yet.** No model is involved, so there is no model evaluation.

## Acceptance criteria

Test files: `SNAP` = `tests/integration/test_snapshot.py`, `INT` = `tests/unit/test_evidence_integrity.py`, `HARD` = `tests/integration/test_snapshot_hardening.py` and `test_output_and_redaction_edges.py`, `ARCH` = `tests/unit/test_architecture.py`.

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Existing Episode 01 behaviour still works | Tested | Every `ep01` test still passes. Operator messages no longer say "Episode 01"; nothing else about `ask` or `observe` results changed. |
| 2 | Every authorized requested device has an explicit outcome | Tested | SNAP: mixed scenario, `test_one_failure_never_discards_other_results`, `test_interrupted_run_is_never_complete` |
| 3 | An unauthorized request collects nothing | Tested | SNAP: `test_any_denied_device_means_zero_collection` |
| 4 | Healthy, unreachable, malformed, stale, and integrity-invalid evidence are distinguished | Tested | SNAP: `test_mixed_scenario_distinguishes_every_outcome`, `test_edited_metadata_invalidates_and_names_the_device` |
| 5 | A partial result is never shown as complete success | Tested | SNAP: partial, failed, interrupted, and CLI exit-code tests |
| 6 | Request bounds and timeouts are enforced | Tested with a fake device library; **live timing open** | HARD: settings reach the CLI and collector. SNAP: `test_device_limit_is_enforced_before_anything_runs`, `test_timeout_reaches_the_device_library_and_later_devices_still_run`. Real elapsed time is **not** verified. |
| 7 | Changes to protected metadata are detected | Tested | INT: every column in the tables, every provenance field, one at a time |
| 8 | A missing observation can't produce a complete snapshot | Tested | SNAP: deleted observation, scope, manifest, and observation plus manifest |
| 9 | Legacy records are readable but never verified | Tested against a database written by the released `ep01` code | INT: `test_ep01_*` |
| 10 | No model for multi-device collection | Tested | ARCH: `test_snapshot_collection_cannot_reach_a_model`; the CLI tests run with no model available |
| 11 | No write path | Tested | ARCH: `test_no_executor_exists_before_episode_09`; the command list is unchanged from `ep01` |
| 12 | Offline exercises work from a clean checkout without Containerlab | Tested | See [Reproduce](#reproduce-offline) |
| 13 | Live behaviour claimed only with dated lab evidence | Met: **no live claim is made** | [Live-lab gate](#live-lab-gate) |
| 14 | Existing and new deterministic tests pass | Tested | See [Reproduce](#reproduce-offline) |
| 15 | Docs, threat model, and architecture match the code and its limits | Reviewed | THREAT_MODEL T9, T10, T16–T22; ARCHITECTURE; EVIDENCE_INTEGRITY |

Controls were also checked by removing them one at a time in a scratch copy (60 removals): each makes at least one test fail.

An independent review on 2026-12-21 found nine defects, including one device's odd data aborting the whole run, and a corrupt byte not being reported as an integrity failure. All are fixed, with regressions in `test_snapshot_hardening.py`. A tenth was found while preparing the live gate: Unicon wraps a command timeout in `SubCommandFailure`, which AVI reported as `unexpected` instead of `timeout` (`test_wrapped_command_timeout_is_a_timeout`).

## Review record

| Review | Code reviewed | Result |
|---|---|---|
| First independent review, 2026-12-21 | before `d296567` | Nine defects; fixed in `d296567` |
| Targeted review of those fixes, 2026-12-21 | `d812f8e` | All nine reproduced on the parent, confirmed fixed, and each has a regression test that fails when the fix is reverted. Seven smaller gaps in the same classes; fixed in `d7463ef` |
| Command timeout reported as `unexpected`, found while writing the live gate | `40cf307` | Fixed in `2f73867` |

The fixes in `2f73867` and `d7463ef` have regression tests and removal checks, but no separate independent review.

**One failure never loses another device's evidence, and partial is never complete.** The targeted reviewer's randomized test ran on `d7463ef` (Linux x86-64, Python 3.12, 2026-12-21). Each run used 2 to 8 devices with a mix of success, failures, exceptions, hostile data, and wrong-device answers. About 60% then had rows deleted or edited without recomputed hashes.

| Seed | Runs | Violations |
|---|---|---|
| 20261221 | 704 | 0 |
| 5 | 722 | 0 |
| 77 | 716 | 0 |

The same script finds violations in the code before the first fixes. It simulates devices, so the [live gate](#live-lab-gate) still has to confirm this on real ones.

## Reproduce offline

```bash
git clone https://github.com/seefor/avi-v2.git && cd avi-v2
git checkout episode-02-network-state      # until an ep02 tag exists
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
pytest                                     # expected: 418 passed, 11 skipped
```

Then follow the demos in [WALKTHROUGH.md](WALKTHROUGH.md).

## Live-lab gate

**Status: open.** Until it passes and the record is committed, nothing multi-device is Verified and Episode 02 isn't released.

On the lab host, with the lab up ([QUICKSTART.md](../../docs/QUICKSTART.md), level 3) and `.env` set to `AVI_COLLECTOR_BACKEND=pyats`:

```bash
pip install -e '.[dev,lab]'
python lab/scripts/ep02_acceptance.py        # add --docker "sudo docker" if you need sudo
```

It takes about 10 minutes. It creates real failures by pausing the lab's own containers, always unpauses them, and never changes device configuration. The record it writes in `.lab/` has the commit, versions, commands, actual output, and elapsed times.

| Step | What it proves | Criteria |
|---|---|---|
| 1. Every device answers | Complete, live, fresh, 8 of 8 peers; `device_facts` too | 2, 4, 13 |
| 2. One unknown device | Rejected with no observations | 3 |
| 3. leaf2 silent before connecting, limits of 5 s and 15 s | Partial; the other three stay stored and verified; actual seconds per device | 4, 5, 6 |
| 4. leaf2 hangs after login, while the command runs | Same, for the command limit; the outcome is `timeout` | 4, 5, 6 |
| 5. No device answers | Failed, never complete; the whole run stays bounded | 5, 6 |
| 6. Test suites | Offline and lab tests pass on the lab host | 14 |

After each failure step, the lab has to return to a complete snapshot with 8 of 8 peers.

**The timing bound is two limits plus 30 s per device:** one limit to connect, one for the command, and an allowance for login and Unicon's disconnect wait (10 s by default in unicon 26.11). The allowance is an estimate until this gate runs. If a device exceeds it, that's a finding to look into, not a number to raise.

## Known limitations

- Timeouts are enforced by Unicon, not AVI. A hang inside the library isn't cut short.
- Edited records with recomputed hashes, deleted runs, and a replaced database aren't detected ([EVIDENCE_INTEGRITY.md](../../docs/EVIDENCE_INTEGRITY.md#what-isnt-detected)).
- The last-known lookup reads every earlier successful record for a device and tool. That's fine for a lab; it hasn't been measured on a large database.
- The mixed scenario is hand-written. Real devices fail in more ways than four.
