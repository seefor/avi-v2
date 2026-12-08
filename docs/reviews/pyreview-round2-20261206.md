# Python Code Review, Round 2: Episode 01 corrections

**Date:** 2026-12-06
**Scope:** files added or changed for the architectural-review corrections (screening, redaction, workflow, evidence store, contracts, planner, capture, CLI, eval harness, lab-config test)
**Reviewers run:** Security-Ops + Correctness (combined), Architecture. **Not re-run this round:** Performance, Readability (their round-1 findings still apply; see [pyreview-avi_core-20261206.md](pyreview-avi_core-20261206.md)).
**Static grounding:** ruff, bandit (clean after fixes). The reviewers verified findings with scratch experiments; no repository files were edited by them.

## Findings and disposition

| Sev | Finding (reviewer's breaking input) | Disposition | Regression test |
|---|---|---|---|
| **Critical** | `INSERT OR REPLACE … (rowid, …) VALUES (1, 'aud-forged', …)` overwrote evidence: the new trigger checked only the text key | **Fixed**: trigger also aborts on an existing rowid. Reproduced first, fix verified. | `test_review_round2.py::test_replace_by_rowid_with_new_key_is_blocked` (mutation-checked) |
| **Critical** | Screen ran on redacted text, so "bgp neighbor password **update** on leaf1" lost its verb and ended `observed` | **Fixed**: screen runs on the original text; only redacted text is stored or sent | `test_screen_sees_change_verbs_hidden_behind_credential_keywords` (mutation-checked) |
| Warning | Screen gaps: -ing forms, missing verbs (kill, stop, drain, wr …), homoglyph "сlear", zero-width split | **Fixed**: verb forms + NFKC + Cf stripping; non-ASCII letters → `unsupported` | `test_change_language_variants_are_refused`, `test_homoglyph_request_is_unscreenable_and_refused` |
| Warning | Past participles / passives ("should be cleared") not screened | **Documented residual risk** (THREAT_MODEL T1b). Matching them would refuse common reads ("is BGP enabled?"). | `test_known_gap_past_participles_are_not_screened` (pins the gap) |
| Warning | Topic false grounding: "ssh sessions", "OSPF neighbors", "mac address-table", "interface uptime", two devices | **Fixed**: foreign-topic list, exactly-one-device rule, "mac" removed from facts terms | `test_ungrounded_reads_need_clarification` |
| Warning | Unexpected error left no `outcome`; failing error-record lost the original exception | **Fixed**: outcome written; chained cause reported | `test_unexpected_error_still_writes_outcome`, `test_failed_error_recording_reports_original_cause` |
| Warning | Raw traceback with a secret on stderr | **Fixed**: redacted last-resort handler, exit 7 | `test_cli_never_prints_an_unredacted_traceback` |
| Warning | Stored request depended on the store's redactor | **Fixed**: workflow redacts once before `start_run` | `test_request_is_redacted_even_if_store_has_no_redactor` |
| Warning | Redaction gaps: `secret 0 X`, `sha512`, `passwords:`, `Bearer`, overlapping secrets, 1-char secret corrupting "leaf1", dict keys | **Fixed** except overlapping-secret fragment (**documented**) | `test_redaction_covers_eos_and_header_forms`, `test_short_secret_does_not_corrupt_words` |
| Suggestion | Model `reason` and `--json` output unredacted | **Fixed** | `test_model_reason_is_redacted_before_reaching_the_operator` |
| Warning | Capture: dotted/hyphen MACs, keys, deny-list provenance, `assert` in script | **Fixed**: allow-list `LIVE_SOURCES`, explicit checks. Lab addressing kept deliberately (documented). | `test_sanitizer_handles_all_mac_formats_and_keys`, `test_capture_provenance_is_an_allow_list` |
| Warning (arch) | Eval harness imported wiring from the CLI; duplicated workflow assembly | **Fixed**: `avi_core/wiring.py` composition root | existing tests |
| Warning (arch) | `SpyCollector` defined three times | **Fixed**: `avi_core/collector/recording.py` (composition, any backend) | existing tests |
| Warning (arch) | Untyped lifecycle callback; stringly-typed provenance | **Fixed**: `Callable[[str], RunResult]`; `CollectedData.is_fixture` | — |
| Suggestion (arch) | `_ask` too long | **Fixed**: `_plan()` extracted | — |
| Suggestion (arch) | `RunResult` drifting toward a god object | `to_dict()` added; discriminated union **tracked** for Ep05 | — |
| Suggestion (arch) | Refusal text names "Episode 01" | **Kept**: the review brief requires the refusal to say Episode 01 is read-only | — |

## Verification

- 225 offline tests pass; ruff and bandit clean (annotated false positives only).
- Mutation checks: removing the rowid clause, screening redacted text, disabling grounding, and returning unrecorded results each make a named test fail.
