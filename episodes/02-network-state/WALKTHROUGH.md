# Episode 02 Walkthrough: Recording Script

> **Draft.** Demos 1–6 are real output from the offline backend, captured 2026-12-21. The live segment can't be recorded until the [live-lab gate](EVALUATION.md#live-lab-gate) passes.

## YouTube package

| | |
|---|---|
| Title | **Stop Feeding Raw CLI Output to AI Agents** |
| Alternates | *Four Devices. One Didn't Answer. Your Agent Won't Tell You.* · *"BGP Looks Healthy" Is Not a Status* |
| Thumbnail | `status: partial` over a four-row device table. Text: **1 OF 4 IS USABLE** |
| Target runtime | 20–25 minutes |

**Trust question:** When one device doesn't answer, does your agent know what it doesn't know?

Core promise: by the end, viewers have multi-device collection that accounts for every device, says how old each answer is, and notices when its own records have been changed.

## Setup

```bash
git clone https://github.com/seefor/avi-v2.git && cd avi-v2
git checkout episode-02-network-state      # replace with ep02 once it's released
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
pytest                                     # 418 passed, 11 skipped
```

No lab and no model are needed. Every demo below is **[offline]**: say "this is recorded data" on camera.

| Open on screen | Explain |
|---|---|
| `avi_core/orchestration/snapshot.py` | `_authorize` finishes before the first `_collect_one` |
| `avi_core/contracts/state.py` | `DeviceOutcome`: eight ways a device can turn out, not two |
| `avi_core/observability/state.py` | `_reconcile`: scope, results, and manifest have to agree |
| `avi_core/evidence/integrity.py` | `open_record`: what gets checked on every read |

## Segment plan

| Time | Segment | Show |
|---|---|---|
| 0:00 | Cold open: "BGP looks healthy" | Demo 2 |
| 1:00 | The trust question | — |
| 2:00 | Why raw CLI fails here | An agent can't see the device that isn't in the paste |
| 4:00 | The good case | Demo 1 |
| 6:30 | One request, four different answers | Demo 2 again, slowly |
| 10:00 | One bad name stops everything | Demo 3 |
| 12:00 | Old isn't wrong, but it isn't current | Demo 4 |
| 14:00 | Someone edits the evidence | Demo 5 |
| 17:30 | Episode 01's records | Demo 6 |
| 19:30 | What the hash doesn't prove | [EVIDENCE_INTEGRITY.md](../../docs/EVIDENCE_INTEGRITY.md) table |
| 21:00 | Live lab | After the gate passes |
| 23:00 | What AVI still can't do, homework, next | README §7 |

## Demo 1: every device answers

```text
$ avi snapshot --tool bgp_summary --all --as-of 2026-12-06T00:01:00+00:00
run:      run-e175ecbc374a
status:   complete
tool:     bgp_summary
coverage: 4 of 4 devices answered; 4 usable (valid and at most 300s old)
as of:    2026-12-06T00:01:00+00:00
evidence: simulated
          ⚠ recorded fixture data, NOT live device observations

  device    outcome            freshness     age         evidence          data
  leaf1     ok                 fresh         60s         evd-40574f50ec4d  2/2 peers established
  leaf2     ok                 fresh         60s         evd-59e729a76803  2/2 peers established
  spine1    ok                 fresh         60s         evd-26313d044b96  2/2 peers established
  spine2    ok                 fresh         60s         evd-15cdc1d35cd7  2/2 peers established

BGP peers established: 8/8 on 4 of 4 devices
$ echo $?
0
```

*"Four asked, four answered, all current. That first line matters more than the table."*

`--as-of` is there because recordings have old timestamps. It judges age as if it were that moment, prints that moment, and is refused for live evidence.

## Demo 2: one request, four different answers

```text
$ export AVI_FIXTURES_DIR=fixtures/eos/scenarios/ep02-mixed
$ avi snapshot --tool bgp_summary --all --as-of 2026-12-06T00:10:00+00:00
run:      run-2786c72e91ff
status:   partial
tool:     bgp_summary
coverage: 2 of 4 devices answered; 1 usable (valid and at most 300s old)
as of:    2026-12-06T00:10:00+00:00
evidence: simulated
          ⚠ recorded fixture data, NOT live device observations

  device    outcome            freshness     age         evidence          data
  leaf1     ok                 fresh         30s         evd-90961bdd029a  2/2 peers established
  leaf2     unreachable        -             -           evd-4a7a69074302  simulated unreachable (fixture)
            last known, NOT from this run: evd-59e729a76803, stale, 600s old
  spine1    malformed          -             -           evd-9e976baf225a  unexpected EOS output shape: TypeError: vrfs.default.peers is str, expected an object
            last known, NOT from this run: evd-26313d044b96, stale, 600s old
  spine2    ok                 stale         600s        evd-f2815fedfa66  2/2 peers established

BGP peers established: 2/2 on 1 of 4 devices
$ echo $?
8
```

Take it one row at a time. **leaf1** is fine. **spine2** answered, but the answer is ten minutes old. **spine1** answered with something that isn't valid BGP data. **leaf2** didn't answer, so AVI shows what it last knew, and says it isn't from this run.

*"The total says 2/2 peers. It also says on 1 of 4 devices. Leave off the second half and you've told someone the network is fine."*

## Demo 3: one bad name stops everything

```text
$ avi snapshot --tool bgp_summary --devices leaf1,leaf9
run:      run-dd9800aa8920
status:   rejected
result:   nothing was collected: device 'leaf9' is not in the lab inventory
$ echo $?
2
```

*"leaf1 is a perfectly good device. It still wasn't contacted. A wrong name means the request is wrong, and I'd rather hear that than get half an answer."*

Compare it with demo 2: an **unknown** device rejects the request, and an **unreachable** one is a result.

## Demo 4: old isn't current

```text
$ unset AVI_FIXTURES_DIR
$ avi snapshot --tool bgp_summary --all          # no --as-of; output shortened
status:   complete
coverage: 4 of 4 devices answered; 0 usable (valid and at most 300s old)
BGP peers established: 0/0 on 0 of 4 devices
$ echo $?
8
```

*"Every device answered. Every answer is valid. It's still exit code 8, because none of it is current."*

## Demo 5: someone edits the evidence

Take the run from demo 1, and change one timestamp behind AVI's back:

```python
import sqlite3
db = sqlite3.connect("data/evidence.db")   # your AVI_EVIDENCE_DB
db.execute("DROP TRIGGER observations_no_update")
db.execute("UPDATE observations SET collected_at = '2026-12-06T00:00:59+00:00' WHERE run_id = 'run-e175ecbc374a' AND device = 'leaf2'")
db.commit()
```

```text
$ avi show-snapshot run-e175ecbc374a --as-of 2026-12-06T00:01:00+00:00
run:      run-e175ecbc374a
status:   invalid
tool:     bgp_summary
coverage: 3 of 4 devices answered; 0 usable (valid and at most 300s old)
as of:    2026-12-06T00:01:00+00:00
evidence: simulated
          ⚠ recorded fixture data, NOT live device observations

  device    outcome            freshness     age         evidence          data
  leaf1     ok                 fresh         60s         evd-40574f50ec4d  2/2 peers established
  leaf2     integrity_invalid  -             -           -                 evd-59e729a76803: metadata doesn't match the sealed record: collected_at
  spine1    ok                 fresh         60s         evd-26313d044b96  2/2 peers established
  spine2    ok                 fresh         60s         evd-15cdc1d35cd7  2/2 peers established

Totals withheld: this run's evidence can't be trusted.
$ echo $?
5
```

*"One field changed, and AVI names the device and the field. It doesn't average it in. It doesn't give me a total at all."*

Say the limit out loud: *"If I'd recomputed the hash too, and the manifest, this would have passed. It catches accidents and careless edits. It doesn't stop someone who owns the file."*

## Demo 6: evidence from Episode 01

```text
$ cp tests/data/ep01_evidence.db /tmp/ep01.db && export AVI_EVIDENCE_DB=/tmp/ep01.db
$ avi show-run run-7ab4264e8363 | grep integrity
      "integrity": "payload_only",
      "integrity": "payload_only",
      "integrity": "payload_only",
```

*"Last episode's records still open. But they're labelled `payload_only`, because back then the hash didn't cover the device name or the time. I'm not going to re-stamp them and pretend it did."*

## Homework

All of these work offline.

1. Run demo 2, then `avi show-snapshot` on the same run without `--as-of`. What changed, and why?
2. Set `AVI_MAX_DEVICES_PER_RUN=3` and snapshot all four devices. Was anything collected? Prove it with `avi show-run`.
3. Copy the mixed scenario and change `_simulated_error` to `auth`. Then try it in a file whose `_provenance` is `captured`. Why does AVI refuse?
4. Repeat demo 5, but delete an observation instead of editing it. How does AVI know that something is missing?
5. In a scratch clone, make `_status` in `observability/state.py` always return `complete`. Which tests fail?

## Next flight

What AVI gained: a picture with the gaps drawn in. Next: that's what the network *is*. What is it *supposed* to be?

## Recording checklist

- [ ] Live-lab gate passed, or the live segment cut
- [ ] Clean clone; `pytest` passes on the recording machine
- [ ] "Recorded data" said and shown for every offline demo
- [ ] Every total shown together with its "on N of M devices"
- [ ] Integrity limits said on camera
- [ ] Demos re-run; run IDs on screen match the ones spoken
