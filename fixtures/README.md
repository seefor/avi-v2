# Fixtures

Recorded device output for offline tests and demos. Two categories, kept separate on purpose.

| Directory | `_provenance` | Purpose | Source |
|---|---|---|---|
| `eos/synthetic/` | `synthetic` | Controlled baselines, edge cases, and failure testing | Hand-written from the documented EOS JSON shape and this lab's addressing |
| `eos/captured/` | `captured` | Prove the parsers handle **real** cEOS output | `lab/scripts/capture_fixtures.py` against the live lab, sanitized |

**Current state:** `eos/captured/` holds 8 sanitized responses (4 devices × 2 tools) captured from cEOS-lab 4.32.0F on 2026-12-08 (see [docs/LIVE_LAB_ACCEPTANCE.md](../docs/LIVE_LAB_ACCEPTANCE.md)). Parsers are tested against both sets.

## Required fields

Every fixture file is a JSON object with:

| Field | Meaning |
|---|---|
| `_provenance` | `synthetic` or `captured`. Shown in AVI's `source` so fixture data never passes as live. |
| `_collected_at` | ISO-8601 with timezone. The fixture's own time, never "now". |
| `_command` | The EOS command the output came from |
| `_eos_version` | EOS version, captured or assumed (synthetic files say "assumed") |
| `output` | The device JSON, exactly as the parser receives it |

Captured files also carry `_source` (collector backend) and `_sanitized: true`.

## Rules

- **Never overwrite synthetic fixtures with captures.** They test different things.
- **Sanitize before committing.** The capture script replaces serial numbers and MAC addresses with documentation-range placeholders. Review each file anyway.
- **Never commit** credentials, running configurations, or output from any network other than this lab.
- **When a capture differs from the synthetic shape,** fix the parser and record the difference in `docs/LIVE_LAB_ACCEPTANCE.md` ("Parser differences found"). Don't edit the capture to match the parser.
