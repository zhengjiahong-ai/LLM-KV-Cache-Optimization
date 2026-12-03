from __future__ import annotations

import pytest

from kvopt.workload.phase5_formal_campaign import (
    FormalCampaignError,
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
