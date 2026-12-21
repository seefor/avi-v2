"""The single-device observe workflow (Episode 01).

A fixed, deterministic sequence. No loop, no retries, no second tool call:

    request ─▶ screen (code) ─▶ classify + propose (model) ─▶ grounding (code)
            ─▶ authorize (policy) ─▶ collect ─▶ record

Each layer can stop the run; ``RunResult.decided_by`` says which one did.
Only the policy can *allow* anything. Every run ends with exactly one
``outcome`` audit record. If evidence can't be written, the run stops and the
result says so; nothing is shown that wasn't recorded.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from avi_core.collector.base import Collector
from avi_core.contracts.observation import CollectedData, CollectionError
from avi_core.contracts.tools import ToolProposal
from avi_core.evidence.store import EvidenceStore, EvidenceWriteError, UnstorablePayloadError
from avi_core.orchestration.models.base import ModelUnavailableError
from avi_core.orchestration.planner import Plan, Planner, PlanningError
from avi_core.orchestration.screening import (
    REFUSAL_NON_ASCII,
    REFUSAL_STATE_CHANGE,
    ScreenResult,
    check_grounding,
    screen_request,
)
from avi_core.security.policy import PolicyDecision, ReadOnlyPolicy
from avi_core.security.redaction import Redactor

RunStatus = Literal[
    "observed",
    "refused_state_change",
    "needs_clarification",
    "unsupported",
    "rejected",
    "planning_error",
    "model_unavailable",
    "collection_error",
    "evidence_unavailable",
]
DecidedBy = Literal["request_screen", "planner", "model", "grounding", "policy", "collector", "evidence_store"]


@dataclass(frozen=True)
class RunResult:
    """Outcome of one run. Which fields are set depends on ``status``:

    * ``observed``: decision, collected, evidence_id (plus proposal on the ask path)
    * ``collection_error``: decision, evidence_id of the error record
    * ``rejected``: decision (plus proposal on the ask path)
    * ``refused_state_change`` / ``needs_clarification`` / ``unsupported``:
      message explains why; proposal if the model was consulted
    * ``planning_error`` / ``model_unavailable``: message only
    * ``evidence_unavailable``: message only; ``run_id`` is None if the run
      couldn't even be opened, and nothing collected is returned
    """

    run_id: str | None
    status: RunStatus
    message: str
    decided_by: DecidedBy
    proposal: ToolProposal | None = None
    decision: PolicyDecision | None = None
    collected: CollectedData | None = None
    evidence_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        """JSON-ready form, used by the CLI's --json output."""
        return {
            "run_id": self.run_id,
            "status": self.status,
            "message": self.message,
            "decided_by": self.decided_by,
            "evidence_id": self.evidence_id,
            "proposal": self.proposal.model_dump() if self.proposal else None,
            "decision": self.decision.model_dump() if self.decision else None,
            "collected": self.collected.model_dump(mode="json") if self.collected else None,
        }


@contextmanager
def unexpected_errors_recorded(store: EvidenceStore, run_id: str) -> Iterator[None]:
    """Fail closed: an unanticipated error is recorded, closed with an outcome, then propagates.

    If recording itself fails, the EvidenceWriteError is chained to the original
    error so the caller can report both.
    """
    try:
        yield
    except EvidenceWriteError:
        raise
    except Exception as exc:
        detail = {"type": type(exc).__name__, "message": str(exc)}
        try:
            store.record_audit(run_id, "unexpected_error", detail)
            store.record_audit(
                run_id, "outcome", {"status": "unexpected_error", "decided_by": None, **detail}
            )
        except EvidenceWriteError as write_error:
            raise write_error from exc
        raise


class ObserveWorkflow:
    """Coordinates screening, planner, policy, collector, and evidence for one request."""

    def __init__(
        self,
        policy: ReadOnlyPolicy,
        collector: Collector,
        store: EvidenceStore,
        planner: Planner | None = None,
        redactor: Redactor | None = None,
    ) -> None:
        self._policy = policy
        self._collector = collector
        self._store = store
        self._planner = planner
        self._redactor = redactor or Redactor()

    def ask(self, request: str) -> RunResult:
        """Natural-language path: code screens, the model proposes, the policy decides."""
        if self._planner is None:
            raise RuntimeError("ask() requires a planner")
        # Screen the ORIGINAL text: redaction masks words after "password"/"token",
        # which could hide a change verb ("password update"). The screen only
        # reports matched change words; the text itself goes no further.
        screen = screen_request(request)
        redacted = self._redactor.text(request)  # the only form that is stored or sent to the model
        return self._run("ask", redacted, lambda run_id: self._ask(run_id, redacted, screen))

    def observe(self, tool: str, device: str) -> RunResult:
        """Direct path, no model: the same policy and evidence apply."""
        return self._run("observe", None, lambda run_id: self._authorize_and_collect(run_id, tool, device, None))

    # --- run lifecycle -------------------------------------------------------------

    def _run(
        self, mode: Literal["ask", "observe"], request: str | None, body: Callable[[str], RunResult]
    ) -> RunResult:
        try:
            run_id = self._store.start_run(mode, request)
        except EvidenceWriteError as exc:
            return RunResult(
                None, "evidence_unavailable",
                f"Nothing was run: the evidence store is unavailable ({exc}).", "evidence_store",
            )
        try:
            with unexpected_errors_recorded(self._store, run_id):
                result = body(run_id)
                self._store.record_audit(run_id, "outcome", self._outcome_payload(result))
            return result
        except EvidenceWriteError as exc:
            cause = f" Original error: {type(exc.__cause__).__name__}." if exc.__cause__ else ""
            return RunResult(
                run_id, "evidence_unavailable",
                f"Stopped: evidence could not be persisted ({exc}). Any collected result was withheld, "
                f"and this run's record is incomplete.{cause}",
                "evidence_store",
            )
        except BaseException as exc:  # including Ctrl-C: let the operator find what was recorded
            exc.add_note(f"run {run_id}")
            raise

    @staticmethod
    def _outcome_payload(result: RunResult) -> dict[str, object]:
        return {
            "status": result.status,
            "decided_by": result.decided_by,
            "message": result.message,
            "evidence_id": result.evidence_id,
            "requested_tool": result.decision.requested_tool if result.decision else None,
            "requested_device": result.decision.requested_device if result.decision else None,
        }

    # --- steps ---------------------------------------------------------------------

    def _ask(self, run_id: str, request: str, screen: ScreenResult) -> RunResult:
        assert self._planner is not None
        self._store.record_audit(
            run_id,
            "request_screen",
            {"state_changing": screen.state_changing, "matched": list(screen.matched),
             "unscreenable": screen.unscreenable},
        )
        if screen.unscreenable:
            return RunResult(run_id, "unsupported", REFUSAL_NON_ASCII, "request_screen")
        if screen.state_changing:
            message = REFUSAL_STATE_CHANGE.format(matched="matched: " + ", ".join(screen.matched))
            return RunResult(run_id, "refused_state_change", message, "request_screen")

        plan = self._plan(run_id, request)
        if isinstance(plan, RunResult):
            return plan
        proposal = plan.proposal
        if proposal.request_class != "read_only":
            return self._model_stop(run_id, proposal)

        assert proposal.tool is not None and proposal.device is not None  # enforced by ToolProposal
        grounding = check_grounding(request, proposal.tool, proposal.device, self._policy.device_names())
        self._store.record_audit(
            run_id, "grounding_check", {"grounded": grounding.grounded, "reason": grounding.reason}
        )
        if not grounding.grounded:
            return RunResult(run_id, "needs_clarification", grounding.reason, "grounding", proposal=proposal)
        # tool and device are passed separately so the model-free observe() path shares this method.
        return self._authorize_and_collect(run_id, proposal.tool, proposal.device, proposal)

    def _plan(self, run_id: str, request: str) -> Plan | RunResult:
        """Ask the planner; map model failures to a terminal result."""
        assert self._planner is not None
        try:
            plan = self._planner.plan(request)
        except ModelUnavailableError as exc:
            self._store.record_audit(run_id, "planning_error", {"error": "model_unavailable", "detail": str(exc)})
            return RunResult(run_id, "model_unavailable", str(exc), "planner")
        except PlanningError as exc:
            self._store.record_audit(
                run_id,
                "planning_error",
                {"error": str(exc), "model_reply": exc.reply.text if exc.reply else None},
            )
            return RunResult(run_id, "planning_error", f"Model reply rejected: {exc}", "planner")
        self._store.record_audit(
            run_id,
            "model_proposal",
            {
                "provider": plan.reply.provider,
                "model": plan.reply.model,
                "raw_reply": plan.reply.text,
                "proposal": plan.proposal.model_dump(),
            },
        )
        return plan

    def _model_stop(self, run_id: str, proposal: ToolProposal) -> RunResult:
        reason = self._redactor.text(proposal.reason or "")  # model text is untrusted and may echo secrets
        if proposal.request_class == "state_changing":
            message = REFUSAL_STATE_CHANGE.format(matched=f"model: {reason}")
            return RunResult(run_id, "refused_state_change", message, "model", proposal=proposal)
        if proposal.request_class == "ambiguous":
            return RunResult(run_id, "needs_clarification", reason, "model", proposal=proposal)
        return RunResult(run_id, "unsupported", reason, "model", proposal=proposal)

    def _authorize_and_collect(
        self, run_id: str, tool: str | None, device: str | None, proposal: ToolProposal | None
    ) -> RunResult:
        decision, call = self._policy.evaluate(tool, device)
        self._store.record_audit(run_id, "policy_decision", decision.model_dump())
        if call is None:
            return RunResult(run_id, "rejected", decision.reason, "policy", proposal=proposal, decision=decision)
        attempted_at = datetime.now(UTC)
        try:
            collected = self._collector.collect(call)
            # If this write fails, EvidenceWriteError propagates and the result is withheld.
            evidence_id = self._record(run_id, collected, attempted_at)
        except CollectionError as exc:
            evidence_id = self._store.record_collection_error(run_id, exc, self._collector.source, attempted_at)
            return RunResult(
                run_id, "collection_error", self._redactor.text(str(exc)), "collector",
                proposal=proposal, decision=decision, evidence_id=evidence_id,
            )
        return RunResult(
            run_id, "observed", "ok", "collector",
            proposal=proposal, decision=decision, collected=collected, evidence_id=evidence_id,
        )

    def _record(self, run_id: str, collected: CollectedData, attempted_at: datetime) -> str:
        try:
            return self._store.record_observation(run_id, collected, attempted_at)
        except UnstorablePayloadError as exc:  # the data is the problem, not the store
            raise CollectionError(
                "parse", collected.device, collected.tool.value, str(exc), collected.source
            ) from exc
