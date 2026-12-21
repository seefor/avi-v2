# Episode 02 Evaluation

Status vocabulary ([docs/EVALUATION_STRATEGY.md](../../docs/EVALUATION_STRATEGY.md)): **Implemented**, **Tested** (offline, automated), **Verified** (against the real dependency, dated), **Planned**, **Blocked**.

Everything here is **Tested** with simulated devices. **Nothing multi-device is Verified yet.** No model is involved, so there is no model evaluation.

## Acceptance criteria

Test files: `SNAP` = `tests/integration/test_snapshot.py`, `INT` = `tests/unit/test_evidence_integrity.py`, `HARD` = `tests/integration/test_snapshot_hardening.py`, `ARCH` = `tests/unit/test_architecture.py`.

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Existing Episode 01 behaviour still works | Tested | Every `ep01` test still passes. Operator messages no longer say "Episode 01"; nothing else about `ask` or `observe` results changed. |
| 2 | Every authorized requested device has an explicit outcome | Tested | SNAP: mixed scenario, `test_one_failure_never_discards_other_results`, `test_interrupted_run_is_never_complete` |
| 3 | An unauthorized request collects nothing | Tested | SNAP: `test_any_denied_device_means_zero_collection` |
| 4 | Healthy, unreachable, malformed, stale, and integrity-invalid evidence are distinguished | Tested | SNAP: `test_mixed_scenario_distinguishes_every_outcome`, `test_edited_metadata_invalidates_and_names_the_device` |
| 5 | A partial result is never shown as complete success | Tested | SNAP: partial, failed, interrupted, and CLI exit-code tests |
| 6 | Request bounds and timeouts are enforced | Tested with a fake device library | HARD: settings reach the CLI and collector. SNAP: `test_device_limit_is_enforced_before_anything_runs`, `test_timeout_reaches_the_device_library_and_later_devices_still_run`. Real elapsed time is **not** verified. |
| 7 | Changes to protected metadata are detected | Tested | INT: every column in the tables, every provenance field, one at a time |
| 8 | A missing observation can't produce a complete snapshot | Tested | SNAP: deleted observation, scope, manifest, and observation plus manifest |
| 9 | Legacy records are readable but never verified | Tested against a database written by the released `ep01` code | INT: `test_ep01_*` |
| 10 | No model for multi-device collection | Tested | ARCH: `test_snapshot_collection_cannot_reach_a_model`; the CLI tests run with no model available |
| 11 | No write path | Tested | ARCH: `test_no_executor_exists_before_episode_09`; the command list is unchanged from `ep01` |
| 12 | Offline exercises work from a clean checkout without Containerlab | Tested | See [Reproduce](#reproduce-offline) |
| 13 | Live behaviour claimed only with dated lab evidence | Met: **no live claim is made** | [Live-lab gate](#live-lab-gate) |
| 14 | Existing and new deterministic tests pass | Tested | See [Reproduce](#reproduce-offline) |
| 15 | Docs, threat model, and architecture match the code and its limits | Reviewed | THREAT_MODEL T9, T10, T16–T22; ARCHITECTURE; EVIDENCE_INTEGRITY |

Controls were also checked by removing them one at a time in a scratch copy (45 removals): each makes at least one test fail.

An independent review on 2026-12-21 found nine defects, including one device's odd data aborting the whole run, and a corrupt byte not being reported as an integrity failure. All are fixed, with regressions in `test_snapshot_hardening.py`.

## Reproduce offline

```bash
git clone https://github.com/seefor/avi-v2.git && cd avi-v2
git checkout episode-02-network-state      # until an ep02 tag exists
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
pytest                                     # expected: 380 passed, 10 skipped
```

Then follow the demos in [WALKTHROUGH.md](WALKTHROUGH.md).

## Live-lab gate

**Status: open.** Needs a host with the cEOS lab running ([QUICKSTART.md](../../docs/QUICKSTART.md), level 3). Until every step has dated output, Episode 02 isn't released.

```bash
AVI_LAB=1 pytest -m lab -v -s              # includes tests/lab/test_live_snapshot.py
avi snapshot --tool bgp_summary --all
avi snapshot --tool device_facts --all
docker pause clab-avi-leaf2                # one device stops answering
time avi snapshot --tool bgp_summary --all
docker unpause clab-avi-leaf2
```

- [ ] Lab tests pass; the elapsed time printed by the ghost-device test is recorded: ______
- [ ] All four devices: `complete`, `evidence: live`, 8/8 peers, exit 0
- [ ] `device_facts` for all four: exit 0
- [ ] One device paused: `partial`, exit 8, the other three present, and leaf2's outcome recorded: ______
- [ ] Wall-clock time with one device paused, with `AVI_COLLECTOR_TIMEOUT_S=15`: ______
- [ ] No device reports `invalid_time` (host clock is sane)
- [ ] Commit SHA, date, and cEOS version recorded

Pausing leaf2 drops its BGP sessions after the hold timer, so the spines may show 1/2 peers. That's correct.

## Known limitations

- Timeouts are enforced by Unicon, not AVI. A hang inside the library isn't cut short.
- Edited records with recomputed hashes, deleted runs, and a replaced database aren't detected ([EVIDENCE_INTEGRITY.md](../../docs/EVIDENCE_INTEGRITY.md#what-isnt-detected)).
- The last-known lookup reads every earlier successful record for a device and tool. That's fine for a lab; it hasn't been measured on a large database.
- The mixed scenario is hand-written. Real devices fail in more ways than four.
