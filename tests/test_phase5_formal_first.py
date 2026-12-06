from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from kvopt.profiling.phase5_formal_analysis import SYSTEM_IDS
from kvopt.workload.phase5_dual_stratum_protocol import STRATA
from kvopt.workload.phase5_formal_first import (
    FORMAL_FIRST_SAP_SHA256,
    FORMAL_GROUPS,
    FormalFirstProtocolError,
    analyze_formal_first_groups,
    materialize_formal_first_campaign_plan,
    project_formal_first_gpu_budget,
    validate_formal_first_protocol,
)

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs/phase5/phase5-dual-stratum-formal-first-protocol-v3.json"
SCHEMA = ROOT / "configs/phase5/schema/phase5-dual-stratum-formal-first-protocol-v3.schema.json"
SAP = ROOT / "docs/experiments/phase5-dual-stratum-sap-v1.1.md"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def test_candidate_retains_history_and_schedules_only_192_formal_runs() -> None:
    report = validate_formal_first_protocol(PROTOCOL, SCHEMA, sap_path=SAP)
    protocol = report["protocol"]
    assert report["status"] == "PASS_M1_FROZEN_EXECUTION_NOT_AUTHORIZED"
    assert protocol["status"] == "M1_FROZEN"
    assert report["sap_sha256"] == FORMAL_FIRST_SAP_SHA256
    assert protocol["campaign"]["planned_gpu_runs"] == 192
    assert protocol["campaign"]["calibration"]["new_gpu_runs"] == 0
    assert protocol["campaign"]["calibration"]["swe_historical_runs"] == 72
    assert protocol["campaign"]["calibration"]["bfcl_status"] == "CANCELLED_NOT_EXECUTED"
    assert protocol["historical_calibration_provenance"]["retroactively_relabelled_as_sap_v1_1"] is False
    assert protocol["historical_calibration_provenance"]["swe_variance_substitutes_for_bfcl"] is False


def test_pending_sap_binding_cannot_materialize_formal_plan() -> None:
    protocol = copy.deepcopy(validate_formal_first_protocol(PROTOCOL, SCHEMA, sap_path=SAP)["protocol"])
    protocol["statistical_binding"]["status"] = "AWAITING_M4_SAP_V1_1"
    protocol["statistical_binding"]["sap_sha256"] = None
    groups = {group for values in FORMAL_GROUPS.values() for group in values}
    with pytest.raises(FormalFirstProtocolError, match="final M4 SAP"):
        materialize_formal_first_campaign_plan(
            protocol=protocol,
            workload_seal_sha256_by_group={group: _digest("seal:" + group) for group in groups},
            arrival_sha256_by_group={group: _digest("arrival:" + group) for group in groups},
            protocol_sha256=_digest("protocol"),
        )


def test_final_sap_binding_materializes_exact_six_system_matrix() -> None:
    protocol = copy.deepcopy(validate_formal_first_protocol(PROTOCOL, SCHEMA, sap_path=SAP)["protocol"])
    groups = {group for values in FORMAL_GROUPS.values() for group in values}
    plan = materialize_formal_first_campaign_plan(
        protocol=protocol,
        workload_seal_sha256_by_group={group: _digest("seal:" + group) for group in groups},
        arrival_sha256_by_group={group: _digest("arrival:" + group) for group in groups},
        protocol_sha256=_digest("protocol"),
    )
    assert plan["run_count"] == 192
    assert plan["execution_authorized"] is False
    assert plan["bfcl_calibration_status"] == "CANCELLED_NOT_EXECUTED"
    assert {row["stratum"] for row in plan["runs"]} == set(STRATA)
    assert {row["system_id"] for row in plan["runs"]} == set(SYSTEM_IDS)
    assert len({row["run_id"] for row in plan["runs"]}) == 192
    assert sum(row["stratum"] == "SWE_BENCH" for row in plan["runs"]) == 96
    assert sum(row["stratum"] == "BFCL_DERIVED_CONTROLLED_TIMING" for row in plan["runs"]) == 96


def test_formal_first_budget_excludes_cancelled_calibration() -> None:
    durations = {stratum: {system: 1200.0 for system in SYSTEM_IDS} for stratum in STRATA}
    report = project_formal_first_gpu_budget(durations)
    assert report["formal_runs"] == 192
    assert report["new_calibration_gpu_runs"] == 0
    assert report["base_gpu_hours"] == pytest.approx(64.0)
    assert report["requested_gpu_hours"] == pytest.approx(70.4)


def test_budget_requires_all_systems_in_each_stratum() -> None:
    durations = {stratum: {system: 1200.0 for system in SYSTEM_IDS} for stratum in STRATA}
    durations["SWE_BENCH"].pop("NATIVE")
    with pytest.raises(FormalFirstProtocolError, match="six systems"):
        project_formal_first_gpu_budget(durations)


def test_formal_first_evaluator_does_not_use_calibration_power_gate() -> None:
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
                            "metric_value": 1000.0 + 100 * stratum_index + group + repeat + offsets[system],
                        }
                    )
    report = analyze_formal_first_groups(
        rows,
        sap_sha256=FORMAL_FIRST_SAP_SHA256,
        bootstrap_resamples=50,
        bootstrap_seed=7,
    )
    assert report["calibration_power_gate_applied"] is False
    assert report["bfcl_prior_80_percent_power_guarantee"] is False
    assert report["swe_variance_used_for_bfcl"] is False
    assert all(
        row["covariance_rank"] <= 7
        and row["covariance_psd_status"] == "PASS_EIGENVALUE_CHECK"
        and row["source"] == "FORMAL_GROUP_DIFFERENCES"
        for row in report["formal_covariance_by_stratum"].values()
    )
    assert report["strata"]["BFCL_DERIVED_CONTROLLED_TIMING"]["contrasts"]["A3_vs_A0"]["prospective_power_status"] == "NOT_ESTABLISHED_NO_BFCL_GPU_CALIBRATION"


def test_formal_covariance_rank_uses_scale_aware_eigenspectrum() -> None:
    rows = []
    offsets = {
        "NATIVE": 8_000_000.0,
        "CONTINUUM_OFFICIAL": 7_000_000.0,
        "CONTINUUM_ADAPTED": 6_000_000.0,
        "A1_ORIGINAL": 5_000_000.0,
        "A3_SUFFIX": 4_000_000.0,
        "DVA_ER_V1": 3_000_000.0,
    }
    for stratum_index, stratum in enumerate(STRATA):
        for group in range(1, 9):
            for repeat in (1, 2):
                for system_index, system in enumerate(SYSTEM_IDS):
                    rows.append(
                        {
                            "run_id": f"{stratum}:g{group}:{system}:r{repeat}",
                            "stratum": stratum,
                            "group_id": f"{stratum}:g{group}",
                            "repeat_index": repeat,
                            "system_id": system,
                            "status": "PASS",
                            "metric_value": (
                                1_000_000_000.0
                                + offsets[system]
                                + group * group * (system_index + 1)
                                + repeat
                                + stratum_index * 10_000.0
                            ),
                        }
                    )
    report = analyze_formal_first_groups(
        rows,
        sap_sha256=FORMAL_FIRST_SAP_SHA256,
        bootstrap_resamples=20,
        bootstrap_seed=11,
    )
    assert all(
        covariance["covariance_rank"] <= 7
        and covariance["covariance_min_eigenvalue"]
        >= -covariance["covariance_psd_tolerance"]
        for covariance in report["formal_covariance_by_stratum"].values()
    )
