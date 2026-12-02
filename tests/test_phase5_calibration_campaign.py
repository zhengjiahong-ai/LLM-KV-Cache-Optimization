from __future__ import annotations

from pathlib import Path

import pytest

from kvopt.workload.phase5_calibration_campaign import (
    CalibrationCampaignError,
    build_remaining_plan,
    completed_archive_paths,
)


def _manifest() -> dict[str, object]:
    return {
        "runs": [
            {
                "run_id": f"run-{index:02d}",
                "group_id": f"SWE_G{index // 18 + 1:02d}",
                "repeat_index": index // 6 % 3 + 1,
                "execution_order_index": index % 6,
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
    with pytest.raises(CalibrationCampaignError, match="six-system"):
        build_remaining_plan(manifest=manifest, completed_run_ids=frozenset())


def test_remaining_plan_preserves_frozen_manifest_order() -> None:
    manifest = _manifest()
    runs = manifest["runs"]
    runs[6], runs[8] = runs[8], runs[6]  # type: ignore[index]
    plan = build_remaining_plan(manifest=manifest, completed_run_ids=frozenset())
    assert plan[6]["run_id"] == "run-08"
    assert plan[8]["run_id"] == "run-06"


def test_completed_archive_paths_loads_failed_campaign_ledger(tmp_path) -> None:
    ledger = tmp_path / "ledger.json"
    ledger.write_text(
        """{
  "schema_version": "phase5.swe_calibration_serial_campaign.v1",
  "status": "FAIL_CLOSED",
  "automatic_retry_allowed": false,
  "completed": [
    {"archive_path": "/evidence/run-00.tar.gz"},
    {"archive_path": "/evidence/run-01.tar.gz"}
  ]
}\n""",
        encoding="utf-8",
    )
    assert completed_archive_paths(
        explicit_archives=(), resume_ledger=ledger
    ) == (
        Path("/evidence/run-00.tar.gz"),
        Path("/evidence/run-01.tar.gz"),
    )


def test_completed_archive_paths_rejects_non_failed_ledger(tmp_path) -> None:
    ledger = tmp_path / "ledger.json"
    ledger.write_text(
        """{
  "schema_version": "phase5.swe_calibration_serial_campaign.v1",
  "status": "RUNNING",
  "automatic_retry_allowed": false,
  "completed": [{"archive_path": "/evidence/run-00.tar.gz"}]
}\n""",
        encoding="utf-8",
    )
    with pytest.raises(CalibrationCampaignError, match="immutable failed"):
        completed_archive_paths(explicit_archives=(), resume_ledger=ledger)
