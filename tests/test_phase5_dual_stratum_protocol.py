from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from kvopt.profiling.phase5_formal_analysis import SYSTEM_IDS
from kvopt.workload.phase5_dual_stratum_protocol import (
    BFCL_CALIBRATION_GROUPS,
    BFCL_FORMAL_GROUPS,
    STRATA,
    DualStratumProtocolError,
    analyze_dual_stratum_formal_groups,
    build_dual_stratum_run_output,
    estimate_dual_stratum_calibration,
    materialize_dual_stratum_campaign_plan,
    project_dual_stratum_gpu_budget,
    validate_dual_stratum_protocol,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "phase5"
SAP = ROOT / "docs" / "experiments" / "phase5-dual-stratum-sap-v1.md"


def _validated():
    return validate_dual_stratum_protocol(
        CONFIG / "phase5-dual-stratum-formal-protocol-v2.json",
        CONFIG / "schema" / "phase5-dual-stratum-formal-protocol-v2.schema.json",
        sap_path=SAP,
    )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _calibration_rows():
    offsets = {
        "NATIVE": 6.0,
        "CONTINUUM_OFFICIAL": -4.0,
        "CONTINUUM_ADAPTED": 0.0,
        "A1_ORIGINAL": -1.0,
        "A3_SUFFIX": -3.0,
        "DVA_ER_V1": 2.0,
    }
    rows = []
    for stratum_index, stratum in enumerate(STRATA):
        for group in range(1, 5):
            for repeat in (1, 2, 3):
                for system in SYSTEM_IDS:
                    rows.append(
                        {
                            "stratum": stratum,
                            "group_id": f"{stratum}:cal:{group}",
                            "repeat_index": repeat,
                            "system_id": system,
                            "recomputed_tokens_E_minus_C": (
                                1000.0
                                + 100.0 * stratum_index
                                + 10.0 * group
                                + repeat
                                + offsets[system]
                            ),
                        }
                    )
    return rows


def _formal_rows():
    offsets = {
        "NATIVE": 6.0,
        "CONTINUUM_OFFICIAL": -4.0,
        "CONTINUUM_ADAPTED": 0.0,
        "A1_ORIGINAL": -1.0,
        "A3_SUFFIX": -3.0,
        "DVA_ER_V1": 2.0,
    }
    rows = []
    for stratum_index, stratum in enumerate(STRATA):
        for group in range(1, 9):
            for repeat in (1, 2):
                for system in SYSTEM_IDS:
                    rows.append(
                        {
                            "run_id": f"{stratum}:g{group}:{system}:r{repeat}",
                            "stratum": stratum,
                            "group_id": f"{stratum}:g{group}",
                            "repeat_index": repeat,
                            "system_id": system,
                            "status": "PASS",
                            "metric_value": (
                                1000.0
                                + 100.0 * stratum_index
                                + group
                                + repeat
                                + offsets[system]
                            ),
                        }
                    )
    return rows


def test_protocol_binds_exact_dual_strata_and_hypothesis_hierarchy() -> None:
    report = _validated()
    protocol = report["protocol"]
    assert report["status"] == "PASS_M1_FROZEN_GPU_NOT_AUTHORIZED"
    assert report["sap_sha256"] == hashlib.sha256(SAP.read_bytes()).hexdigest()
    assert protocol["execution_authorized"] is False
    assert protocol["status"] == "M1_FROZEN"
    assert protocol["campaign"]["planned_total_runs"] == 336
    bfcl = next(row for row in protocol["strata"] if row["id"] == STRATA[1])
    assert tuple(bfcl["calibration_group_ids"]) == BFCL_CALIBRATION_GROUPS
    assert tuple(bfcl["formal_group_ids"]) == BFCL_FORMAL_GROUPS
    assert protocol["hypotheses"]["primary"] == ["A3_vs_A0"]
    assert protocol["statistical_binding"]["status"] == "FINAL_M4_BINDING"


def test_protocol_validator_accepts_jointly_reviewed_state_before_freeze(
    tmp_path: Path,
) -> None:
    frozen_text = (
        CONFIG / "phase5-dual-stratum-formal-protocol-v2.json"
    ).read_text(encoding="utf-8")
    reviewed_text = frozen_text.replace(
        '"status": "M1_FROZEN"', '"status": "M4_M6_REVIEWED"', 1
    )
    reviewed_protocol = tmp_path / "reviewed-protocol.json"
    reviewed_protocol.write_text(reviewed_text, encoding="utf-8")
    report = validate_dual_stratum_protocol(
        reviewed_protocol,
        CONFIG / "schema" / "phase5-dual-stratum-formal-protocol-v2.schema.json",
        sap_path=SAP,
    )
    assert report["status"] == "PASS_M4_M6_REVIEWED_GPU_NOT_AUTHORIZED"
    assert report["protocol"]["status"] == "M4_M6_REVIEWED"
    assert report["protocol"]["execution_authorized"] is False


@pytest.mark.parametrize("phase,expected", [("CALIBRATION", 144), ("FORMAL", 192)])
def test_dual_campaign_materializes_exact_run_matrix_without_authority(
    phase: str, expected: int
) -> None:
    report = _validated()
    protocol = report["protocol"]
    field = "calibration_group_ids" if phase == "CALIBRATION" else "formal_group_ids"
    groups = {group for stratum in protocol["strata"] for group in stratum[field]}
    plan = materialize_dual_stratum_campaign_plan(
        protocol=protocol,
        phase=phase,
        workload_seal_sha256_by_group={group: _digest("seal:" + group) for group in groups},
        arrival_sha256_by_group={group: _digest("arrival:" + group) for group in groups},
        protocol_sha256=report["protocol_sha256"],
    )
    assert plan["run_count"] == expected
    assert plan["execution_authorized"] is False
    assert {row["stratum"] for row in plan["runs"]} == set(STRATA)
    assert all(row["sap_sha256"] == report["sap_sha256"] for row in plan["runs"])
    assert all(row["analysis_role"] in {"CALIBRATION", "FORMAL", "EVALUATION"} for row in plan["runs"])
    assert len({row["run_id"] for row in plan["runs"]}) == expected


def test_dual_calibration_keeps_stratum_variances_and_interaction_separate() -> None:
    report = estimate_dual_stratum_calibration(_calibration_rows())
    assert report["status"] == "PASS_FINAL_SAP_BOUND_NOT_EXECUTION_AUTHORIZATION"
    assert report["strata_pooled_as_iid"] is False
    primary = report["contrasts"]["A3_vs_A0"]
    assert set(primary["by_stratum"]) == set(STRATA)
    assert primary["inferential_status"] == "FINAL_SAP_BOUND"
    assert all(row["df_between"] == 3 for row in primary["by_stratum"].values())
    assert all(len(row["contrast_covariance_8x8"]) == 8 for row in report["covariance_by_stratum"].values())
    assert all(row["covariance_rank"] <= 3 for row in report["covariance_by_stratum"].values())
    assert all("8" in row["power_by_n"] for row in primary["by_stratum"].values())


def test_dual_formal_evaluator_reports_tiers_strata_and_interactions() -> None:
    calibration = estimate_dual_stratum_calibration(_calibration_rows())
    report = analyze_dual_stratum_formal_groups(
        _formal_rows(), calibration_report=calibration, bootstrap_resamples=50, bootstrap_seed=7
    )
    assert report["status"] == "PASS_FINAL_SAP_BOUND"
    assert report["strata_pooled_as_iid"] is False
    assert report["confirmatory_decisions_emitted"] is True
    assert set(report["strata"]) == set(STRATA)
    assert report["hypothesis_tiers"]["PRIMARY"] == ["A3_vs_A0"]
    assert "DVA_vs_A1" not in report["hypothesis_tiers"]["EXPLORATORY"]
    assert set(report["stratum_interactions"]) == {
        contrast for contrasts in report["hypothesis_tiers"].values() for contrast in contrasts
    }
    assert all(
        row["complete_group_count"] == 8 for row in report["strata"].values()
    )
    assert all(row["primary_df"] == 7 for row in report["strata"].values())
    assert all(row["interaction_status"] == "DESCRIPTIVE" for row in report["strata"].values())
    assert all(row["primary_supported"] is False for row in report["strata"].values())


def test_formal_evaluator_fails_closed_on_calibration_sap_mismatch() -> None:
    calibration = estimate_dual_stratum_calibration(_calibration_rows())
    calibration["sap_sha256"] = "0" * 64
    with pytest.raises(DualStratumProtocolError, match="SAP binding mismatch"):
        analyze_dual_stratum_formal_groups(
            _formal_rows(),
            calibration_report=calibration,
            bootstrap_resamples=10,
        )


def test_incomplete_stratum_keeps_frozen_primary_family_and_blocks_both_claims() -> None:
    rows = _formal_rows()
    target = next(
        row
        for row in rows
        if row["stratum"] == "BFCL_DERIVED_CONTROLLED_TIMING"
        and row["group_id"].endswith(":g1")
        and row["system_id"] == "DVA_ER_V1"
        and row["repeat_index"] == 1
    )
    target["status"] = "FAIL_CLOSED"
    calibration = estimate_dual_stratum_calibration(
        _calibration_rows(), bootstrap_resamples=50
    )
    report = analyze_dual_stratum_formal_groups(
        rows,
        calibration_report=calibration,
        bootstrap_resamples=50,
        bootstrap_seed=7,
    )
    assert report["primary_family_complete"] is False
    assert report["confirmatory_decisions_emitted"] is False
    assert all(
        result["primary_supported"] is False
        for result in report["strata"].values()
    )
    assert report["strata"]["SWE_BENCH"]["primary_p_holm"] >= report["strata"][
        "SWE_BENCH"
    ]["primary_p_two_sided"]
    assert report["strata"]["BFCL_DERIVED_CONTROLLED_TIMING"][
        "primary_p_holm"
    ] == 1.0


def test_resource_budget_uses_all_336_runs_and_keeps_gpu_unauthorized() -> None:
    fields = {
        "calibration": 10.0,
        "formal": 12.0,
        "startup": 2.0,
        "restart": 1.0,
        "archive": 3.0,
        "evaluator": 2.0,
    }
    timings = {
        stratum: {system: dict(fields) for system in SYSTEM_IDS} for stratum in STRATA
    }
    report = project_dual_stratum_gpu_budget(timings, failure_reserve_fraction=0.1)
    assert report["planned_runs"] == 336
    assert report["reserved_gpu_hours"] > report["raw_gpu_hours"]
    assert report["gpu_execution_authorized"] is False


def test_missing_stratum_or_pseudoreplicated_calibration_fails_closed() -> None:
    rows = _calibration_rows()
    with pytest.raises(DualStratumProtocolError, match="144 cells"):
        estimate_dual_stratum_calibration(rows[:-1])
    with pytest.raises(DualStratumProtocolError, match="eight Groups per stratum"):
        analyze_dual_stratum_formal_groups(
            [row for row in _formal_rows() if row["stratum"] == STRATA[0]],
            bootstrap_resamples=10,
        )


def test_run_output_binds_nec_serving_resources_and_all_mechanism_levels() -> None:
    metrics = {
        "status": "PASS",
        "requests": [
            {"request_id": "r1", "right_censored": False},
            {"request_id": "r2", "right_censored": True},
        ],
        "aggregates": {
            "native_prompt_tokens": 100,
            "eligible_prefix_tokens": 80,
            "native_cached_prefix_tokens": 32,
            "recomputed_tokens": 48,
            "actual_prefill_tokens": 68,
            "throughput_requests_per_second": 1.5,
            "throughput_tokens_per_second": 20.0,
            "completion_time_ms": 1000.0,
        },
    }
    output = build_dual_stratum_run_output(
        run_id="bfcl-g04-a3-r1",
        stratum="BFCL_DERIVED_CONTROLLED_TIMING",
        system_id="A3_SUFFIX",
        formal_metrics=metrics,
        mechanism_counts={f"M{index}": 0 for index in range(6)},
        resource_metrics={
            "gpu_memory_peak_mib": 8000.0,
            "policy_overhead_ms_per_decision": 0.5,
            "wall_time_seconds": 120.0,
            "archive_bytes": 2048.0,
        },
    )
    assert output["primary_metric"]["value"] == 48
    assert output["secondary_metrics"]["recomputed_tokens_N_minus_C"] == 68
    assert output["mechanism_positive_gate"] is False
    assert output["right_censoring"]["right_censored_request_count"] == 1
    assert output["bfcl_interpretation"].startswith("CONTROLLED_TIMING_ONLY")
    assert output["sap_sha256"] == hashlib.sha256(SAP.read_bytes()).hexdigest()
    assert output["analysis_role"] == "FORMAL"
