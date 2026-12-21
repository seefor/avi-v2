# Evidence Integrity

How AVI detects that a stored record has changed, and what it can't detect. Code: `avi_core/evidence/integrity.py`. Tests: `tests/unit/test_evidence_integrity.py`.

## Three different questions

| Question | Answered by | Not answered by it |
|---|---|---|
| **Record integrity:** is this record what AVI wrote? | The hash over the payload and every column | Whether all the records are there |
| **Collection completeness:** is there an outcome for every authorized device? | Comparing the authorized scope, the recorded observations, and the run's manifest | Whether a record is genuine |
| **Tamper resistance:** could someone have forged this? | **Nothing in AVI today** | — |

An unkeyed hash shows that a record agrees with itself. It doesn't show who wrote it.

## Format (version 2)

Observations use the schema `avi.observation/2` and audit events use `avi.audit/2`. Each is stored in `payload_json` as one document:

```json
{"meta": {"...": "every column, plus provenance"}, "payload": {"...": "..."}, "schema": "avi.observation/2"}
```

- **Canonical form:** JSON with sorted keys, separators `,` and `:`, non-ASCII escaped, no NaN or Infinity, UTF-8. `payload_sha256` is the SHA-256 of exactly that text.
- **Columns covered (observations):** `evidence_id`, `run_id`, `device`, `tool`, `status`, `source`, `collected_at`, `recorded_at`, `error_kind`.
- **Provenance covered:** `evidence_kind` (simulated, captured, or live), `command`, `attempted_at`, `avi_version`.
- **Payload covered:** normalized `data` and `raw` device JSON, or the error `message`.
- **Columns covered (audit events):** `event_id`, `run_id`, `kind`, `recorded_at`.

The covered fields must match the table's columns exactly. A column added later without being covered makes every read fail, so it can't go unprotected unnoticed.

## Checks on read

1. The hash matches the stored text.
2. The schema is one AVI supports for that table. Anything else is refused.
3. Every covered value equals its column.
4. For snapshots: the record has full coverage, the evidence kind matches the source, times have a timezone, and the data satisfies its typed contract, including its counts.

`show-run` applies 1–3 and stops with exit code 5 on the first bad record. Snapshots apply all four and accept only `VerifiedObservation`, which only `avi_core/evidence/` can create.

A corrupt byte or a wrong storage type fails check 1 for that record only; the others are still read.

## Episode 01 records

Their hash covered the payload only, and they have no `schema` key.

| Behaviour | |
|---|---|
| Readable with `avi show-run` | Yes, labelled `"integrity": "payload_only"` |
| Used in a snapshot or as a last-known result | **Never** |
| Rewritten, rehashed, or upgraded | **Never**; that would certify metadata nobody can check |
| Migration step | None. The tables are unchanged, and new records are appended to the same file. |

A changed device name on a successful Episode 01 observation is still caught, because its payload contains the name. Changed times and sources aren't. The released `ep01` code can also open a database that contains version 2 records (checked by hand, 2026-12-21); it applies only its own, weaker checks.

## What isn't detected

| Case | Why |
|---|---|
| A record edited **and** its hash recomputed | No key is involved. Pinned by `test_known_limit_edit_plus_recomputed_hash_is_not_detected`. |
| A whole run deleted, or the database replaced or rolled back | Nothing outside the file remembers it |
| An observation deleted from an `ask` or `observe` run | Only snapshot runs have a manifest |
| A run's `mode`, `started_at`, or `request` edited | The `runs` row isn't hashed. No snapshot decision uses it. |
| An older record hidden from the last-known lookup by editing its device, tool, or status | The lookup selects by column, so it can miss the edited row. Reading that row directly does detect the edit. |

## Why not signatures or a hash chain?

A key would sit in the same user account as the database, and anyone who can rewrite the file can rebuild a chain. Neither adds real protection until something outside this account checks the evidence. Revisit this in Episode 08, when approval records make forgery worthwhile.
