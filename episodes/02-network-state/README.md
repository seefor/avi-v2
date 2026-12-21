# Episode 02: Stop Feeding Raw CLI Output to AI Agents

**NAF alignment:** **Collector** (several devices) and **Observability** (state rebuilt from verified evidence). Orchestration gains one deterministic workflow.
**Status:** implemented and tested offline. **Not verified in the live lab, not tagged, not released.** See the [live-lab gate](EVALUATION.md#live-lab-gate).

## 1. The operational problem

You ask four devices for their BGP state. One doesn't answer, one returns something odd, and one answer is ten minutes old. The usual script prints three tables and moves on, and the usual agent pastes them into a prompt and says "BGP looks healthy."

Neither one said what it *doesn't* know. If AVI looks at four devices and one doesn't answer, what does "the BGP state" mean?

## 2. The engineering principle

**State what you know, what you don't, and how old it is, before anyone reasons about it.** A model can't recover a gap the application hid from it.

## 3. NAF alignment

| Block | This episode |
|---|---|
| Collector | Same collector and the same two commands, now for several devices |
| Observability | New `observability/state.py`: rebuilds a snapshot from stored evidence |
| Orchestration | New `orchestration/snapshot.py`: limits → authorize all → collect in order → record |
| Presentation | `avi snapshot`, `avi show-snapshot` |
| Intent, Executor | Unchanged: not yet, and doesn't exist |

## 4. Architectural decisions

| Decision | Why |
|---|---|
| Separate commands with **no model**; `avi ask` stays single-device | Nothing here needs judgement. A model would add a way to be wrong. |
| Authorize **every** device before collecting any | An unknown device means the request is wrong. Running the "good half" hides that. |
| An unreachable device is a **result**, not a refusal | The request was fine; the network wasn't. The other devices' answers still count. |
| One device at a time, at most 8 | Easy to follow, bounded, and enough for this lab. Concurrency hasn't been tested with pyATS here, so it isn't claimed. |
| Outcome, freshness, and coverage are separate | "It answered" and "the answer is current" are different facts |
| The snapshot shown is read back from storage | AVI can't show something its evidence doesn't support |
| The hash covers metadata as well as data | In Episode 01, an edited device name or timestamp could go unnoticed |
| Episode 01 records are labelled, never upgraded | Rehashing old records would certify metadata nobody can check |

## 5. Three questions people mix up

| Question | Answered by |
|---|---|
| Is this record what AVI wrote? | **Record integrity:** a hash over the data and its metadata |
| Did we hear from everyone? | **Collection completeness:** scope = decisions = records = manifest |
| Could someone have forged it? | **Not answered.** Anyone who can rewrite the file can recompute the hashes. |

Details and known gaps: [EVIDENCE_INTEGRITY.md](../../docs/EVIDENCE_INTEGRITY.md).

## 6. Implementation

| File | What to look at |
|---|---|
| `avi_core/orchestration/snapshot.py` | `_authorize`: every decision happens before the first connection |
| `avi_core/evidence/integrity.py` | `open_record`: the checks on every read |
| `avi_core/observability/state.py` | `_reconcile`: what happens when records and scope disagree |
| `avi_core/contracts/state.py` | `NetworkSnapshot.clean`: the only "nothing needs attention" |
| `fixtures/eos/scenarios/ep02-mixed/` | One healthy, one stale, one malformed, one unreachable device |

## 7. What AVI still can't do

- Change anything. There is still no write path.
- Say whether the network is *right*. It reports what devices said, not what they should say (Ep03).
- Explain why a device didn't answer (Ep06).
- Keep a history or notice that state changed. It can show the last known result for a device that failed, and nothing more.
- Collect from devices in parallel, or stop a hang inside the device library.
- Detect that a whole run was deleted, or that evidence was rewritten together with its hashes.
- Claim live multi-device results. That needs the [live-lab gate](EVALUATION.md#live-lab-gate).

## 8. Next episode

Now AVI can say what the network *is*, with its gaps showing. Episode 03 asks what it *should be*, and why "unknown" must never be reported as drift.
