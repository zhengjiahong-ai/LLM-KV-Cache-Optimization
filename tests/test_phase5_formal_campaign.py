from __future__ import annotations

import pytest

from kvopt.workload.phase5_formal_campaign import (
    FormalCampaignError,
    prepare_formal_runtime_workdir,
    validate_formal_execution_order,
)


def _plan() -> dict[str, object]:
    rows = []
    for index in range(192):
        rows.append(
            {
                "run_id": f"run-{index}",
                "stratum": "SWE_BENCH" if index < 96 else "BFCL_DERIVED_CONTROLLED_TIMING",
            }
        )
    return {"runs": rows}


def test_formal_campaign_accepts_exact_96_plus_96() -> None:
    assert len(validate_formal_execution_order(_plan())) == 192


def test_formal_campaign_rejects_duplicate_or_wrong_stratum_count() -> None:
    duplicate = _plan()
    duplicate["runs"][1]["run_id"] = "run-0"  # type: ignore[index]
    with pytest.raises(FormalCampaignError, match="duplicated"):
        validate_formal_execution_order(duplicate)
    wrong = _plan()
    wrong["runs"][95]["stratum"] = "BFCL_DERIVED_CONTROLLED_TIMING"  # type: ignore[index]
    with pytest.raises(FormalCampaignError, match=r"96\+96"):
        validate_formal_execution_order(wrong)


def test_formal_runtime_workdir_isolates_relative_official_outputs(
    tmp_path,
) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    output_root = tmp_path / "artifacts" / "formal-campaign"
    workdir = prepare_formal_runtime_workdir(
        output_root=output_root,
        run_id="phase5-formal-swe-G05-r1-continuum_official",
    )

    relative_output = workdir / "continuum_exp" / "scheduler_timestamps"
    relative_output.parent.mkdir()
    relative_output.write_text("official runtime output\n", encoding="utf-8")

    assert relative_output.is_file()
    assert not (repository / "continuum_exp").exists()
    with pytest.raises(FormalCampaignError, match="workdir already exists"):
        prepare_formal_runtime_workdir(
            output_root=output_root,
            run_id="phase5-formal-swe-G05-r1-continuum_official",
        )
