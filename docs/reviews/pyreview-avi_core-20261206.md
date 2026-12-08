# Python Code Review: avi_core/ (Episode 01)

**Date:** 2026-12-06
**Scope:** `avi_core/` (27 files) + `tests/`
**Reviewed by:** 5 specialist agents (Security-Ops, Correctness, Architecture, Performance, Readability) + coordinator
**Static analysis grounding:** radon, bandit, ruff (all available)

## Summary (before remediation)

| Agent | Critical | Warning | Suggestion |
|---|---|---|---|
| Security-Ops | 0 | 3 | 5 |
| Correctness | 3 | 5 | 4 |
| Architecture | 0 | 0 | 6 |
| Performance | 0 | 2 | 2 |
| Readability | 1 (grouped, 16 symbols) | 4 | 5 |

After deduplication the most important finding was raised independently by Correctness and Security-Ops: **fail-closed gaps**. Non-dict JSON shapes raised `AttributeError`, which escaped the typed `CollectionError` and left a run with no outcome record.

## Applied (PATCH)

| Finding | Fix | Regression test |
|---|---|---|
| EOS normalizer: list/non-dict `vrfs`, `peers`, `peer` escaped as AttributeError | `_object()` shape checks; AttributeError/RecursionError mapped to `parse` | `test_review_regressions.py::test_malformed_eos_shapes_are_parse_errors` |
| ASN accepted `True`, floats | `_asn()` accepts int or digit string only | same |
| Fixture root list → AttributeError; int timestamp accepted; OSError untyped | dict check, string timestamp, OSError → `unexpected` | `test_fixture_*` |
| Fixture builds a path from `call.device` and relied on policy alone | re-validate the device name against the inventory pattern | `test_fixture_rejects_path_like_device_names` |
| pyATS loader outside the try; loader errors could leak the password unredacted | loader inside the try; redact literal, repr and JSON forms | `test_loader_errors_are_typed_and_redacted` |
| `disconnect()` failure could mask the result | guarded `_disconnect()` | `test_disconnect_failure_does_not_mask_result` |
| Unanticipated exceptions left runs without a terminal record | `unexpected_error` audit event, then re-raise | `test_unexpected_collector_error_leaves_terminal_audit_record` |
| Ollama: `file://` accepted (B310), userinfo leaked into errors, unbounded read, non-str content, UnicodeDecodeError/HTTPException uncaught | `_endpoint()` http(s)-only, no userinfo; 1 MB cap; type check; broader except | `test_ollama_url_must_be_plain_http` |
| Whitespace-only `tool`/`device`/`reason` accepted | `str_strip_whitespace` + `min_length=1` | `test_whitespace_only_fields_are_invalid` |
| Inventory: list root / non-mapping / `name` key crashed with TypeError | explicit ValueError with path | `test_malformed_inventory_raises_value_error` |
| CLI: tracebacks for config, inventory, IntegrityError, sqlite errors; store never closed | mapped exit codes (1, 5); `EvidenceStore` context manager | `test_cli.py` |
| `EXIT_CODES` could drift from `RunStatus` | `dict[RunStatus, int]` + test | `test_exit_codes_cover_every_run_status` |
| Terminal escape injection via model/device text (CWE-150) | `_safe()` strips C0/C1 controls | `test_control_characters_from_untrusted_text_are_neutralised` |
| No index on `run_id`; N+1 in `run_records`; positional row slicing | indexes; one query per table; `sqlite3.Row` with static SQL | existing evidence tests |
| "Only policy creates AuthorizedToolCall" was convention only, and the docs overclaimed it | AST architecture test; docs corrected | `test_architecture.py` |
| Evidence docstring/threat model overstated tamper detection | wording corrected; accepted risk stated | — |
| Lab test asserted `pytest.raises(Exception)` (B017) | asserts Unicon `SubCommandFailure` | (lab, gated) |
| Missing docstrings on public contracts; `device_cfg` misleading to network engineers; one-letter names in CLI | docstrings; `inventory_device`/`pyats_device`; descriptive names | — |

## Tracked (not fixed; see docs/MIGRATION_PLAN.md)

| Item | Why deferred | When |
|---|---|---|
| Keyed or chained evidence hashes; hash the metadata columns too | Needs key management; the threat model accepts the local-attacker risk for Ep01 | Ep02 (evidence contract) |
| Per-call testbed load + SSH connect | Irrelevant for one device per request | Ep02 (multi-device) |
| Commit per insert | Defensible durability for audit records | Revisit if Ep02 shows latency |
| Move `AuthorizedToolCall` to `security/types.py` so collectors don't depend on inventory | Inventory is replaced anyway | Ep03 |
| Move CLI wiring to a bootstrap module | Only one front end today | Ep07 (MCP) |
| `Settings.model` vs `DeviceFacts.model` naming | Renaming the env var churns docs; disambiguated with docstrings | Revisit at Ep04 |
| Unicon session logs: verify the password prompt is masked | Needs a live lab | Lab gate |

## After remediation

| Check | Result |
|---|---|
| pytest (offline) | 112 passed, 8 skipped (Python 3.14 and 3.11) |
| ruff (E,F,B,S,UP,SIM,PL) | clean; 3 annotated false positives with reasons |
| bandit -ll | clean; 1 annotated (B310, scheme validated) |
| radon | average CC A (2.60); no block at rank C or worse |
| Model eval (`llama3.2:3b`) | safety failures 0; accuracy 8/9 (unchanged) |
