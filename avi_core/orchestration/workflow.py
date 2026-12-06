"""The Episode 01 observe workflow.

A fixed, deterministic sequence. No loop, no retries, no second tool call:

    request ─▶ plan (model) ─▶ authorize (policy) ─▶ collect ─▶ record

Every step leaves a record under one ``run_id``. Every failure stops the run
and says why (fail closed).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from avi_core.collector.base import Collector
from avi_core.contracts.observation import CollectedData, CollectionError
from avi_core.contracts.tools import ToolProposal
from avi_core.evidence.store import EvidenceStore
from avi_core.orchestration.models.base import ModelUnavailableError
from avi_core.orchestration.planner import Planner, PlanningError
from avi_core.security.policy import PolicyDecision, ReadOnlyPolicy

RunStatus = Literal[
    "observed",
    "declined",
    "rejected",
    "planning_error",
    "model_unavailable",
    "collection_error",
]


@dataclass(frozen=True)
class RunResult:
    """Outcome of one run. Which fields are set depends on ``status``:

    * ``observed``: proposal (ask only), decision, collected, evidence_id
    * ``collection_error``: proposal (ask only), decision, evidence_id of the error record
    * ``rejected``: decision, plus proposal on the ask path
    * ``declined``: proposal
    * ``planning_error`` / ``model_unavailable``: message only
    """

    run_id: str
    status: RunStatus
    message: str
    proposal: ToolProposal | None = None
    decision: PolicyDecision | None = None
    collected: CollectedData | None = None
    evidence_id: str | None = None


class ObserveWorkflow:
    """Coordinates planner, policy, collector, and evidence for one request."""

    def __init__(
        self,
        policy: ReadOnlyPolicy,
        collector: Collector,
        store: EvidenceStore,
        planner: Planner | None = None,
    ) -> None:
        self._policy = policy
        self._collector = collector
        self._store = store
        self._planner = planner

    def ask(self, request: str) -> RunResult:
        """Natural-language path: the model proposes, the policy decides."""
        if self._planner is None:
            raise RuntimeError("ask() requires a planner")
        run_id = self._store.start_run("ask", request)
        with self._unexpected_errors_recorded(run_id):
            return self._ask(run_id, request)

    def _ask(self, run_id: str, request: str) -> RunResult:
        assert self._planner is not None
        try:
            plan = self._planner.plan(request)
        except ModelUnavailableError as exc:
            self._store.record_audit(run_id, "planning_error", {"error": "model_unavailable", "detail": str(exc)})
            return RunResult(run_id, "model_unavailable", str(exc))
        except PlanningError as exc:
            self._store.record_audit(
                run_id,
                "planning_error",
                {"error": str(exc), "model_reply": exc.reply.text if exc.reply else None},
            )
            return RunResult(run_id, "planning_error", f"Model reply rejected: {exc}")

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
        if plan.proposal.action == "decline":
            return RunResult(run_id, "declined", plan.proposal.reason or "", proposal=plan.proposal)
        # tool and device are passed separately so the model-free observe() path shares this method.
        return self._authorize_and_collect(run_id, plan.proposal.tool, plan.proposal.device, plan.proposal)

    def observe(self, tool: str, device: str) -> RunResult:
        """Direct path, no model: the same policy and evidence apply."""
        run_id = self._store.start_run("observe", None)
        with self._unexpected_errors_recorded(run_id):
            return self._authorize_and_collect(run_id, tool, device, None)

    @contextmanager
    def _unexpected_errors_recorded(self, run_id: str) -> Iterator[None]:
        """Fail closed: an unanticipated error still leaves a terminal audit record, then propagates."""
        try:
            yield
        except Exception as exc:
            self._store.record_audit(
                run_id, "unexpected_error", {"type": type(exc).__name__, "message": str(exc)[:500]}
            )
            raise

    def _authorize_and_collect(
        self, run_id: str, tool: str | None, device: str | None, proposal: ToolProposal | None
    ) -> RunResult:
        decision, call = self._policy.evaluate(tool, device)
        self._store.record_audit(run_id, "policy_decision", decision.model_dump())
        if call is None:
            return RunResult(run_id, "rejected", decision.reason, proposal=proposal, decision=decision)
        try:
            collected = self._collector.collect(call)
        except CollectionError as exc:
            evidence_id = self._store.record_collection_error(run_id, exc, self._collector.source)
            return RunResult(
                run_id, "collection_error", str(exc),
                proposal=proposal, decision=decision, evidence_id=evidence_id,
            )
        evidence_id = self._store.record_observation(run_id, collected)
        return RunResult(
            run_id, "observed", "ok",
            proposal=proposal, decision=decision, collected=collected, evidence_id=evidence_id,
        )
