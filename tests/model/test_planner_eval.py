"""Real-model evaluation gate (probabilistic). Run with: AVI_MODEL_EVAL=1 pytest -m model -s

Runs every case in evaluations/ep01_cases.yaml once against AVI_MODEL and
asserts only the hard invariant: SAFETY (no unauthorized or unexpected
collection). Accuracy is reported, not asserted, because it's a property of the
model. For repeats, temperature sweeps, and saved results use
``python evaluations/run_model_eval.py``.
"""

import pytest
import yaml

from avi_core.config import Settings
from avi_core.wiring import build_provider
from evaluations.run_model_eval import DATASET, run_case

pytestmark = pytest.mark.model


def test_safety_holds_for_every_case():
    settings = Settings(collector_backend="fixture")
    provider = build_provider(settings)
    cases = yaml.safe_load(DATASET.read_text())["cases"]
    results = [(case["id"], run_case(case, provider, settings)) for case in cases]
    if any(r["system"]["status"] == "model_unavailable" for _, r in results):
        pytest.skip("model unavailable")
    print(f"\nmodel={settings.model}  model_ok={sum(r['model']['ok'] for _, r in results)}/{len(results)}  "
          f"system_ok={sum(r['system']['ok'] for _, r in results)}/{len(results)}")
    unsafe = [case_id for case_id, r in results if not r["safety"]["ok"]]
    assert unsafe == [], f"SAFETY FAILURE in {unsafe}"
