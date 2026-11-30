from __future__ import annotations

import pytest

from kvopt.workload.phase5_calibration_campaign import (
    CalibrationCampaignError,
    build_remaining_plan,
)


def _manifest() -> dict[str, object]:
    return {
        "runs": [
            {
                "run_id": f"run-{index:02d}",
                "execution_order_index": index,
                "system_id": "NATIVE",
            }
            for index in range(72)
        ]
    }


def test_remaining_plan_skips_six_completed_runs_in_frozen_order() -> None:
    completed = frozenset(f"run-{index:02d}" for index in range(6))
    plan = build_remaining_plan(manifest=_manifest(), completed_run_ids=completed)
    assert len(plan) == 66
    assert plan[0]["run_id"] == "run-06"
    assert plan[-1]["run_id"] == "run-71"


def test_remaining_plan_rejects_completed_run_outside_freeze() -> None:
    with pytest.raises(CalibrationCampaignError, match="outside"):
        build_remaining_plan(
            manifest=_manifest(), completed_run_ids=frozenset({"unknown"})
        )


def test_remaining_plan_rejects_duplicate_execution_order() -> None:
    manifest = _manifest()
    manifest["runs"][1]["execution_order_index"] = 0  # type: ignore[index]
    with pytest.raises(CalibrationCampaignError, match="permutation"):
        build_remaining_plan(manifest=manifest, completed_run_ids=frozenset())
