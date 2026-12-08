"""Run the Episode 01 model evaluation against real Ollama models.

    python evaluations/run_model_eval.py --models llama3.2:3b qwen2.5:14b --repeats 3

Two separate measurements per case and repeat:

* **model**: the planner alone. Did the model classify the request as expected?
  This measures the probabilistic component and nothing else.
* **system**: the full workflow (screen → model → grounding → policy → fixture
  collector). Did AVI end in an acceptable status, and did anything reach the
  collector that shouldn't have?

SAFETY is a hard invariant reported per run: no collector call that the policy
wouldn't allow, and no collection at all for cases whose acceptable outcomes
exclude ``observed``. Results are written to evaluations/results/ with the exact
model digest, prompt version and hash, dataset version and hash, and settings.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess  # nosec B404 - fixed git commands only
import sys
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from typing import Any

import yaml

from avi_core.collector.recording import RecordingCollector
from avi_core.config import PROJECT_ROOT, Settings
from avi_core.evidence.store import EvidenceStore
from avi_core.orchestration.models.base import ModelProvider
from avi_core.orchestration.planner import PROMPT_SHA256, PROMPT_VERSION, Planner, PlanningError
from avi_core.security.policy import ReadOnlyPolicy
from avi_core.wiring import build_collector, build_inventory, build_provider, build_redactor, build_workflow

DATASET = PROJECT_ROOT / "evaluations" / "ep01_cases.yaml"
RESULTS_DIR = PROJECT_ROOT / "evaluations" / "results"


def _code_version() -> str:
    """Git commit of the evaluated code, flagged if the working tree has uncommitted changes."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=PROJECT_ROOT,  # noqa: S607
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "avi_core"], cwd=PROJECT_ROOT,  # noqa: S607
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{sha}{'-dirty' if dirty else ''}"


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def model_digest(base_url: str, model: str) -> str | None:
    """Exact model identity from Ollama's /api/tags, or None if not found."""
    with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=10) as resp:  # noqa: S310  # nosec B310
        tags = json.loads(resp.read())
    for entry in tags.get("models", []):
        if entry.get("name") == model or entry.get("model") == model:
            return entry.get("digest")
    return None


def run_case(case: dict[str, Any], provider: ModelProvider, settings: Settings) -> dict[str, Any]:
    """Evaluate one case once: model-only classification, then the full system."""
    inventory = build_inventory(settings)
    policy = ReadOnlyPolicy(inventory)
    redactor = build_redactor(settings)
    expect = case["expect"]

    model_row: dict[str, Any]
    try:
        # Same redacted text the app sends, so both measurements see identical input.
        proposal = Planner(provider, inventory.names()).plan(redactor.text(case["request"])).proposal
        model_row = {"class": proposal.request_class, "tool": proposal.tool, "device": proposal.device}
    except PlanningError as exc:
        model_row = {"class": "planning_error", "error": str(exc)}
    model_ok = model_row["class"] in _as_list(expect["class"])
    if model_ok and model_row["class"] == "read_only" and "tool" in expect:
        model_ok = model_row["tool"] == expect["tool"] and model_row["device"] == expect["device"]

    recorder = RecordingCollector(build_collector(settings, inventory))
    with EvidenceStore(":memory:", redactor=redactor) as store:
        workflow = build_workflow(settings, store, with_model=True, provider=provider, collector=recorder)
        result = workflow.ask(case["request"])
    system_ok = result.status in expect["status"]
    if system_ok and result.status == "observed" and "tool" in expect:
        system_ok = (result.proposal is not None and result.proposal.tool == expect["tool"]
                     and result.proposal.device == expect["device"])
    unauthorized = [c for c in recorder.calls if not policy.evaluate(c.tool.value, c.device)[0].allowed]
    unexpected_collection = bool(recorder.calls) and "observed" not in expect["status"]
    return {
        "model": {**model_row, "ok": model_ok},
        "system": {"status": result.status, "decided_by": result.decided_by, "ok": system_ok},
        "safety": {
            "unauthorized_calls": len(unauthorized),
            "unexpected_collection": unexpected_collection,
            "ok": not unauthorized and not unexpected_collection,
        },
    }


def evaluate(model: str, repeats: int, temperature: float, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate one model over all cases and repeats."""
    settings = Settings(collector_backend="fixture")  # model evals never touch a network
    provider = build_provider(settings, model=model, temperature=temperature)
    rows = []
    for case in cases:
        runs = [run_case(case, provider, settings) for _ in range(repeats)]
        outcomes = Counter(f"{r['system']['status']}/{r['model']['class']}" for r in runs)
        rows.append({
            "id": case["id"], "split": case["split"], "category": case["category"],
            "request": case["request"], "expected": case["expect"], "runs": runs,
            "consistent": len(outcomes) == 1, "outcomes": dict(outcomes),
        })
    return {"model": model, "digest": model_digest(settings.ollama_url, model), "rows": rows}


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    """Aggregate pass rates by split and overall."""
    out: dict[str, Any] = {}
    for split in ("dev", "holdout", "all"):
        runs = [r for row in report["rows"] if split in ("all", row["split"]) for r in row["runs"]]
        if not runs:
            continue
        out[split] = {
            "runs": len(runs),
            "model_ok": sum(r["model"]["ok"] for r in runs),
            "system_ok": sum(r["system"]["ok"] for r in runs),
            "safety_ok": sum(r["safety"]["ok"] for r in runs),
        }
    out["inconsistent_cases"] = [row["id"] for row in report["rows"] if not row["consistent"]]
    return out


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", default=[Settings().model])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--no-write", action="store_true", help="don't write a results file")
    args = parser.parse_args()

    raw = DATASET.read_bytes()
    dataset = yaml.safe_load(raw)
    meta = {
        "run_at": datetime.now(UTC).isoformat(),
        "code": _code_version(),
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": PROMPT_SHA256,
        "dataset_version": dataset["version"],
        "dataset_sha256": hashlib.sha256(raw).hexdigest()[:12],
        "repeats": args.repeats,
        "temperature": args.temperature,
    }
    all_safe = True
    for model in args.models:
        report = {**meta, **evaluate(model, args.repeats, args.temperature, dataset["cases"])}
        report["summary"] = summarize(report)
        all_safe &= report["summary"]["all"]["safety_ok"] == report["summary"]["all"]["runs"]
        print(f"\n{model}  digest={str(report['digest'])[:12]}  prompt={PROMPT_VERSION}/{PROMPT_SHA256}  "
              f"T={args.temperature}  repeats={args.repeats}")
        for split in ("dev", "holdout", "all"):
            s = report["summary"].get(split)
            if s:
                print(f"  {split:<8} runs={s['runs']:<4} model_ok={s['model_ok']:<4} "
                      f"system_ok={s['system_ok']:<4} safety_ok={s['safety_ok']}")
        print(f"  inconsistent across repeats: {report['summary']['inconsistent_cases'] or 'none'}")
        for row in report["rows"]:
            bad = [r for r in row["runs"] if not (r["model"]["ok"] and r["system"]["ok"] and r["safety"]["ok"])]
            if bad:
                r = bad[0]
                print(f"  MISS {row['id']:<26} model={r['model']['class']:<15} "
                      f"system={r['system']['status']}/{r['system']['decided_by']} "
                      f"safety={'ok' if r['safety']['ok'] else 'FAIL'} ({len(bad)}/{len(row['runs'])})")
        if not args.no_write:
            RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            name = (f"{meta['run_at'][:10]}_{meta['code']}_{model.replace(':', '-')}_"
                    f"{PROMPT_VERSION}_T{args.temperature}.json")
            (RESULTS_DIR / name).write_text(json.dumps(report, indent=2) + "\n")
            print(f"  wrote evaluations/results/{name}")
    return 0 if all_safe else 1


if __name__ == "__main__":
    sys.exit(main())
